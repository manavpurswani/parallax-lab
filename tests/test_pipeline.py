from datetime import date

import pytest

from parallax import evaluate, ingest, runs
from parallax.detectors import ModelUnavailable


def test_synthetic_clip_is_a_test_set_without_audio(crossing):
    assert crossing["test_set"] and crossing["delete_after"] is None
    assert crossing["terms"]["analysis_allowed"] == "yes"
    assert len(crossing["sha256"]) == 64


def test_run_record_has_everything_rule_5_lists(crossing_run):
    r = crossing_run
    assert r["video"]["sha256"] and r["video"]["frame_range"] == [0, 250]
    assert r["model"]["model_id"] == "blob-synthetic" and r["model"]["version"]
    assert r["tracker"]["name"] == "SORT" and r["tracker"]["version"] and r["tracker"]["settings"]
    assert r["libraries"]["supervision"] and r["libraries"]["trackers"]
    assert r["hardware"]["os"] and "seed" in r and r["created_at"]
    assert r["outputs"]["tracks.json"]


def test_track_ids_are_renumbered_per_run(crossing_run):
    ids = {o[6] for fr in runs.get_tracks(crossing_run["run_id"])["frames"] for o in fr["o"]}
    assert ids == set(range(1, len(ids) + 1))


def test_sort_scores_on_crossing_scene(crossing_run):
    e = evaluate.evaluate_run(crossing_run["run_id"])
    assert e["tracking"]["status"] == "ok"
    assert e["tracking"]["MOTA"] > 0.9 and e["tracking"]["IDF1"] > 0.9
    assert e["detection"]["disc"]["all"]["recall"] > 0.9
    assert any(f["type"] == "merge" for f in e["failures"])  # touching shapes merge, and the lab says so


def test_unknown_model_stops_without_fallback(crossing):
    with pytest.raises(ModelUnavailable):
        runs.execute(runs.RunSpec(video_id=crossing["id"], model_id="does-not-exist"))


def test_explicit_missing_device_is_an_error(monkeypatch):
    from parallax import detectors

    torch = pytest.importorskip("torch")
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: False)
    with pytest.raises(ModelUnavailable):
        detectors.resolve_device("mps")


def test_terms_that_forbid_analysis_are_refused(tmp_path, crossing):
    src = ingest.video_path(crossing)
    terms = ingest.SourceTerms(origin="a public webcam", owner="someone else", terms="no analysis allowed",
                               terms_checked=date.today(), analysis_allowed="no")
    with pytest.raises(ingest.TermsForbidAnalysis):
        ingest.ingest(src, terms)


def test_tampered_clip_is_detected(tmp_path, crossing):
    from parallax import synth

    meta = synth.ingest_scene("dwell")
    p = ingest.video_path(meta)
    data = p.read_bytes()
    p.write_bytes(data + b"\0")
    try:
        with pytest.raises(RuntimeError, match="hash"):
            runs.execute(runs.RunSpec(video_id=meta["id"], model_id="blob-synthetic"))
    finally:
        p.write_bytes(data)


def test_retention_sweep_deletes_expired_non_test_clips(crossing):
    meta = ingest.update_video(crossing["id"], test_set=False, delete_after="2000-01-01")
    try:
        assert crossing["id"] in ingest.sweep_retention(apply=False)
    finally:
        ingest.update_video(meta["id"], test_set=True)
    assert crossing["id"] not in ingest.sweep_retention(apply=False)


def test_rfdetr_classes_are_mapped_by_name_not_by_coco_id():
    """RF-DETR class_id is a COCO category id (person=1, handbag=31); class_names is an 80-name list."""
    import numpy as np
    import supervision as sv

    from parallax.detectors import COCO80, ModelUnavailable
    from parallax.detectors.rfdetr_det import class_indices

    det = sv.Detections(xyxy=np.zeros((3, 4)), confidence=np.ones(3), class_id=np.array([1, 3, 31]),
                        data={"class_name": np.array(["person", "car", "handbag"])})
    idx = class_indices(det, list(COCO80))
    assert [COCO80[i] for i in idx] == ["person", "car", "handbag"]
    bare = sv.Detections(xyxy=np.zeros((1, 4)), confidence=np.ones(1), class_id=np.array([1]))
    with pytest.raises(ModelUnavailable):
        class_indices(bare, list(COCO80))


def test_reproduction_of_a_deterministic_run_is_exact(crossing_run):
    from parallax import runs

    rep = runs.reproduce(crossing_run["run_id"])
    assert rep["verdict"] == "reproduced" and rep["max_box_deviation_px"] == 0
    assert runs.get_record(rep["reproduction"])["spec"]["note"] == f"Reproduction of {crossing_run['run_id']}"
