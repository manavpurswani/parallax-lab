"""A classical colour-blob detector for the synthetic scenes.

It finds saturated colour regions (the shapes) on a grey ground and calls a region a "disc"
or a "block" from how much of its box it fills. No learned weights. It is useless on real
footage and its model card says so; it exists so the tracking, counting and measurement
layers can be tested where the true answer is known.
"""

from __future__ import annotations

import cv2
import numpy as np

from .. import __version__
from . import FrameDetections


class BlobDetector:
    def __init__(self, card: dict):
        self.card = card
        self.class_names = ["disc", "block"]
        p = card.get("params", {})
        self.min_saturation = int(p.get("min_saturation", 90))
        self.min_area = int(p.get("min_area", 60))

    def detect(self, frame_bgr: np.ndarray, threshold: float = 0.1) -> FrameDetections:
        hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, (0, self.min_saturation, 60), (180, 255, 255))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        boxes, scores, classes = [], [], []
        for i in range(1, n):  # noqa: B007
            x, y, w, h, area = stats[i]
            if area < self.min_area:
                continue
            fill = area / float(w * h)
            # a disc fills pi/4 (0.785) of its box, a block fills ~1.0
            cls = 0 if fill < 0.89 else 1
            gap = abs(fill - 0.89)  # distance from the decision boundary drives confidence
            sat = float(hsv[..., 1][labels == i].mean()) / 255.0
            score = float(np.clip(0.5 + gap * 3.0, 0.3, 0.99) * np.clip(sat * 1.3, 0.5, 1.0))
            if score < threshold:
                continue
            boxes.append([x, y, x + w, y + h])
            scores.append(score)
            classes.append(cls)
        if not boxes:
            return FrameDetections.empty()
        return FrameDetections(np.array(boxes, np.float32), np.array(scores, np.float32), np.array(classes, np.int32))

    def info(self) -> dict:
        return {
            "model_id": self.card["id"],
            "name": self.card["name"],
            "version": f"parallax-lab {__version__}",
            "weights_file": None,
            "weights_sha256": None,
            "device": "cpu",
            "params": {"min_saturation": self.min_saturation, "min_area": self.min_area},
        }
