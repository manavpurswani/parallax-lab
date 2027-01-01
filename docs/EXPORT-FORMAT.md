# Evidence export format: `parallax.evidence-export` version 2

This is the file the lab writes for the research engine's evidence store (VISION section 12). It holds line counts, zone occupancy and speeds per time bucket with their uncertainty, full provenance and the source terms. It never holds images, video, appearance data or how long any one object stayed somewhere.

- JSON Schema (draft 2020-12): [`schemas/evidence-export.v2.schema.json`](../schemas/evidence-export.v2.schema.json). Version 1 files keep [`schemas/evidence-export.v1.schema.json`](../schemas/evidence-export.v1.schema.json)
- Reference validator: `parallax.export.validate(doc) -> list[str]` (empty list means valid), or on the command line `uv run parallax validate-export FILE`. It checks each file against the schema and rules of its own major version
- Writer: `parallax.export.create(run_id, analysis_id)`, or the Export tab in the interface
- A complete example written by the lab from the synthetic "crossing" scene: [`docs/examples/evidence-export-v2-synthetic.json`](examples/evidence-export-v2-synthetic.json)

The lab only pushes files out. It never accepts instructions, requests or files back from the engine.

## Versioning

`format` is always `"parallax.evidence-export"`. `version` is semantic. Minor versions only add optional fields; a reader for 2.0 can read any 2.x file. A breaking change gets a new major version and a new schema file. Readers should reject a major version they do not know.

The lab writes `2.0.0`. The validator still reads `1.x` files with the version 1 schema and rules, so older exports stay checkable.

### What changed from version 1

- New series kind `zone_occupancy`: the time-weighted mean number of objects of one class inside a zone, per bucket, with `low` and `high`. Unit `"objects"`, statistic `"time_weighted_mean"`, and a per-series `measured_error`.
- `uncertainty.measured_occupancy_error` lists the occupancy error behind each occupancy series.
- `time_basis` now says where the start came from: `clip_start_source` (`"typed"`, `"metadata:<tag>"` or `"file_modified_time"`), `clip_start_time_zone` and `clip_start_confirmed_at`. `time_basis` no longer accepts extra fields.
- New rules: real footage must use `wall_clock`; every point's `start` and `end` must agree with `clip_start` plus its offset to within 1 second; no field named like `dwell` anywhere (dwell stays in the lab for privacy); occupancy cannot be negative.

## Top level

| Field | Type | Meaning |
|---|---|---|
| `format` | string | `"parallax.evidence-export"` |
| `version` | string | `"2.0.0"` today |
| `export_id` | string | `ex-YYYYmmdd-HHMMSS-xxxxxx`, unique per file |
| `exported_at` | string | UTC ISO 8601 time the file was written (ingestion time of the export) |
| `producer` | object | `name`, `version`, `commit` of the lab that wrote it |
| `run_id`, `analysis_id` | string | The run and the analysis the numbers come from |
| `source` | object | Where the footage came from and what its terms allow (below) |
| `time_basis` | object | How bucket times relate to real time (below) |
| `series` | array | One entry per measured quantity (below) |
| `uncertainty` | object | How the ranges were made and what error was measured |
| `provenance` | object | Everything needed to reproduce the numbers |
| `gates` | array | The four quality gates and their results |
| `contains_images` | `false` | Always false; the validator also scans for image payloads |

### `source`

`video_sha256` (SHA-256 of the stored clip), `stream_id` (null for files), `camera` (clip name), `origin`, `owner`, `terms` (text or link), `terms_checked` (date, never after `exported_at`), `analysis_allowed` and `derived_storage_allowed` (both must be `"yes"` in a valid export), `license` (or null), `synthetic` (true when the clip came from the lab's own scene generator; the engine should treat those as pipeline tests, not evidence about the world).

### `time_basis`

- `kind: "clip_offset"`: the recording's wall-clock start is unknown. Use `start_offset_s` and `end_offset_s` (seconds from the clip's first frame). `start` and `end` on every point are null. Only synthetic clips may be exported this way in version 2.
- `kind: "wall_clock"`: a person confirmed when the first frame was recorded. `clip_start` is that time in UTC and every point also has `start` and `end` as UTC ISO 8601 times, each equal to `clip_start` plus its offset (the validator allows 1 s).
- `clip_start_source`: `"typed"` when the person typed the time, `"metadata:com.apple.quicktime.creationdate"` or `"metadata:creation_time"` when they confirmed the value the file carried, `"file_modified_time"` when they confirmed the file's last-modified time. The lab decides this by comparing the confirmed instant with the suggestion, so it cannot be mislabelled. `clip_start_time_zone` is the zone the person picked (an IANA name or a fixed offset such as `UTC-04:00`), and `clip_start_confirmed_at` is when they confirmed it.

How the start is entered: the Export tab shows a date, a time with seconds and a time zone, filled in from the file's metadata when it has some, with a warning about what that metadata often gets wrong. Nothing is used until the person checks and confirms it. Local times skipped by a daylight-saving change are refused, times that happen twice ask which one, and starts in the future, before 1990, or that would make the clip end after it was added to the lab are refused.

### `series[]`

| Field | Meaning |
|---|---|
| `series_id` | `LINE:CLASS:DIRECTION` for counts, `ZONE:CLASS:occupancy` for occupancy, `speed:CLASS` for speeds |
| `kind` | `"line_count"`, `"zone_occupancy"` or `"speed"` |
| `target` | `{type: "line", id, name}`, `{type: "zone", id, name}` or `{type: "scene", id: "scene"}` |
| `class` | Object class name from the model (for example `car`) |
| `direction` | `"in"`, `"out"` or null. In is the side marked "in" on the video when the line was drawn |
| `unit` | `"count"`, `"objects"` (occupancy) or `"m/s"` (speeds are only exported in metres per second, after a calibration check passed) |
| `statistic` | `"sum"` for counts, `"time_weighted_mean"` for occupancy, `"median"` for speeds |
| `measured_error` | Occupancy only: the per-frame occupancy error behind the range (`scope`, `mean_error`, `sd_error`, `error_p05`, `error_p95`, `labelled_frames`, and for pooled errors `checks`, `conditions`, `videos`) |
| `bucket_seconds` | Bucket length |
| `status` | `"validated"` (error measured on labels of this clip) or `"validated elsewhere"` (error measured on other labelled clips with the same model and tracker). Unvalidated numbers are never exported: an unvalidated line blocks the export, an unvalidated zone is left out and the preview says so |
| `points[]` | Contiguous buckets: `start_offset_s`, `end_offset_s`, `start`, `end`, `value`, `low`, `high`, `gap`, optional `gap_seconds` |

Rules a schema cannot express, all checked by the validator:

1. Buckets are contiguous. A bucket that overlaps a dropped-frame gap is kept and marked `gap: true` with `gap_seconds`; nothing is skipped silently.
2. `low <= value <= high` for every point with a value. A null `value` is only allowed when `gap` is true.
3. Counts are whole numbers, zero or more.
4. A series in `m/s` requires `provenance.calibration`.
5. All four gates are present and passed.
6. `terms_checked` is not after `exported_at`.
7. No field looks like image or appearance data (base64 images, data URLs, embeddings).

Version 2 adds:

8. Real footage (`source.synthetic: false`) uses `wall_clock` with `clip_start` and `clip_start_source`; `clip_offset` files carry no `clip_start`.
9. With `wall_clock`, every point's `start` and `end` equal `clip_start` plus the offset, within 1 second.
10. No key anywhere contains `dwell`.
11. Occupancy series are `objects`, `time_weighted_mean`, on a zone, and never negative; line counts are a `sum` of `count`.

### `gates[]`

Each gate is `{id, passed, detail}`. The ids are fixed:

| id | Passes when |
|---|---|
| `terms` | The source terms allow both analysis and storing derived counts. Unknown counts as no |
| `measured_error` | Every exported series has an error measured on labelled footage |
| `gaps` | Gaps in the footage are written as gaps (always true for files the lab wrote; the detail says how many) |
| `calibration` | Speeds come from a calibration whose known-distance check passed (counts do not need one) |

The lab refuses to write a file when any gate fails, so a file with a failed gate was edited by hand or written by something else. The engine should refuse it.

### `uncertainty`

`method` (text), `measured_count_error` (scope `"this clip"` with per-line predicted, true and error, or scope `"pooled"` with the number of checks, true events, the relative error range and the conditions of the clips it came from), `measured_occupancy_error` (one entry per occupancy series: zone, class and the error fields above), `speed_check` (measured against known speeds, when there is a reference), `condition_flags` (conditions of this clip such as `dark`, `blurry`, `heavy_compression`, `dropped_frames`), `validated_conditions`, and `condition_mismatch` (true when this clip's conditions differ from the footage the error was measured on, for example night footage with an error measured in daylight). See [UNCERTAINTY.md](UNCERTAINTY.md).

### `provenance`

`run_record_sha256` and `analysis_sha256` (hashes of the lab's own files, so a later re-run can be compared), `video_sha256`, `frame_range`, `model` (`id`, `name`, `version`, `weights_sha256`, `license`, `device`), `tracker` (`name`, `version`, `settings`), `threshold`, `classes`, `geometry` (lines, zones, anchor, bucket length, and `count_rule`: `once_per_track` counts each track at most once per line in the direction of its net movement, `every_crossing` counts every change of side; see [UNCERTAINTY.md](UNCERTAINTY.md)), `calibration`, `code` (commit and whether `src/` had uncommitted changes), `libraries`, `hardware`.

`hardware` describes the computer the run used (chip, memory, OS build, Python). Exports of your own clips keep the real values, because they help explain speed and reproduce a run. Exports of synthetic scenes never record them (every value reads `not recorded for synthetic clips`), since those are the files that end up in docs, fixtures and bug reports. Before you share a file, take the copy without them: `parallax copy-export <export_id> out.json --redact-hardware`, or "For sharing" on the Exports page. Every hardware value then reads `redacted`; `run_record_sha256` still ties the copy to the full local run record. The published example uses `example` in their place.

## What the engine must accept, in short

- Read `format` and the major `version`; reject anything else.
- Run the validator (or a port of its rules plus the schema for that major version) on intake, and refuse files that fail.
- Occupancy is a mean over time, so sum it over buckets only as "object-seconds" (value times bucket length), never as a count of visits.
- Treat `source.synthetic: true` as a test of the pipeline, not as evidence.
- Use `time_basis.kind` to decide between offsets and wall-clock times.
- Keep `low` and `high` with every value, and carry `uncertainty.condition_mismatch` forward as a warning.
- Never expect images, and never send anything back to the lab.

## Example (shortened)

```json
{
  "format": "parallax.evidence-export",
  "version": "2.0.0",
  "export_id": "ex-20261226-120000-a1b2c3",
  "exported_at": "2026-12-26T12:00:00Z",
  "source": {"video_sha256": "944bf770…", "camera": "Synthetic: Crossing line", "analysis_allowed": "yes",
             "derived_storage_allowed": "yes", "terms_checked": "2026-12-26", "synthetic": true, "…": "…"},
  "time_basis": {"kind": "clip_offset", "clip_start": null, "clip_start_source": null},
  "series": [{
    "series_id": "L1:disc:in", "kind": "line_count", "target": {"type": "line", "id": "L1", "name": "Counting line"},
    "class": "disc", "direction": "in", "unit": "count", "statistic": "sum", "bucket_seconds": 5,
    "status": "validated",
    "points": [{"start_offset_s": 0.0, "end_offset_s": 5.0, "start": null, "end": null,
                "value": 1, "low": 1, "high": 1, "gap": false}]
  }, {
    "series_id": "Z1:disc:occupancy", "kind": "zone_occupancy", "target": {"type": "zone", "id": "Z1", "name": "Middle"},
    "class": "disc", "direction": null, "unit": "objects", "statistic": "time_weighted_mean", "bucket_seconds": 5,
    "status": "validated",
    "measured_error": {"scope": "this clip", "mean_error": 0.0, "sd_error": 0.1, "error_p05": 0, "error_p95": 0,
                       "labelled_frames": 250},
    "points": [{"start_offset_s": 0.0, "end_offset_s": 5.0, "start": null, "end": null,
                "value": 0.84, "low": 0.64, "high": 1.04, "gap": false}]
  }],
  "gates": [{"id": "terms", "passed": true, "detail": "…"}, {"id": "measured_error", "passed": true, "detail": "…"},
            {"id": "gaps", "passed": true, "detail": "…"}, {"id": "calibration", "passed": true, "detail": "…"}],
  "contains_images": false
}
```
