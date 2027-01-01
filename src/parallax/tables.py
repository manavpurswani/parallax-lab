"""Spreadsheet copies (CSV) of measured results: one row per bucket, with the same ranges the app shows.

Only aggregates go in: line counts and time-weighted zone occupancy. Per-object stays, dwell times,
tracks and images are never written. Text cells that a spreadsheet would treat as a formula
(starting with = + - @ or a tab or carriage return) are prefixed with an apostrophe, so a line named
"=HYPERLINK(...)" stays text.

The same source-terms rule as exports applies: a clip whose terms forbid storing derived data gets no
table, and a clip whose terms are unknown gets one marked "local only" in every row and in its file name.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta

COLUMNS = ["measure", "target_id", "target_name", "class", "direction", "bucket", "clip_start_s", "clip_end_s",
           "start_utc", "end_utc", "value", "low", "high", "true", "unit", "status", "sharing", "run_id", "analysis_id"]
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(v):
    if isinstance(v, str) and v.startswith(_FORMULA_START):
        return "'" + v
    return v


def _utc(start: datetime | None, offset: float) -> str:
    if start is None:
        return ""
    return (start + timedelta(seconds=offset)).astimezone(UTC).isoformat().replace("+00:00", "Z")


def analysis_rows(an: dict, recorded_at: str | None = None, local_only: bool = False) -> list[dict]:
    start = datetime.fromisoformat(recorded_at.replace("Z", "+00:00")) if recorded_at else None
    sharing = ("local only: the source's terms do not say derived data may be stored or shared" if local_only
               else "source terms allow storing derived counts")
    base = {"run_id": an["run_id"], "analysis_id": an["analysis_id"], "sharing": sharing}
    rows = []
    for ln in an["lines"]:
        for s in ln["series"]:
            for p in s["points"]:
                rows.append({**base, "measure": "line_count", "target_id": ln["line"]["id"],
                             "target_name": ln["line"].get("name", ""), "class": s["class"],
                             "direction": s["direction"], "bucket": p["bucket"], "clip_start_s": p["start_s"],
                             "clip_end_s": p["end_s"], "start_utc": _utc(start, p["start_s"]),
                             "end_utc": _utc(start, p["end_s"]), "value": p["value"], "low": p["low"],
                             "high": p["high"], "true": p.get("true", ""), "unit": "objects crossing",
                             "status": ln["status"]})
    for z in an["zones"]:
        for c in z.get("occupancy_by_class", []):
            for p in c["points"]:
                rows.append({**base, "measure": "zone_occupancy", "target_id": z["zone"]["id"],
                             "target_name": z["zone"].get("name", ""), "class": c["class"], "direction": "",
                             "bucket": p["bucket"], "clip_start_s": p["start_s"], "clip_end_s": p["end_s"],
                             "start_utc": _utc(start, p["start_s"]), "end_utc": _utc(start, p["end_s"]),
                             "value": "" if p["value"] is None else p["value"], "low": p.get("low", ""),
                             "high": p.get("high", ""), "true": p.get("true", ""),
                             "unit": "objects inside, time-weighted mean", "status": c["status"]})
    return rows


def to_csv(rows: list[dict], columns: list[str] = COLUMNS) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore", lineterminator="\r\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: safe_cell(r.get(k, "")) for k in columns})
    return buf.getvalue()


def analysis_csv(an: dict, recorded_at: str | None = None, local_only: bool = False) -> str:
    return to_csv(analysis_rows(an, recorded_at, local_only))
