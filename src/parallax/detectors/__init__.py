"""Detection layer: a registry of model cards and the connectors that run them.

A run names one model card. If that model cannot load (package missing, weights missing,
device unavailable), the run stops with ModelUnavailable and says why. There is no
fallback to another model (CLAUDE.md rule 5).
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import paths
from ..privacy import check_card

COCO80 = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
    "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
    "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard",
    "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard", "cell phone",
    "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush",
]


class ModelUnavailable(RuntimeError):
    """The chosen model cannot run here. The message says why and how to fix it."""


@dataclass
class FrameDetections:
    xyxy: np.ndarray  # (N, 4) float32
    score: np.ndarray  # (N,) float32
    class_id: np.ndarray  # (N,) int32, index into Detector.class_names

    @classmethod
    def empty(cls) -> FrameDetections:
        return cls(np.zeros((0, 4), np.float32), np.zeros((0,), np.float32), np.zeros((0,), np.int32))


class Detector:
    card: dict
    class_names: list[str]

    def detect(self, frame_bgr: np.ndarray, threshold: float = 0.1) -> FrameDetections:  # pragma: no cover
        raise NotImplementedError

    def info(self) -> dict:  # pragma: no cover - interface
        raise NotImplementedError


def load_cards() -> dict[str, dict]:
    cards = {}
    for p in sorted(Path(paths.cards_dir()).glob("*.toml")):
        with open(p, "rb") as f:
            card = tomllib.load(f)
        check_card(card)  # refuses identification models (privacy.py)
        card["card_file"] = p.name
        cards[card["id"]] = card
    return cards


def availability(card: dict) -> dict:
    """Can this model run here right now? Never installs anything."""
    connector = card["connector"]
    if connector == "blob":
        return {"available": True, "reason": None}
    if connector == "rfdetr":
        from .rfdetr_det import availability as a

        return a(card)
    if connector == "ultralytics":
        from .ultralytics_det import availability as a

        return a(card)
    return {"available": False, "reason": f"unknown connector {connector!r}"}


def resolve_device(requested: str = "auto") -> str:
    """'auto' picks MPS on Apple silicon, CUDA if present, else CPU. An explicit device that is missing is an error."""
    try:
        import torch
    except ImportError:
        if requested in ("auto", "cpu"):
            return "cpu"
        raise ModelUnavailable(f"device {requested!r} needs PyTorch, which is not installed") from None
    has_mps = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())
    if requested == "auto":
        if torch.cuda.is_available():
            return "cuda"
        return "mps" if has_mps else "cpu"
    if requested == "mps" and not has_mps:
        raise ModelUnavailable("MPS (Apple GPU) was requested but PyTorch reports it is not available")
    if requested == "cuda" and not torch.cuda.is_available():
        raise ModelUnavailable("CUDA was requested but no CUDA device is available")
    if requested not in ("cpu", "mps", "cuda"):
        raise ModelUnavailable(f"unknown device {requested!r}")
    return requested


def create(model_id: str, device: str = "auto") -> Detector:
    cards = load_cards()
    if model_id not in cards:
        raise ModelUnavailable(f"no model card named {model_id!r}. Known: {', '.join(sorted(cards))}")
    card = cards[model_id]
    connector = card["connector"]
    if connector == "blob":
        from .blob import BlobDetector

        return BlobDetector(card)
    if connector == "rfdetr":
        from .rfdetr_det import RFDETRDetector

        return RFDETRDetector(card, resolve_device(device))
    if connector == "ultralytics":
        from .ultralytics_det import UltralyticsDetector

        return UltralyticsDetector(card, resolve_device(device))
    raise ModelUnavailable(f"model card {model_id!r} names an unknown connector {connector!r}")
