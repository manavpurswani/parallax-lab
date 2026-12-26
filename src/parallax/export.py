"""Evidence-store export, format `parallax.evidence-export` version 1 (docs/EXPORT-FORMAT.md).

The lab only writes an export when all four quality gates from VISION section 12 pass:
  1. terms: the source allows analysis AND storing derived counts (unknown means refuse);
  2. measured_error: every series has an error measured on labelled footage;
  3. gaps: no unexplained gaps (buckets touching a dropped-frame gap are written as gaps);
  4. calibration: speeds need a calibration whose distance check passed (counts need none).
`preview()` shows the gates without writing anything. `validate()` checks any export file
against the JSON Schema plus rules a schema cannot express. The research engine should run
the same validator (or its own port of it) on intake; the lab never takes instructions back.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from . import __version__, paths
from .ingest import get_video
from .measure import get_analysis
from .privacy import find_image_payloads
from .runs import get_record
from .util import new_id, now_iso, read_json, safe_id, sha256_file, sha256_json, write_json

FORMAT = "parallax.evidence-export"
VERSION = "1.0.0"
SCHEMA_FILE = "evidence-export.v1.schema.json"


class ExportRefused(Exception):
    def __init__(self, gates: list[dict]):
        self.gates = gates
        failed = [g for g in gates if not g["passed"]]
        super().__init__("; ".join(f"{g['id']}: {g['detail']}" for g in failed))


def _gaps(video: dict) -> list[tuple[float, float]]:
    """Dropped-frame gaps as (start_s, end_s), from the timestamps checked at ingestion."""
    fps = video["fps"]
    return [((g["after_frame"]) / fps, (g["after_frame"]) / fps + g["gap_s"]) for g in video["quality"]["timestamp_gaps"]]


def _iso(start: datetime | None, offset: float) -> str | None:
    if start is None:
        return None
    return (start + timedelta(seconds=offset)).astimezone(UTC).isoformat().replace("+00:00", "Z")


def build(run_id: str, analysis_id: str, include_speed: bool = True) -> tuple[dict, list[dict]]:
    rec = get_record(run_id)
    an = get_analysis(run_id, analysis_id)
    video = get_video(rec["video"]["id"])
    terms = video["terms"]
    gates: list[dict] = []

    ok_terms = terms.get("analysis_allowed") == "yes" and terms.get("derived_storage_allowed") == "yes"
    gates.append({"id": "terms", "passed": ok_terms, "detail": (
        f"Terms allow analysis and storing derived counts (checked {terms['terms_checked']})." if ok_terms else
        "The clip's terms must say yes to both analysis and storing derived counts. Unknown counts as no: "
        "clips with unknown terms stay private and local.")})

    gaps = _gaps(video)
    clip_start = None
    if video.get("recorded_at"):
        clip_start = datetime.fromisoformat(video["recorded_at"].replace("Z", "+00:00"))

    series = []
    unvalidated = []
    for line in an["lines"]:
        if line["status"] not in ("validated", "validated elsewhere"):
            unvalidated.append(f"line {line['line']['name'] or line['line']['id']}")
            continue
        for s in line["series"]:
            pts = []
            for p in s["points"]:
                gap = sum(max(0.0, min(p["end_s"], b) - max(p["start_s"], a)) for a, b in gaps)
                pt = {"start_offset_s": p["start_s"], "end_offset_s": p["end_s"], "start": _iso(clip_start, p["start_s"]),
                      "end": _iso(clip_start, p["end_s"]), "value": p["value"], "low": p["low"], "high": p["high"],
                      "gap": gap > 0}
                if gap > 0:
                    pt["gap_seconds"] = round(gap, 3)
                pts.append(pt)
            series.append({"series_id": f"{line['line']['id']}:{s['class']}:{s['direction']}", "kind": "line_count",
                           "target": {"type": "line", "id": line["line"]["id"], "name": line["line"]["name"]},
                           "class": s["class"], "direction": s["direction"], "unit": "count", "statistic": "sum",
                           "bucket_seconds": an["geometry"]["bucket_s"], "status": line["status"], "points": pts})

    speed_series = []
    skipped = []
    if include_speed and an["speeds"]:
        sc = an.get("speed_check")
        if an["speed_unit"] != "m/s":
            skipped.append("Speeds are left out: without a passing calibration they are pixels per second.")
        elif not sc:
            skipped.append("Speeds are left out: there is no measured reference speed to compare them with.")
        else:
            by_class: dict[str, list[dict]] = {}
            for sp in an["speeds"]:
                by_class.setdefault(sp["class"], []).append(sp)
            span = (an["frame_range"][1] - an["frame_range"][0]) / video["fps"]
            for cls, rows in sorted(by_class.items()):
                meds = sorted(r["median"] for r in rows)
                lows = sorted(r["low"] for r in rows)
                highs = sorted(r["high"] for r in rows)
                mid = len(meds) // 2
                speed_series.append({
                    "series_id": f"speed:{cls}", "kind": "speed", "target": {"type": "scene", "id": "scene"},
                    "class": cls, "direction": None, "unit": "m/s", "statistic": "median",
                    "bucket_seconds": round(span, 3), "status": "validated",
                    "points": [{"start_offset_s": 0.0, "end_offset_s": round(span, 3), "start": _iso(clip_start, 0.0),
                                "end": _iso(clip_start, span), "value": meds[mid], "low": lows[mid],
                                "high": highs[mid], "gap": bool(gaps)}]})
    series += speed_series

    gates.append({"id": "measured_error", "passed": bool(series) and not unvalidated, "detail": (
        "Every exported series has an error measured on labelled footage." if series and not unvalidated else
        ("Not measured yet: " + ", ".join(unvalidated) + ". Label a segment of this clip, or of a similar clip "
         "with the same model and tracker, then analyse again.") if unvalidated else
        "Nothing to export: draw a counting line first.")})
    gates.append({"id": "gaps", "passed": True, "detail": (
        f"{len(gaps)} dropped-frame gaps; buckets that touch them are written with gap=true." if gaps else
        "No dropped frames found in the clip's timestamps.")})
    cal = an["calibration_check"]
    if speed_series:
        gates.append({"id": "calibration", "passed": bool(cal.get("passed")), "detail": (
            f"Calibration check passed ({cal.get('relative_error', 0):+.1%} on a known distance)." if cal.get("passed")
            else "Speeds need a calibration whose known-distance check passed.")})
    else:
        gates.append({"id": "calibration", "passed": True, "detail": "Counts do not need a calibration."})

    pooled = an["validation"].get("pooled")
    this_clip = an["validation"].get("this_clip")
    validated_conditions = pooled["conditions"] if pooled and not this_clip else an["condition_flags"]
    mismatch = sorted(set(an["condition_flags"]) ^ set(validated_conditions)) if pooled and not this_clip else []
    run_file = paths.runs_dir() / safe_id(run_id) / "record.json"
    an_file = paths.runs_dir() / safe_id(run_id) / "analyses" / f"{safe_id(analysis_id)}.json"
    doc = {
        "format": FORMAT,
        "version": VERSION,
        "export_id": new_id("ex"),
        "exported_at": now_iso(),
        "producer": {"name": "parallax-lab", "version": __version__, "commit": rec["code"].get("commit")},
        "run_id": run_id,
        "analysis_id": analysis_id,
        "source": {"video_sha256": video["sha256"], "stream_id": None, "camera": video["name"],
                   "origin": terms["origin"], "owner": terms["owner"], "terms": terms["terms"],
                   "terms_checked": terms["terms_checked"], "analysis_allowed": terms["analysis_allowed"],
                   "derived_storage_allowed": terms.get("derived_storage_allowed", "unknown"),
                   "license": terms.get("license"), "synthetic": bool(video.get("synthetic"))},
        "time_basis": {"kind": "wall_clock" if clip_start else "clip_offset",
                       "clip_start": _iso(clip_start, 0.0) if clip_start else None,
                       "note": "Bucket times are seconds from the clip's first frame (container timestamps)."
                       + (" Wall-clock times use the recording start entered for the clip." if clip_start else
                          " The recording's wall-clock start was not entered.")},
        "series": series,
        "uncertainty": {
            "method": "Count ranges: measured count error on labelled frames (this clip, or pooled from clips analysed "
                      "with the same model and tracker), plus crossings by low-confidence tracks. Speed ranges: box "
                      "jitter and a calibration sensitivity test. See docs/UNCERTAINTY.md.",
            "measured_count_error": (
                {"scope": "this clip", **this_clip,
                 "lines": [{"line": ln["line"]["id"], "predicted": ln["total"], "true": ln["true_total"],
                            "error": ln["count_error"]} for ln in an["lines"] if ln["true_total"] is not None]}
                if this_clip else ({"scope": "pooled", **pooled} if pooled else None)),
            "speed_check": an.get("speed_check"),
            "condition_flags": an["condition_flags"],
            "validated_conditions": validated_conditions,
            "condition_mismatch": bool(mismatch),
        },
        "provenance": {
            "run_record_sha256": sha256_file(run_file),
            "analysis_sha256": sha256_file(an_file),
            "video_sha256": video["sha256"],
            "frame_range": rec["video"]["frame_range"],
            "model": {"id": rec["model"]["model_id"], "name": rec["model"]["name"], "version": rec["model"]["version"],
                      "weights_sha256": rec["model"].get("weights_sha256"), "license": rec["model"]["license"],
                      "device": rec["model"].get("device")},
            "tracker": {"name": rec["tracker"]["name"], "version": rec["tracker"]["version"],
                        "settings": rec["tracker"]["settings"]},
            "threshold": rec["model"]["threshold"],
            "classes": rec["model"].get("classes"),
            "geometry": {k: an["geometry"][k] for k in ("lines", "zones", "anchor", "bucket_s")},
            "calibration": an["geometry"].get("calibration"),
            "code": rec["code"],
            "libraries": rec["libraries"],
            "hardware": rec["hardware"],
        },
        "gates": gates,
        "contains_images": False,
    }
    doc["_skipped"] = skipped
    return doc, gates


def preview(run_id: str, analysis_id: str) -> dict:
    doc, gates = build(run_id, analysis_id)
    skipped = doc.pop("_skipped")
    problems = validate(doc) if all(g["passed"] for g in gates) else []
    return {"gates": gates, "would_export": all(g["passed"] for g in gates) and not problems,
            "series": len(doc["series"]), "problems": problems, "left_out": skipped}


def create(run_id: str, analysis_id: str) -> dict:
    doc, gates = build(run_id, analysis_id)
    doc.pop("_skipped")
    if not all(g["passed"] for g in gates):
        raise ExportRefused(gates)
    problems = validate(doc)
    if problems:
        raise ExportRefused([{"id": "measured_error", "passed": False, "detail": "; ".join(problems)}])
    write_json(paths.exports_dir() / f"{doc['export_id']}.json", doc)
    return doc


def list_exports() -> list[dict]:
    out = []
    for p in sorted(paths.exports_dir().glob("ex-*.json"), reverse=True):
        d = read_json(p)
        out.append({"export_id": d["export_id"], "exported_at": d["exported_at"], "run_id": d["run_id"],
                    "series": len(d["series"]), "camera": d["source"].get("camera")})
    return out


def get_export(export_id: str) -> dict:
    p = paths.exports_dir() / f"{safe_id(export_id)}.json"
    if not p.exists():
        raise KeyError(export_id)
    return read_json(p)


def _schema() -> dict:
    return json.loads((paths.schemas_dir() / SCHEMA_FILE).read_text())


def validate(doc: dict) -> list[str]:
    """Return a list of problems; empty means the export is valid. Schema first, then semantic rules."""
    import jsonschema

    problems: list[str] = []
    validator = jsonschema.Draft202012Validator(_schema(), format_checker=jsonschema.FormatChecker())
    for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.absolute_path)):
        loc = "/".join(str(p) for p in err.absolute_path) or "(root)"
        problems.append(f"schema: {loc}: {err.message}")
    if problems:
        return problems
    for g in doc["gates"]:
        if not g["passed"]:
            problems.append(f"gate {g['id']} did not pass: {g['detail']}")
    if {g["id"] for g in doc["gates"]} != {"terms", "measured_error", "gaps", "calibration"}:
        problems.append("all four gates must be present")
    hits = find_image_payloads(doc)
    if hits:
        problems.append(f"looks like image or appearance data at {', '.join(hits[:5])}")
    try:
        checked = date.fromisoformat(doc["source"]["terms_checked"])
        exported = datetime.fromisoformat(doc["exported_at"].replace("Z", "+00:00")).date()
        if checked > exported:
            problems.append("terms_checked is after exported_at")
    except ValueError as e:
        problems.append(f"bad date: {e}")
    has_cal = bool(doc["provenance"].get("calibration"))
    for s in doc["series"]:
        if s["unit"] == "m/s" and not has_cal:
            problems.append(f"{s['series_id']}: metres per second without a calibration")
        prev_end = None
        for i, p in enumerate(s["points"]):
            if p["end_offset_s"] <= p["start_offset_s"]:
                problems.append(f"{s['series_id']} point {i}: end is not after start")
            if prev_end is not None and not math.isclose(p["start_offset_s"], prev_end, abs_tol=1e-3):
                problems.append(f"{s['series_id']} point {i}: buckets must be contiguous (gaps are flagged, not skipped)")
            prev_end = p["end_offset_s"]
            v, lo, hi = p["value"], p["low"], p["high"]
            if v is None:
                if not p["gap"]:
                    problems.append(f"{s['series_id']} point {i}: a missing value must be marked as a gap")
                continue
            if lo is None or hi is None or not (lo <= v <= hi):
                problems.append(f"{s['series_id']} point {i}: needs low <= value <= high")
            if s["unit"] == "count" and (v < 0 or v != int(v)):
                problems.append(f"{s['series_id']} point {i}: counts are whole numbers >= 0")
    return problems


def validate_file(path: str | Path) -> list[str]:
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        return [f"cannot read JSON: {e}"]
    return validate(doc)


def export_hash(doc: dict) -> str:
    return sha256_json(doc)
