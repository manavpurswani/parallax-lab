"""Tracking layer: the `trackers` library (Roboflow, Apache 2.0) behind one interface.

Each tracker is a choice with its own settings. Settings are read from the tracker's
constructor so the UI always shows the real defaults of the installed version. Appearance
re-identification is not offered (see privacy.py).
"""

from __future__ import annotations

import importlib.metadata as md
import inspect

import numpy as np
import supervision as sv

from .privacy import check_tracker_settings

TRACKERS = {
    "bytetrack": {
        "class": "ByteTrackTracker",
        "name": "ByteTrack",
        "summary": "Uses low-confidence boxes in a second matching pass. A good default for crowded scenes.",
        "uses_frame": False,
    },
    "sort": {
        "class": "SORTTracker",
        "name": "SORT",
        "summary": "Kalman filter plus box overlap. Fast and simple; loses identities in occlusion and crowds.",
        "uses_frame": False,
    },
    "ocsort": {
        "class": "OCSORTTracker",
        "name": "OC-SORT",
        "summary": "Corrects the motion model after an object reappears. Better through occlusion and turns.",
        "uses_frame": False,
    },
    "botsort": {
        "class": "BoTSORTTracker",
        "name": "BoT-SORT",
        "summary": "Compensates for camera motion using the image. Heavier; meant for moving cameras.",
        "uses_frame": True,
    },
}

# Settings never exposed: internal classes, and appearance re-identification (privacy.py).
_HIDDEN = {"self", "state_estimator_class", "iou", "reid_model", "reid_config", "frame_rate"}


def _cls(key: str):
    import trackers

    if key not in TRACKERS:
        raise KeyError(f"unknown tracker {key!r}; choose from {sorted(TRACKERS)}")
    return getattr(trackers, TRACKERS[key]["class"])


def settings_schema(key: str) -> list[dict]:
    """The tracker's own constructor defaults, typed, for the UI and the run record."""
    sig = inspect.signature(_cls(key).__init__)
    out = []
    for name, p in sig.parameters.items():
        if name in _HIDDEN or p.kind in (p.VAR_KEYWORD, p.VAR_POSITIONAL):
            continue
        default = p.default
        if isinstance(default, bool):
            kind = "bool"
        elif isinstance(default, int):
            kind = "int"
        elif isinstance(default, float):
            kind = "float"
        elif isinstance(default, str):
            kind = "str"
        else:
            continue
        entry = {"name": name, "type": kind, "default": default}
        ann = str(p.annotation)
        if "Literal[" in ann:
            entry["choices"] = [c.strip().strip("'\"") for c in ann.split("Literal[", 1)[1].split("]", 1)[0].split(",")]
        out.append(entry)
    return out


def list_trackers() -> list[dict]:
    version = md.version("trackers")
    return [
        {"id": k, **{kk: vv for kk, vv in v.items() if kk != "class"}, "library": f"trackers {version}",
         "license": "Apache-2.0", "settings": settings_schema(k)}
        for k, v in TRACKERS.items()
    ]


def clean_settings(key: str, settings: dict | None) -> dict:
    """Validate and coerce user settings against the tracker's schema. Unknown keys are an error."""
    settings = dict(settings or {})
    check_tracker_settings(settings)
    schema = {s["name"]: s for s in settings_schema(key)}
    out = {}
    for k, v in settings.items():
        if k not in schema:
            raise ValueError(f"{TRACKERS[key]['name']} has no setting {k!r}")
        t = schema[k]["type"]
        try:
            if t == "bool":
                v = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
            elif t == "int":
                v = int(v)
            elif t == "float":
                v = float(v)
            else:
                v = str(v)
        except (TypeError, ValueError):
            raise ValueError(f"{k} must be a {t}") from None
        if "choices" in schema[k] and v not in schema[k]["choices"]:
            raise ValueError(f"{k} must be one of {schema[k]['choices']}")
        out[k] = v
    return out


def full_settings(key: str, settings: dict | None) -> dict:
    """Every setting with its effective value (defaults filled in), as stored in the run record."""
    eff = {s["name"]: s["default"] for s in settings_schema(key)}
    eff.update(clean_settings(key, settings))
    return eff


class Tracker:
    def __init__(self, key: str, settings: dict | None, fps: float):
        self.key = key
        self.settings = full_settings(key, settings)
        self.uses_frame = TRACKERS[key]["uses_frame"]
        self._t = _cls(key)(frame_rate=fps, **self.settings)

    def update(self, xyxy: np.ndarray, score: np.ndarray, class_id: np.ndarray, frame=None,
               timestamp: float | None = None) -> sv.Detections:
        det = sv.Detections(xyxy=xyxy.astype(np.float32).reshape(-1, 4), confidence=score.astype(np.float32),
                            class_id=class_id.astype(int))
        out = self._t.update(det, frame=frame if self.uses_frame else None, timestamp=timestamp)
        if out.tracker_id is None:
            return out[np.zeros(len(out), bool)]
        return out[out.tracker_id >= 0]

    def info(self) -> dict:
        return {"id": self.key, "name": TRACKERS[self.key]["name"], "library": "trackers",
                "version": md.version("trackers"), "settings": self.settings}
