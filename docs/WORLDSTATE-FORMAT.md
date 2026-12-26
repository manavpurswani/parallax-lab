# World-state stream: `parallax.worldstate` version 1

A plain, versioned stream of what the lab sees, frame by frame, for a robot, a simulator or a script. Newline-delimited JSON: one JSON object per line. Download it from a run's Export tab, from `GET /api/runs/{run_id}/worldstate.ndjson[?analysis_id=…]`, or build it in Python with `parallax.worldstate.build(...)`. Read it back with `parallax.worldstate.parse(lines)`, which checks the format and major version.

There are no images and no appearance features in the stream. Track ids are anonymous and only mean something inside one run.

## Line 1: header

```json
{"kind": "header", "format": "parallax.worldstate", "version": "1.0.0", "run_id": "run-…",
 "fps": 25.0, "frame_size": [640, 360], "frame_range": [0, 250], "classes": ["disc", "block"],
 "anchor": "bottom_center", "ground": {"calibrated": false, "unit": null},
 "units": {"image_xy": "px", "image_v": "px/s", "ground_xy": "m", "ground_v": "m/s", "t": "s"},
 "processing_ms_per_frame": 1.9, "injected_errors": null, "privacy": "…"}
```

`ground.calibrated` is true only when the stream was built from an analysis whose calibration passed its known-distance check. `injected_errors` is set when the stream was deliberately degraded for a robot experiment (`drop`, `noise_px`, `swap`, `seed`).

## One `state` line per frame

```json
{"kind": "state", "t": 4.4, "frame": 110, "latency_ms": 1.9,
 "objects": [{"id": 3, "class": "disc", "conf": 0.82, "bbox": [400.1, 210.0, 450.3, 260.2],
              "image_xy": [425.2, 260.2], "image_v": [-81.3, 0.4],
              "ground_xy": null, "ground_v": null, "size_px": [50.2, 50.2]}],
 "events": [{"type": "appear", "id": 3}]}
```

- `t`: seconds from the clip's first frame. `frame`: frame number in the clip.
- `image_xy`: the anchor point in pixels (bottom centre of the box by default, see the header's `anchor`).
- `image_v` and `ground_v`: velocity from positions of the same track about 0.2 s apart; null on a track's first frame.
- `ground_xy` and `ground_v`: metres on the ground plane, or null when not calibrated.
- `events`: `appear` when a track id is first seen, `disappear` on the first frame it is missing.
- `latency_ms`: average processing time per frame for this run (detection plus tracking), a stand-in for capture-to-output delay on stored clips.

## Last line

```json
{"kind": "end", "frames": 250}
```

## Compatibility

Minor versions only add fields. Readers should ignore fields they do not know and reject a major version other than 1.
