"""Count-accuracy harness on tiny fake datasets where the answer is known (no real footage needed)."""

import cv2
import numpy as np
import pytest

from parallax import countcheck as cc
from parallax import paths
from parallax.detectors import FrameDetections
from parallax.geometry import Line

W, H, N = 400, 400, 40


def _walker(i):
    """One object walking straight down the frame, 10 px per frame."""
    y = 10 + i * 9.5
    return [180.0, y - 40, 220.0, y]


def _frames(boxes_per_frame):
    return [{"f": i + 1, "t": i / 10, "o": [[*b, 1.0, 0, tid] for tid, b in objs]}
            for i, objs in enumerate(boxes_per_frame)]


def test_count_lines_counts_crossings_and_respects_ignored_regions():
    frames = _frames([[(1, _walker(i))] for i in range(N)])
    lines = [Line("h", (0, 200), (W, 200)), Line("v", (300, 0), (300, H))]
    got = cc.count_lines(frames, lines, [])
    assert got["h"]["count"] == 1 and got["v"]["count"] == 0
    assert cc.count_lines(frames, lines, [[150, 150, 250, 250]])["h"]["count"] == 0


def test_once_per_track_ignores_jitter_on_the_line():
    ys = [150, 190, 205, 195, 210, 198, 215, 260]  # wobbles across y=200 before moving on
    frames = _frames([[(1, [180.0, y - 40, 220.0, y])] for y in ys])
    lines = [Line("h", (0, 200), (W, 200))]
    assert cc.count_lines(frames, lines, [], rule="every_crossing")["h"]["count"] == 5
    assert cc.count_lines(frames, lines, [], rule="once_per_track")["h"]["count"] == 1
    back = _frames([[(1, [180.0, y - 40, 220.0, y])] for y in (150, 210, 250, 190, 150)])  # crosses and returns
    assert cc.count_lines(back, lines, [], rule="once_per_track")["h"]["count"] == 0


def test_summary_and_bootstrap():
    rows = [{"sequence": s, "line": ln, "true": 10, "pred": 10, "low": 9, "high": 11}
            for s in "abcde" for ln in ("h", "v")]
    s = cc._summary(rows)
    assert s["relative_error"] == 0 and s["app_range_covers_truth"] == 1 and s["within_10_percent"] == 1
    assert cc.bootstrap(rows)["relative_error"] == [0.0, 0.0]
    rows[0]["pred"] = 20  # one sequence over-counts: the interval must widen to include it
    iv = cc.bootstrap(rows)["relative_error"]
    assert iv[0] == 0.0 and iv[1] > 0.15
    assert cc.bootstrap(rows[:6])["relative_error"] is None  # three clips: no interval rather than a false one


def _fake_mot17():
    d = paths.datasets_dir() / "mot17" / "mot17" / "val" / "MOT17-99-FRCNN"
    (d / "img1").mkdir(parents=True, exist_ok=True)
    (d / "gt").mkdir(exist_ok=True)
    (d / "seqinfo.ini").write_text(f"[Sequence]\nframeRate=10\nimWidth={W}\nimHeight={H}\n")
    rows = []
    for i in range(N):
        cv2.imwrite(str(d / "img1" / f"{i + 1:06d}.jpg"), np.zeros((H, W, 3), np.uint8))
        x1, y1, x2, y2 = _walker(i)
        rows.append(f"{i + 1},1,{x1},{y1},{x2 - x1},{y2 - y1},1,1,1.0")
        rows.append(f"{i + 1},2,10,10,30,60,0,7,1.0")  # a distractor the truth must leave out
    (d / "gt" / "gt.txt").write_text("\n".join(rows) + "\n")


class _FakeDetector:
    class_names = ["person", "car"]

    def __init__(self):
        self.i = 0

    def detect(self, frame, threshold=0.1):
        b = _walker(self.i)
        self.i += 1
        return FrameDetections(np.array([b, [300, 300, 340, 340]], np.float32), np.array([0.9, 0.9], np.float32),
                               np.array([0, 1], np.int32))  # the car is not a target class for people counts

    def info(self):
        return {"model_id": "fake", "name": "Fake", "version": "1", "connector_revision": 1, "device": "cpu"}


def test_run_end_to_end_on_a_known_answer(monkeypatch):
    _fake_mot17()
    seqs = cc.sequences("mot17")
    assert [s["name"] for s in seqs] == ["MOT17-99"]
    gt, ignored = cc.truth("mot17", seqs[0])
    assert all(len(f["o"]) == 1 for f in gt) and ignored == []

    import parallax.detectors as det

    monkeypatch.setattr(det, "create", lambda model_id, device="auto": _FakeDetector())
    r = cc.run("mot17", "fake", tracker="bytetrack")
    assert r["format"] == "parallax.countcheck" and r["license"]["license"] == "CC BY-NC-SA 3.0"
    by_line = {row["line"]: row for row in r["results"]["once_per_track"]["rows"]}
    # the walker crosses every horizontal line once and no vertical line; the prediction must agree
    assert {k: v["true"] for k, v in by_line.items()} == {"h40": 1, "h55": 1, "h70": 1, "h85": 1,
                                                          "v30": 0, "v50": 0, "v70": 0}
    assert all(v["pred"] == v["true"] for v in by_line.values())
    assert r["results"]["every_crossing"]["summary"]["all"]["relative_error"] == 0
    assert r["results"]["once_per_track"]["summary"]["all"]["relative_error"] == 0
    assert "rows" not in cc.latest("mot17")[0]["results"]["once_per_track"]
    ref = cc.reference_for("fake", "bytetrack", {"person": 10, "car": 3})
    assert [x["dataset"] for x in ref] == ["mot17"] and ref[0]["count"] == 10 and ref[0]["relative_error"] == 0
    assert ref[0]["interval_95"] is None and ref[0]["low"] is None  # one clip: no interval, so no range
    assert cc.reference_for("fake", "sort", {"person": 10}) == []
    # second run reads cached detections rather than calling the detector again
    monkeypatch.setattr(det, "create", lambda model_id, device="auto": _NoDetect())
    assert cc.run("mot17", "fake")["results"]["once_per_track"]["summary"]["all"]["relative_error"] == 0


class _NoDetect(_FakeDetector):
    def detect(self, frame, threshold=0.1):  # pragma: no cover - must not be called
        raise AssertionError("cache was not used")


def test_unknown_dataset_and_missing_data():
    with pytest.raises(ValueError):
        cc.sequences("nope")
    with pytest.raises(FileNotFoundError):
        cc.run("ua-detrac", "fake")


def test_detrac_xml_loader_reads_ignored_regions(tmp_path, monkeypatch):
    base = paths.datasets_dir() / "ua-detrac"
    (base / "images" / "MVI_20011").mkdir(parents=True, exist_ok=True)
    (base / "xml").mkdir(exist_ok=True)
    for i in (1, 2):
        cv2.imwrite(str(base / "images" / "MVI_20011" / f"img{i:05d}.jpg"), np.zeros((8, 8, 3), np.uint8))
    (base / "xml" / "MVI_20011.xml").write_text(
        '<sequence name="MVI_20011"><sequence_attribute camera_state="unstable" sence_weather="sunny"/>'
        '<ignored_region><box left="1" top="2" width="3" height="4"/></ignored_region>'
        '<frame density="1" num="1"><target_list><target id="5"><box left="10" top="20" width="30" height="40"/>'
        '<attribute vehicle_type="car"/></target></target_list></frame></sequence>')
    seq = cc.sequences("ua-detrac")[0]
    assert seq["condition"] == "sunny, camera unstable" and not seq["static_camera"]
    gt, ignored = cc.truth("ua-detrac", seq)
    assert ignored == [[1.0, 2.0, 4.0, 6.0]]
    assert gt[0]["o"] == [[10.0, 20.0, 40.0, 60.0, 1.0, 0, 5]] and gt[1]["o"] == []
    import shutil

    shutil.rmtree(base)


def test_reference_uses_single_line_error_and_flags_other_settings():
    summ = {"relative_error": 0.02, "interval_95": {"relative_error": [-0.02, 0.05], "sequences": 12, "rough": False},
            "mean_abs_relative_error_per_line": 0.13, "line_error_p05": -0.2, "line_error_p95": 0.25,
            "app_range_covers_truth": 0.6, "lines": 84}
    res = [{"dataset": "ua-detrac", "model": {"model_id": "m"}, "tracker": "bytetrack", "threshold": 0.3,
            "lines": {"anchor": "bottom_center"}, "created_at": "x", "license": cc.LICENSES["ua-detrac"],
            "results": {"once_per_track": {"summary": {"all": summ}}}}]
    ref = cc.reference_for("m", "bytetrack", {"car": 100}, threshold=0.3, anchor="bottom_center", results=res)[0]
    assert ref["settings_match"] and (ref["low"], ref["high"]) == (80, 125)  # 100/1.25 and 100/0.8
    other = cc.reference_for("m", "bytetrack", {"car": 100}, threshold=0.5, anchor="center", results=res)[0]
    assert not other["settings_match"] and other["low"] is None and len(other["mismatch"]) == 2
    assert cc.reference_for("m", "bytetrack", {"person": 3}, results=res) == []
