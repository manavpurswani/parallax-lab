# Evidence export format: `parallax.evidence-export` version 1

This is the file the lab writes for the research engine's evidence store (VISION section 12). It holds counts and speeds per time bucket with their uncertainty, full provenance and the source terms. It never holds images, video or appearance data.

- JSON Schema (draft 2020-12): [`schemas/evidence-export.v1.schema.json`](../schemas/evidence-export.v1.schema.json)
- Reference validator: `parallax.export.validate(doc) -> list[str]` (empty list means valid), or on the command line `uv run parallax validate-export FILE`
- Writer: `parallax.export.create(run_id, analysis_id)`, or the Export tab in the interface

The lab only pushes files out. It never accepts instructions, requests or files back from the engine.

## Versioning

`format` is always `"parallax.evidence-export"`. `version` is semantic: `1.x.y`. Minor versions only add optional fields; a reader for 1.0 can read any 1.x file. A breaking change becomes version 2 with a new schema file. Readers should reject a major version they do not know.

## Top level

| Field | Type | Meaning |
|---|---|---|
| `format` | string | `"parallax.evidence-export"` |
| `version` | string | `"1.0.0"` today |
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

- `kind: "clip_offset"`: the recording's wall-clock start is unknown. Use `start_offset_s` and `end_offset_s` (seconds from the clip's first frame). `start` and `end` on every point are null.
- `kind: "wall_clock"`: the user entered when the clip was recorded. `clip_start` is that time in UTC and every point also has `start` and `end` as UTC ISO 8601 times.

### `series[]`

| Field | Meaning |
|---|---|
| `series_id` | `LINE:CLASS:DIRECTION` for counts, `speed:CLASS` for speeds |
| `kind` | `"line_count"` or `"speed"` |
| `target` | `{type: "line", id, name}` or `{type: "scene", id: "scene"}` |
| `class` | Object class name from the model (for example `car`) |
| `direction` | `"in"`, `"out"` or null. In is the side marked "in" on the video when the line was drawn |
| `unit` | `"count"` or `"m/s"` (speeds are only exported in metres per second, after a calibration check passed) |
| `statistic` | `"sum"` for counts, `"median"` for speeds |
| `bucket_seconds` | Bucket length |
| `status` | `"validated"` (error measured on labels of this clip) or `"validated elsewhere"` (error measured on other labelled clips with the same model and tracker). Unvalidated numbers are never exported |
| `points[]` | Contiguous buckets: `start_offset_s`, `end_offset_s`, `start`, `end`, `value`, `low`, `high`, `gap`, optional `gap_seconds` |

Rules a schema cannot express, all checked by the validator:

1. Buckets are contiguous. A bucket that overlaps a dropped-frame gap is kept and marked `gap: true` with `gap_seconds`; nothing is skipped silently.
2. `low <= value <= high` for every point with a value. A null `value` is only allowed when `gap` is true.
3. Counts are whole numbers, zero or more.
4. A series in `m/s` requires `provenance.calibration`.
5. All four gates are present and passed.
6. `terms_checked` is not after `exported_at`.
7. No field looks like image or appearance data (base64 images, data URLs, embeddings).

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

`method` (text), `measured_count_error` (scope `"this clip"` with per-line predicted, true and error, or scope `"pooled"` with the number of checks, true events, the relative error range and the conditions of the clips it came from), `speed_check` (measured against known speeds, when there is a reference), `condition_flags` (conditions of this clip such as `dark`, `blurry`, `heavy_compression`, `dropped_frames`), `validated_conditions`, and `condition_mismatch` (true when this clip's conditions differ from the footage the error was measured on, for example night footage with an error measured in daylight). See [UNCERTAINTY.md](UNCERTAINTY.md).

### `provenance`

`run_record_sha256` and `analysis_sha256` (hashes of the lab's own files, so a later re-run can be compared), `video_sha256`, `frame_range`, `model` (`id`, `name`, `version`, `weights_sha256`, `license`, `device`), `tracker` (`name`, `version`, `settings`), `threshold`, `classes`, `geometry` (lines, zones, anchor, bucket length), `calibration`, `code` (commit and whether `src/` had uncommitted changes), `libraries`, `hardware`.

## What the engine must accept, in short

- Read `format` and the major `version`; reject anything else.
- Run the validator (or a port of its seven rules plus the schema) on intake, and refuse files that fail.
- Treat `source.synthetic: true` as a test of the pipeline, not as evidence.
- Use `time_basis.kind` to decide between offsets and wall-clock times.
- Keep `low` and `high` with every value, and carry `uncertainty.condition_mismatch` forward as a warning.
- Never expect images, and never send anything back to the lab.

## Example (shortened)

```json
{
  "format": "parallax.evidence-export",
  "version": "1.0.0",
  "export_id": "ex-20261226-120000-a1b2c3",
  "exported_at": "2026-12-26T12:00:00Z",
  "source": {"video_sha256": "944bf770…", "camera": "Synthetic: Crossing line", "analysis_allowed": "yes",
             "derived_storage_allowed": "yes", "terms_checked": "2026-12-26", "synthetic": true, "…": "…"},
  "time_basis": {"kind": "clip_offset", "clip_start": null},
  "series": [{
    "series_id": "L1:disc:in", "kind": "line_count", "target": {"type": "line", "id": "L1", "name": "Counting line"},
    "class": "disc", "direction": "in", "unit": "count", "statistic": "sum", "bucket_seconds": 5,
    "status": "validated",
    "points": [{"start_offset_s": 0.0, "end_offset_s": 5.0, "start": null, "end": null,
                "value": 1, "low": 1, "high": 1, "gap": false}]
  }],
  "gates": [{"id": "terms", "passed": true, "detail": "…"}, {"id": "measured_error", "passed": true, "detail": "…"},
            {"id": "gaps", "passed": true, "detail": "…"}, {"id": "calibration", "passed": true, "detail": "…"}],
  "contains_images": false
}
```
