"""Tracker benchmark on MOT17 (validation half), using the dataset's public detections.

Every tracker gets exactly the same boxes, so the scores compare association alone. Data
comes from the `trackers` library's mirror of MOT17 (annotations and public detections, about
2 MB; no frames). MOT17 is licensed CC BY-NC-SA 3.0 (motchallenge.net/data/MOT17, checked
2026-12-26): fine for local, non-commercial evaluation; the files stay in data/ (gitignored)
and are never committed or redistributed. Downloading requires an explicit acknowledgement.

BoT-SORT normally compensates for camera motion using the frames. Frames are not downloaded,
so it runs with that switched off, and the results say so.
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from . import paths
from .tracking import TRACKERS, Tracker
from .util import now_iso, read_json, write_json

LICENSE = {
    "dataset": "MOT17 (MOTChallenge)",
    "license": "CC BY-NC-SA 3.0",
    "url": "https://motchallenge.net/data/MOT17/",
    "checked": "2026-12-26",
    "notes": "Non-commercial use, attribution, share-alike. Some sequences come from third-party sources whose "
             "conditions may also apply. Kept locally in data/, never committed or redistributed.",
    "citation": "Milan, Leal-Taixe, Reid, Roth, Schindler. MOT16: A Benchmark for Multi-Object Tracking. arXiv:1603.00831",
}

# Frame rates from the MOT17 table on motchallenge.net (checked 2026-12-26)
FPS = {"02": 30.0, "04": 30.0, "05": 14.0, "09": 30.0, "10": 30.0, "11": 30.0, "13": 25.0}
CONDITIONS = {"02": "static camera, square", "04": "static camera, night, elevated", "05": "moving platform, street",
              "09": "static camera, low angle", "10": "moving camera, night", "11": "moving camera, mall",
              "13": "moving camera (bus), intersection"}
DETECTORS = ("FRCNN", "SDP", "DPM")


def root() -> Path:
    return paths.datasets_dir() / "mot17"


def status() -> dict:
    val = root() / "mot17" / "val"
    seqs = sorted({p.name.split("-")[1] for p in val.glob("MOT17-*")}) if val.exists() else []
    return {"downloaded": bool(seqs), "sequences": seqs, "license": LICENSE, "results": latest_results()}


def download(accept_license: bool) -> dict:
    if not accept_license:
        raise PermissionError("MOT17 is CC BY-NC-SA 3.0 (non-commercial). Confirm you accept the license to download it.")
    import trackers

    out = root()
    out.mkdir(parents=True, exist_ok=True)
    trackers.download_dataset(name="mot17", split="val", asset=["annotations", "detections"], output=str(out),
                              cache_dir=str(paths.cache_dir() / "trackers-datasets"))
    write_json(out / "LICENSE-NOTE.json", LICENSE | {"downloaded_at": now_iso()})
    return status()


def _load_dets(path: Path, min_conf: float) -> dict[int, np.ndarray]:
    raw = np.loadtxt(path, delimiter=",", ndmin=2)
    out: dict[int, np.ndarray] = {}
    for f in np.unique(raw[:, 0]).astype(int):
        r = raw[raw[:, 0] == f]
        r = r[r[:, 6] >= min_conf] if r.shape[1] > 6 else r
        xyxy = np.stack([r[:, 2], r[:, 3], r[:, 2] + r[:, 4], r[:, 3] + r[:, 5]], axis=1)
        conf = r[:, 6] if r.shape[1] > 6 else np.ones(len(r))
        out[int(f)] = np.concatenate([xyxy, conf[:, None]], axis=1)
    return out


def _normalise_conf(dets: dict[int, np.ndarray]) -> dict[int, np.ndarray]:
    """DPM scores are not in 0..1. Rescale each detector's scores to 0..1 by rank so thresholds mean the same thing."""
    allc = np.concatenate([d[:, 4] for d in dets.values() if len(d)]) if dets else np.zeros(0)
    if not len(allc) or (allc.min() >= 0 and allc.max() <= 1):
        return dets
    order = np.sort(allc)
    return {f: np.concatenate([d[:, :4], (np.searchsorted(order, d[:, 4]) / len(order))[:, None]], axis=1)
            for f, d in dets.items()}


def run(trackers_: list[str] | None = None, detector: str = "FRCNN", settings: dict | None = None,
        progress=None) -> dict:
    from trackers.eval import evaluate_mot_sequence

    progress = progress or (lambda p, m: None)
    if detector not in DETECTORS:
        raise ValueError(f"detector must be one of {DETECTORS}")
    val = root() / "mot17" / "val"
    if not val.exists():
        raise FileNotFoundError("MOT17 is not downloaded yet")
    keys = trackers_ or list(TRACKERS)
    seqs = sorted({p.name.split("-")[1] for p in val.glob("MOT17-*")})
    out_dir = paths.sub("benchmarks", "mot17", now_iso().replace(":", ""))
    rows = []
    total = len(keys) * len(seqs)
    done = 0
    for key in keys:
        tr_settings = dict((settings or {}).get(key, {}))
        note = None
        if key == "botsort":
            tr_settings["enable_cmc"] = False
            note = "camera-motion compensation off (no frames downloaded)"
        for seq in seqs:
            done += 1
            progress(done / total, f"{TRACKERS[key]['name']} on MOT17-{seq}")
            det_path = val / f"MOT17-{seq}-{detector}" / "det" / "det.txt"
            gt_path = val / f"MOT17-{seq}-FRCNN" / "gt" / "gt.txt"
            dets = _normalise_conf(_load_dets(det_path, -1e9))
            n_frames = int(max(np.loadtxt(gt_path, delimiter=",", ndmin=2)[:, 0].max(), max(dets) if dets else 0))
            tracker = Tracker(key, tr_settings, fps=FPS[seq])
            lines = []
            t0 = time.perf_counter()
            for f in range(1, n_frames + 1):
                d = dets.get(f, np.zeros((0, 5)))
                res = tracker.update(d[:, :4], d[:, 4], np.zeros(len(d), int), timestamp=(f - 1) / FPS[seq])
                for i in range(len(res)):
                    x1, y1, x2, y2 = res.xyxy[i]
                    lines.append(f"{f},{int(res.tracker_id[i])},{x1:.1f},{y1:.1f},{x2 - x1:.1f},{y2 - y1:.1f},1,-1,-1,-1")
            secs = time.perf_counter() - t0
            pred = out_dir / f"{key}-MOT17-{seq}-{detector}.txt"
            pred.write_text("\n".join(lines) + "\n")
            r = evaluate_mot_sequence(gt_path, pred, metrics=["CLEAR", "HOTA", "Identity"], class_config="mot17")
            rows.append({"tracker": key, "tracker_name": TRACKERS[key]["name"], "sequence": f"MOT17-{seq}",
                         "conditions": CONDITIONS.get(seq, ""), "frames": n_frames,
                         "HOTA": round(r.HOTA.HOTA, 4), "MOTA": round(r.CLEAR.MOTA, 4), "IDF1": round(r.Identity.IDF1, 4),
                         "IDSW": int(r.CLEAR.IDSW), "FP": int(r.CLEAR.CLR_FP), "FN": int(r.CLEAR.CLR_FN),
                         "AssA": round(r.HOTA.AssA, 4), "DetA": round(r.HOTA.DetA, 4),
                         "tracker_fps": round(n_frames / secs, 1) if secs else None, "note": note})
    summary = {}
    for key in keys:
        rs = [r for r in rows if r["tracker"] == key]
        frames = sum(r["frames"] for r in rs)
        summary[key] = {
            "tracker_name": TRACKERS[key]["name"],
            # frame-weighted means, so long sequences count for more
            **{m: round(sum(r[m] * r["frames"] for r in rs) / frames, 4) for m in ("HOTA", "MOTA", "IDF1", "AssA", "DetA")},
            "IDSW": sum(r["IDSW"] for r in rs),
            "tracker_fps": round(frames / sum(r["frames"] / r["tracker_fps"] for r in rs if r["tracker_fps"]), 1),
            "note": rs[0]["note"] if rs else None,
        }
    from .runs import hardware, library_versions

    result = {"format": "parallax.benchmark", "version": 1, "dataset": "MOT17 val (trackers mirror)",
              "license": LICENSE, "detector": detector, "created_at": now_iso(), "rows": rows, "summary": summary,
              "averaging": "frame-weighted mean over sequences", "hardware": hardware(),
              "libraries": library_versions(), "settings": settings or {},
              "caveat": "Public detections, class-agnostic boxes of people. Scores compare trackers on this footage; "
                        "they do not tell you how a tracker does on yours."}
    write_json(out_dir / "result.json", result)
    return result


def latest_results() -> dict | None:
    base = paths.datasets_dir().parent / "benchmarks" / "mot17"
    found = sorted(base.glob("*/result.json")) if base.exists() else []
    return read_json(found[-1]) if found else None
