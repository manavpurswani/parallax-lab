"""Ingestion: store a local clip with its hash, its source terms and a quality report.

Rules this module enforces (CLAUDE.md rules 3, 4 and 8):
- every clip records origin, owner, terms and the date the terms were checked;
- a source whose terms forbid analysis is refused;
- unknown terms are allowed for private local experiments only (exports refuse them later);
- the stored copy has no audio; the original file is never modified;
- clips carry a delete-after date unless marked as part of a test set.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from pydantic import BaseModel, Field, field_validator

from . import clocktime, paths
from .util import now_iso, read_json, safe_id, sha256_file, write_json

AnalysisAllowed = Literal["yes", "no", "unknown"]
DEFAULT_RETENTION_DAYS = 30
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}


class SourceTerms(BaseModel):
    """Where a clip came from and what its terms allow."""

    origin: str = Field(min_length=1, max_length=300, description="How the clip was made or where it was found")
    owner: str = Field(min_length=1, max_length=200, description="Who holds the rights")
    terms: str = Field(min_length=1, max_length=2000, description="The terms, a summary of them or a link")
    terms_checked: date = Field(description="The date the terms were read")
    analysis_allowed: AnalysisAllowed = Field(description="Do the terms allow analysing the footage?")
    derived_storage_allowed: AnalysisAllowed = Field(
        default="unknown", description="Do the terms allow storing counts derived from it?"
    )
    license: str | None = Field(default=None, max_length=200)

    @field_validator("terms_checked")
    @classmethod
    def _not_future(cls, v: date) -> date:
        if v > date.today() + timedelta(days=1):
            raise ValueError("terms_checked cannot be in the future")
        return v


class TermsForbidAnalysis(Exception):
    """The source's terms forbid analysis; the clip is not stored."""


class NotAVideo(Exception):
    pass


@dataclass
class Probe:
    width: int
    height: int
    fps: float
    frame_count: int
    duration_s: float
    codec: str


def probe(path: str | Path) -> Probe:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise NotAVideo(f"cannot open {Path(path).name} as video")
    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fourcc = int(cap.get(cv2.CAP_PROP_FOURCC))
        codec = "".join(chr((fourcc >> 8 * i) & 0xFF) for i in range(4)).strip("\x00") or "unknown"
        ok, _ = cap.read()
        if not ok or width <= 0 or height <= 0:
            raise NotAVideo(f"{Path(path).name} has no readable frames")
    finally:
        cap.release()
    if fps <= 0 or fps > 1000:
        raise NotAVideo(f"{Path(path).name} reports an unusable frame rate ({fps})")
    return Probe(width, height, fps, count, count / fps if fps else 0.0, codec)


def frame_timestamps(path: str | Path, max_frames: int | None = None) -> list[float]:
    """Real per-frame timestamps in seconds, read from the container (not frame_index / fps)."""
    cap = cv2.VideoCapture(str(path))
    out: list[float] = []
    try:
        while max_frames is None or len(out) < max_frames:
            if not cap.grab():
                break
            out.append(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0)
    finally:
        cap.release()
    return out


def quality_report(path: str | Path, pr: Probe, samples: int = 24) -> dict:
    """Flag conditions that make measurements less trustworthy. Each flag says how it was measured."""
    ts = frame_timestamps(path)
    flags: list[dict] = []
    gaps = []
    if len(ts) > 2:
        d = np.diff(np.array(ts))
        nominal = 1.0 / pr.fps
        big = np.where(d > nominal * 1.5)[0]
        gaps = [{"after_frame": int(i), "gap_s": round(float(d[i]), 4)} for i in big[:50]]
        if len(big):
            flags.append(
                {
                    "flag": "dropped_frames",
                    "detail": f"{len(big)} gaps longer than 1.5 frame intervals",
                    "how": "container timestamps",
                }
            )
    cap = cv2.VideoCapture(str(path))
    brightness, sharpness = [], []
    n = max(1, len(ts) or pr.frame_count)
    try:
        for idx in np.linspace(0, n - 1, num=min(samples, n)).astype(int):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
            ok, frame = cap.read()
            if not ok:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            brightness.append(float(gray.mean()))
            sharpness.append(float(cv2.Laplacian(gray, cv2.CV_64F).var()))
    finally:
        cap.release()
    mean_b = float(np.mean(brightness)) if brightness else 0.0
    med_s = float(np.median(sharpness)) if sharpness else 0.0
    if brightness and mean_b < 50:
        flags.append({"flag": "dark", "detail": f"mean brightness {mean_b:.0f}/255", "how": "sampled frames"})
    if sharpness and med_s < 30:
        flags.append({"flag": "blurry", "detail": f"median Laplacian variance {med_s:.0f}", "how": "sampled frames"})
    size = Path(path).stat().st_size
    bits_per_pixel = (size * 8) / max(1, pr.width * pr.height * max(1, len(ts) or pr.frame_count))
    if bits_per_pixel < 0.02:
        flags.append(
            {
                "flag": "heavy_compression",
                "detail": f"{bits_per_pixel:.3f} bits per pixel",
                "how": "file size over pixels",
            }
        )
    return {
        "frames_read": len(ts),
        "timestamp_gaps": gaps,
        "mean_brightness": round(mean_b, 1),
        "median_sharpness": round(med_s, 1),
        "bits_per_pixel": round(bits_per_pixel, 4),
        "flags": flags,
    }


def _strip_audio(src: Path, dst: Path) -> bool:
    """Copy the video stream only. Returns False if ffmpeg is missing (then the file is copied as is)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        shutil.copyfile(src, dst)
        return False
    subprocess.run(
        [ffmpeg, "-v", "error", "-y", "-i", str(src), "-map", "0:v:0", "-c:v", "copy", "-an", str(dst)],
        check=True,
        timeout=600,
    )
    return True


def make_proxy(src: Path, dst: Path) -> bool:
    """H.264 copy the browser can play. The analysed file stays the stored one, not the proxy."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    subprocess.run(
        [
            ffmpeg, "-v", "error", "-y", "-i", str(src), "-an", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dst),
        ],
        check=True,
        timeout=1200,
    )
    return True


def ingest(
    path: str | Path,
    terms: SourceTerms,
    *,
    name: str | None = None,
    test_set: bool = False,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    file_last_modified_ms: float | None = None,
) -> dict:
    """Store a clip under data/store/videos/<id>/ and return its record."""
    src = Path(path)
    if not src.is_file():
        raise FileNotFoundError(str(src))
    if src.suffix.lower() not in VIDEO_EXTENSIONS:
        raise NotAVideo(f"{src.suffix or 'no extension'} is not a supported video type")
    if terms.analysis_allowed == "no":
        raise TermsForbidAnalysis(
            "The source's terms forbid analysis, so the clip was not stored. "
            "Use footage you filmed or footage whose license allows analysis."
        )
    probe(src)  # refuse unreadable files before hashing or copying them
    # a suggested recording start, read from the original file before anything is rewritten; never applied on its own
    suggestion = (clocktime.suggestion_from_tags(clocktime.read_container_tags(src))
                  or clocktime.suggestion_from_file_time(file_last_modified_ms))
    source_hash = sha256_file(src)
    vid = source_hash[:16]
    folder = paths.videos_dir() / vid
    if (folder / "meta.json").exists():
        meta = read_json(folder / "meta.json")
        meta["already_stored"] = True
        return meta
    folder.mkdir(parents=True, exist_ok=True)
    stored = folder / f"video{src.suffix.lower()}"
    try:
        audio_stripped = _strip_audio(src, stored)
        stored_pr = probe(stored)
        stored_hash = sha256_file(stored)
        proxy_ok = make_proxy(stored, folder / "proxy.mp4")
        quality = quality_report(stored, stored_pr)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    today = datetime.now(UTC).date()
    meta = {
        "id": vid,
        "name": (name or src.stem)[:120],
        "file": stored.name,
        "source_sha256": source_hash,
        "sha256": stored_hash,
        "ingested_at": now_iso(),
        "width": stored_pr.width,
        "height": stored_pr.height,
        "fps": round(stored_pr.fps, 4),
        "frame_count": quality["frames_read"] or stored_pr.frame_count,
        "duration_s": round((quality["frames_read"] or stored_pr.frame_count) / stored_pr.fps, 3),
        "codec": stored_pr.codec,
        "audio_removed": audio_stripped,
        "proxy": proxy_ok,
        "terms": terms.model_dump(mode="json"),
        "quality": quality,
        "test_set": test_set,
        "delete_after": None if test_set else (today + timedelta(days=retention_days)).isoformat(),
        "synthetic": None,
        "recorded_at": None,
        "recorded_at_suggestion": suggestion,
        "recorded_at_info": None,
    }
    write_json(folder / "meta.json", meta)
    return meta


def list_videos() -> list[dict]:
    out = []
    for meta_path in sorted(paths.videos_dir().glob("*/meta.json")):
        try:
            out.append(read_json(meta_path))
        except (OSError, ValueError):
            continue
    out.sort(key=lambda m: m.get("ingested_at", ""), reverse=True)
    return out


def get_video(video_id: str) -> dict:
    folder = paths.videos_dir() / safe_id(video_id)
    if not (folder / "meta.json").exists():
        raise KeyError(video_id)
    return read_json(folder / "meta.json")


def video_path(meta: dict) -> Path:
    return paths.videos_dir() / safe_id(meta["id"]) / meta["file"]


def update_video(video_id: str, **changes) -> dict:
    meta = get_video(video_id)
    allowed = {"name", "test_set", "terms", "delete_after"}
    for k, v in changes.items():
        if k not in allowed:
            raise ValueError(f"cannot change {k}")
        meta[k] = v
    if meta.get("test_set"):
        meta["delete_after"] = None
    write_json(paths.videos_dir() / meta["id"] / "meta.json", meta)
    return meta


def set_recording_start(video_id: str, local: str, time_zone: str, fold: int | None = None) -> dict:
    """Validate and store a confirmed recording start. Raises clocktime.ClockError."""
    meta = get_video(video_id)
    result = clocktime.check(meta, local, time_zone, fold)
    meta["recorded_at"] = result["recorded_at"]
    meta["recorded_at_info"] = clocktime.info_for_storage(result, meta.get("recorded_at_suggestion"))
    write_json(paths.videos_dir() / meta["id"] / "meta.json", meta)
    return meta


def clear_recording_start(video_id: str) -> dict:
    meta = get_video(video_id)
    meta["recorded_at"] = None
    meta["recorded_at_info"] = None
    write_json(paths.videos_dir() / meta["id"] / "meta.json", meta)
    return meta


def delete_video(video_id: str) -> None:
    folder = paths.videos_dir() / safe_id(video_id)
    if folder.exists():
        shutil.rmtree(folder)


def sweep_retention(today: date | None = None, apply: bool = True) -> list[str]:
    """Delete clips whose delete-after date has passed and that are not in a test set."""
    today = today or datetime.now(UTC).date()
    due = []
    for meta in list_videos():
        da = meta.get("delete_after")
        if meta.get("test_set") or not da:
            continue
        if date.fromisoformat(da) < today:
            due.append(meta["id"])
            if apply:
                delete_video(meta["id"])
    return due
