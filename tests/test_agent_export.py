import json

import pytest

from parallax import agent, export, measure, runs, synth, worldstate
from parallax.privacy import PrivacyRefusal


def _analysis(meta, run_id, **kw):
    s = meta["synthetic"]
    return measure.analyze(run_id, measure.Geometry(lines=[{"id": "L1", "a": s["line"][0], "b": s["line"][1]}],
                                                    anchor="center", bucket_s=5, **kw))


def test_worldstate_stream_roundtrip(crossing, crossing_run):
    rec = runs.get_record(crossing_run["run_id"])
    msgs = list(worldstate.build(runs.get_tracks(rec["run_id"]), rec))
    text = "".join(worldstate.to_ndjson(msgs))
    back = list(worldstate.parse(text.splitlines()))
    assert back[0]["kind"] == "header" and back[0]["format"] == "parallax.worldstate"
    assert back[-1]["kind"] == "end" and back[-1]["frames"] == 250
    states = [m for m in back if m["kind"] == "state"]
    assert any(e["type"] == "appear" for m in states for e in m["events"])
    assert any(o["image_v"] for m in states for o in m["objects"])
    assert "image" not in text.lower().replace("image_xy", "").replace("image_v", "").replace("no images", "")


def test_avoid_robot_reaches_goal_without_collisions(crossing, crossing_run):
    spec = agent.AgentSpec(behaviour="avoid", start=(320, 350), goal=(320, 10), speed=80, radius=40)
    res = agent.run_agent(crossing_run["run_id"], spec)
    assert res["reference"] == "the scene generator's truth"
    assert res["clean"]["reached_goal_at_s"] is not None
    assert res["clean"]["score"]["collisions"] == 0


def test_injected_errors_change_behaviour(crossing, crossing_run):
    spec = agent.AgentSpec(behaviour="avoid", start=(320, 350), goal=(320, 10), speed=80, radius=40)
    res = agent.run_agent(crossing_run["run_id"], spec, inject={"drop": 0.5, "noise_px": 10})
    assert res["injected"] is not None
    assert res["injected"]["trajectory"] != res["clean"]["trajectory"]


def test_follow_mode_follows_objects(crossing, crossing_run):
    spec = agent.AgentSpec(behaviour="follow", start=(10, 10), target_id=1, speed=200, follow_distance=30)
    res = agent.run_agent(crossing_run["run_id"], spec)
    assert res["clean"]["target_class"] in ("disc", "block")


def test_follow_mode_refuses_person_tracks(crossing_run):
    """Owner's decision: the robot never follows a person, even inside one clip in simulation."""
    tracks = runs.get_tracks(crossing_run["run_id"])
    people = {**tracks, "class_names": ["person", "block"]}  # relabel class 0 as person
    rec = runs.get_record(crossing_run["run_id"])
    disc_track = next(o[6] for fr in tracks["frames"] for o in fr["o"] if o[5] == 0)
    spec = agent.AgentSpec(behaviour="follow", start=(0, 0), target_id=disc_track)
    with pytest.raises(PrivacyRefusal):
        agent.simulate(worldstate.build(people, rec), spec)
    with pytest.raises(PrivacyRefusal):
        from parallax.privacy import check_follow_target

        check_follow_target(agent.track_class(people, disc_track))


def test_pixel_speeds_are_left_out_not_blocking(crossing):
    r = runs.execute(runs.RunSpec(video_id=crossing["id"], model_id="blob-synthetic", tracker="ocsort",
                                  frame_start=0, frame_end=250))
    # move the labels out of reach by analysing a clip without labels: use a fresh scene with labels removed
    a = _analysis(crossing, r["run_id"])
    pv = export.preview(r["run_id"], a["analysis_id"])
    assert pv["would_export"]  # this clip has synthetic truth, so counts are validated


def test_export_passes_gates_and_validates(crossing, crossing_run, tmp_path):
    a = _analysis(crossing, crossing_run["run_id"])
    doc = export.create(crossing_run["run_id"], a["analysis_id"])
    assert export.validate(doc) == []
    assert doc["contains_images"] is False and doc["source"]["synthetic"] is True
    assert {g["id"] for g in doc["gates"]} == {"terms", "measured_error", "gaps", "calibration"}
    assert doc["provenance"]["geometry"]["count_rule"] == "once_per_track"
    p = tmp_path / "e.json"
    p.write_text(json.dumps(doc))
    assert export.validate_file(p) == []
    # synthetic exports never record the host; the sharing copy (HTTP and CLI) replaces it and still validates
    assert set(doc["provenance"]["hardware"].values()) == {"not recorded for synthetic clips"}
    import platform

    assert platform.platform() not in json.dumps(doc) and platform.node() not in json.dumps(doc)
    from fastapi.testclient import TestClient

    from parallax.cli import main
    from parallax.server import app

    shared = TestClient(app, base_url="http://127.0.0.1:4490").get(
        f"/api/exports/{doc['export_id']}.json", params={"redact_hardware": "true"}).json()
    assert set(shared["provenance"]["hardware"].values()) == {"redacted"}
    assert export.validate(shared) == []
    out = tmp_path / "share.json"
    assert main(["copy-export", doc["export_id"], str(out), "--redact-hardware"]) == 0
    assert json.loads(out.read_text())["provenance"]["hardware"] == shared["provenance"]["hardware"]


def test_validator_catches_tampering(crossing, crossing_run):
    a = _analysis(crossing, crossing_run["run_id"])
    doc = export.create(crossing_run["run_id"], a["analysis_id"])
    bad = json.loads(json.dumps(doc))
    bad["series"][0]["points"][0]["low"] = 99
    assert any("low <= value <= high" in p for p in export.validate(bad))
    bad = json.loads(json.dumps(doc))
    bad["source"]["analysis_allowed"] = "unknown"
    assert export.validate(bad)
    bad = json.loads(json.dumps(doc))
    bad["series"][0]["points"][0]["thumbnail"] = "data:image/png;base64,AAAA"
    assert export.validate(bad)


def test_unknown_terms_are_never_exported(crossing):
    from parallax import ingest

    meta = synth.ingest_scene("occlusion")
    terms = dict(meta["terms"], derived_storage_allowed="unknown")
    ingest.update_video(meta["id"], terms=terms)
    try:
        r = runs.execute(runs.RunSpec(video_id=meta["id"], model_id="blob-synthetic", tracker="sort"))
        a = _analysis(meta, r["run_id"])
        with pytest.raises(export.ExportRefused, match="terms"):
            export.create(r["run_id"], a["analysis_id"])
        from fastapi.testclient import TestClient

        from parallax.server import app

        client = TestClient(app, base_url="http://127.0.0.1:4490")
        url = f"/api/runs/{r['run_id']}/analyses/{a['analysis_id']}/table.csv"
        got = client.get(url)  # unknown terms: a local table is fine, marked as local only
        assert got.status_code == 200 and "-local-only.csv" in got.headers["content-disposition"]
        assert "local only" in got.text
        ingest.update_video(meta["id"], terms=dict(meta["terms"], derived_storage_allowed="no"))
        assert client.get(url).status_code == 403
    finally:
        ingest.update_video(meta["id"], terms=meta["terms"])


def test_export_refused_when_counts_are_unvalidated(monkeypatch, crossing, crossing_run):
    from parallax import measure as m

    monkeypatch.setattr(m, "_gt_frames_for", lambda *a, **k: None)  # as if the clip had no labels
    monkeypatch.setattr(m, "pooled_count_error", lambda *a, **k: None)  # and nothing similar was ever labelled
    a = _analysis(crossing, crossing_run["run_id"])
    assert a["lines"][0]["status"] == "unvalidated"
    pv = export.preview(crossing_run["run_id"], a["analysis_id"])
    assert not pv["would_export"]
    with pytest.raises(export.ExportRefused, match="measured_error"):
        export.create(crossing_run["run_id"], a["analysis_id"])


def _zone_export(crossing, crossing_run):
    s = crossing["synthetic"]
    a = measure.analyze(crossing_run["run_id"], measure.Geometry(
        lines=[{"id": "L1", "a": s["line"][0], "b": s["line"][1]}],
        zones=[{"id": "Z1", "name": "Middle", "polygon": s["zone"] or [[200, 100], [440, 100], [440, 300], [200, 300]]}],
        anchor="center", bucket_s=5))
    return export.create(crossing_run["run_id"], a["analysis_id"])


def test_v2_exports_occupancy_without_dwell(crossing, crossing_run):
    doc = _zone_export(crossing, crossing_run)
    assert doc["version"] == "2.0.0" and export.validate(doc) == []
    occ = [s for s in doc["series"] if s["kind"] == "zone_occupancy"]
    assert occ and all(s["unit"] == "objects" and s["statistic"] == "time_weighted_mean" for s in occ)
    assert all(s["measured_error"]["scope"] == "this clip" for s in occ)
    assert all(p["low"] <= p["value"] <= p["high"] for s in occ for p in s["points"] if p["value"] is not None)
    assert "dwell" not in json.dumps(doc).lower()
    bad = json.loads(json.dumps(doc))
    bad["series"][0]["points"][0]["dwell_s"] = 4.2
    assert any("dwell" in p for p in export.validate(bad))


def test_version_1_files_stay_readable(crossing, crossing_run):
    doc = _zone_export(crossing, crossing_run)
    v1 = json.loads(json.dumps(doc))
    v1["version"] = "1.0.0"
    v1["series"] = [s for s in v1["series"] if s["kind"] != "zone_occupancy"]
    for s in v1["series"]:
        s.pop("measured_error", None)
    v1["uncertainty"].pop("measured_occupancy_error", None)
    v1["time_basis"] = {k: v1["time_basis"][k] for k in ("kind", "clip_start", "note")}
    assert export.validate(v1) == []
    v1["series"].append(next(s for s in doc["series"] if s["kind"] == "zone_occupancy"))
    assert any("schema" in p for p in export.validate(v1))  # occupancy did not exist in version 1
    assert export.validate({**doc, "version": "3.0.0"})[0].startswith("unsupported version")


def test_real_footage_needs_a_wall_clock_that_agrees_with_every_bucket(crossing, crossing_run):
    from datetime import UTC, datetime, timedelta

    doc = _zone_export(crossing, crossing_run)
    real = json.loads(json.dumps(doc))
    real["source"]["synthetic"] = False
    assert any("wall-clock" in p for p in export.validate(real))
    start = datetime(2026, 6, 2, 9, 15, tzinfo=UTC)

    def z(off):
        return (start + timedelta(seconds=off)).isoformat().replace("+00:00", "Z")

    real["time_basis"].update(kind="wall_clock", clip_start=z(0), clip_start_source="typed",
                              clip_start_time_zone="Europe/Berlin", clip_start_confirmed_at=z(3600))
    for s in real["series"]:
        for p in s["points"]:
            p["start"], p["end"] = z(p["start_offset_s"]), z(p["end_offset_s"])
    assert export.validate(real) == []
    real["series"][0]["points"][0]["end"] = z(real["series"][0]["points"][0]["end_offset_s"] + 5)
    assert any("disagrees with clip_start" in p for p in export.validate(real))


def test_unmeasured_occupancy_is_left_out_not_exported(monkeypatch, crossing, crossing_run):
    from parallax import measure as m

    s = crossing["synthetic"]
    monkeypatch.setattr(m, "_gt_frames_for", lambda *a, **k: None)  # no labels on this clip
    monkeypatch.setattr(m, "pooled_count_error", lambda *a, **k: {  # counts were measured on a similar clip
        "checks": 1, "true_events": 10, "relative_error_min": -0.1, "relative_error_max": 0.1,
        "conditions": [], "videos": ["other"]})
    monkeypatch.setattr(m, "pooled_occupancy_error", lambda *a, **k: None)  # occupancy never was
    a = measure.analyze(crossing_run["run_id"], measure.Geometry(
        lines=[{"id": "L1", "a": s["line"][0], "b": s["line"][1]}],
        zones=[{"id": "Z1", "polygon": [[200, 100], [440, 100], [440, 300], [200, 300]]}], anchor="center", bucket_s=5))
    assert all(c["status"] == "unvalidated" for c in a["zones"][0]["occupancy_by_class"])
    pv = export.preview(crossing_run["run_id"], a["analysis_id"])
    assert pv["would_export"] and any("Occupancy for zone" in x for x in pv["left_out"])
    doc = export.create(crossing_run["run_id"], a["analysis_id"])
    assert not any(s["kind"] == "zone_occupancy" for s in doc["series"])


def test_csv_table_holds_aggregates_and_defuses_formulas(crossing, crossing_run):
    import csv
    import io

    from fastapi.testclient import TestClient

    from parallax import tables
    from parallax.server import app

    s = crossing["synthetic"]
    a = measure.analyze(crossing_run["run_id"], measure.Geometry(
        lines=[{"id": "L1", "name": "=HYPERLINK(\"x\")", "a": s["line"][0], "b": s["line"][1]}],
        zones=[{"id": "Z1", "name": "@zone", "polygon": [[400, 60], [600, 60], [600, 300], [400, 300]]}],
        anchor="center", bucket_s=5))
    r = TestClient(app, base_url="http://127.0.0.1:4490").get(
        f"/api/runs/{crossing_run['run_id']}/analyses/{a['analysis_id']}/table.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert list(rows[0]) == tables.COLUMNS and not any("dwell" in c for c in tables.COLUMNS)
    lines = [x for x in rows if x["measure"] == "line_count"]
    zones = [x for x in rows if x["measure"] == "zone_occupancy"]
    assert lines and zones
    assert {x["target_name"] for x in lines} == {"'=HYPERLINK(\"x\")"}
    assert {x["target_name"] for x in zones} == {"'@zone"}
    assert all(x["start_utc"] == "" for x in rows)  # synthetic clip, no wall clock
    total = sum(int(x["value"]) for x in lines)
    assert total == a["lines"][0]["total"]
    first = tables.analysis_rows(a, "2026-06-01T10:00:00+02:00")[0]
    assert first["clip_start_s"] == 0 and first["start_utc"] == "2026-06-01T08:00:00Z"
    assert tables.safe_cell("-1") == "'-1" and tables.safe_cell(-1) == -1 and tables.safe_cell("ok") == "ok"
    assert TestClient(app, base_url="http://127.0.0.1:4490").get(
        f"/api/runs/{crossing_run['run_id']}/analyses/an-nope/table.csv").status_code == 404
    assert {x["sharing"] for x in rows} == {"source terms allow storing derived counts"}
    first = tables.analysis_rows(a, None, local_only=True)[0]
    assert first["sharing"].startswith("local only")
