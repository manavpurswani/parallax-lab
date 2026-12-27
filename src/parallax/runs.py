"""Runs: detection + tracking over a clip, with a run record that can regenerate every output.

A run record holds everything CLAUDE.md rule 5 lists: video hash and frame range; model
name, version and weights hash; tracker name, version and settings; thresholds; code and
library versions; seed; hardware and OS; date. Zones, lines and calibration belong to an
analysis of a run (measure.py), which has its own record pointing back here, so you can
redraw a line without re-running the model.

Raw detections are cached per (video, model, weights, frame range), so swapping the tracker
re-runs in seconds and every tracker sees exactly the same boxes.
"""

from __future__ import annotations

import importlib.metadata as md
import platform
import random
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
from pydantic import BaseModel, Field, field_validator

from . import __version__, paths
from .detectors import ModelUnavailable, create, load_cards
from .ingest import get_video, video_path
from .tracking import TRACKERS, Tracker, full_settings
from .util import new_id, now_iso, read_json, safe_id, sha256_file, sha256_json, write_json

RECORD_FORMAT = "parallax.run-record"
RECORD_VERSION = "1.0.0"
DETECTION_FLOOR = 0.05  # cached detections keep everything above this; the run threshold filters later


class RunSpec(BaseModel):
    video_id: str
    model_id: str
    tracker: str = "bytetrack"
    tracker_settings: dict = Field(default_factory=dict)
    threshold: float = Field(default=0.3, ge=0.05, le=0.99)
    classes: list[str] | None = None
    device: str = "auto"
    frame_start: int = Field(default=0, ge=0)
    frame_end: int | None = Field(default=None, ge=1)  # exclusive
    seed: int = 0
    note: str = Field(default="", max_length=500)

    @field_validator("tracker")
    @classmethod
    def _known_tracker(cls, v: str) -> str:
        if v not in TRACKERS:
            raise ValueError(f"unknown tracker {v!r}; choose from {sorted(TRACKERS)}")
        return v


class RunCancelled(Exception):
    pass


def _git_state() -> dict:
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=paths.REPO_ROOT, capture_output=True, text=True,
                                timeout=5).stdout.strip() or None
        dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", "src"], cwd=paths.REPO_ROOT,
                                    capture_output=True, text=True, timeout=5).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        commit, dirty = None, None
    return {"commit": commit, "uncommitted_changes_in_src": dirty}


def hardware() -> dict:
    chip = platform.processor() or platform.machine()
    mem_gb = None
    if platform.system() == "Darwin":
        try:
            chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True,
                                  timeout=5).stdout.strip() or chip
            mem = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True,
                                     timeout=5).stdout.strip())
            mem_gb = round(mem / 2**30)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return {"machine": platform.machine(), "chip": chip, "memory_gb": mem_gb, "os": platform.platform(),
            "python": platform.python_version()}


def library_versions() -> dict:
    out = {}
    for pkg in ("supervision", "trackers", "numpy", "opencv-python", "torch", "rfdetr", "ultralytics", "scipy"):
        try:
            out[pkg] = md.version(pkg)
        except md.PackageNotFoundError:
            out[pkg] = None
    return out


def _detections_cache(video: dict, det_info: dict, start: int, end: int) -> Path:
    key = sha256_json({"video": video["sha256"], "model": det_info["model_id"], "version": det_info["version"],
                       "weights": det_info.get("weights_sha256"), "params": det_info.get("params"),
                       "floor": DETECTION_FLOOR, "range": [start, end],
                       "connector_revision": det_info.get("connector_revision", 1)})[:24]
    return paths.sub("cache", "detections") / f"{key}.npz"


def _read_frames(path: Path, start: int, end: int):
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f"cannot open {path.name}")
    try:
        if start:
            cap.set(cv2.CAP_PROP_POS_FRAMES, start)
        idx = start
        while idx < end:
            ok, frame = cap.read()
            if not ok:
                break
            yield idx, cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0, frame
            idx += 1
    finally:
        cap.release()


def execute(spec: RunSpec, progress: Callable[[float, str], None] | None = None,
            cancelled: Callable[[], bool] | None = None) -> dict:
    """Run detection and tracking. Returns the run record. Raises ModelUnavailable without fallback."""
    progress = progress or (lambda p, msg: None)
    cancelled = cancelled or (lambda: False)
    random.seed(spec.seed)
    np.random.seed(spec.seed)
    try:
        import torch

        torch.manual_seed(spec.seed)
    except ImportError:
        pass

    video = get_video(spec.video_id)
    vpath = video_path(video)
    progress(0.01, "Checking the clip's hash")
    actual = sha256_file(vpath)
    if actual != video["sha256"]:
        raise RuntimeError("The stored clip no longer matches its recorded hash. It was changed after ingestion.")
    start = spec.frame_start
    end = min(spec.frame_end or video["frame_count"], video["frame_count"])
    if end <= start:
        raise ValueError("the frame range is empty")

    cards = load_cards()
    if spec.model_id not in cards:
        raise ModelUnavailable(f"no model card named {spec.model_id!r}")
    card = cards[spec.model_id]
    progress(0.03, f"Loading {card['name']}")
    detector = create(spec.model_id, spec.device)
    det_info = detector.info()
    class_names = detector.class_names
    if spec.classes:
        unknown = [c for c in spec.classes if c not in class_names]
        if unknown:
            raise ValueError(f"{card['name']} does not know these classes: {', '.join(unknown)}")
    keep_ids = {class_names.index(c) for c in spec.classes} if spec.classes else None

    cache = _detections_cache(video, det_info, start, end)
    timing = {"decode_ms": 0.0, "detect_ms": 0.0, "track_ms": 0.0}
    cache_hit = cache.exists()
    per_frame: list[tuple[int, float, np.ndarray]] = []  # frame, t, (N,6) x1 y1 x2 y2 score cls
    if cache_hit:
        progress(0.05, "Reusing cached detections for this clip and model")
        z = np.load(cache, allow_pickle=False)
        frames, ts, counts, rows = z["frames"], z["ts"], z["counts"], z["rows"]
        offs = np.concatenate([[0], np.cumsum(counts)])
        for i in range(len(frames)):
            per_frame.append((int(frames[i]), float(ts[i]), rows[offs[i]:offs[i + 1]]))
        timing.update({k: float(z["timing"][j]) for j, k in enumerate(("decode_ms", "detect_ms"))})
    else:
        total = end - start
        t_prev = time.perf_counter()
        for idx, ts, frame in _read_frames(vpath, start, end):
            if cancelled():
                raise RunCancelled()
            t0 = time.perf_counter()
            timing["decode_ms"] += (t0 - t_prev) * 1000
            fd = detector.detect(frame, threshold=DETECTION_FLOOR)
            t1 = time.perf_counter()
            timing["detect_ms"] += (t1 - t0) * 1000
            rows = np.concatenate([fd.xyxy, fd.score[:, None], fd.class_id[:, None].astype(np.float32)], axis=1) \
                if len(fd.score) else np.zeros((0, 6), np.float32)
            per_frame.append((idx, ts, rows.astype(np.float32)))
            t_prev = time.perf_counter()
            done = idx - start + 1
            if done % 10 == 0 or done == total:
                progress(0.05 + 0.85 * done / total, f"Detecting: frame {done} of {total}")
        counts = np.array([len(r) for _, _, r in per_frame], np.int32)
        rows = np.concatenate([r for _, _, r in per_frame]) if per_frame else np.zeros((0, 6), np.float32)
        np.savez_compressed(cache, frames=np.array([f for f, _, _ in per_frame], np.int32),
                            ts=np.array([t for _, t, _ in per_frame], np.float64), counts=counts, rows=rows,
                            timing=np.array([timing["decode_ms"], timing["detect_ms"]]))

    progress(0.92, f"Tracking with {TRACKERS[spec.tracker]['name']}")
    tracker = Tracker(spec.tracker, spec.tracker_settings, fps=video["fps"])
    need_frames = tracker.uses_frame
    frame_iter = _read_frames(vpath, start, end) if need_frames else None
    out_frames = []
    for f, ts, rows in per_frame:
        if cancelled():
            raise RunCancelled()
        frame = None
        if frame_iter is not None:
            _, _, frame = next(frame_iter)
        sel = rows[rows[:, 4] >= spec.threshold] if len(rows) else rows
        if keep_ids is not None and len(sel):
            sel = sel[np.isin(sel[:, 5].astype(int), list(keep_ids))]
        t0 = time.perf_counter()
        tracked = tracker.update(sel[:, :4], sel[:, 4], sel[:, 5].astype(int), frame=frame, timestamp=ts)
        timing["track_ms"] += (time.perf_counter() - t0) * 1000
        objs = []
        for i in range(len(tracked)):
            x1, y1, x2, y2 = (round(float(v), 1) for v in tracked.xyxy[i])
            conf = float(tracked.confidence[i]) if tracked.confidence is not None else 1.0
            objs.append([x1, y1, x2, y2, round(conf, 3), int(tracked.class_id[i]), int(tracked.tracker_id[i])])
        out_frames.append({"f": f, "t": round(ts, 4), "o": objs})

    # Track IDs are renumbered 1..n in order of first appearance, so they mean nothing outside this run.
    remap: dict[int, int] = {}
    for fr in out_frames:
        for o in fr["o"]:
            o[6] = remap.setdefault(o[6], len(remap) + 1)

    run_id = new_id("run")
    folder = paths.runs_dir() / run_id
    folder.mkdir(parents=True)
    tracks_doc = {"format": "parallax.tracks", "version": 1, "run_id": run_id, "class_names": class_names,
                  "columns": ["x1", "y1", "x2", "y2", "score", "class", "track"], "frames": out_frames}
    write_json(folder / "tracks.json", tracks_doc)
    write_mot(folder / "pred.txt", out_frames)
    n = len(per_frame)
    record = {
        "format": RECORD_FORMAT,
        "version": RECORD_VERSION,
        "run_id": run_id,
        "created_at": now_iso(),
        "note": spec.note,
        "spec": spec.model_dump(),
        "video": {"id": video["id"], "name": video["name"], "sha256": video["sha256"],
                  "frame_range": [start, start + n], "fps": video["fps"], "width": video["width"],
                  "height": video["height"], "terms": video["terms"], "synthetic": video.get("synthetic")},
        "model": {**det_info, "license": card["license"], "license_flag": card.get("license_flag"),
                  "card_file": card["card_file"], "threshold": spec.threshold, "classes": spec.classes,
                  "detection_floor": DETECTION_FLOOR},
        "tracker": tracker.info(),
        "detections_cache": {"file": cache.name, "hit": cache_hit, "sha256": sha256_file(cache)},
        "code": {"parallax_lab": __version__, **_git_state()},
        "libraries": library_versions(),
        "seed": spec.seed,
        "hardware": hardware(),
        "timing": {
            **{k: round(v, 1) for k, v in timing.items()},
            "frames": n,
            "detect_fps": round(n / (timing["detect_ms"] / 1000), 1) if timing["detect_ms"] else None,
            "pipeline_fps": round(n / (sum(timing.values()) / 1000), 1) if sum(timing.values()) else None,
            "detections_from_cache": cache_hit,
        },
        "outputs": {"tracks.json": sha256_file(folder / "tracks.json"), "pred.txt": sha256_file(folder / "pred.txt")},
        "summary": summarise_tracks(out_frames, class_names),
    }
    write_json(folder / "record.json", record)
    progress(1.0, "Done")
    return record


def write_mot(path: Path, frames: list[dict]) -> None:
    lines = []
    for fr in frames:
        for x1, y1, x2, y2, conf, cls, tid in fr["o"]:
            lines.append(f"{fr['f'] + 1},{tid},{x1:.1f},{y1:.1f},{x2 - x1:.1f},{y2 - y1:.1f},{conf:.3f},{cls + 1},-1")
    path.write_text("\n".join(lines) + ("\n" if lines else ""))


def summarise_tracks(frames: list[dict], class_names: list[str]) -> dict:
    tracks: dict[int, dict] = {}
    for fr in frames:
        for o in fr["o"]:
            t = tracks.setdefault(o[6], {"first": fr["f"], "last": fr["f"], "n": 0, "classes": {}, "score": 0.0})
            t["last"] = fr["f"]
            t["n"] += 1
            t["score"] += o[4]
            t["classes"][o[5]] = t["classes"].get(o[5], 0) + 1
    by_class: dict[str, int] = {}
    short = 0
    flips = 0
    for t in tracks.values():
        cls = max(t["classes"], key=t["classes"].get)
        by_class[class_names[cls]] = by_class.get(class_names[cls], 0) + 1
        if t["n"] < 10:
            short += 1
        if len(t["classes"]) > 1:
            flips += 1
    return {"tracks": len(tracks), "tracks_by_class": by_class, "short_tracks": short, "class_flips": flips,
            "boxes": sum(len(fr["o"]) for fr in frames)}


def list_runs(video_id: str | None = None) -> list[dict]:
    out = []
    for rec in sorted(paths.runs_dir().glob("*/record.json"), reverse=True):
        try:
            r = read_json(rec)
        except (OSError, ValueError):
            continue
        if video_id and r["video"]["id"] != video_id:
            continue
        out.append({k: r[k] for k in ("run_id", "created_at", "note", "summary", "timing")}
                   | {"video": r["video"]["id"], "model": r["model"]["model_id"], "model_name": r["model"]["name"],
                      "tracker": r["tracker"]["id"], "tracker_name": r["tracker"]["name"],
                      "threshold": r["model"]["threshold"], "device": r["model"]["device"]})
    return out


def get_record(run_id: str) -> dict:
    p = paths.runs_dir() / safe_id(run_id) / "record.json"
    if not p.exists():
        raise KeyError(run_id)
    return read_json(p)


def get_tracks(run_id: str) -> dict:
    return read_json(paths.runs_dir() / safe_id(run_id) / "tracks.json")


def delete_run(run_id: str) -> None:
    import shutil

    folder = paths.runs_dir() / safe_id(run_id)
    if folder.exists():
        shutil.rmtree(folder)


def reproduce(run_id: str, progress=None) -> dict:
    """Re-run from the record alone and compare outputs. Detections are recomputed, not read from cache."""
    rec = get_record(run_id)
    spec = RunSpec(**(rec["spec"] | {"note": f"Reproduction of {run_id}"}))
    cache = paths.sub("cache", "detections") / rec["detections_cache"]["file"]
    moved = None
    if cache.exists():
        moved = cache.with_suffix(".npz.bak")
        cache.replace(moved)
    try:
        new = execute(spec, progress=progress)
    finally:
        if moved and moved.exists():
            if cache.exists():
                moved.unlink()
            else:
                moved.replace(cache)
    a = get_tracks(run_id)["frames"]
    b = get_tracks(new["run_id"])["frames"]
    # pred.txt holds only frames, ids, boxes and scores; tracks.json also names its own run id
    identical = new["outputs"]["pred.txt"] == rec["outputs"]["pred.txt"] and a == b
    max_dev = 0.0
    same_ids = len(a) == len(b)
    if same_ids:
        for fa, fb in zip(a, b):
            if len(fa["o"]) != len(fb["o"]):
                same_ids = False
                break
            for oa, ob in zip(fa["o"], fb["o"]):
                if oa[6] != ob[6] or oa[5] != ob[5]:
                    same_ids = False
                max_dev = max(max_dev, max(abs(oa[i] - ob[i]) for i in range(4)))
    env_changed = {k: (rec["libraries"].get(k), new["libraries"].get(k)) for k in new["libraries"]
                   if rec["libraries"].get(k) != new["libraries"].get(k)}
    result = {
        "original": run_id,
        "reproduction": new["run_id"],
        "byte_identical": identical,
        "same_tracks": same_ids,
        "max_box_deviation_px": round(max_dev, 2),
        "library_changes": env_changed,
        "code_changed": rec["code"].get("commit") != new["code"].get("commit"),
        "verdict": "reproduced" if identical else ("reproduced within tolerance" if same_ids and max_dev <= 1.0
                                                    else "not reproduced"),
    }
    write_json(paths.runs_dir() / safe_id(run_id) / "reproduction.json", result)
    return result


def effective_tracker_settings(key: str, settings: dict) -> dict:
    return full_settings(key, settings)
