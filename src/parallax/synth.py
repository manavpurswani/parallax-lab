"""Synthetic scenes where the true answer is known.

Each scene is flat coloured shapes moving over a ground plane seen through a known camera
(a homography from ground metres to image pixels). Because the lab draws every frame itself,
it knows every object's exact box, visibility, ground position and speed, every line
crossing and every zone stay. Tests use these to check geometry, counting, speed and
evaluation code separately from any learned model (CLAUDE.md conventions).

The videos are generated on your machine and are free of any third-party rights.
"""

from __future__ import annotations

import math
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .util import write_json

CLASSES = ["disc", "block"]
PALETTE = {  # BGR, saturated so the colour-blob detector can find them
    "coral": (80, 90, 240),
    "teal": (170, 160, 20),
    "amber": (20, 170, 240),
    "violet": (200, 70, 140),
    "green": (70, 190, 60),
    "blue": (220, 120, 30),
}


@dataclass
class Mover:
    cls: str  # "disc" or "block"
    color: str
    size_m: float  # disc diameter or block side, in metres
    start_m: tuple[float, float]
    velocity_mps: tuple[float, float]
    start_frame: int = 0
    stops: list[tuple[int, int]] = field(default_factory=list)  # (frame_from, frame_to) the mover holds still

    def position(self, frame: int, fps: float) -> tuple[float, float] | None:
        if frame < self.start_frame:
            return None
        moving_frames = 0
        for f in range(self.start_frame, frame):
            if not any(a <= f < b for a, b in self.stops):
                moving_frames += 1
        t = moving_frames / fps
        return (self.start_m[0] + self.velocity_mps[0] * t, self.start_m[1] + self.velocity_mps[1] * t)

    def moving(self, frame: int) -> bool:
        return not any(a <= frame < b for a, b in self.stops)


@dataclass
class Scene:
    name: str
    title: str
    description: str
    width: int
    height: int
    fps: float
    frames: int
    ground_m: tuple[float, float]  # width, depth of the visible ground rectangle in metres
    image_quad: list[tuple[float, float]]  # where the ground rectangle's corners land in the image (TL, TR, BR, BL)
    movers: list[Mover]
    line: tuple[tuple[float, float], tuple[float, float]] | None = None  # in image px
    zone: list[tuple[float, float]] | None = None  # in image px
    occluder: tuple[int, int, int, int] | None = None  # x1, y1, x2, y2 in image px
    noise: float = 4.0
    seed: int = 7

    def homography(self) -> np.ndarray:
        """Ground metres -> image pixels."""
        gw, gd = self.ground_m
        src = np.float32([[0, 0], [gw, 0], [gw, gd], [0, gd]])
        dst = np.float32(self.image_quad)
        return cv2.getPerspectiveTransform(src, dst)


def _scene_crossing() -> Scene:
    fps, frames = 25.0, 250
    movers = []
    lanes = [1.5, 3.2, 4.9, 6.6, 8.3]
    specs = [
        ("disc", "coral", 0.9, 0, 1, 2.6),
        ("block", "teal", 1.0, 10, 2, -3.1),
        ("disc", "amber", 0.8, 30, 3, 3.6),
        ("block", "violet", 1.1, 55, 0, 2.2),
        ("disc", "green", 0.9, 80, 4, -2.8),
        ("block", "blue", 0.9, 100, 1, 4.0),
        ("disc", "teal", 0.8, 130, 3, -3.4),
        ("block", "coral", 1.0, 150, 2, 2.9),
    ]
    for cls, color, size, start, lane, v in specs:
        x0 = -1.0 if v > 0 else 17.0
        movers.append(Mover(cls, color, size, (x0, lanes[lane]), (v, 0.0), start_frame=start))
    return Scene(
        name="crossing",
        title="Crossing line",
        description="Eight shapes cross a counting line in both directions. True counts are known.",
        width=640,
        height=360,
        fps=fps,
        frames=frames,
        ground_m=(16.0, 9.0),
        image_quad=[(0, 0), (640, 0), (640, 360), (0, 360)],
        movers=movers,
        line=((320, 10), (320, 350)),
        zone=[(400, 60), (600, 60), (600, 300), (400, 300)],
    )


def _scene_perspective() -> Scene:
    fps, frames = 30.0, 240
    movers = [
        Mover("block", "coral", 1.2, (-2.0, 2.0), (4.0, 0.0), 0),
        Mover("disc", "teal", 1.0, (22.0, 5.0), (-6.0, 0.0), 20),
        Mover("block", "amber", 1.2, (-2.0, 8.0), (8.0, 0.0), 45),
        Mover("disc", "violet", 1.0, (-2.0, 11.0), (3.0, 0.0), 70),
        Mover("block", "green", 1.2, (22.0, 14.0), (-5.0, 0.0), 95),
        Mover("disc", "blue", 1.0, (-2.0, 5.0), (7.0, 0.0), 140),
    ]
    return Scene(
        name="perspective",
        title="Speed on a tilted ground",
        description="A camera looks down at a 20 m by 16 m ground at an angle. Each shape moves at a known speed.",
        width=640,
        height=360,
        fps=fps,
        frames=frames,
        ground_m=(20.0, 16.0),
        image_quad=[(170, 70), (470, 70), (640, 360), (0, 360)],
        movers=movers,
        line=((320, 72), (320, 358)),
    )


def _scene_occlusion() -> Scene:
    fps, frames = 25.0, 200
    movers = [
        Mover("disc", "coral", 0.9, (-1.0, 2.5), (3.0, 0.0), 0),
        Mover("block", "teal", 1.0, (17.0, 4.5), (-2.5, 0.0), 15),
        Mover("disc", "amber", 0.9, (-1.0, 6.5), (2.2, 0.0), 40),
        Mover("block", "violet", 1.0, (17.0, 3.0), (-3.4, 0.0), 70),
        Mover("disc", "green", 0.9, (-1.0, 5.5), (4.0, 0.0), 90),
    ]
    return Scene(
        name="occlusion",
        title="Behind a pillar",
        description="Shapes pass behind a pillar in the middle of the frame. Trackers must keep their identity.",
        width=640,
        height=360,
        fps=fps,
        frames=frames,
        ground_m=(16.0, 9.0),
        image_quad=[(0, 0), (640, 0), (640, 360), (0, 360)],
        movers=movers,
        line=((420, 10), (420, 350)),
        occluder=(280, 0, 340, 360),
    )


def _scene_dwell() -> Scene:
    fps, frames = 25.0, 300
    movers = [
        Mover("disc", "coral", 0.9, (-1.0, 3.0), (3.0, 0.0), 0, stops=[(80, 155)]),
        Mover("block", "teal", 1.0, (-1.0, 6.0), (2.5, 0.0), 30, stops=[(140, 190)]),
        Mover("disc", "amber", 0.9, (17.0, 4.5), (-3.0, 0.0), 90, stops=[(165, 260)]),
    ]
    return Scene(
        name="dwell",
        title="Stop and wait",
        description="Shapes stop inside a zone for known lengths of time, then leave.",
        width=640,
        height=360,
        fps=fps,
        frames=frames,
        ground_m=(16.0, 9.0),
        image_quad=[(0, 0), (640, 0), (640, 360), (0, 360)],
        movers=movers,
        zone=[(220, 60), (420, 60), (420, 300), (220, 300)],
    )


SCENES = {
    "crossing": _scene_crossing,
    "perspective": _scene_perspective,
    "occlusion": _scene_occlusion,
    "dwell": _scene_dwell,
}


def _outline_m(m: Mover, pos: tuple[float, float]) -> np.ndarray:
    cx, cy = pos
    if m.cls == "disc":
        r = m.size_m / 2
        a = np.linspace(0, 2 * math.pi, 32, endpoint=False)
        return np.stack([cx + r * np.cos(a), cy + r * np.sin(a)], axis=1)
    h = m.size_m / 2
    return np.array([[cx - h, cy - h], [cx + h, cy - h], [cx + h, cy + h], [cx - h, cy + h]], dtype=float)


def _to_image(H: np.ndarray, pts: np.ndarray) -> np.ndarray:
    p = cv2.perspectiveTransform(pts.reshape(-1, 1, 2).astype(np.float64), H)
    return p.reshape(-1, 2)


def _background(scene: Scene, rng: np.random.Generator, H: np.ndarray) -> np.ndarray:
    gw, gd = scene.ground_m
    scale = 40  # top-down canvas pixels per metre
    cw, ch = int(gw * scale), int(gd * scale)
    canvas = rng.normal(105, 9, size=(ch, cw)).clip(0, 255).astype(np.uint8)
    canvas = cv2.GaussianBlur(canvas, (5, 5), 0)
    canvas = cv2.cvtColor(canvas, cv2.COLOR_GRAY2BGR)
    for y in np.arange(0, gd + 0.01, gd / 5)[1:-1]:  # pale lane marks every fifth of the depth
        for x in np.arange(0, gw, 2.0):
            cv2.line(canvas, (int(x * scale), int(y * scale)), (int((x + 1.0) * scale), int(y * scale)),
                     (200, 200, 200), 2)
    for mx, my in [(0.5, 0.5), (gw - 0.5, 0.5), (gw - 0.5, gd - 0.5), (0.5, gd - 0.5)]:  # calibration crosses
        c = (int(mx * scale), int(my * scale))
        cv2.drawMarker(canvas, c, (235, 235, 235), cv2.MARKER_CROSS, 18, 3)
    S = np.array([[1 / scale, 0, 0], [0, 1 / scale, 0], [0, 0, 1]], dtype=np.float64)  # canvas px -> metres
    img = cv2.warpPerspective(canvas, H @ S, (scene.width, scene.height), borderValue=(52, 52, 56))
    return img


def generate(scene_name: str, out_dir: str | Path, *, encode_h264: bool = True) -> dict:
    """Render a scene to out_dir/video.mp4 and its truth to out_dir/truth.json and gt.txt (MOT format)."""
    if scene_name not in SCENES:
        raise KeyError(f"unknown scene {scene_name!r}; choose from {sorted(SCENES)}")
    scene = SCENES[scene_name]()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(scene.seed)
    H = scene.homography()
    bg = _background(scene, rng, H)
    raw_path = out / "raw.avi"
    writer = cv2.VideoWriter(str(raw_path), cv2.VideoWriter_fourcc(*"MJPG"), scene.fps, (scene.width, scene.height))
    if not writer.isOpened():
        raise RuntimeError("OpenCV could not open a video writer")
    frames_truth = []
    tracks: dict[int, list[dict]] = {}
    W, Hh = scene.width, scene.height
    for f in range(scene.frames):
        img = bg.copy()
        objs = []
        for oid, m in enumerate(scene.movers, start=1):
            pos = m.position(f, scene.fps)
            if pos is None:
                continue
            poly = _to_image(H, _outline_m(m, pos))
            x1, y1 = poly.min(axis=0)
            x2, y2 = poly.max(axis=0)
            if x2 < 0 or y2 < 0 or x1 >= W or y1 >= Hh:
                continue
            mask = np.zeros((Hh, W), np.uint8)
            cv2.fillPoly(mask, [np.round(poly).astype(np.int32)], 255)
            area_full = max(1.0, float(cv2.contourArea(poly.astype(np.float32))))
            visible = mask > 0
            if scene.occluder:
                ox1, oy1, ox2, oy2 = scene.occluder
                visible[oy1:oy2, ox1:ox2] = False
            vis_frac = float(visible.sum()) / area_full
            img[mask > 0] = PALETTE[m.color]
            center_img = _to_image(H, np.array([pos], dtype=float))[0]
            bx1, by1 = max(0.0, float(x1)), max(0.0, float(y1))
            bx2, by2 = min(float(W), float(x2)), min(float(Hh), float(y2))
            if bx2 - bx1 < 1 or by2 - by1 < 1:
                continue
            obj = {
                "id": oid,
                "cls": m.cls,
                "box": [round(bx1, 2), round(by1, 2), round(bx2, 2), round(by2, 2)],
                "visibility": round(min(1.0, vis_frac), 3),
                "ground_m": [round(pos[0], 4), round(pos[1], 4)],
                "center_px": [round(float(center_img[0]), 2), round(float(center_img[1]), 2)],
                "moving": m.moving(f),
            }
            objs.append(obj)
            tracks.setdefault(oid, []).append({"frame": f, **obj})
        if scene.occluder:
            ox1, oy1, ox2, oy2 = scene.occluder
            img[oy1:oy2, ox1:ox2] = (88, 92, 96)
        noise = rng.normal(0, scene.noise, size=img.shape)
        img = np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)
        writer.write(img)
        frames_truth.append({"frame": f, "t": round(f / scene.fps, 6), "objects": objs})
    writer.release()

    video_path = out / "video.mp4"
    ffmpeg = shutil.which("ffmpeg")
    if encode_h264 and ffmpeg:
        subprocess.run(
            [ffmpeg, "-v", "error", "-y", "-i", str(raw_path), "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(scene.fps), str(video_path)],
            check=True, timeout=600,
        )
        raw_path.unlink()
    else:
        video_path = raw_path

    truth = _summarise(scene, H, frames_truth, tracks)
    truth["video_file"] = video_path.name
    write_json(out / "truth.json", truth)
    _write_mot_gt(out / "gt.txt", frames_truth)
    return truth


def _crosses(p0: tuple[float, float], p1: tuple[float, float], a, b) -> int:
    """+1 if the step p0->p1 crosses segment a->b from its right to its left (cross product sign change), -1 the
    other way, 0 if no crossing. Matches the convention used by geometry.Line."""
    def side(p):
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

    s0, s1 = side(p0) >= 0, side(p1) >= 0  # a point exactly on the line counts as the left side
    if s0 == s1:
        return 0
    return 1 if s1 else -1


def _summarise(scene: Scene, H: np.ndarray, frames_truth, tracks) -> dict:
    gw, gd = scene.ground_m
    marks_m = [(0.5, 0.5), (gw - 0.5, 0.5), (gw - 0.5, gd - 0.5), (0.5, gd - 0.5)]
    marks_px = _to_image(H, np.array(marks_m)).round(2).tolist()
    objects = []
    crossings = []
    zone_stays = []
    for oid, m in enumerate(scene.movers, start=1):
        tr = tracks.get(oid, [])
        speed = math.hypot(*m.velocity_mps)
        objects.append({"id": oid, "cls": m.cls, "color": m.color, "speed_mps": round(speed, 4),
                        "frames": [tr[0]["frame"], tr[-1]["frame"]] if tr else None})
        if scene.line and tr:
            a, b = scene.line
            for prev, cur in zip(tr, tr[1:]):
                d = _crosses(tuple(prev["center_px"]), tuple(cur["center_px"]), a, b)
                if d:
                    crossings.append({"id": oid, "cls": m.cls, "frame": cur["frame"],
                                      "t": round(cur["frame"] / scene.fps, 4), "direction": "in" if d > 0 else "out"})
        if scene.zone and tr:
            poly = np.array(scene.zone, dtype=np.float32)
            inside = [cv2.pointPolygonTest(poly, tuple(map(float, o["center_px"])), False) >= 0 for o in tr]
            start = None
            for o, ins in zip(tr, inside):
                if ins and start is None:
                    start = o["frame"]
                if not ins and start is not None:
                    zone_stays.append({"id": oid, "cls": m.cls, "enter": start, "exit": o["frame"],
                                       "dwell_s": round((o["frame"] - start) / scene.fps, 4)})
                    start = None
            if start is not None:
                zone_stays.append({"id": oid, "cls": m.cls, "enter": start, "exit": None, "dwell_s": None})
    counts: dict[str, dict[str, int]] = {}
    for c in crossings:
        counts.setdefault(c["cls"], {"in": 0, "out": 0})[c["direction"]] += 1
    return {
        "format": "parallax.synthetic-truth",
        "version": 1,
        "scene": scene.name,
        "title": scene.title,
        "description": scene.description,
        "width": scene.width,
        "height": scene.height,
        "fps": scene.fps,
        "frames": scene.frames,
        "classes": CLASSES,
        "homography_m_to_px": H.round(8).tolist(),
        "calibration": {"image_px": marks_px, "ground_m": [list(p) for p in marks_m]},
        "line": [list(p) for p in scene.line] if scene.line else None,
        "zone": [list(p) for p in scene.zone] if scene.zone else None,
        "occluder": list(scene.occluder) if scene.occluder else None,
        "objects": objects,
        "crossings": crossings,
        "line_counts": counts,
        "zone_stays": zone_stays,
        "per_frame": frames_truth,
    }


def _write_mot_gt(path: Path, frames_truth) -> None:
    """MOT Challenge gt.txt: frame(1-based), id, x, y, w, h, conf(1=evaluate), class, visibility."""
    lines = []
    for fr in frames_truth:
        for o in fr["objects"]:
            x1, y1, x2, y2 = o["box"]
            cls = CLASSES.index(o["cls"]) + 1
            lines.append(f"{fr['frame'] + 1},{o['id']},{x1:.2f},{y1:.2f},{x2 - x1:.2f},{y2 - y1:.2f},1,{cls},"
                         f"{o['visibility']:.3f}")
    path.write_text("\n".join(lines) + "\n")


SYNTHETIC_TERMS = {
    "origin": "Generated on this computer by parallax-lab's synthetic scene generator",
    "owner": "You (generated locally, no third-party content)",
    "terms": "No third-party rights. Code is MIT licensed; the frames are drawn by the lab.",
    "analysis_allowed": "yes",
    "derived_storage_allowed": "yes",
    "license": "MIT",
}


def ingest_scene(scene_name: str) -> dict:
    """Generate a scene, ingest it as a test-set clip and store its truth as ground-truth labels."""
    import tempfile
    from datetime import date

    from . import labels
    from .ingest import SourceTerms, ingest, update_video

    with tempfile.TemporaryDirectory(prefix="parallax-synth-") as tmp:
        truth = generate(scene_name, tmp)
        terms = SourceTerms(**SYNTHETIC_TERMS, terms_checked=date.today())
        meta = ingest(Path(tmp) / truth["video_file"], terms, name=f"Synthetic: {truth['title']}", test_set=True)
        if meta.get("already_stored") and meta.get("synthetic"):
            return meta
        from .ingest import video_path

        vdir = video_path(meta).parent
        slim = {k: v for k, v in truth.items() if k != "per_frame"}
        write_json(vdir / "truth.json", slim)
        meta = update_video(meta["id"], test_set=True)
        meta["synthetic"] = {"scene": scene_name, "title": truth["title"], "description": truth["description"],
                             "line": truth["line"], "zone": truth["zone"], "calibration": truth["calibration"],
                             "line_counts": truth["line_counts"], "zone_stays": truth["zone_stays"],
                             "objects": truth["objects"]}
        write_json(vdir / "meta.json", meta)
        labels.save_truth_labels(meta, truth)
    return meta
