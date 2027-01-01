# parallax-lab

A local lab for turning video into measured facts: what is in the scene, where each object goes, how many cross a line, how long they stay in a zone, how fast they move, and how often those numbers are wrong.

It runs on your computer, on clips you add. Nothing is uploaded.

> Working name. Status: early, usable, tested on synthetic scenes and the MOT17 benchmark. Not yet validated on your own footage, because that needs your own labels.

## What it refuses to do

- **No identification of people.** No face recognition, no plate reading, no re-identification, no tracking a chosen person across clips or days. Model cards that declare those tasks are rejected on load, and appearance-matching settings are stripped from every tracker.
- **Track numbers are anonymous** and restart in every run.
- **The simulated robot never follows a person.** It follows vehicles, animals or objects, and treats people only as obstacles. A test proves it.
- **Exports hold numbers, never images.**
- **No silent model swaps.** If the model you picked cannot run, the run stops and says why.
- **Clips whose terms forbid analysis are refused**, and clips with unknown terms are never exported.

Contributions that add identification features will not be accepted.

## Quick start

Needs Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 20.19 or 22.12 and newer, and ffmpeg.

```sh
uv sync                      # core: supervision, trackers, the API server
uv sync --extra rfdetr       # optional: RF-DETR detectors (Apache 2.0, weights download on first use)
cd web && npm install && npm run build && cd ..
uv run parallax serve        # open http://127.0.0.1:4490
```

Press **Open the demo scene** on the first page. It generates a synthetic clip on your computer where every true count and speed is known, so you can see the whole loop (run, count, score, export, robot) in about a minute.

## What you can do

| Step | Where | What you get |
|---|---|---|
| Add a clip | Clips page | Hash, quality flags (dark, blur, compression, dropped frames), audio removed, source terms recorded, delete-after date |
| Run | Run tab | Any detector card plus SORT, ByteTrack, OC-SORT or BoT-SORT from Roboflow `trackers`, with every setting. A run record names the clip hash, weights hash, settings, code commit, libraries and hardware |
| Lines and zones | Lines and zones tab | Counting lines with a visible in/out side, zones, and a ground calibration checked against a known distance |
| Counts | Counts tab | Crossings, zone occupancy, stays and speeds, each with a range and a status: validated on this clip, validated elsewhere, or unvalidated. Counts and occupancy download as a CSV, one row per bucket |
| Label | Label tab | Keyframe boxes with interpolation, optionally started from a run's boxes. Every save is a new version |
| Score | Score tab | HOTA, MOTA, IDF1 (computed by `trackers.eval`, TrackEval-compatible), detection precision, recall and AP50 by class and size, and a gallery of failures you can jump to |
| Compare | Compare tab | Two runs side by side, what differs between them, and whether one setting explains the score change |
| Export | Export tab | Recording start (suggested from the file's metadata, confirmed by you in a named time zone), evidence export behind four quality gates, world-state stream, annotated video (people blurred by default), run record, and a from-scratch reproduction check |
| Robot | Robot tab | A point robot that avoids objects, waits for a crossing to clear, or follows a non-person object, driven by the run's world-state stream, with optional injected tracking errors |
| Benchmark | Benchmark page | All trackers on MOT17 with identical public detections |

Everything in the interface is also in the API (listed at `http://127.0.0.1:4490/#/api`, OpenAPI at `/api/openapi.json`) and on the command line: `uv run parallax --help`.

## Formats

- [Evidence export](docs/EXPORT-FORMAT.md): `parallax.evidence-export` v2 (line counts, zone occupancy, speeds; v1 files still validate), with JSON Schemas and a validator (`uv run parallax validate-export FILE`)
- [World-state stream](docs/WORLDSTATE-FORMAT.md): `parallax.worldstate` v1, newline-delimited JSON
- [How ranges are computed](docs/UNCERTAINTY.md)
- [Models, licenses and measured speed](docs/MODELS.md)
- [Count accuracy on public footage](docs/COUNT-ACCURACY.md): line-count error with 95% intervals on MOT17 (people) and UA-DETRAC (vehicles)

## Measured so far

On synthetic scenes with known truth (in the test suite): SORT and OC-SORT count all 8 crossings of the crossing scene. ByteTrack misses one. BoT-SORT misses three when each track counts once per line (the default), because an identity switch at the line cancels two crossings, and misses one when every change of side counts. The interface shows the true count outside its range in each case. Speeds on the tilted-ground scene are within 2% of the truth after calibration.

MOT17 validation half, public Faster R-CNN detections, frame-weighted over 7 sequences (measured 2026-12-26):

| Tracker | HOTA | MOTA | IDF1 | ID switches |
|---|---|---|---|---|
| BoT-SORT (camera-motion compensation off: no frames downloaded) | 0.506 | 0.504 | 0.586 | 214 |
| ByteTrack | 0.498 | 0.507 | 0.568 | 234 |
| SORT | 0.492 | 0.494 | 0.567 | 260 |
| OC-SORT | 0.483 | 0.483 | 0.562 | 157 |

Line counts on public footage with known truth (RF-DETR Nano with ByteTrack, once per line, measured 2027-01-01): people on MOT17 −14% (95% interval −30% to +4%, 37% error on a single line), vehicles on UA-DETRAC +2% (−2% to +5%, 13% on a single line). Details in [COUNT-ACCURACY.md](docs/COUNT-ACCURACY.md).

These compare trackers on that footage. They say nothing about how a tracker does on yours: label a stretch of your own clip for that.

## Data and privacy

Clips, labels, runs and exports live in `data/` (gitignored), or wherever `PARALLAX_DATA` points. The server binds to 127.0.0.1 only and rejects requests from other hosts and other websites. There are no accounts, analytics or telemetry. Model weights download once from their publisher.

Rules on filming and analysing people in public places differ by country and city. Check the ones that apply before pointing this at real cameras. This is not legal advice.

## Licenses

The lab's code is MIT. It builds on [supervision](https://github.com/roboflow/supervision) (MIT) and [trackers](https://github.com/roboflow/trackers) (Apache 2.0). RF-DETR Nano, Small, Medium and Large are Apache 2.0. The optional Ultralytics connector is AGPL-3.0 and marked as such wherever it appears. MOT17 is CC BY-NC-SA 3.0: non-commercial evaluation only, downloaded on request, never committed or redistributed.

## Development

```sh
uv run pytest            # Python tests, including synthetic-scene accuracy checks
uv run ruff check src tests
cd web && npm run typecheck && npm run dev   # interface on 127.0.0.1:4491, API proxied to 4490
```
