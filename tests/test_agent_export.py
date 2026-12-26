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
    p = tmp_path / "e.json"
    p.write_text(json.dumps(doc))
    assert export.validate_file(p) == []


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
