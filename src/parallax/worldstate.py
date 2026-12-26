"""World-state stream, format `parallax.worldstate` version 1 (docs/WORLDSTATE-FORMAT.md).

Newline-delimited JSON. Line 1 is a header; then one `state` line per frame with every
tracked object (anonymous id, class, confidence, box, image position and velocity, ground
position and velocity when calibrated, size) plus appear/disappear events; the last line is
`end`. Anything that reads JSON lines can consume it: the simulated robot (agent.py), a
script, or a live socket client.

Positions use the object's anchor point (bottom centre of the box by default). Velocities are
finite differences over about 0.2 s of the same track. There are no images and no appearance
features in the stream.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator

import numpy as np

from .geometry import Calibration, anchor_point

FORMAT = "parallax.worldstate"
VERSION = "1.0.0"


def build(tracks_doc: dict, record: dict, calibration: Calibration | None = None, anchor: str = "bottom_center",
          injected: dict | None = None) -> Iterator[dict]:
    frames = tracks_doc["frames"]
    names = tracks_doc["class_names"]
    fps = record["video"]["fps"]
    window = max(1, int(round(fps / 5)))
    t = record.get("timing") or {}
    per_frame_ms = None
    if t.get("frames"):
        per_frame_ms = round((t.get("detect_ms", 0) + t.get("track_ms", 0)) / t["frames"], 2)
    yield {
        "kind": "header",
        "format": FORMAT,
        "version": VERSION,
        "run_id": record["run_id"],
        "fps": fps,
        "frame_size": [record["video"]["width"], record["video"]["height"]],
        "frame_range": record["video"]["frame_range"],
        "classes": names,
        "anchor": anchor,
        "ground": {"calibrated": calibration is not None, "unit": "m" if calibration else None},
        "units": {"image_xy": "px", "image_v": "px/s", "ground_xy": "m", "ground_v": "m/s", "t": "s"},
        "processing_ms_per_frame": per_frame_ms,
        "injected_errors": injected,
        "privacy": "Track ids are anonymous and only mean something inside this run. No images, no appearance features.",
    }
    history: dict[int, list[tuple[float, np.ndarray, np.ndarray | None]]] = {}
    present: set[int] = set()
    for fr in frames:
        objs = []
        now_ids = set()
        for o in fr["o"]:
            tid = int(o[6])
            now_ids.add(tid)
            p = np.array(anchor_point(o, anchor))
            g = calibration.to_ground([p])[0] if calibration else None
            h = history.setdefault(tid, [])
            h.append((fr["t"], p, g))
            if len(h) > window + 1:
                del h[0]
            v_img = v_g = None
            if len(h) > 1 and h[-1][0] > h[0][0]:
                dt = h[-1][0] - h[0][0]
                v_img = ((h[-1][1] - h[0][1]) / dt).round(3).tolist()
                if g is not None and h[0][2] is not None:
                    v_g = ((h[-1][2] - h[0][2]) / dt).round(4).tolist()
            objs.append({
                "id": tid,
                "class": names[int(o[5])] if int(o[5]) < len(names) else str(o[5]),
                "conf": o[4],
                "bbox": o[:4],
                "image_xy": p.round(2).tolist(),
                "image_v": v_img,
                "ground_xy": g.round(4).tolist() if g is not None else None,
                "ground_v": v_g,
                "size_px": [round(o[2] - o[0], 1), round(o[3] - o[1], 1)],
            })
        events = [{"type": "appear", "id": i} for i in sorted(now_ids - present)]
        events += [{"type": "disappear", "id": i} for i in sorted(present - now_ids)]
        for i in present - now_ids:
            history.pop(i, None)
        present = now_ids
        yield {"kind": "state", "t": fr["t"], "frame": fr["f"], "objects": objs, "events": events,
               "latency_ms": per_frame_ms}
    yield {"kind": "end", "frames": len(frames)}


def to_ndjson(messages: Iterable[dict]) -> Iterator[str]:
    for m in messages:
        yield json.dumps(m, separators=(",", ":")) + "\n"


def parse(lines: Iterable[str]) -> Iterator[dict]:
    """Read a stream back, checking the header's format and major version."""
    it = iter(lines)
    first = next(it, None)
    if first is None:
        raise ValueError("empty stream")
    header = json.loads(first)
    if header.get("format") != FORMAT or not str(header.get("version", "")).startswith("1."):
        raise ValueError(f"not a {FORMAT} v1 stream")
    yield header
    for line in it:
        line = line.strip()
        if line:
            yield json.loads(line)


def inject_errors(tracks_doc: dict, drop: float = 0.0, noise_px: float = 0.0, swap: float = 0.0,
                  seed: int = 0) -> dict:
    """A copy of a run's tracks with simulated perception errors: dropped boxes, position noise, identity swaps."""
    rng = np.random.default_rng(seed)
    out_frames = []
    swap_map: dict[int, int] = {}
    for fr in tracks_doc["frames"]:
        objs = []
        ids = [int(o[6]) for o in fr["o"]]
        if swap > 0 and len(ids) >= 2 and rng.random() < swap:
            a, b = rng.choice(ids, size=2, replace=False)
            swap_map[int(a)], swap_map[int(b)] = swap_map.get(int(b), int(b)), swap_map.get(int(a), int(a))
        for o in fr["o"]:
            if drop > 0 and rng.random() < drop:
                continue
            o = list(o)
            if noise_px > 0:
                dx, dy = rng.normal(0, noise_px, 2)
                o[0], o[2] = o[0] + dx, o[2] + dx
                o[1], o[3] = o[1] + dy, o[3] + dy
            o[6] = swap_map.get(int(o[6]), int(o[6]))
            objs.append(o)
        out_frames.append({**fr, "o": objs})
    return {**tracks_doc, "frames": out_frames}
