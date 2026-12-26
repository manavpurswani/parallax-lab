"""Geometry: counting lines, zones and ground-plane calibration.

The same code runs on predicted tracks and on ground-truth tracks, so a count error is always
"the lab's logic on the model's output" versus "the lab's logic on the truth".

Direction convention for a line drawn from A to B: a track that ends up on the LEFT of the
arrow A->B (as seen on screen, y pointing down) crossed "in"; one that ends up on the right
crossed "out". A point exactly on the line counts as left.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

ANCHORS = ("bottom_center", "center")


def anchor_point(box, anchor: str = "bottom_center") -> tuple[float, float]:
    x1, y1, x2, y2 = box[:4]
    if anchor == "center":
        return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)
    if anchor == "bottom_center":
        return ((x1 + x2) / 2.0, float(y2))
    raise ValueError(f"unknown anchor {anchor!r}; use one of {ANCHORS}")


@dataclass
class Line:
    id: str
    a: tuple[float, float]
    b: tuple[float, float]
    name: str = ""

    def side(self, p) -> bool:
        (ax, ay), (bx, by) = self.a, self.b
        return (bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax) >= 0

    def _within_span(self, p0, p1) -> bool:
        """True if segment p0-p1 intersects the drawn segment (not just its infinite extension)."""
        def orient(p, q, r):
            return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

        a, b = self.a, self.b
        d1, d2 = orient(a, b, p0), orient(a, b, p1)
        d3, d4 = orient(p0, p1, a), orient(p0, p1, b)
        return ((d1 >= 0) != (d2 >= 0)) and ((d3 >= 0) != (d4 >= 0) or d3 == 0 or d4 == 0)

    def crossing(self, p0, p1) -> int:
        """+1 crossed in, -1 crossed out, 0 no crossing of the drawn segment."""
        s0, s1 = self.side(p0), self.side(p1)
        if s0 == s1 or not self._within_span(p0, p1):
            return 0
        return 1 if s1 else -1

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "a": list(self.a), "b": list(self.b)}

    @classmethod
    def from_dict(cls, d: dict) -> Line:
        return cls(id=str(d["id"]), a=tuple(map(float, d["a"])), b=tuple(map(float, d["b"])),
                   name=str(d.get("name", "")))


@dataclass
class Zone:
    id: str
    polygon: list[tuple[float, float]]
    name: str = ""
    _poly: np.ndarray = field(init=False, repr=False)

    def __post_init__(self):
        if len(self.polygon) < 3:
            raise ValueError("a zone needs at least three points")
        self._poly = np.array(self.polygon, dtype=np.float32)

    def contains(self, p) -> bool:
        return cv2.pointPolygonTest(self._poly, (float(p[0]), float(p[1])), False) >= 0

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "polygon": [list(p) for p in self.polygon]}

    @classmethod
    def from_dict(cls, d: dict) -> Zone:
        return cls(id=str(d["id"]), polygon=[tuple(map(float, p)) for p in d["polygon"]], name=str(d.get("name", "")))


class CalibrationError(ValueError):
    pass


@dataclass
class Calibration:
    """Image pixels <-> ground metres through a homography fitted to four or more marked points."""

    image_px: list[tuple[float, float]]
    ground_m: list[tuple[float, float]]
    check: dict | None = None  # {"a_px":[x,y], "b_px":[x,y], "distance_m": d}
    H: np.ndarray = field(init=False, repr=False)  # image -> ground
    reprojection_error_m: float = field(init=False)

    def __post_init__(self):
        if len(self.image_px) < 4 or len(self.image_px) != len(self.ground_m):
            raise CalibrationError("calibration needs four or more image points, each with ground coordinates")
        src = np.array(self.image_px, dtype=np.float64)
        dst = np.array(self.ground_m, dtype=np.float64)
        if _degenerate(src) or _degenerate(dst):
            raise CalibrationError("three of the points are on one line; spread them out")
        H, _ = cv2.findHomography(src, dst, 0)
        if H is None:
            raise CalibrationError("could not fit a ground plane to these points")
        self.H = H
        proj = self.to_ground(src)
        self.reprojection_error_m = float(np.sqrt(((proj - dst) ** 2).sum(axis=1)).mean())

    def to_ground(self, pts) -> np.ndarray:
        p = np.asarray(pts, dtype=np.float64).reshape(-1, 1, 2)
        return cv2.perspectiveTransform(p, self.H).reshape(-1, 2)

    def to_image(self, pts) -> np.ndarray:
        p = np.asarray(pts, dtype=np.float64).reshape(-1, 1, 2)
        return cv2.perspectiveTransform(p, np.linalg.inv(self.H)).reshape(-1, 2)

    def check_result(self, tolerance: float = 0.05) -> dict:
        """Measure a known distance with the calibration. Passes if within tolerance (default 5 %)."""
        if not self.check:
            return {"status": "not_checked", "passed": False,
                    "detail": "Mark two points a known distance apart to check the calibration."}
        a, b = self.to_ground([self.check["a_px"], self.check["b_px"]])
        measured = float(np.hypot(*(a - b)))
        true = float(self.check["distance_m"])
        if true <= 0:
            return {"status": "invalid", "passed": False, "detail": "The known distance must be above zero."}
        err = (measured - true) / true
        return {"status": "checked", "passed": abs(err) <= tolerance, "measured_m": round(measured, 3),
                "true_m": true, "relative_error": round(err, 4), "tolerance": tolerance}

    def to_dict(self) -> dict:
        return {"image_px": [list(map(float, p)) for p in self.image_px],
                "ground_m": [list(map(float, p)) for p in self.ground_m],
                "check": self.check, "reprojection_error_m": round(self.reprojection_error_m, 5)}

    @classmethod
    def from_dict(cls, d: dict | None) -> Calibration | None:
        if not d:
            return None
        return cls(image_px=[tuple(p) for p in d["image_px"]], ground_m=[tuple(p) for p in d["ground_m"]],
                   check=d.get("check"))

    def perturbed(self, rng: np.random.Generator, px: float) -> Calibration:
        """The same calibration with each image point moved by up to px pixels (sensitivity test)."""
        jitter = rng.uniform(-px, px, size=(len(self.image_px), 2))
        pts = [tuple(np.array(p) + j) for p, j in zip(self.image_px, jitter)]
        return Calibration(image_px=pts, ground_m=list(self.ground_m), check=self.check)

    def grid_lines_px(self, step_m: float = 1.0) -> list[list[list[float]]]:
        """Ground grid drawn back onto the image, to eyeball whether the calibration looks right."""
        g = np.array(self.ground_m)
        x0, y0 = g.min(axis=0)
        x1, y1 = g.max(axis=0)
        lines = []
        for x in np.arange(np.floor(x0), np.ceil(x1) + 1e-9, step_m):
            lines.append(self.to_image([[x, y0], [x, y1]]).round(1).tolist())
        for y in np.arange(np.floor(y0), np.ceil(y1) + 1e-9, step_m):
            lines.append(self.to_image([[x0, y], [x1, y]]).round(1).tolist())
        return lines


def _degenerate(pts: np.ndarray) -> bool:
    n = len(pts)
    if n > 4:  # with extra points, some may share a line; only reject if the hull is nearly flat
        hull = cv2.convexHull(pts.astype(np.float32))
        scale = max(1e-9, np.ptp(pts, axis=0).max() ** 2)
        return cv2.contourArea(hull) / scale < 1e-2
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                a, b, c = pts[i], pts[j], pts[k]
                area = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
                scale = max(1e-9, np.ptp(pts, axis=0).max() ** 2)
                if area / scale < 1e-3:
                    return True
    return False
