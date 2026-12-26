# Models

Each detector is a model card in `models/cards/*.toml`: license (checked against the publisher's own repository, with the date), what it is good and bad at, published numbers with their source, and speed measured on real hardware. The lab refuses cards that declare identification tasks (faces, plates, re-identification).

| Card | License | Commercial use | Measured speed |
|---|---|---|---|
| Colour blob (synthetic scenes only) | MIT (this repo) | yes | over 250 fps per run on the demo scenes; useless on real footage |
| RF-DETR Nano | Apache-2.0 | yes | 63 fps (Apple M4 Pro GPU), 11 fps (CPU) |
| RF-DETR Small | Apache-2.0 | yes | 41 fps (Apple M4 Pro GPU) |
| RF-DETR Medium | Apache-2.0 | yes | 27 fps (Apple M4 Pro GPU) |
| RF-DETR Large | Apache-2.0 | yes | 25 fps (Apple M4 Pro GPU) |
| YOLO11n (optional) | AGPL-3.0 | conditional | not measured (not installed by default) |

Speeds were measured on 2026-12-26 with rfdetr 1.14.0 and torch 2.16.0: one 640x360 frame at a time through `predict()`, after 5 warm-up frames, over 60 frames of a real street clip. They are per-frame detection speeds without batching or model optimisation; a full run also decodes video and tracks.

## Licenses, as checked

- **rfdetr 1.14.0** (github.com/roboflow/rf-detr, checked 2026-12-26): code and the Nano, Small, Medium and Large detection weights are Apache 2.0. Atto, Femto, Pico, XL and 2XL weights are under Roboflow's PML 1.0 and are not offered here.
- **Ultralytics 8.4** (github.com/ultralytics/ultralytics, checked 2026-12-26): AGPL-3.0. Shipping it, or serving it over a network, means releasing the whole application under AGPL-3.0 or buying an enterprise license. Kept optional for comparison.
- **supervision 0.34.2**: MIT. **trackers 2.7.1**: Apache 2.0.

## A bug this caught

RF-DETR returns COCO category ids in `class_id` (person is 1, handbag is 31), while its `class_names` list has 80 entries starting at person. Reading `class_id` as a list position turned every person into a bicycle and every car into a motorcycle. It was found by running each model on a public-domain street photo before claiming anything, and the connector now maps classes by name (`detectors/rfdetr_det.py`, with a regression test). Cached detections from before the fix are not reused.

## Adding a model

Write a card with `task = "detection"` or `"segmentation"`, the license fields and the connector name, then add a connector in `src/parallax/detectors/` that returns boxes, scores and indices into its own class list. Measure it on labelled footage before calling it good.
