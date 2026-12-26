"""Evaluation: scores against ground truth, and the failure moments behind them.

Tracking scores (HOTA, MOTA, IDF1 and friends) come from `trackers.eval`, which is written
to match TrackEval. They are computed class-agnostically over the labelled segment: every
labelled object is a target and every tracked box is a prediction. Detection precision,
recall and AP@0.5 are computed here per class and per object size, matching classes by name.

Failures are found by matching predictions to labels frame by frame (Hungarian matching,
IoU >= 0.5) and grouping consecutive frames of the same problem into one moment.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

from . import labels as labels_mod
from . import paths
from .util import now_iso, read_json, safe_id, write_json

IOU_MATCH = 0.5
SIZE_BUCKETS = {"small": (0, 32**2), "medium": (32**2, 96**2), "large": (96**2, float("inf"))}


def iou_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    x1 = np.maximum(a[:, None, 0], b[None, :, 0])
    y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2])
    y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area_a = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    area_b = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / np.maximum(area_a[:, None] + area_b[None, :] - inter, 1e-9)


def _match(gt: np.ndarray, pr: np.ndarray, thr: float = IOU_MATCH) -> list[tuple[int, int, float]]:
    m = iou_matrix(gt, pr)
    if m.size == 0:
        return []
    r, c = linear_sum_assignment(-m)
    return [(int(i), int(j), float(m[i, j])) for i, j in zip(r, c) if m[i, j] >= thr]


def _write_agnostic_mot(path: Path, rows: list[tuple[int, int, list[float], float]]) -> None:
    path.write_text("".join(f"{f + 1},{tid},{b[0]:.2f},{b[1]:.2f},{b[2] - b[0]:.2f},{b[3] - b[1]:.2f},{c:.3f},1,1\n"
                            for f, tid, b, c in rows))


def tracking_scores(gt_frames: dict[int, list], pred_frames: dict[int, list]) -> dict:
    from trackers.eval import MOTClassConfig, evaluate_mot_sequence

    gt_rows = [(f, int(r[5]), r[:4], 1.0) for f, rs in gt_frames.items() for r in rs]
    pr_rows = [(f, int(o[6]), o[:4], float(o[4])) for f, os_ in pred_frames.items() for o in os_]
    if not gt_rows:
        return {"status": "no_labels"}
    with tempfile.TemporaryDirectory(prefix="parallax-eval-") as tmp:
        g, p = Path(tmp) / "gt.txt", Path(tmp) / "pred.txt"
        _write_agnostic_mot(g, gt_rows)
        _write_agnostic_mot(p, pr_rows)
        res = evaluate_mot_sequence(g, p, metrics=["CLEAR", "HOTA", "Identity"],
                                    class_config=MOTClassConfig(scored_classes=(1,), distractor_classes=()))
    c, h, i = res.CLEAR, res.HOTA, res.Identity
    return {
        "status": "ok",
        "HOTA": round(h.HOTA, 4), "DetA": round(h.DetA, 4), "AssA": round(h.AssA, 4), "LocA": round(h.LocA, 4),
        "MOTA": round(c.MOTA, 4), "MOTP": round(c.MOTP, 4), "IDF1": round(i.IDF1, 4),
        "IDSW": int(c.IDSW), "FP": int(c.CLR_FP), "FN": int(c.CLR_FN), "TP": int(c.CLR_TP),
        "MT": int(c.MT), "PT": int(c.PT), "ML": int(c.ML),
        "recall": round(c.CLR_Re, 4), "precision": round(c.CLR_Pr, 4),
        "gt_boxes": len(gt_rows), "gt_tracks": len({r[1] for r in gt_rows}), "pred_boxes": len(pr_rows),
        "engine": "trackers.eval (TrackEval-compatible), class-agnostic, IoU 0.5",
    }


def _ap(scores: list[float], tp: list[bool], n_gt: int) -> float | None:
    if n_gt == 0:
        return None
    if not scores:
        return 0.0
    order = np.argsort(-np.array(scores))
    tps = np.array(tp)[order].astype(float)
    ctp = np.cumsum(tps)
    cfp = np.cumsum(1 - tps)
    rec = ctp / n_gt
    prec = ctp / np.maximum(ctp + cfp, 1e-9)
    ap = 0.0
    for t in np.linspace(0, 1, 101):  # COCO-style 101-point interpolation
        p = prec[rec >= t]
        ap += (p.max() if len(p) else 0.0) / 101
    return float(ap)


def detection_scores(gt_frames, pred_frames, gt_classes: list[str], pred_classes: list[str]) -> dict:
    """Per class (matched by name) and per size: precision, recall, AP@0.5."""
    out = {}
    for ci, name in enumerate(gt_classes):
        if name not in pred_classes:
            out[name] = {"status": "model_does_not_know_class"}
            continue
        pi = pred_classes.index(name)
        buckets = {"all": ([], [], 0)} | {k: ([], [], 0) for k in SIZE_BUCKETS}
        acc = {k: {"scores": [], "tp": [], "n_gt": 0} for k in buckets}
        for f, grs in gt_frames.items():
            g = np.array([r[:4] for r in grs if r[4] == ci], dtype=float).reshape(-1, 4)
            prs = [o for o in pred_frames.get(f, []) if o[5] == pi]
            p = np.array([o[:4] for o in prs], dtype=float).reshape(-1, 4)
            matches = {j: i for i, j, _ in _match(g, p)}
            g_area = (g[:, 2] - g[:, 0]) * (g[:, 3] - g[:, 1]) if len(g) else np.zeros(0)
            for k, (lo, hi) in [("all", (0, float("inf"))), *SIZE_BUCKETS.items()]:
                acc[k]["n_gt"] += int(((g_area >= lo) & (g_area < hi)).sum())
                for j, o in enumerate(prs):
                    if j in matches:
                        a = g_area[matches[j]]
                        if not (lo <= a < hi):
                            continue
                        acc[k]["scores"].append(float(o[4]))
                        acc[k]["tp"].append(True)
                    else:
                        pa = (o[2] - o[0]) * (o[3] - o[1])
                        if lo <= pa < hi:
                            acc[k]["scores"].append(float(o[4]))
                            acc[k]["tp"].append(False)
        res = {}
        for k, a in acc.items():
            tp = sum(a["tp"])
            n_pred = len(a["tp"])
            res[k] = {
                "n_gt": a["n_gt"],
                "n_pred": n_pred,
                "precision": round(tp / n_pred, 4) if n_pred else None,
                "recall": round(tp / a["n_gt"], 4) if a["n_gt"] else None,
                "ap50": None if a["n_gt"] == 0 else round(_ap(a["scores"], a["tp"], a["n_gt"]), 4),
            }
        out[name] = res
    return out


def find_failures(gt_frames, pred_frames, gt_classes, pred_classes, min_len: int = 3,
                  frame_size: tuple[int, int] | None = None) -> list[dict]:
    """Missed objects, false detections, wrong classes, identity switches, fragmentation, merges."""
    frames = sorted(gt_frames)
    events: list[dict] = []
    open_miss: dict[int, dict] = {}
    open_fp: dict[int, dict] = {}
    last_pred_for_gt: dict[int, int] = {}
    gt_seen_matched: dict[int, int] = {}  # gt id -> last matched frame
    W, H = frame_size or (None, None)

    def close(store: dict, key, f_end):
        ev = store.pop(key)
        ev["frame_end"] = f_end
        if ev["frame_end"] - ev["frame_start"] + 1 >= min_len:  # one- or two-frame blips are noise, not moments
            events.append(ev)

    for f in frames:
        grs = gt_frames[f]
        prs = pred_frames.get(f, [])
        g = np.array([r[:4] for r in grs], dtype=float).reshape(-1, 4)
        p = np.array([o[:4] for o in prs], dtype=float).reshape(-1, 4)
        matches = _match(g, p)
        mg = {i: j for i, j, _ in matches}
        mp = {j: i for i, j, _ in matches}
        # merges: one prediction covering two labelled objects
        if len(g) > 1 and len(p):
            ioa = _ioa(g, p)
            for j in range(len(p)):
                covered = np.where(ioa[:, j] > 0.6)[0]
                if len(covered) >= 2:
                    events.append({"type": "merge", "cause": "objects touching", "frame_start": f, "frame_end": f,
                                   "gt_ids": [int(grs[i][5]) for i in covered], "pred_id": int(prs[j][6]),
                                   "box": [round(v, 1) for v in prs[j][:4]]})
        for i, r in enumerate(grs):
            gid = int(r[5])
            if i in mg:
                o = prs[mg[i]]
                if gid in open_miss:
                    close(open_miss, gid, f - 1)
                pid = int(o[6])
                prev = last_pred_for_gt.get(gid)
                if prev is not None and prev != pid:
                    gap = f - gt_seen_matched.get(gid, f)
                    events.append({"type": "fragmentation" if gap > 1 else "id_switch",
                                   "cause": "lost then found again" if gap > 1 else "boxes swapped or crossed",
                                   "frame_start": f, "frame_end": f, "gt_id": gid, "pred_id": pid,
                                   "previous_pred_id": prev, "box": [round(v, 1) for v in r[:4]]})
                last_pred_for_gt[gid] = pid
                gt_seen_matched[gid] = f
                gcls = gt_classes[int(r[4])]
                pcls = pred_classes[int(o[5])] if int(o[5]) < len(pred_classes) else str(o[5])
                if gcls != pcls:
                    events.append({"type": "wrong_class", "cause": f"labelled {gcls}, predicted {pcls}",
                                   "frame_start": f, "frame_end": f, "gt_id": gid, "pred_id": pid,
                                   "box": [round(v, 1) for v in r[:4]]})
            else:
                if gid not in open_miss:
                    open_miss[gid] = {"type": "missed", "cause": _miss_cause(r, g, i, W, H), "frame_start": f,
                                      "frame_end": f, "gt_id": gid, "box": [round(v, 1) for v in r[:4]]}
        for gid in list(open_miss):
            if gid not in {int(r[5]) for r in grs}:
                close(open_miss, gid, f - 1)
        for j, o in enumerate(prs):
            pid = int(o[6])
            if j not in mp:
                if pid not in open_fp:
                    open_fp[pid] = {"type": "false_detection", "cause": "nothing labelled here", "frame_start": f,
                                    "frame_end": f, "pred_id": pid, "box": [round(v, 1) for v in o[:4]],
                                    "score": round(float(o[4]), 3)}
            elif pid in open_fp:
                close(open_fp, pid, f - 1)
        for pid in list(open_fp):
            if pid not in {int(o[6]) for o in prs}:
                close(open_fp, pid, f - 1)
    end = frames[-1] if frames else 0
    for gid in list(open_miss):
        close(open_miss, gid, end)
    for pid in list(open_fp):
        close(open_fp, pid, end)
    # collapse per-frame wrong_class events of the same object into moments
    events = _collapse(events, "wrong_class")
    events.sort(key=lambda e: (e["frame_start"], e["type"]))
    for k, e in enumerate(events, start=1):
        e["id"] = k
    return events


def _collapse(events: list[dict], typ: str) -> list[dict]:
    keep = [e for e in events if e["type"] != typ]
    groups: dict[tuple, dict] = {}
    for e in sorted((e for e in events if e["type"] == typ), key=lambda e: e["frame_start"]):
        key = (e.get("gt_id"), e.get("cause"))
        g = groups.get(key)
        if g and e["frame_start"] <= g["frame_end"] + 1:
            g["frame_end"] = e["frame_start"]
        else:
            if g:
                keep.append(g)
            groups[key] = dict(e)
    keep.extend(groups.values())
    return keep


def _ioa(g: np.ndarray, p: np.ndarray) -> np.ndarray:
    """Intersection over the labelled box's area."""
    x1 = np.maximum(g[:, None, 0], p[None, :, 0])
    y1 = np.maximum(g[:, None, 1], p[None, :, 1])
    x2 = np.minimum(g[:, None, 2], p[None, :, 2])
    y2 = np.minimum(g[:, None, 3], p[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    ga = (g[:, 2] - g[:, 0]) * (g[:, 3] - g[:, 1])
    return inter / np.maximum(ga[:, None], 1e-9)


def _miss_cause(r, g: np.ndarray, i: int, W, H) -> str:
    x1, y1, x2, y2 = r[:4]
    vis = r[6] if len(r) > 6 else None
    if vis is not None and vis < 0.5:
        return "occluded"
    if len(g) > 1:
        others = np.delete(g, i, axis=0)
        if (_ioa(np.array([r[:4]], float), others) > 0.3).any():
            return "overlapping another object"
    if W and H and (x1 <= 1 or y1 <= 1 or x2 >= W - 1 or y2 >= H - 1):
        return "at the frame edge"
    if (x2 - x1) * (y2 - y1) < 32**2:
        return "small"
    return "unexplained"


def evaluate_run(run_id: str, label_version: int | None = None) -> dict:
    from .runs import get_record, get_tracks

    rec = get_record(run_id)
    vid = rec["video"]["id"]
    lv = label_version or (labels_mod.versions(vid)[-1]["label_version"] if labels_mod.versions(vid) else None)
    if lv is None:
        raise ValueError("This clip has no labels yet. Label a segment first.")
    lab = labels_mod.get(vid, lv)
    a, b = lab["segment"]
    ra, rb = rec["video"]["frame_range"]
    seg = (max(a, ra), min(b, rb))
    if seg[1] <= seg[0]:
        raise ValueError("The run does not cover the labelled frames.")
    gt_frames = {int(f): rows for f, rows in lab["frames"].items() if seg[0] <= int(f) < seg[1]}
    tracks = get_tracks(run_id)
    pred_frames = {fr["f"]: fr["o"] for fr in tracks["frames"] if seg[0] <= fr["f"] < seg[1]}
    result = {
        "format": "parallax.evaluation",
        "version": 1,
        "run_id": run_id,
        "video_id": vid,
        "label_version": lv,
        "label_kind": lab["kind"],
        "labels_sha256": lab["sha256"],
        "segment": list(seg),
        "frames": seg[1] - seg[0],
        "created_at": now_iso(),
        "model": rec["model"]["model_id"],
        "tracker": rec["tracker"]["id"],
        "tracker_settings": rec["tracker"]["settings"],
        "threshold": rec["model"]["threshold"],
        "conditions": [fl["flag"] for fl in _video_flags(vid)],
        "tracking": tracking_scores(gt_frames, pred_frames),
        "detection": detection_scores(gt_frames, pred_frames, lab["classes"], tracks["class_names"]),
        "failures": find_failures(gt_frames, pred_frames, lab["classes"], tracks["class_names"],
                                  frame_size=(rec["video"]["width"], rec["video"]["height"])),
    }
    counts = {}
    for e in result["failures"]:
        counts[e["type"]] = counts.get(e["type"], 0) + 1
    result["failure_counts"] = counts
    write_json(paths.runs_dir() / safe_id(run_id) / f"eval-v{lv}.json", result)
    return result


def _video_flags(video_id: str) -> list[dict]:
    from .ingest import get_video

    try:
        return get_video(video_id)["quality"]["flags"]
    except KeyError:
        return []


def get_evaluation(run_id: str, label_version: int | None = None) -> dict | None:
    folder = paths.runs_dir() / safe_id(run_id)
    if label_version:
        p = folder / f"eval-v{int(label_version)}.json"
        return read_json(p) if p.exists() else None
    found = sorted(folder.glob("eval-v*.json"), key=lambda p: int(p.stem.split("-v")[1]))
    return read_json(found[-1]) if found else None


def all_evaluations() -> list[dict]:
    out = []
    for p in paths.runs_dir().glob("*/eval-v*.json"):
        try:
            out.append(read_json(p))
        except (OSError, ValueError):
            continue
    return out
