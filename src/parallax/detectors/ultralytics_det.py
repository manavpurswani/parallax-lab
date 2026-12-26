"""Ultralytics YOLO connector. OPTIONAL and flagged: Ultralytics code and weights are AGPL-3.0.

AGPL-3.0 means that if you ship this in a product, or let people use it over a network, you
must release your whole application's source under AGPL-3.0 or buy a commercial license from
Ultralytics. The lab never installs it by default (uv sync --extra ultralytics) and every run
that uses it carries the license flag in its run record.
"""

from __future__ import annotations

import importlib.metadata as md
from pathlib import Path

import numpy as np

from .. import paths
from ..util import sha256_file
from . import FrameDetections, ModelUnavailable


def availability(card: dict) -> dict:
    try:
        md.version("ultralytics")
    except md.PackageNotFoundError:
        return {"available": False, "reason": "Ultralytics is not installed (AGPL-3.0, optional). "
                                              "Run: uv sync --extra ultralytics"}
    w = paths.data_dir() / "models" / card["weights_file"]
    return {"available": True, "reason": None if w.exists() else "weights download on first run"}


class UltralyticsDetector:
    def __init__(self, card: dict, device: str):
        self.card = card
        self.device = device
        try:
            from ultralytics import YOLO
        except ImportError as e:
            raise ModelUnavailable("Ultralytics is not installed (AGPL-3.0, optional)") from e
        wdir = paths.data_dir() / "models"
        wdir.mkdir(parents=True, exist_ok=True)
        self._weights = Path(wdir) / card["weights_file"]
        try:
            self.model = YOLO(str(self._weights) if self._weights.exists() else card["weights_file"])
            if not self._weights.exists() and Path(card["weights_file"]).exists():
                Path(card["weights_file"]).replace(self._weights)
                self.model = YOLO(str(self._weights))
        except Exception as e:
            raise ModelUnavailable(f"{card['name']} could not load: {e}") from e
        names = self.model.names
        self.class_names = [names[i] for i in range(len(names))]
        self._weights_hash = sha256_file(self._weights) if self._weights.exists() else None

    def detect(self, frame_bgr: np.ndarray, threshold: float = 0.1) -> FrameDetections:
        r = self.model.predict(frame_bgr, conf=threshold, device=self.device, verbose=False)[0]
        if r.boxes is None or len(r.boxes) == 0:
            return FrameDetections.empty()
        b = r.boxes
        return FrameDetections(
            b.xyxy.cpu().numpy().astype(np.float32),
            b.conf.cpu().numpy().astype(np.float32),
            b.cls.cpu().numpy().astype(np.int32),
        )

    def info(self) -> dict:
        return {
            "model_id": self.card["id"],
            "name": self.card["name"],
            "version": f"ultralytics {md.version('ultralytics')}",
            "weights_file": self._weights.name,
            "weights_sha256": self._weights_hash,
            "device": self.device,
            "license_flag": "AGPL-3.0",
        }
