"""RF-DETR connector (Roboflow, Apache 2.0 for Nano/Small/Medium/Large detection weights).

Install with: uv sync --extra rfdetr. Weights download from Roboflow on first use into the
RF-DETR cache (RF_HOME, default ~/.cache/roboflow/models); the run record stores the weights
file and its SHA-256.
"""

from __future__ import annotations

import importlib
import importlib.metadata as md
import warnings
from pathlib import Path

import numpy as np

from ..util import sha256_file
from . import FrameDetections, ModelUnavailable


def availability(card: dict) -> dict:
    try:
        importlib.import_module("rfdetr")
    except ImportError:
        return {"available": False, "reason": "RF-DETR is not installed. Run: uv sync --extra rfdetr"}
    try:
        import rfdetr

        getattr(rfdetr, card["variant"])
    except AttributeError:
        return {"available": False, "reason": f"this rfdetr version has no {card['variant']}"}
    w = _weights_path(card)
    note = None if (w and w.exists()) else "weights download on first run (about 100-400 MB)"
    return {"available": True, "reason": note}


def _weights_path(card: dict) -> Path | None:
    try:
        from rfdetr.assets.model_weights import get_model_cache_dir
    except ImportError:
        return None
    name = card.get("weights_file")
    return Path(get_model_cache_dir()) / name if name else None


class RFDETRDetector:
    def __init__(self, card: dict, device: str):
        self.card = card
        self.device = device
        try:
            import rfdetr
        except ImportError as e:
            raise ModelUnavailable("RF-DETR is not installed. Run: uv sync --extra rfdetr") from e
        cls = getattr(rfdetr, card["variant"], None)
        if cls is None:
            raise ModelUnavailable(f"installed rfdetr has no {card['variant']}")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                self.model = cls(device=device)
        except Exception as e:  # download failure, bad checkpoint, device error
            raise ModelUnavailable(f"{card['name']} could not load on {device}: {e}") from e
        names = getattr(self.model, "class_names", None)
        if isinstance(names, dict):
            size = max(names) + 1
            self.class_names = [names.get(i, f"class_{i}") for i in range(size)]
        elif isinstance(names, list | tuple):
            self.class_names = list(names)
        else:
            raise ModelUnavailable(f"{card['name']} did not report its class names")
        configured = getattr(getattr(self.model, "model_config", None), "pretrain_weights", None)
        self._weights = Path(configured) if configured and Path(configured).exists() else _weights_path(card)
        self._weights_hash = sha256_file(self._weights) if self._weights and self._weights.exists() else None
        self._optimised = False

    def detect(self, frame_bgr: np.ndarray, threshold: float = 0.1) -> FrameDetections:
        rgb = np.ascontiguousarray(frame_bgr[:, :, ::-1])
        det = self.model.predict(rgb, threshold=threshold)
        if det is None or len(det) == 0:
            return FrameDetections.empty()
        return FrameDetections(
            det.xyxy.astype(np.float32), det.confidence.astype(np.float32), det.class_id.astype(np.int32)
        )

    def info(self) -> dict:
        return {
            "model_id": self.card["id"],
            "name": self.card["name"],
            "version": f"rfdetr {md.version('rfdetr')}",
            "weights_file": self._weights.name if self._weights else None,
            "weights_sha256": self._weights_hash,
            "device": self.device,
            "torch": md.version("torch"),
        }
