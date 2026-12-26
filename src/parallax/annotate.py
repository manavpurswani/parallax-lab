"""Annotated video: boxes, anonymous track numbers, trails, lines and zones drawn back onto the clip.

Drawn with supervision annotators. People are blurred by default in the annotated copy, so a
shared demo video shows what the lab measured without showing who was there. The output is
H.264 MP4 (ffmpeg) so any browser can play it.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np
import supervision as sv

from . import paths
from .ingest import get_video, video_path
from .privacy import PEOPLE_CLASSES
from .runs import get_record, get_tracks
from .util import safe_id


def render(run_id: str, geometry: dict | None = None, blur_people: bool = True, trails: bool = True,
           progress=None) -> Path:
    progress = progress or (lambda p, m: None)
    rec = get_record(run_id)
    tracks = get_tracks(run_id)
    video = get_video(rec["video"]["id"])
    names = tracks["class_names"]
    people = [i for i, n in enumerate(names) if n.lower() in PEOPLE_CLASSES]
    by_frame = {fr["f"]: fr["o"] for fr in tracks["frames"]}
    start, end = rec["video"]["frame_range"]
    out = paths.runs_dir() / safe_id(run_id) / "annotated.mp4"
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is needed to write the annotated video")
    w, h = video["width"], video["height"]
    proc = subprocess.Popen(
        [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(video["fps"]),
         "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
         "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE,
    )
    palette = sv.ColorPalette.from_hex(["#E4572E", "#17BEBB", "#FFC914", "#76B041", "#7E6BC4", "#2E86AB"])
    box = sv.BoxAnnotator(color=palette, thickness=2, color_lookup=sv.ColorLookup.TRACK)
    label = sv.LabelAnnotator(color=palette, text_scale=0.45, text_padding=4, color_lookup=sv.ColorLookup.TRACK)
    trace = sv.TraceAnnotator(color=palette, thickness=2, trace_length=40, color_lookup=sv.ColorLookup.TRACK)
    blur = sv.BlurAnnotator(kernel_size=31)
    cap = cv2.VideoCapture(str(video_path(video)))
    cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    geometry = geometry or {}
    try:
        for f in range(start, end):
            ok, frame = cap.read()
            if not ok:
                break
            objs = by_frame.get(f, [])
            if objs:
                arr = np.array(objs, dtype=np.float32)
                det = sv.Detections(xyxy=arr[:, :4], confidence=arr[:, 4], class_id=arr[:, 5].astype(int),
                                    tracker_id=arr[:, 6].astype(int))
                if blur_people and people:
                    frame = blur.annotate(frame, det[np.isin(det.class_id, people)])
                if trails:
                    frame = trace.annotate(frame, det)
                frame = box.annotate(frame, det)
                labels = [f"#{t} {names[c]}" for t, c in zip(det.tracker_id, det.class_id)]
                frame = label.annotate(frame, det, labels=labels)
            for ln in geometry.get("lines", []):
                cv2.line(frame, tuple(map(int, ln["a"])), tuple(map(int, ln["b"])), (255, 255, 255), 2, cv2.LINE_AA)
            for z in geometry.get("zones", []):
                cv2.polylines(frame, [np.array(z["polygon"], np.int32)], True, (255, 255, 255), 2, cv2.LINE_AA)
            proc.stdin.write(frame.tobytes())
            if (f - start) % 25 == 0:
                progress((f - start) / max(1, end - start), f"Drawing frame {f - start + 1} of {end - start}")
    finally:
        cap.release()
        proc.stdin.close()
        proc.wait(timeout=600)
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg failed to write the annotated video")
    return out
