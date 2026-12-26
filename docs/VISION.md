# Perception lab: what the finished product does

Describes the finished product, not build steps. Facts about third-party projects were checked against their repository pages in December 2026.

## 1. Vision
The lab turns video into structured facts: what is in the scene, where each object is, how it moves, and how sure the system is. It serves three purposes: learning perception properly by measuring failures and not only watching demos; producing counts, dwell times and speeds, with uncertainty, for the research engine's evidence store; and emitting a world-state stream (tracked objects with positions and velocities) that a simulated robot or agent can consume. A rendering mode draws the same data as ASCII art. It is a lab and not a surveillance product.

## 2. Principles and refusals
Principles: measure before claiming (each capability ships with its error rate on a labelled sample); models are swappable (detection, tracking, geometry are separate layers); uncertainty travels with the number; failures are collected, not hidden; runs are reproducible; privacy by design (count and measure objects, never identify people).
Refusals: no face recognition, license-plate reading or tracking of a named individual; no use of camera feeds in ways their terms forbid; no accuracy claim that was not measured on similar footage.

## 3. Core user session
Create a project; load a clip from a source whose terms are recorded (file hash stored); pick a detector and a tracker; see annotated video (boxes, track IDs, trails) and a list of classes and track counts; draw counting lines and zones; get counts per class per minute and dwell times, each with a confidence range from the detector's score distribution and the tracker's measured ID-switch rate on a labelled sample; label 60 seconds of ground truth; get scores and a list of failure moments (jump to each); change the tracker, re-run and compare side by side on the same ground truth; export to the evidence store with provenance; optionally render the clip as ASCII screensaver.

## 4. Video sources and ingestion
| Source | Use | Recorded |
| --- | --- | --- |
| Local file | Main path for learning and evaluation | File hash, duration, resolution, frame rate, origin note |
| Webcam | Live demos, quick tests | Device, resolution, start time; nothing kept unless the user chooses to record |
| Network stream (RTSP or similar) | Cameras the user owns or has permission for | Address, owner, permission note |
| Public camera feeds | Only where operator terms allow analysis | Operator, terms link, date terms were checked |
Ingestion: normalise to a known frame rate and resolution keeping the original untouched; record each frame's real timestamp so speeds and flows are in real units; flag quality problems (dropped frames, heavy compression, night, lens obstruction); optional privacy step that blurs marked regions before any frame is stored. A source with unknown terms cannot feed the evidence store.

## 5. Perception capabilities
| Capability | Produces | Comes from |
| --- | --- | --- |
| Object detection | Boxes, classes, scores per frame | A connected detection model |
| Instance segmentation | Pixel masks per object | A connected segmentation model |
| Tracking | Persistent ID per object across frames | The `trackers` library |
| Pose and keypoints | Joint positions | A connected pose model; not provided by supervision itself (verify) |
| Zone counting | Objects inside a polygon over time | supervision zone tools |
| Line crossing | Counts crossing a line, by direction | supervision line-zone tools |
| Dwell time | Time each track stays in a zone | supervision tutorial pattern with tracking |
| Speed estimation | Speed per track in real units | Tracking plus calibrated transform |
| Heatmaps | Where objects spend time or pass | supervision annotators |
| Small-object handling | Detection on tiled frames | supervision slicing tools |
| Annotated video | Boxes, labels, trails, masks drawn back | supervision annotators |
| ASCII rendering | Frame or detections as text characters | The lab's own renderer |
Every capability exposes its output, its settings and its measured error on the labelled sample; with no measured error it is shown as "unvalidated".

## 6. Model layer
supervision is model-agnostic and has connectors for Ultralytics, Hugging Face Transformers, MMDetection, Roboflow Inference and RF-DETR. The lab adds a model registry. Each model card: name, version, source, license (including whether it allows the intended use); classes it knows and any class mapping; input size, speed on the owner's hardware, memory; measured scores on the owner's labelled clips (separate from published benchmarks); recorded weaknesses ("misses cyclists at night"). Supports: swapping models on the same clip with side-by-side comparison; ensemble or fallback (small fast model first, larger on uncertain frames); class and confidence restrictions stored in the run record; fine-tuning on the owner's labelled frames as a separate versioned entry; licensing flags before commercial use. A run never silently falls back to another model.

## 7. Tracking layer
`trackers` provides clean-room SORT, ByteTrack, OC-SORT and BoT-SORT (Apache 2.0), usable from CLI or code, with HOTA/MOTA/IDF1 tuning and camera motion compensation. The lab exposes them as interchangeable choices with per-run settings saved. Expectations to replace with the owner's own measurements: SORT for simple fast scenes (weak on occlusion and crowds); ByteTrack for crowded scenes with low-confidence detections; OC-SORT for non-linear motion and occlusion; BoT-SORT for moving cameras (heavier). Features: automatic tuning against ground truth with search history kept; camera-motion compensation; track repair offered as a suggestion to accept or reject (never silent); track quality flags (short tracks, tracks starting or ending mid-scene, class flips). Report scores on a clip held out from tuning, because tuned settings overfit one clip.

## 8. Geometry, calibration and measurement
Calibration: mark four or more image points forming a known ground shape (crosswalk corners, lane section) and enter real dimensions; compute the perspective transform; draw the ground grid over the video to check; map objects using a stable reference point (usually bottom centre of the box) and warn it is wrong for tall or partly out-of-frame objects.
| Measurement | Computed as | Main errors |
| --- | --- | --- |
| Speed | Ground distance between positions over elapsed time, smoothed | Calibration error, box jitter, wrong reference point |
| Distance between objects | Ground distance | Same, plus occlusion |
| Flow | Count crossing a line per period, by direction | Missed detections, ID switches double-counting |
| Occupancy | Objects in a zone at each moment | Misses, zone edges |
| Dwell time | Zone exit time minus entry time per track | Track breaks split one stay into two |
Every measurement has an uncertainty range from the labelled sample, a calibration check against a known distance, and a sensitivity test that moves the calibration points slightly and recomputes. Without calibration, values are shown in pixels.

## 9. Evaluation and failure analysis
Ground truth: built-in labelling of objects and identities on sampled frames or a continuous segment (needed for tracking), stored separately and versioned. Scores: precision, recall and average precision by class and object size; HOTA, MOTA, IDF1 for tracking; count error versus manual count with direction. Failure taxonomy: missed object (by cause: small, occluded, blurred, dark, unusual pose); false detection; wrong class; identity switch; fragmentation; merge. Failure gallery: each failure becomes a clip with frame range, type, model, tracker and settings, filterable by type or condition (night, rain). Regression suite: fixed labelled clips re-run whenever a model, tracker or setting changes, showing what got better and worse. Scores shared with others carry sample size, clip conditions and run date.

## 10. Outputs and the world-state stream
| Output | Form | Use |
| --- | --- | --- |
| Annotated video | MP4 with boxes, IDs, trails, zones, counters | Demonstration and visual checks |
| Tables | Per-frame detections and per-track summaries as files | Analysis in code or spreadsheet |
| Time series | Counts, occupancy, speed, flow per time bucket, with uncertainty | Export to the evidence store |
| Events | Zone entries/exits, line crossings, stops, unusual movements, each with time and track ID | Alerts and review |
| World-state stream | Continuous list of tracked objects with class, position (image and ground if calibrated), velocity, size, confidence | Simulated agent or other programs |
The world-state stream emits, at each time step, the time and each tracked object's ID, class, position, velocity, size and confidence, plus appear/disappear events. The format is plain, documented and versioned. All outputs carry a header with the run ID. ASCII mode ("screensaver") renders the whole frame as characters or only the detections over a dark background; switched on by choice only.

## 11. The vision-for-robots angle
The lab teaches the perception half of a robot: turning camera input into a structured picture of the scene. It does not build a robot. It provides: a scene model (the world-state stream); a simulated consumer (a point robot on a grid built from the ground-plane view that avoids moving objects, waits for a crosswalk to clear, or follows a chosen track, showing how perception errors become behaviour errors such as an ID switch making the agent chase the wrong object); latency and rate reporting from frame capture to output; error injection (dropped detections, position noise) to see which errors matter; a possible later path to real hardware, with its own safety work and no claim of readiness. Pose and keypoints, where used, are one more structured input (for example gesture control) from a separate model and follow the same measured-error rule.

## 12. Bridge to the evidence store
Export contains: time series of counts, occupancy, flow or speed per time bucket for one zone or line of one camera; event time per bucket and ingestion time of the export; uncertainty per value (count error measured on the labelled sample, plus a flag when current footage differs from labelled conditions such as night or rain); provenance (video hash or stream ID, model and tracker names and versions, all settings, calibration, run ID); source terms and the date checked.
Quality gates before an export is accepted: (1) terms allow analysis and storage of derived counts; (2) the capability has measured error on footage like this; (3) no unexplained stream gaps, or gaps written as gaps; (4) the calibration check passed.
A camera count at one corner is a weak proxy for company sales: mainly a worked example of the whole pipeline and a possible check for local retail or traffic ideas. The engine's registry may judge it "not useful". The lab may also read from the store to replay a past event (for example re-run a stored clip with a new model and compare the exported series).

## 13. Privacy, ethics and source terms
Does not: recognise faces, read plates, identify individuals; follow a chosen person across cameras or days; infer sensitive attributes (ethnicity, health, emotion); process footage of private spaces without permission of those responsible. Reduces risk by: anonymous per-clip track IDs; optional blurring of regions or people before storage; retention limits; aggregates instead of images in exports; a log of what footage was used, from where, under which terms. Public camera feeds: each source's terms are recorded and re-checked; forbidden means not used; unclear means local private experiments only. The public repo states what the lab is for and ships no identification features. Rules on filming and analysing people in public differ by place; this is not legal advice and the relevant rules are checked before any public deployment on real cameras.

## 14. Performance and reproducibility
Report frames per second per model and tracker pair on the owner's hardware, memory use and capture-to-output delay. Real-time use on a webcam with a small model; batch use on stored clips with a larger model; long clips processed in resumable segments. Whether a given laptop runs a given model in real time is measured when the lab exists, not guessed. Run records (see CLAUDE.md rule 5) let the lab regenerate every output; a run that cannot be reproduced is marked as such. A comparison view lines up runs on the same clip and attributes score changes to setting changes. Large videos and outputs in a managed local store with hashes; repo holds code, config, small licensed sample clips and labels.

## 15. Non-goals
No face, plate or person identification and no cross-camera tracking of individuals; no physical robot or claim of safety for controlling one; no training large models from scratch; no cloud service storing other people's footage; no promise of real-time on every machine; no claim that a camera count predicts any company's results.

## 16. Open questions
- Best model families per second on the owner's hardware, and their licenses for commercial use.
- Does supervision cover pose and keypoints directly or only through other models?
- Which public camera feeds permit analysis, and which local ones can be used?
- Where can the owner film test clips and with what permissions?
- Owner's computer and whether it has a GPU.
- Should the ASCII screensaver live in the main app or be a separate small project?

## 17. Definition of done
1. A new user can load a clip, pick a model and tracker, draw a zone and a line, and get counts and annotated video in one session.
2. Calibration works on a clip with known distances, and speed estimates fall within a stated error of a measured reference.
3. A labelled test set exists and the lab reports detection and tracking scores on it.
4. The failure gallery lists and categorises errors from at least two scenes.
5. Swapping a model or tracker changes the scores, and the comparison view attributes the change.
6. Any run can be reproduced from its run record.
7. An export into the evidence store passes the intake checks.
8. The world-state stream drives the simulated agent.
9. No feature identifies people, and the README says so.

## Sources
- https://github.com/roboflow/supervision (MIT)
- https://github.com/roboflow/trackers (Apache 2.0)
- Reel by jackk_flick that named these projects.
