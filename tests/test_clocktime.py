"""Recording start: suggested from metadata, confirmed by a person, never assumed, hard to get wrong."""

import subprocess
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from parallax import clocktime, ingest
from parallax.clocktime import ClockError
from parallax.server import app

H = {"x-parallax": "1"}


def test_skipped_local_time_is_refused():
    # 2026-03-08 02:30 never happened in New York: clocks jumped from 02:00 to 03:00
    with pytest.raises(ClockError) as e:
        clocktime.resolve("2026-03-08T02:30:00", "America/New_York")
    assert e.value.code == "nonexistent"


def test_doubled_local_time_needs_a_choice():
    with pytest.raises(ClockError) as e:
        clocktime.resolve("2026-11-01T01:30:00", "America/New_York")
    assert e.value.code == "ambiguous"
    assert [o["offset"] for o in e.value.extra["options"]] == ["-04:00", "-05:00"]
    first = clocktime.resolve("2026-11-01T01:30:00", "America/New_York", fold=0)
    second = clocktime.resolve("2026-11-01T01:30:00", "America/New_York", fold=1)
    assert second.astimezone(UTC) - first.astimezone(UTC) == timedelta(hours=1)  # same-zone subtraction ignores fold


def test_fixed_offsets_and_bad_zones():
    dt = clocktime.resolve("2026-05-01T14:03:22", "UTC-04:00")
    assert dt.astimezone(UTC).isoformat() == "2026-05-01T18:03:22+00:00"
    for bad in ("Mars/Olympus", "UTC+15:00", "UTC+05:07", "EST5EDT; rm"):
        with pytest.raises(ClockError):
            clocktime.resolve("2026-05-01T14:03:22", bad)
    with pytest.raises(ClockError):
        clocktime.resolve("2026-05-01 14:03", "UTC")  # needs the T form
    with pytest.raises(ClockError):
        clocktime.resolve("2026-02-30T10:00:00", "UTC")


def test_metadata_suggestions_ignore_placeholder_dates():
    qt = clocktime.suggestion_from_tags({"com.apple.quicktime.creationdate": "2026-05-01T14:03:22-0400",
                                         "creation_time": "2026-05-01T18:03:25.000000Z"})
    assert qt["source"] == "metadata:com.apple.quicktime.creationdate"
    assert qt["instant"] == "2026-05-01T18:03:22Z" and qt["offset"] == "-04:00" and qt["local"] == "2026-05-01T14:03:22"
    mp4 = clocktime.suggestion_from_tags({"creation_time": "2026-05-01T18:03:25.000000Z"})
    assert mp4["offset"] is None and mp4["local"] is None  # the zone is unknown, so it is not guessed
    assert clocktime.suggestion_from_tags({"creation_time": "1904-01-01T00:00:00.000000Z"}) is None
    assert clocktime.suggestion_from_tags({"creation_time": "1970-01-01T00:00:00Z"}) is None
    assert clocktime.suggestion_from_tags({"creation_time": "2026-05-01 18:03:25"}) is None  # no zone, not an instant
    assert clocktime.suggestion_from_file_time(0) is None


def _video(**kw):
    v = {"duration_s": 60.0, "ingested_at": "2026-12-01T12:00:00Z", "recorded_at_suggestion": None}
    v.update(kw)
    return v


def test_check_refuses_impossible_starts():
    with pytest.raises(ClockError, match="future"):
        clocktime.check(_video(ingested_at="2999-01-01T00:00:00Z"),
                        (datetime.now(UTC) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S"), "UTC")
    with pytest.raises(ClockError, match="1990"):
        clocktime.check(_video(), "1980-01-01T00:00:00", "UTC")
    with pytest.raises(ClockError, match="after the clip was added"):
        clocktime.check(_video(duration_s=600), "2026-12-01T11:55:00", "UTC")  # would end 5 min after ingestion
    ok = clocktime.check(_video(), "2026-12-01T11:00:00", "Europe/Madrid")
    assert ok["utc"] == "2026-12-01T10:00:00Z" and ok["source"] == "typed"


def test_source_says_metadata_only_when_the_instant_matches():
    sug = clocktime.suggestion_from_tags({"creation_time": "2026-05-01T18:03:25Z"})
    v = _video(recorded_at_suggestion=sug)
    same = clocktime.check(v, "2026-05-01T20:03:25", "Europe/Madrid")  # same instant, shown in another zone
    assert same["source"] == "metadata:creation_time" and same["warnings"] == []
    typed = clocktime.check(v, "2026-05-01T20:10:00", "Europe/Madrid")
    assert typed["source"] == "typed" and "after" in typed["warnings"][0]


def _tagged_clip(tmp_path, creation_time: str):
    out = tmp_path / "tagged.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
                    "-pix_fmt", "yuv420p", "-metadata", f"creation_time={creation_time}", str(out)], check=True)
    return out


def test_ingest_reads_a_suggestion_but_never_applies_it(tmp_path):
    clip = _tagged_clip(tmp_path, "2026-06-02T09:15:00Z")
    terms = ingest.SourceTerms(origin="made by the test", owner="the test", terms="test only",
                               terms_checked=datetime.now(UTC).date(), analysis_allowed="yes")
    meta = ingest.ingest(clip, terms, name="tagged")
    assert meta["recorded_at"] is None
    assert meta["recorded_at_suggestion"]["instant"] == "2026-06-02T09:15:00Z"

    c = TestClient(app, base_url="http://127.0.0.1:4490")
    url = f"/api/videos/{meta['id']}/recording-start"
    assert c.get(url).json()["recorded_at"] is None
    pv = c.post(url, json={"local": "2026-06-02T11:15:00", "time_zone": "Europe/Berlin"}, headers=H)
    assert pv.status_code == 200 and pv.json()["preview"]["source"] == "metadata:creation_time"
    assert ingest.get_video(meta["id"])["recorded_at"] is None  # a preview stores nothing
    bad = c.post(url, json={"local": "2026-03-29T02:30:00", "time_zone": "Europe/Berlin", "confirm": True}, headers=H)
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "nonexistent"
    saved = c.post(url, json={"local": "2026-06-02T11:15:00", "time_zone": "Europe/Berlin", "confirm": True},
                   headers=H).json()
    assert saved["recorded_at"] == "2026-06-02T11:15:00+02:00"
    assert saved["info"]["source"] == "metadata:creation_time" and saved["info"]["time_zone"] == "Europe/Berlin"
    typed = c.post(url, json={"local": "2026-06-02T11:20:00", "time_zone": "Europe/Berlin", "confirm": True},
                   headers=H).json()
    assert typed["info"]["source"] == "typed"
    assert c.delete(url, headers=H).json()["recorded_at"] is None
    # the old unchecked path is gone: PATCH ignores recorded_at
    c.patch(f"/api/videos/{meta['id']}", json={"recorded_at": "2026-06-02 11:15"}, headers=H)
    assert ingest.get_video(meta["id"])["recorded_at"] is None
