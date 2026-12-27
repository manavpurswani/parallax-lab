"""Recording start: the wall-clock time of a clip's first frame, entered by a person and never assumed.

Exports put real times on their buckets only when someone has confirmed when the recording
started. The lab can suggest a start from the file's own metadata, but a suggestion is only a
suggestion: cameras often store local time labelled as UTC, the time recording stopped, or
the time the file was copied. So the flow is always: suggest, show, let the person check or
type it, resolve it in a named time zone, and store where the value came from.

Rules:
- the local time and the time zone are entered separately; the zone is an IANA name
  ("Europe/Madrid") or a fixed offset ("UTC-04:00"), never a guess from the computer;
- local times that do not exist (the hour skipped when clocks go forward) are refused;
  local times that happen twice (when clocks go back) need the person to pick which one;
- a start in the future, before 1990, or that would make the clip end after it was added to
  the lab is refused;
- the stored record says whether the value was typed or confirmed from metadata. The server
  decides this by comparing the resolved instant with the metadata suggestion, so the label
  cannot be wrong.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from .util import now_iso

EARLIEST = datetime(1990, 1, 1, tzinfo=UTC)
SAME_INSTANT_S = 0.5
_OFFSET = re.compile(r"^UTC(?P<sign>[+-])(?P<h>\d{2}):(?P<m>\d{2})$")
_LOCAL = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?$")

# Container tags, best first. QuickTime's creationdate carries the local offset; creation_time is UTC.
_TAGS = (
    ("com.apple.quicktime.creationdate", "QuickTime creation date"),
    ("creation_time", "MP4/QuickTime creation_time"),
)


class ClockError(ValueError):
    """The entered start cannot be used. `code` lets the interface ask the right follow-up question."""

    def __init__(self, message: str, code: str = "invalid", **extra):
        super().__init__(message)
        self.code = code
        self.extra = extra


def _parse_tag(value: str) -> datetime | None:
    v = value.strip()
    if not v:
        return None
    v = v.replace("Z", "+00:00")
    v = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", v)  # -0400 -> -04:00
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        return None
    return dt if dt.tzinfo else None  # a time without a zone is not a usable instant


def _plausible(dt: datetime) -> bool:
    return EARLIEST <= dt <= datetime.now(UTC) + timedelta(days=1)


def suggestion_from_tags(tags: dict[str, str]) -> dict | None:
    """Pick the best start suggestion from container tags. Placeholder dates (1904, 1970) are ignored."""
    for key, label in _TAGS:
        if key in tags:
            dt = _parse_tag(tags[key])
            if dt and _plausible(dt):
                offset_known = key != "creation_time"
                return {
                    "instant": dt.astimezone(UTC).isoformat().replace("+00:00", "Z"),
                    "local": dt.replace(tzinfo=None).isoformat(timespec="seconds") if offset_known else None,
                    "offset": _fmt_offset(dt.utcoffset()) if offset_known else None,
                    "source": f"metadata:{key}",
                    "label": label,
                    "raw": tags[key][:64],
                    "caution": ("Cameras sometimes write this when recording stops, not when it starts." if offset_known
                                else "Stored in UTC. Some cameras write local time here and still label it UTC, "
                                     "so compare it with a clock or the light in the footage."),
                }
    return None


def read_container_tags(path: str | Path) -> dict[str, str]:
    """Creation tags from the container (format first, then streams). Empty if ffprobe is missing."""
    if not shutil.which("ffprobe"):
        return {}
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags:stream_tags", "-of", "json",
                              str(path)], capture_output=True, text=True, timeout=30, check=False)
        doc = json.loads(out.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}
    tags: dict[str, str] = {}
    for src in [doc.get("format", {})] + doc.get("streams", []):
        for k, v in (src.get("tags") or {}).items():
            k = k.lower()
            if k in dict(_TAGS) and isinstance(v, str):
                tags.setdefault(k, v)
    return tags


def suggestion_from_file_time(ms_epoch: float | None) -> dict | None:
    """The browser's File.lastModified: a weak hint, often when recording stopped or when the file was copied."""
    if not ms_epoch:
        return None
    try:
        dt = datetime.fromtimestamp(float(ms_epoch) / 1000, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None
    if not _plausible(dt):
        return None
    return {"instant": dt.isoformat(timespec="seconds").replace("+00:00", "Z"), "local": None, "offset": None,
            "source": "file_modified_time", "label": "the file's last-modified time",
            "raw": str(int(float(ms_epoch))),
            "caution": "This is when the file was last changed. That is often when recording stopped, or when the "
                       "file was copied, so it may be well after the start."}


def _fmt_offset(td: timedelta | None) -> str:
    secs = int((td or timedelta()).total_seconds())
    sign = "+" if secs >= 0 else "-"
    secs = abs(secs)
    return f"{sign}{secs // 3600:02d}:{secs % 3600 // 60:02d}"


def _zone(name: str):
    m = _OFFSET.match(name)
    if m:
        h, mi = int(m["h"]), int(m["m"])
        if h > 14 or mi not in (0, 15, 30, 45):
            raise ClockError("That offset is not a real time zone offset (UTC-12:00 to UTC+14:00).")
        sign = 1 if m["sign"] == "+" else -1
        return timezone(sign * timedelta(hours=h, minutes=mi))
    if name == "UTC":
        return UTC
    if name not in _zone_names():
        raise ClockError(f"{name[:60]!r} is not a time zone name this computer knows. Pick one from the list.")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ClockError(f"Unknown time zone {name[:60]!r}.") from e


_ZONES: set[str] | None = None


def _zone_names() -> set[str]:
    global _ZONES
    if _ZONES is None:
        _ZONES = available_timezones()
    return _ZONES


def resolve(local: str, time_zone: str, fold: int | None = None) -> datetime:
    """Turn a wall-clock reading in a named zone into an aware datetime, refusing skipped or doubled times."""
    if not _LOCAL.match(local or ""):
        raise ClockError("Enter the date and time as shown on a clock, for example 2026-05-01T14:03:22.")
    try:
        naive = datetime.fromisoformat(local)
    except ValueError as e:
        raise ClockError(f"That date or time does not exist: {e}.") from e
    tz = _zone(time_zone)
    a = naive.replace(tzinfo=tz, fold=0)
    b = naive.replace(tzinfo=tz, fold=1)
    # a time skipped when clocks go forward does not survive the round trip (check before ambiguity:
    # zoneinfo also gives skipped times two different offsets)
    if a.astimezone(UTC).astimezone(tz).replace(tzinfo=None) != naive:
        raise ClockError(f"{naive:%H:%M} did not happen on {naive:%d %b %Y} in {time_zone}: the clocks jumped forward "
                         "past it. Check the time, or the time zone.", code="nonexistent")
    if a.utcoffset() != b.utcoffset():
        if fold not in (0, 1):
            raise ClockError(
                f"{naive:%H:%M} happened twice on {naive:%d %b %Y} in {time_zone} because the clocks went back. "
                "Pick the first or the second time.", code="ambiguous",
                options=[{"fold": 0, "offset": _fmt_offset(a.utcoffset()), "utc": _z(a)},
                         {"fold": 1, "offset": _fmt_offset(b.utcoffset()), "utc": _z(b)}])
        return b if fold == 1 else a
    return a


def _z(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def check(video: dict, local: str, time_zone: str, fold: int | None = None) -> dict:
    """Resolve and validate a start for this clip. Returns what would be stored, plus warnings."""
    start = resolve(local, time_zone, fold)
    utc = start.astimezone(UTC)
    now = datetime.now(UTC)
    if utc > now:
        raise ClockError("That start is in the future.")
    if utc < EARLIEST:
        raise ClockError("That start is before 1990, which is almost certainly a camera's placeholder date.")
    end = utc + timedelta(seconds=float(video.get("duration_s") or 0))
    ingested = datetime.fromisoformat(video["ingested_at"].replace("Z", "+00:00"))
    if end > ingested + timedelta(minutes=1):
        raise ClockError(f"With this start the recording would end at {_z(end)}, after the clip was added to the lab "
                         f"({_z(ingested)}). The start must be earlier.")
    sug = video.get("recorded_at_suggestion")
    warnings = []
    source = "typed"
    diff = None
    if sug:
        sug_dt = datetime.fromisoformat(sug["instant"].replace("Z", "+00:00"))
        diff = round((utc - sug_dt).total_seconds(), 3)
        if abs(diff) <= SAME_INSTANT_S:
            source = sug["source"]
        elif abs(diff) > 60:
            warnings.append(f"This is {_human(abs(diff))} {'after' if diff > 0 else 'before'} {sug['label']}. "
                            "That is fine if you checked it, for example against a clock in the footage.")
    if fold is not None and start.fold != fold:
        warnings.append("The first/second choice did not apply because this time is not ambiguous.")
    return {
        "recorded_at": start.isoformat(),
        "utc": _z(utc),
        "ends_utc": _z(end),
        "time_zone": time_zone,
        "offset": _fmt_offset(start.utcoffset()),
        "entered_local": local,
        "fold": start.fold,
        "source": source,
        "differs_from_suggestion_s": diff,
        "warnings": warnings,
    }


def info_for_storage(result: dict, suggestion: dict | None) -> dict:
    return {
        "source": result["source"],
        "time_zone": result["time_zone"],
        "offset": result["offset"],
        "entered_local": result["entered_local"],
        "fold": result["fold"],
        "confirmed_at": now_iso(),
        "suggestion": suggestion,
        "differs_from_suggestion_s": result["differs_from_suggestion_s"],
    }


def _human(s: float) -> str:
    if s < 120:
        return f"{int(s)} seconds"
    if s < 7200:
        return f"{int(s // 60)} minutes"
    if s < 172800:
        return f"{s / 3600:.1f} hours"
    return f"{int(s // 86400)} days"
