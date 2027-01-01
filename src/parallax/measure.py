"""Measurement: counts, occupancy, dwell and speed from a run's tracks, each with an uncertainty range.

An analysis applies lines, zones and an optional calibration to a finished run. It never
re-runs the model, so redrawing a line takes milliseconds. Its record names the run, the
geometry and how each range was computed.

How the ranges are built (also in docs/UNCERTAINTY.md):

- Counts. If the clip has labels over the analysed frames, the same lines are applied to the
  labelled tracks and the difference is the measured count error for this clip ("validated").
  Count errors measured this way are pooled per model and tracker in a local validation log,
  and an unlabelled clip borrows the pooled range ("validated elsewhere", with the conditions
  of the clips it came from). With no measurement at all the count is "unvalidated" and its
  range only covers two visible risks: crossings by low-confidence tracks (may be false) and
  tracks that ended or started right beside the line (may be missed crossings).
- Dwell: one frame either side (timing resolution), and stays cut short by the clip's edges
  are flagged as partial, never silently included.
- Speed: only in metres per second when a calibration exists and its check passed; otherwise
  pixels per second, labelled as pixels. The range combines box jitter (spread of per-step
  speeds) and a sensitivity test that moves each calibration point by a few pixels.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from . import paths
from .geometry import ANCHORS, Calibration, Line, Zone, anchor_point
from .ingest import get_video
from .util import new_id, now_iso, read_json, safe_id, write_json

FORMAT = "parallax.analysis"
VERSION = "1.0.0"
LOW_CONF = 0.5
NEAR_LINE_PX = 30.0


class Geometry(BaseModel):
    lines: list[dict] = Field(default_factory=list)
    zones: list[dict] = Field(default_factory=list)
    calibration: dict | None = None
    anchor: str = "bottom_center"
    bucket_s: float = Field(default=60.0, gt=0, le=86400)
    sensitivity_px: float = Field(default=3.0, ge=0, le=50)
    count_rule: Literal["once_per_track", "every_crossing"] = "once_per_track"
    note: str = Field(default="", max_length=500)


def _tracks_by_id(frames: list[dict]) -> dict[int, list[tuple[int, float, list]]]:
    out: dict[int, list] = defaultdict(list)
    for fr in frames:
        for o in fr["o"]:
            out[int(o[6])].append((fr["f"], fr["t"], o))
    return out


def _majority_class(obs) -> int:
    counts: dict[int, int] = defaultdict(int)
    for _, _, o in obs:
        counts[int(o[5])] += 1
    return max(counts, key=counts.get)


COUNT_RULES = ("once_per_track", "every_crossing")


def _net_events(events: list[dict]) -> list[dict]:
    """One event per track and line: the direction the track ended up moving across it, or none if it came back."""
    by: dict[tuple, list] = defaultdict(list)
    for e in events:
        by[(e["track"], e["line"])].append(e)
    out = []
    for evs in by.values():
        net = sum(1 if e["direction"] == "in" else -1 for e in evs)
        if net:
            want = "in" if net > 0 else "out"
            out.append(next(e for e in reversed(evs) if e["direction"] == want))
    return out


def line_events(tracks, lines: list[Line], anchor: str, class_names: list[str],
                rule: str = "once_per_track") -> list[dict]:
    """Line crossings. `every_crossing` counts each change of side, so a box jittering on the line counts many
    times; `once_per_track` keeps one crossing per track and line, in the direction of its net movement, and none
    for a track that crossed and came back. Measured on MOT17 and UA-DETRAC (docs/COUNT-ACCURACY.md)."""
    if rule not in COUNT_RULES:
        raise ValueError(f"unknown count rule {rule!r}")
    events = []
    for tid, obs in tracks.items():
        cls = class_names[_majority_class(obs)]
        mean_conf = float(np.mean([o[4] for _, _, o in obs]))
        for line in lines:
            for (_f0, _t0, o0), (f1, t1, o1) in zip(obs, obs[1:]):
                d = line.crossing(anchor_point(o0, anchor), anchor_point(o1, anchor))
                if d:
                    events.append({"type": "line_cross", "line": line.id, "track": tid, "class": cls,
                                   "direction": "in" if d > 0 else "out", "frame": f1, "t": t1,
                                   "track_confidence": round(mean_conf, 3)})
    if rule == "once_per_track":
        events = _net_events(events)
    events.sort(key=lambda e: (e["frame"], e["track"]))
    return events


def _point_segment_distance(p, a, b) -> float:
    p, a, b = np.array(p), np.array(a), np.array(b)
    ab = b - a
    t = float(np.clip(np.dot(p - a, ab) / max(np.dot(ab, ab), 1e-9), 0, 1))
    return float(np.linalg.norm(p - (a + t * ab)))


def near_line_track_ends(tracks, line: Line, anchor: str, crossed: set[int], frame_range) -> int:
    """Tracks that never crossed but started or ended within NEAR_LINE_PX of the line, away from the clip edges."""
    n = 0
    f_lo, f_hi = frame_range
    for tid, obs in tracks.items():
        if tid in crossed:
            continue
        first, last = obs[0], obs[-1]
        for f, _, o in (first, last):
            if f in (f_lo, f_hi - 1):
                continue
            if _point_segment_distance(anchor_point(o, anchor), line.a, line.b) <= NEAR_LINE_PX:
                n += 1
                break
    return n


def zone_stays(tracks, zones: list[Zone], anchor: str, class_names, frame_range, fps: float) -> list[dict]:
    stays = []
    f_lo, f_hi = frame_range
    for tid, obs in tracks.items():
        cls = class_names[_majority_class(obs)]
        for z in zones:
            start = None
            prev_f = None
            for f, t, o in obs:
                inside = z.contains(anchor_point(o, anchor))
                if inside and start is None:
                    start = (f, t)
                if not inside and start is not None:
                    stays.append(_stay(tid, cls, z.id, start, (f, t), partial_start=start[0] == f_lo or start[0] == obs[0][0],
                                       partial_end=False, fps=fps))
                    start = None
                prev_f = f
            if start is not None:
                end_f = prev_f if prev_f is not None else start[0]
                stays.append(_stay(tid, cls, z.id, start, (end_f, None), partial_start=start[0] in (f_lo, obs[0][0]),
                                   partial_end=True, fps=fps, clip_end=end_f >= f_hi - 1))
    return stays


def _stay(tid, cls, zid, start, end, partial_start, partial_end, fps, clip_end=False) -> dict:
    f0, t0 = start
    f1, t1 = end
    dur = (t1 - t0) if t1 is not None else (f1 - f0 + 1) / fps
    reason = []
    if partial_start:
        reason.append("already inside when the track began")
    if partial_end:
        reason.append("still inside at the end of the clip" if clip_end else "track ended inside the zone")
    return {"track": tid, "class": cls, "zone": zid, "enter_frame": f0, "exit_frame": f1 if t1 is not None else None,
            "dwell_s": round(dur, 3), "low_s": round(max(0.0, dur - 1 / fps), 3), "high_s": round(dur + 1 / fps, 3),
            "partial": bool(reason), "partial_reason": "; ".join(reason) or None}


def occupancy_series(frames, zones: list[Zone], anchor: str, bucket_s: float, t0: float, t_end: float) -> dict:
    out = {}
    n_buckets = max(1, math.ceil((t_end - t0) / bucket_s))
    for z in zones:
        sums = np.zeros(n_buckets)
        peaks = np.zeros(n_buckets)
        n = np.zeros(n_buckets)
        for fr in frames:
            b = min(n_buckets - 1, int((fr["t"] - t0) // bucket_s))
            k = sum(1 for o in fr["o"] if z.contains(anchor_point(o, anchor)))
            sums[b] += k
            peaks[b] = max(peaks[b], k)
            n[b] += 1
        out[z.id] = [{"bucket": i, "start_s": round(t0 + i * bucket_s, 3), "end_s": round(min(t_end, t0 + (i + 1) * bucket_s), 3),
                      "mean": round(float(sums[i] / n[i]), 3) if n[i] else None, "peak": int(peaks[i]),
                      "frames": int(n[i])} for i in range(n_buckets)]
    return out


OCC_QUANTILES = (0.05, 0.95)


def _frame_weights(frames, fps: float) -> list[float]:
    """Seconds each frame stands for: the gap to the next frame, capped at two frame periods (longer gaps are
    dropped-frame gaps, flagged separately and not filled in)."""
    w = []
    for i, fr in enumerate(frames):
        nxt = frames[i + 1]["t"] if i + 1 < len(frames) else fr["t"] + 1 / fps
        w.append(min(max(nxt - fr["t"], 0.0), 2 / fps))
    return w


def zone_counts_per_frame(frames, zones: list[Zone], anchor: str, class_names) -> dict:
    """{zone_id: {class: {frame: objects inside}}} with zeros for frames where none are inside."""
    out: dict = {z.id: defaultdict(dict) for z in zones}
    present = sorted({class_names[int(o[5])] for fr in frames for o in fr["o"]})
    for fr in frames:
        for z in zones:
            for cls in present:
                out[z.id][cls][fr["f"]] = 0
            for o in fr["o"]:
                if z.contains(anchor_point(o, anchor)):
                    out[z.id][class_names[int(o[5])]][fr["f"]] += 1
    return out


def occupancy_by_class(frames, counts: dict, bucket_s: float, t0: float, t_end: float, fps: float) -> dict:
    """Time-weighted mean number of objects inside each zone, per class and bucket."""
    n_buckets = max(1, math.ceil((t_end - t0) / bucket_s))
    weights = _frame_weights(frames, fps)
    out = {}
    for zid, by_cls in counts.items():
        out[zid] = {}
        for cls, per_frame in by_cls.items():
            num = np.zeros(n_buckets)
            den = np.zeros(n_buckets)
            for fr, w in zip(frames, weights):
                b = min(n_buckets - 1, int((fr["t"] - t0) // bucket_s))
                num[b] += w * per_frame.get(fr["f"], 0)
                den[b] += w
            out[zid][cls] = [{"bucket": i, "start_s": round(t0 + i * bucket_s, 3),
                              "end_s": round(min(t_end, t0 + (i + 1) * bucket_s), 3),
                              "mean": round(float(num[i] / den[i]), 4) if den[i] else None,
                              "seconds": round(float(den[i]), 3)} for i in range(n_buckets)]
    return out


def _error_histogram(pred: dict, true: dict) -> dict[str, int]:
    """Per-frame occupancy error (predicted minus true objects inside), as {error: frames}."""
    h: dict[str, int] = defaultdict(int)
    for f in set(pred) | set(true):
        h[str(pred.get(f, 0) - true.get(f, 0))] += 1
    return dict(h)


def _error_stats(hist: dict[str, int]) -> dict | None:
    """Mean and standard deviation of the per-frame occupancy error, plus its 5th and 95th percentiles."""
    n = sum(hist.values())
    if not n:
        return None
    vals = sorted((int(k), v) for k, v in hist.items())
    mean = sum(e * c for e, c in vals) / n
    sd = math.sqrt(sum(c * (e - mean) ** 2 for e, c in vals) / n)
    qs = []
    for q in OCC_QUANTILES:
        acc = 0
        for e, c in vals:
            acc += c
            if acc >= q * n:
                qs.append(e)
                break
    return {"mean_error": round(mean, 4), "sd_error": round(sd, 4), "error_p05": qs[0], "error_p95": qs[1], "labelled_frames": n}


def pooled_occupancy_error(model_id: str, tracker: str, cls: str, exclude_video: str | None = None) -> dict | None:
    checks = [e for e in _load_validation() if e.get("kind") == "occupancy" and e["model"] == model_id
              and e["tracker"] == tracker and e["video_id"] != exclude_video and cls in e["histograms"]]
    if not checks:
        return None
    hist: dict[str, int] = defaultdict(int)
    for e in checks:
        for k, v in e["histograms"][cls].items():
            hist[k] += v
    return {"checks": len(checks), **_error_stats(hist),
            "conditions": sorted({c for e in checks for c in e.get("conditions", [])}),
            "videos": sorted({e["video_id"] for e in checks})}


def track_speeds(tracks, cal: Calibration | None, anchor: str, class_names, fps: float, sensitivity_px: float,
                 seed: int = 0, min_steps: int = 5) -> list[dict]:
    rng = np.random.default_rng(seed)
    perturbed = [cal.perturbed(rng, sensitivity_px) for _ in range(20)] if cal and sensitivity_px > 0 else []
    window = max(1, int(round(fps / 5)))  # compare positions ~0.2 s apart to tame box jitter
    out = []
    for tid, obs in tracks.items():
        if len(obs) < min_steps + window:
            continue
        pts = np.array([anchor_point(o, anchor) for _, _, o in obs])
        ts = np.array([t for _, t, _ in obs])

        def speeds(xy, ts=ts):
            d = np.linalg.norm(xy[window:] - xy[:-window], axis=1)
            dt = ts[window:] - ts[:-window]
            ok = dt > 0
            return d[ok] / dt[ok]

        if cal:
            s = speeds(cal.to_ground(pts))
            sens = [float(np.median(speeds(c.to_ground(pts)))) for c in perturbed]
            unit = "m/s"
        else:
            s = speeds(pts)
            sens = []
            unit = "px/s"
        if not len(s):
            continue
        med = float(np.median(s))
        q1, q3 = (float(v) for v in np.percentile(s, [25, 75]))
        jitter = (q3 - q1) / math.sqrt(len(s))
        lo = med - jitter
        hi = med + jitter
        if sens:
            lo = min(lo, min(sens))
            hi = max(hi, max(sens))
        out.append({"track": tid, "class": class_names[_majority_class(obs)], "unit": unit,
                    "median": round(med, 3), "low": round(max(0.0, lo), 3), "high": round(hi, 3),
                    "steps": int(len(s)), "first_frame": obs[0][0], "last_frame": obs[-1][0],
                    "sensitivity_spread": round(max(sens) - min(sens), 4) if sens else None})
    return out


def _bucketize_line(events, line_id, t0, t_end, bucket_s, class_names_present):
    n_buckets = max(1, math.ceil((t_end - t0) / bucket_s))
    series = {}
    for cls in class_names_present:
        for direction in ("in", "out"):
            vals = [0] * n_buckets
            low_conf = [0] * n_buckets
            for e in events:
                if e["type"] != "line_cross" or e["line"] != line_id or e["class"] != cls or e["direction"] != direction:
                    continue
                b = min(n_buckets - 1, int((e["t"] - t0) // bucket_s))
                vals[b] += 1
                if e["track_confidence"] < LOW_CONF:
                    low_conf[b] += 1
            series[f"{cls}|{direction}"] = {"class": cls, "direction": direction, "values": vals, "low_conf": low_conf}
    return series, n_buckets


def _validation_log_path():
    return paths.data_dir() / "validation-log.json"


def _load_validation() -> list[dict]:
    p = _validation_log_path()
    return read_json(p) if p.exists() else []


def _record_validation(entry: dict) -> None:
    log = [e for e in _load_validation() if e.get("analysis_id") != entry["analysis_id"]]
    log.append(entry)
    write_json(_validation_log_path(), log)


def pooled_count_error(model_id: str, tracker: str, exclude_video: str | None = None,
                       rule: str = "once_per_track") -> dict | None:
    # entries written before the rule existed used every_crossing
    checks = [e for e in _load_validation() if e.get("kind", "count") == "count" and e["model"] == model_id
              and e["tracker"] == tracker and e["video_id"] != exclude_video and e["true_total"] > 0
              and e.get("count_rule", "every_crossing") == rule]
    if not checks:
        return None
    rel = [(e["pred_total"] - e["true_total"]) / e["true_total"] for e in checks]
    return {"checks": len(checks), "true_events": sum(e["true_total"] for e in checks),
            "relative_error_min": round(min(rel), 4), "relative_error_max": round(max(rel), 4),
            "conditions": sorted({c for e in checks for c in e.get("conditions", [])}),
            "videos": sorted({e["video_id"] for e in checks})}


def _gt_frames_for(video_id: str, frame_range) -> tuple[list[dict], list[str], dict] | None:
    from . import labels

    vs = labels.versions(video_id)
    if not vs:
        return None
    lab = labels.get(video_id, vs[-1]["label_version"])
    a, b = lab["segment"]
    lo, hi = frame_range
    if a > lo or b < hi:
        return None  # labels must cover the whole analysed range to validate counts
    frames = []
    fps = get_video(video_id)["fps"]
    for f in range(lo, hi):
        rows = lab["frames"].get(str(f), [])
        frames.append({"f": f, "t": f / fps, "o": [[*r[:4], 1.0, int(r[4]), int(r[5])] for r in rows]})
    return frames, lab["classes"], {"label_version": lab["label_version"], "labels_sha256": lab["sha256"],
                                    "kind": lab["kind"]}


def analyze(run_id: str, geo: Geometry) -> dict:
    from .runs import get_record, get_tracks

    if geo.anchor not in ANCHORS:
        raise ValueError(f"anchor must be one of {ANCHORS}")
    rec = get_record(run_id)
    tracks_doc = get_tracks(run_id)
    frames = tracks_doc["frames"]
    class_names = tracks_doc["class_names"]
    video = get_video(rec["video"]["id"])
    fps = video["fps"]
    lines = [Line.from_dict(d) for d in geo.lines]
    zones = [Zone.from_dict(d) for d in geo.zones]
    if len({x.id for x in lines} | {z.id for z in zones}) != len(lines) + len(zones):
        raise ValueError("every line and zone needs its own id")
    cal = Calibration.from_dict(geo.calibration) if geo.calibration else None
    cal_check = cal.check_result() if cal else {"status": "none", "passed": False,
                                                "detail": "No calibration: speeds are in pixels per second."}
    use_cal = cal if (cal and cal_check["passed"]) else None
    frange = tuple(rec["video"]["frame_range"])
    t0 = frames[0]["t"] if frames else 0.0
    t_end = (frames[-1]["t"] + 1 / fps) if frames else 0.0
    tracks = _tracks_by_id(frames)

    events = line_events(tracks, lines, geo.anchor, class_names, geo.count_rule)
    stays = zone_stays(tracks, zones, geo.anchor, class_names, frange, fps)
    for s in stays:
        events.append({"type": "zone_stay", **s, "t": round(t0 + (s["enter_frame"] - frange[0]) / fps, 4)})
    speeds = track_speeds(tracks, use_cal, geo.anchor, class_names, fps, geo.sensitivity_px, seed=rec["seed"])

    # ground truth on this clip, if labels cover the analysed frames
    gt = _gt_frames_for(video["id"], frange)
    gt_counts = None
    if gt and lines:
        gt_frames, gt_classes, gt_meta = gt
        gt_tracks = _tracks_by_id(gt_frames)
        gt_events = line_events(gt_tracks, lines, geo.anchor, gt_classes, geo.count_rule)
        gt_counts = {"labels": gt_meta, "events": gt_events}

    pooled = pooled_count_error(rec["model"]["model_id"], rec["tracker"]["id"], exclude_video=video["id"],
                                rule=geo.count_rule)
    flags = [f["flag"] for f in video["quality"]["flags"]]

    present = sorted({e["class"] for e in events if e["type"] == "line_cross"} |
                     ({e["class"] for e in gt_counts["events"]} if gt_counts else set()))
    line_results = []
    bench = None
    for line in lines:
        series, n_buckets = _bucketize_line(events, line.id, t0, t_end, geo.bucket_s, present)
        crossed_tracks = {e["track"] for e in events if e["type"] == "line_cross" and e["line"] == line.id}
        near = near_line_track_ends(tracks, line, geo.anchor, crossed_tracks, frange)
        pred_total = sum(1 for e in events if e["type"] == "line_cross" and e["line"] == line.id)
        true_total = None
        if gt_counts:
            true_total = sum(1 for e in gt_counts["events"] if e["line"] == line.id)
            gt_series, _ = _bucketize_line(gt_counts["events"], line.id, t0, t_end, geo.bucket_s, present)
        status = "validated" if gt_counts else ("validated elsewhere" if pooled else "unvalidated")
        out_series = []
        for key, s in series.items():
            points = []
            for b in range(n_buckets):
                c = s["values"][b]
                lo = c - s["low_conf"][b]
                hi = c
                if pooled:
                    emin, emax = pooled["relative_error_min"], pooled["relative_error_max"]
                    lo = min(lo, math.floor(c / (1 + emax)) if emax > -1 else 0)
                    hi = max(hi, math.ceil(c / (1 + emin)) if emin > -1 else c * 2)
                p = {"bucket": b, "start_s": round(t0 + b * geo.bucket_s, 3),
                     "end_s": round(min(t_end, t0 + (b + 1) * geo.bucket_s), 3),
                     "value": c, "low": max(0, int(lo)), "high": int(max(hi, c))}
                if gt_counts:
                    p["true"] = gt_series[key]["values"][b]
                points.append(p)
            out_series.append({"class": s["class"], "direction": s["direction"], "points": points,
                               "total": sum(s["values"]),
                               "true_total": sum(gt_series[key]["values"]) if gt_counts else None})
        # tracks ending beside the line widen the clip-level total, not any single bucket
        total_low = pred_total - sum(1 for e in events if e["type"] == "line_cross" and e["line"] == line.id
                                     and e["track_confidence"] < LOW_CONF)
        total_high = pred_total + near
        if pooled:
            total_low = min(total_low, math.floor(pred_total / (1 + pooled["relative_error_max"])))
            total_high = max(total_high, math.ceil(pred_total / (1 + pooled["relative_error_min"])))
        reference = []
        if status != "validated":
            from .countcheck import latest, reference_for

            if bench is None:
                bench = latest()  # read the benchmark files once per analysis

            class_totals: dict[str, int] = defaultdict(int)
            for sr in out_series:
                class_totals[sr["class"]] += sr["total"]
            reference = reference_for(rec["model"]["model_id"], rec["tracker"]["id"], dict(class_totals),
                                      geo.count_rule, threshold=rec["model"]["threshold"], anchor=geo.anchor,
                                      results=bench)
        line_results.append({
            "public_reference": reference,
            "line": line.to_dict(), "status": status, "total": pred_total, "low": max(0, total_low),
            "high": total_high, "true_total": true_total,
            "count_error": (pred_total - true_total) if true_total is not None else None,
            "true_within_range": (max(0, total_low) <= true_total <= total_high) if true_total is not None else None,
            "near_line_track_ends": near, "series": out_series,
        })

    zone_results = []
    occ = occupancy_series(frames, zones, geo.anchor, geo.bucket_s, t0, t_end)
    pred_counts = zone_counts_per_frame(frames, zones, geo.anchor, class_names)
    pred_occ = occupancy_by_class(frames, pred_counts, geo.bucket_s, t0, t_end, fps)
    true_counts = true_occ = None
    if gt and zones:
        gt_frames, gt_classes, _ = gt
        true_counts = zone_counts_per_frame(gt_frames, zones, geo.anchor, gt_classes)
        true_occ = occupancy_by_class(gt_frames, true_counts, geo.bucket_s, t0, t_end, fps)
    occ_histograms: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for z in zones:
        zs = [s for s in stays if s["zone"] == z.id]
        complete = [s for s in zs if not s["partial"]]
        classes = sorted(set(pred_counts[z.id]) | (set(true_counts[z.id]) if true_counts else set()))
        by_class = []
        for cls in classes:
            pts = pred_occ[z.id].get(cls) or [{**p, "mean": None if p["mean"] is None else 0.0}
                                              for p in true_occ[z.id][cls]]
            if true_counts is not None:
                hist = _error_histogram(pred_counts[z.id].get(cls, {}), true_counts[z.id].get(cls, {}))
                for k, v in hist.items():
                    occ_histograms[cls][k] += v
                err = {"scope": "this clip", **_error_stats(hist)}
                status = "validated"
            else:
                pooled_occ = pooled_occupancy_error(rec["model"]["model_id"], rec["tracker"]["id"], cls,
                                                    exclude_video=video["id"])
                err = {"scope": "pooled", **pooled_occ} if pooled_occ else None
                status = "validated elsewhere" if pooled_occ else "unvalidated"
            points = []
            for i, p in enumerate(pts):
                m = p["mean"]
                point = {"bucket": p["bucket"], "start_s": p["start_s"], "end_s": p["end_s"], "value": m,
                         "seconds": p["seconds"]}
                if m is not None and err:
                    # remove the measured bias, then allow two per-frame standard deviations either way. Not divided
                    # by the number of frames: errors persist across neighbouring frames, so they do not average out
                    point["low"] = round(max(0.0, min(m, m - err["mean_error"] - 2 * err["sd_error"])), 4)
                    point["high"] = round(max(m, m - err["mean_error"] + 2 * err["sd_error"]), 4)
                if true_occ is not None:
                    tp = true_occ[z.id].get(cls)
                    point["true"] = tp[i]["mean"] if tp else 0.0
                points.append(point)
            by_class.append({"class": cls, "status": status, "error": err, "points": points})
        zone_results.append({"zone": z.to_dict(), "stays": zs, "complete_stays": len(complete),
                             "partial_stays": len(zs) - len(complete),
                             "mean_dwell_s": round(float(np.mean([s["dwell_s"] for s in complete])), 3) if complete else None,
                             "occupancy": occ[z.id],
                             "occupancy_by_class": by_class,
                             "status": "validated" if gt else "unvalidated"})

    speed_check = _synthetic_speed_check(video, tracks, speeds, frames) if use_cal else None
    analysis_id = new_id("an")
    doc = {
        "format": FORMAT,
        "version": VERSION,
        "analysis_id": analysis_id,
        "run_id": run_id,
        "created_at": now_iso(),
        "geometry": geo.model_dump(),
        "calibration_check": cal_check,
        "speed_unit": "m/s" if use_cal else "px/s",
        "time_basis": "seconds from the start of the clip",
        "frame_range": list(frange),
        "condition_flags": flags,
        "validation": {"this_clip": gt_counts["labels"] if gt_counts else None, "pooled": pooled},
        "lines": line_results,
        "zones": zone_results,
        "speeds": speeds,
        "speed_check": speed_check,
        "events": events,
    }
    folder = paths.runs_dir() / safe_id(run_id) / "analyses"
    write_json(folder / f"{analysis_id}.json", doc)
    if gt_counts and lines:
        _record_validation({"analysis_id": analysis_id, "kind": "count", "count_rule": geo.count_rule,
                            "run_id": run_id, "video_id": video["id"],
                            "model": rec["model"]["model_id"], "tracker": rec["tracker"]["id"],
                            "pred_total": sum(r["total"] for r in line_results),
                            "true_total": sum(r["true_total"] or 0 for r in line_results),
                            "conditions": flags, "label_version": gt_counts["labels"]["label_version"],
                            "created_at": doc["created_at"]})
    if gt and zones:
        _record_validation({"analysis_id": f"{analysis_id}:occupancy", "kind": "occupancy", "run_id": run_id,
                            "video_id": video["id"], "model": rec["model"]["model_id"], "tracker": rec["tracker"]["id"],
                            "histograms": {c: dict(h) for c, h in occ_histograms.items()}, "conditions": flags,
                            "label_version": gt[2]["label_version"], "created_at": doc["created_at"]})
    return doc


def _synthetic_speed_check(video, tracks, speeds, frames) -> dict | None:
    """For synthetic scenes, compare each measured speed with the generator's true speed."""
    if not video.get("synthetic"):
        return None
    from .evaluate import iou_matrix
    from .labels import latest

    lab = latest(video["id"])
    if not lab or lab["kind"] != "synthetic-truth":
        return None
    truth_speed = {o["id"]: o["speed_mps"] for o in video["synthetic"]["objects"]}
    votes: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    for fr in frames:
        g = lab["frames"].get(str(fr["f"]), [])
        if not g or not fr["o"]:
            continue
        m = iou_matrix(np.array([r[:4] for r in g], float), np.array([o[:4] for o in fr["o"]], float))
        for j, o in enumerate(fr["o"]):
            i = int(np.argmax(m[:, j]))
            if m[i, j] >= 0.5:
                votes[int(o[6])][int(g[i][5])] += 1
    rows = []
    for s in speeds:
        v = votes.get(s["track"])
        if not v:
            continue
        gid = max(v, key=v.get)
        true = truth_speed.get(gid)
        if not true:
            continue
        rows.append({"track": s["track"], "true_mps": true, "measured_mps": s["median"],
                     "relative_error": round((s["median"] - true) / true, 4),
                     "true_within_range": s["low"] <= true <= s["high"]})
    if not rows:
        return None
    errs = [abs(r["relative_error"]) for r in rows]
    return {"tracks": rows, "mean_abs_relative_error": round(float(np.mean(errs)), 4),
            "max_abs_relative_error": round(float(np.max(errs)), 4),
            "true_within_range": sum(r["true_within_range"] for r in rows)}


def list_analyses(run_id: str) -> list[dict]:
    folder = paths.runs_dir() / safe_id(run_id) / "analyses"
    out = []
    for p in sorted(folder.glob("an-*.json"), reverse=True) if folder.exists() else []:
        d = read_json(p)
        out.append({"analysis_id": d["analysis_id"], "created_at": d["created_at"], "lines": len(d["lines"]),
                    "zones": len(d["zones"]), "speed_unit": d["speed_unit"]})
    return out


def get_analysis(run_id: str, analysis_id: str) -> dict:
    p = paths.runs_dir() / safe_id(run_id) / "analyses" / f"{safe_id(analysis_id)}.json"
    if not p.exists():
        raise KeyError(analysis_id)
    return read_json(p)
