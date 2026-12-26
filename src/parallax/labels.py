"""Ground-truth labels: versioned, stored apart from runs.

Manual labels are keyframes per object (like CVAT's track mode): draw a box on a few frames
and the frames between are filled by linear interpolation. A keyframe marked hidden ends the
object until its next visible keyframe. Every frame inside the labelled segment is treated as
fully labelled, which is what tracking scores need.

Each save creates a new version; old versions are never overwritten, so a score always names
the exact labels it was computed against.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field, model_validator

from . import paths
from .util import now_iso, read_json, safe_id, sha256_json, write_json

FORMAT = "parallax.labels"


class Keyframe(BaseModel):
    f: int = Field(ge=0)
    box: list[float] = Field(min_length=4, max_length=4)
    hidden: bool = False


class LabelTrack(BaseModel):
    id: int = Field(ge=1)
    cls: str = Field(min_length=1, max_length=60)
    keyframes: list[Keyframe] = Field(min_length=1)


class LabelSet(BaseModel):
    segment: tuple[int, int]
    classes: list[str] = Field(min_length=1)
    tracks: list[LabelTrack] = Field(default_factory=list)
    note: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _check(self):
        a, b = self.segment
        if a < 0 or b <= a:
            raise ValueError("segment end must be after its start")
        if b - a > 20000:
            raise ValueError("a labelled segment can be at most 20000 frames")
        ids = [t.id for t in self.tracks]
        if len(ids) != len(set(ids)):
            raise ValueError("object numbers must be unique")
        for t in self.tracks:
            if t.cls not in self.classes:
                raise ValueError(f"object {t.id} has class {t.cls!r}, which is not in the class list")
            for k in t.keyframes:
                x1, y1, x2, y2 = k.box
                if x2 <= x1 or y2 <= y1:
                    raise ValueError(f"object {t.id} has an empty box on frame {k.f}")
        return self


def expand(ls: LabelSet) -> dict[int, list[list]]:
    """Per-frame boxes [x1, y1, x2, y2, class_index, id] inside the segment."""
    a, b = ls.segment
    frames: dict[int, list[list]] = {f: [] for f in range(a, b)}
    for t in ls.tracks:
        cls = ls.classes.index(t.cls)
        kfs = sorted(t.keyframes, key=lambda k: k.f)
        for i, k in enumerate(kfs):
            if k.hidden:
                continue
            if a <= k.f < b:
                frames[k.f].append([*(round(v, 2) for v in k.box), cls, t.id])
            nxt = kfs[i + 1] if i + 1 < len(kfs) else None
            if nxt is None or nxt.hidden:
                continue
            span = nxt.f - k.f
            for f in range(k.f + 1, nxt.f):
                if not (a <= f < b):
                    continue
                w = (f - k.f) / span
                box = [round(k.box[j] * (1 - w) + nxt.box[j] * w, 2) for j in range(4)]
                frames[f].append([*box, cls, t.id])
    return frames


def _dir(video_id: str) -> Path:
    return paths.sub("labels", safe_id(video_id))


def versions(video_id: str) -> list[dict]:
    out = []
    for p in sorted(_dir(video_id).glob("v*.json"), key=lambda p: int(p.stem[1:])):
        d = read_json(p)
        out.append({k: d[k] for k in ("label_version", "created_at", "kind", "note", "segment", "classes")}
                   | {"objects": len(d.get("tracks", [])) or d.get("object_count", 0), "sha256": d["sha256"]})
    return out


def latest(video_id: str) -> dict | None:
    vs = versions(video_id)
    return get(video_id, vs[-1]["label_version"]) if vs else None


def get(video_id: str, version: int) -> dict:
    p = _dir(video_id) / f"v{int(version)}.json"
    if not p.exists():
        raise KeyError(f"labels v{version} for {video_id}")
    return read_json(p)


def _next_version(video_id: str) -> int:
    vs = versions(video_id)
    return (vs[-1]["label_version"] + 1) if vs else 1


def _finish(video: dict, doc: dict) -> dict:
    doc["sha256"] = sha256_json({k: doc[k] for k in ("video_sha256", "segment", "classes", "frames")})
    write_json(_dir(video["id"]) / f"v{doc['label_version']}.json", doc)
    write_gt(_dir(video["id"]) / f"v{doc['label_version']}.gt.txt", doc)
    return doc


def save(video: dict, ls: LabelSet, kind: str = "manual") -> dict:
    if ls.segment[1] > video["frame_count"]:
        raise ValueError(f"segment ends after the clip's last frame ({video['frame_count']})")
    frames = expand(ls)
    doc = {
        "format": FORMAT,
        "version": 1,
        "video_id": video["id"],
        "video_sha256": video["sha256"],
        "label_version": _next_version(video["id"]),
        "created_at": now_iso(),
        "kind": kind,
        "note": ls.note,
        "segment": list(ls.segment),
        "classes": ls.classes,
        "tracks": [t.model_dump() for t in ls.tracks],
        "frames": {str(f): v for f, v in frames.items()},
    }
    return _finish(video, doc)


def save_truth_labels(video: dict, truth: dict) -> dict:
    """Synthetic truth becomes a label version of kind 'synthetic-truth' (every frame, exact boxes)."""
    frames = {}
    for fr in truth["per_frame"]:
        frames[str(fr["frame"])] = [[*o["box"], truth["classes"].index(o["cls"]), o["id"], o["visibility"]]
                                    for o in fr["objects"]]
    doc = {
        "format": FORMAT,
        "version": 1,
        "video_id": video["id"],
        "video_sha256": video["sha256"],
        "label_version": _next_version(video["id"]),
        "created_at": now_iso(),
        "kind": "synthetic-truth",
        "note": "Exact boxes from the scene generator.",
        "segment": [0, truth["frames"]],
        "classes": truth["classes"],
        "tracks": [],
        "object_count": len(truth["objects"]),
        "frames": frames,
    }
    return _finish(video, doc)


def gt_path(video_id: str, version: int) -> Path:
    return _dir(video_id) / f"v{int(version)}.gt.txt"


def write_gt(path: Path, doc: dict) -> None:
    """MOT gt.txt. Column 8 is the class index + 1 inside this label set's class list."""
    lines = []
    for f in sorted(doc["frames"], key=int):
        for row in doc["frames"][f]:
            x1, y1, x2, y2, cls, tid = row[:6]
            vis = row[6] if len(row) > 6 else 1.0
            lines.append(f"{int(f) + 1},{tid},{x1:.2f},{y1:.2f},{x2 - x1:.2f},{y2 - y1:.2f},1,{cls + 1},{vis:.3f}")
    path.write_text("\n".join(lines) + ("\n" if lines else ""))
