"""AprilTag detection with a common output format.

Backends:
* ``opencv``  : cv2.aruco (AprilTag dictionaries), available on every platform
                with ``opencv-python`` >= 4.7, no extra dependency.
* ``pupil``   : the reference AprilTag C library through ``pupil-apriltags``.

Corners are always returned in the order top-left, top-right, bottom-right,
bottom-left *of the printed tag* (cv2.aruco convention), in image pixels.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
import time
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from ..config import DetectorConfig

log = logging.getLogger(__name__)


@dataclass
class TagDetection:
    id: int
    corners: np.ndarray  # (4, 2) float64, TL TR BR BL
    source: str = "decoded"  # decoded | local | klt
    decode_age: float = 0.0  # seconds since the identity was actually decoded

    @property
    def center(self) -> np.ndarray:
        return self.corners.mean(axis=0)

    @property
    def top_mid(self) -> np.ndarray:
        return (self.corners[0] + self.corners[1]) / 2.0


_ARUCO_FAMILIES = {
    "tag16h5": "DICT_APRILTAG_16h5",
    "tag25h9": "DICT_APRILTAG_25h9",
    "tag36h10": "DICT_APRILTAG_36h10",
    "tag36h11": "DICT_APRILTAG_36h11",
}


def aruco_dictionary(family: str):
    return cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, _ARUCO_FAMILIES[family]))


def render_tag(family: str, tag_id: int, side_px: int, quiet_zone: float = 0.25) -> np.ndarray:
    """Render a printable tag (grayscale) with a white quiet zone around it."""
    img = cv2.aruco.generateImageMarker(aruco_dictionary(family), int(tag_id), int(side_px), borderBits=1)
    pad = int(round(side_px * quiet_zone))
    return cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=255)


class TagDetector:
    def __init__(self, cfg: DetectorConfig):
        self.cfg = cfg
        self.backend = cfg.backend
        self._pupil = None
        self._aruco = None
        self._last: Dict[int, Tuple[np.ndarray, float]] = {}  # tag id -> (corners, when last seen)
        self.recovered: List[int] = []  # tags of the last frame found only by the local search
        self.local_attempts = 0
        if self.backend in ("auto", "pupil"):
            try:
                from pupil_apriltags import Detector  # type: ignore

                self._pupil = Detector(
                    families=cfg.family,
                    quad_decimate=max(1.0, float(cfg.decimate)),
                    refine_edges=1,
                )
                self.backend = "pupil"
            except Exception as exc:  # pragma: no cover - optional dependency
                if self.backend == "pupil":
                    log.warning("pupil-apriltags unavailable (%s), falling back to OpenCV", exc)
                self.backend = "opencv"
        if self.backend == "opencv":
            params = cv2.aruco.DetectorParameters()
            params.cornerRefinementMethod = {
                "none": cv2.aruco.CORNER_REFINE_NONE,
                "subpix": cv2.aruco.CORNER_REFINE_SUBPIX,
                "contour": cv2.aruco.CORNER_REFINE_CONTOUR,
                "apriltag": cv2.aruco.CORNER_REFINE_APRILTAG,
            }[cfg.corner_refinement]
            params.minMarkerPerimeterRate = float(cfg.min_marker_perimeter)
            self._aruco = cv2.aruco.ArucoDetector(aruco_dictionary(cfg.family), params)
            rp = cv2.aruco.DetectorParameters()
            rp.cornerRefinementMethod = params.cornerRefinementMethod
            rp.minMarkerPerimeterRate = 0.05  # in a crop around one tag
            self._aruco_roi = cv2.aruco.ArucoDetector(aruco_dictionary(cfg.family), rp)

    # A tag seen recently is searched again where it was, enlarged, when the whole image misses it: a small or
    # oblique tag (a few pixels per cell) is decoded far more often at 2-4x, and a fixed tag stays found
    MEMORY_S = 1.5  # how long a tag's last position is used
    ROI_TARGET_PX = 64  # a tag side is enlarged to about this
    MAX_ROIS = 16
    EDGE_PAD = 16  # the detector ignores shapes touching the image edge: a tag cut by it is found once padded

    def detect(self, image: np.ndarray, now: Optional[float] = None) -> List[TagDetection]:
        gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        now = time.monotonic() if now is None else now
        p = self.EDGE_PAD
        padded = cv2.copyMakeBorder(gray, p, p, p, p, cv2.BORDER_REPLICATE)
        found: Dict[int, TagDetection] = {}
        for d in self._detect_gray(padded):
            found.setdefault(d.id, TagDetection(d.id, d.corners - p))
        self.recovered: List[int] = []
        self.local_attempts = 0
        rois = 0
        for tid, (corners, seen) in sorted(self._last.items(), key=lambda kv: -kv[1][1]):
            if tid in found or now - seen > self.MEMORY_S or rois >= self.MAX_ROIS:
                continue
            rois += 1
            d = self.detect_local(gray, tid, corners)
            if d is not None:
                found[tid] = d
                self.recovered.append(tid)
        for tid, d in found.items():
            self._last[tid] = (d.corners.copy(), now)
        for tid in [t for t, (_, seen) in self._last.items() if now - seen > self.MEMORY_S]:
            del self._last[tid]
        return list(found.values())

    def detect_local(self, gray: np.ndarray, tid: int, corners: np.ndarray) -> Optional[TagDetection]:
        """Decode the expected ID in a full-resolution, enlarged crop. Never returns a remembered pose."""
        self.local_attempts += 1
        h, w = gray.shape[:2]
        side = max(4.0, float(np.mean(np.linalg.norm(np.roll(corners, -1, 0) - corners, axis=1))))
        m = max(1.5 * side, 24.0)
        x0, y0 = int(max(0, corners[:, 0].min() - m)), int(max(0, corners[:, 1].min() - m))
        x1, y1 = int(min(w, corners[:, 0].max() + m)), int(min(h, corners[:, 1].max() + m))
        if x1 - x0 < 8 or y1 - y0 < 8:
            return None
        scale = float(min(4.0, max(1.0, self.ROI_TARGET_PX / side)))
        roi = gray[y0:y1, x0:x1]
        if scale > 1.0:
            roi = cv2.resize(roi, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        p = self.EDGE_PAD
        roi = cv2.copyMakeBorder(roi, p, p, p, p, cv2.BORDER_REPLICATE)
        for d in self._detect_gray(roi, roi=True):
            if d.id == tid:
                pts = (d.corners - p + 0.5) / scale - 0.5 + np.array([x0, y0], dtype=np.float64)
                return TagDetection(tid, pts, source="local")
        return None

    def _detect_gray(self, gray: np.ndarray, roi: bool = False) -> List[TagDetection]:
        if self._pupil is not None:
            out = []
            for d in self._pupil.detect(gray):
                # pupil-apriltags order: (-1,1),(1,1),(1,-1),(-1,-1) in tag frame,
                # i.e. BL, BR, TR, TL in image space -> reorder to TL TR BR BL.
                c = np.asarray(d.corners, dtype=np.float64)[[3, 2, 1, 0]]
                out.append(TagDetection(int(d.tag_id), c))
            return out

        scale = 1.0 if roi else float(self.cfg.decimate)  # a crop is already enlarged
        work = gray
        if scale > 1.0:
            work = cv2.resize(gray, None, fx=1.0 / scale, fy=1.0 / scale, interpolation=cv2.INTER_AREA)
        corners, ids, _ = (self._aruco_roi if roi else self._aruco).detectMarkers(work)
        if ids is None:
            return []
        out = []
        for c, i in zip(corners, ids.flatten()):
            pts = np.asarray(c, dtype=np.float64).reshape(4, 2)
            if scale > 1.0:
                pts = (pts + 0.5) * scale - 0.5
            out.append(TagDetection(int(i), pts))
        return out
