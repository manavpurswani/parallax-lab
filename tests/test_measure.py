import pytest

from parallax import measure, runs, synth


def _geo(meta, **kw):
    s = meta["synthetic"]
    return measure.Geometry(lines=[{"id": "L1", "a": s["line"][0], "b": s["line"][1]}],
                            zones=[{"id": "Z1", "polygon": s["zone"]}] if s["zone"] else [], anchor="center", **kw)


def test_counts_match_truth_with_sort(crossing, crossing_run):
    a = measure.analyze(crossing_run["run_id"], _geo(crossing, bucket_s=5))
    line = a["lines"][0]
    assert line["status"] == "validated"
    assert line["true_total"] == 8
    assert line["total"] == 8 and line["count_error"] == 0
    by = {(s["class"], s["direction"]): (s["total"], s["true_total"]) for s in line["series"]}
    assert by[("disc", "in")] == (2, 2) and by[("block", "out")] == (3, 3)
    assert all(p["low"] <= p["value"] <= p["high"] for s in line["series"] for p in s["points"])


def test_uncalibrated_speeds_are_pixels(crossing, crossing_run):
    a = measure.analyze(crossing_run["run_id"], _geo(crossing))
    assert a["speed_unit"] == "px/s"
    assert all(s["unit"] == "px/s" for s in a["speeds"])


def test_speed_on_calibrated_perspective_scene_is_within_5_percent():
    meta = synth.ingest_scene("perspective")
    r = runs.execute(runs.RunSpec(video_id=meta["id"], model_id="blob-synthetic", tracker="ocsort"))
    c = meta["synthetic"]["calibration"]
    cal = {"image_px": c["image_px"], "ground_m": c["ground_m"],
           "check": {"a_px": c["image_px"][0], "b_px": c["image_px"][1], "distance_m": 19.0}}
    a = measure.analyze(r["run_id"], measure.Geometry(calibration=cal, anchor="center"))
    assert a["speed_unit"] == "m/s" and a["calibration_check"]["passed"]
    sc = a["speed_check"]
    assert sc and len(sc["tracks"]) >= 5
    assert sc["max_abs_relative_error"] < 0.05


def test_failed_calibration_check_falls_back_to_pixels_and_says_so():
    meta = synth.ingest_scene("perspective")
    r = runs.list_runs(meta["id"])[0]
    c = meta["synthetic"]["calibration"]
    cal = {"image_px": c["image_px"], "ground_m": c["ground_m"],
           "check": {"a_px": c["image_px"][0], "b_px": c["image_px"][1], "distance_m": 25.0}}
    a = measure.analyze(r["run_id"], measure.Geometry(calibration=cal, anchor="center"))
    assert not a["calibration_check"]["passed"] and a["speed_unit"] == "px/s"


def test_dwell_stays_have_ranges():
    meta = synth.ingest_scene("dwell")
    r = runs.execute(runs.RunSpec(video_id=meta["id"], model_id="blob-synthetic", tracker="sort"))
    a = measure.analyze(r["run_id"], measure.Geometry(zones=[{"id": "Z", "polygon": meta["synthetic"]["zone"]}],
                                                      anchor="center"))
    z = a["zones"][0]
    truth = sorted(s["dwell_s"] for s in meta["synthetic"]["zone_stays"])
    got = sorted(s["dwell_s"] for s in z["stays"] if not s["partial"])
    assert len(got) == len(truth)
    for g, t in zip(got, truth):
        assert abs(g - t) <= 0.2
    assert all(s["low_s"] <= s["dwell_s"] <= s["high_s"] for s in z["stays"])


def test_duplicate_geometry_ids_rejected(crossing, crossing_run):
    with pytest.raises(ValueError):
        measure.analyze(crossing_run["run_id"], measure.Geometry(
            lines=[{"id": "A", "a": [0, 0], "b": [1, 1]}], zones=[{"id": "A", "polygon": [[0, 0], [1, 0], [1, 1]]}]))


def test_zone_occupancy_is_time_weighted_and_validated_against_labels():
    meta = synth.ingest_scene("dwell")
    r = runs.list_runs(meta["id"])[0] if runs.list_runs(meta["id"]) else runs.execute(
        runs.RunSpec(video_id=meta["id"], model_id="blob-synthetic", tracker="sort"))
    a = measure.analyze(r["run_id"], measure.Geometry(zones=[{"id": "Z", "polygon": meta["synthetic"]["zone"]}],
                                                      anchor="center", bucket_s=2))
    occ = a["zones"][0]["occupancy_by_class"]
    assert occ and all(c["status"] == "validated" for c in occ)
    for c in occ:
        assert c["error"]["scope"] == "this clip" and c["error"]["labelled_frames"] > 0
        for p in c["points"]:
            if p["value"] is None:
                continue
            assert p["low"] <= p["value"] <= p["high"]
            assert p["low"] - 1e-9 <= p["true"] <= p["high"] + 1e-9
            assert abs(p["value"] - p["true"]) < 0.25


def test_frame_weights_cap_dropped_frame_gaps():
    frames = [{"f": 0, "t": 0.0}, {"f": 1, "t": 0.1}, {"f": 2, "t": 1.1}, {"f": 3, "t": 1.2}]
    w = measure._frame_weights(frames, fps=10)
    assert w == pytest.approx([0.1, 0.2, 0.1, 0.1])  # the 1 s gap counts as two frame periods, not one second


def test_error_stats():
    st = measure._error_stats({"-1": 5, "0": 90, "1": 5})
    assert st["labelled_frames"] == 100 and st["mean_error"] == 0 and st["sd_error"] == pytest.approx(0.3162, abs=1e-3)
    assert st["error_p05"] == -1 and st["error_p95"] == 0


def test_pooled_count_error_only_pools_the_same_counting_rule(monkeypatch):
    from parallax import measure as m

    base = {"kind": "count", "model": "m", "tracker": "t", "video_id": "v1", "pred_total": 11, "true_total": 10}
    log = [base, {**base, "count_rule": "once_per_track", "pred_total": 9, "video_id": "v2"}]
    monkeypatch.setattr(m, "_load_validation", lambda: log)
    assert m.pooled_count_error("m", "t", rule="every_crossing")["relative_error_max"] == 0.1  # old entries
    once = m.pooled_count_error("m", "t", rule="once_per_track")
    assert once["checks"] == 1 and once["relative_error_min"] == -0.1
    with pytest.raises(ValueError):
        m.line_events({}, [], "center", [], rule="sometimes")
