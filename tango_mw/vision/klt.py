"""Robot-only optical flow. IDs are periodically decoded; world tags are never extrapolated."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable

import cv2
import numpy as np

from ..config import DetectorConfig
from .detector import TagDetection, TagDetector


@dataclass
class _Track:
    corners: np.ndarray
    points: np.ndarray
    decoded_at: float
    decoded_frame: int


class KLTDetector:
    def __init__(self, cfg: DetectorConfig, robot_ids: Iterable[int], world_ids: Iterable[int]):
        self.cfg = cfg.klt
        self.robot_ids = {i for i in robot_ids if i >= 0} - set(world_ids)
        self.world_ids = set(world_ids)
        self.decoder = TagDetector(cfg)
        self.tracks: Dict[int, _Track] = {}
        self.seeds = {}  # last location for local reacquisition, never emitted without an image measurement
        self.landmarks = {}
        self.previous = None
        self.previous_stamp = None
        self.index = 0
        self.global_search = False
        self.world_sample = False
        self.local_attempts = 0

    def _points(self, gray, corners):
        mask = np.zeros(gray.shape, np.uint8)
        cv2.fillConvexPoly(mask, np.round(corners).astype(np.int32), 255)
        pts = cv2.goodFeaturesToTrack(gray, maxCorners=40, qualityLevel=0.01,
                                     minDistance=3, mask=mask, blockSize=3)
        return pts if pts is not None else np.empty((0, 1, 2), np.float32)

    def _flow(self, gray):
        """One pair of LK calls for all robots, so image pyramids are shared."""
        if self.previous is None or not self.tracks:
            return {}
        tracks = list(self.tracks.items())
        points = np.concatenate([t.points for _, t in tracks]).astype(np.float32)
        if not len(points):
            return {}
        args = dict(winSize=(15, 15), maxLevel=2,
                    criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.01))
        nxt, ok, err = cv2.calcOpticalFlowPyrLK(self.previous, gray, points, None, **args)
        if nxt is None:
            return {}
        # Invalid coordinates must not enter the backward pass.
        safe = nxt.copy()
        safe[~np.isfinite(safe)] = 0
        back, bok, _ = cv2.calcOpticalFlowPyrLK(gray, self.previous, safe, None, **args)
        if back is None:
            return {}
        valid = (ok.ravel() != 0) & (bok.ravel() != 0) & (err.ravel() < 25)
        valid &= np.isfinite(nxt).all(axis=(1, 2)) & np.isfinite(back).all(axis=(1, 2))
        valid &= np.linalg.norm(back - points, axis=2).ravel() <= self.cfg.fb_error
        out, start = {}, 0
        h, w = gray.shape
        for tid, track in tracks:
            end = start + len(track.points)
            keep = valid[start:end]
            src = points[start:end][keep].reshape(-1, 2)
            dst = nxt[start:end][keep].reshape(-1, 2)
            start = end
            if len(src) < self.cfg.min_points:
                continue
            H, inliers = cv2.findHomography(src, dst, cv2.RANSAC, 1.5)
            if H is None or inliers is None or not np.isfinite(H).all():
                continue
            inliers = inliers.ravel().astype(bool)
            if inliers.sum() < self.cfg.min_points or inliers.mean() < 0.6:
                continue
            old_area = abs(cv2.contourArea(track.corners.astype(np.float32)))
            if abs(cv2.contourArea(cv2.convexHull(src[inliers]))) < 0.12 * old_area:
                continue  # points concentrated on one cell cannot constrain the whole tag
            corners = cv2.perspectiveTransform(track.corners.astype(np.float32)[None], H)[0]
            area = cv2.contourArea(corners, oriented=True)
            old_signed = cv2.contourArea(track.corners.astype(np.float32), oriented=True)
            if (not np.isfinite(corners).all() or not cv2.isContourConvex(corners)
                    or area * old_signed <= 0 or not 0.5 < abs(area) / max(old_area, 1) < 2.0
                    or corners[:, 0].min() < 0 or corners[:, 0].max() >= w
                    or corners[:, 1].min() < 0 or corners[:, 1].max() >= h):
                continue
            out[tid] = _Track(corners.astype(np.float64), dst[inliers].reshape(-1, 1, 2),
                              track.decoded_at, track.decoded_frame)
        return out

    def detect(self, image, now):
        gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        gap = None if self.previous_stamp is None else now - self.previous_stamp
        reset = (self.previous is None or self.previous.shape != gray.shape or gap is None
                 or gap <= 0 or gap > self.cfg.max_frame_gap)
        if reset:
            self.tracks, self.seeds, self.landmarks = {}, {}, {}
            self.decoder._last.clear()
            self.previous = None
            self.index = 0
        flowed = self._flow(gray)
        self.global_search = self.index % self.cfg.global_interval == 0
        self.world_sample = self.global_search or self.index % self.cfg.redetect_interval == 0
        self.decoder.local_attempts = 0
        found = {d.id: d for d in self.decoder.detect(gray, now)} if self.global_search else {}

        # Keep measuring the fixed field tags, including camera motion, between global searches.
        if self.world_sample and not self.global_search:
            for tid, (corners, seen) in list(self.landmarks.items()):
                if now - seen > self.decoder.MEMORY_S:
                    del self.landmarks[tid]
                    continue
                d = self.decoder.detect_local(gray, tid, corners)
                if d is not None:
                    found[tid] = d
        for tid, d in found.items():
            if tid in self.world_ids:
                self.landmarks[tid] = (d.corners, now)

        next_tracks = {}
        for tid in sorted(self.robot_ids):
            flow = flowed.get(tid)
            seed = self.seeds.get(tid)
            if tid not in found and seed is not None:
                corners, seen = seed
                if now - seen > self.decoder.MEMORY_S:
                    del self.seeds[tid]
                    continue
                due = (flow is None or self.index - flow.decoded_frame >= self.cfg.redetect_interval
                       or now - flow.decoded_at >= self.cfg.max_decode_age)
                if due:
                    d = self.decoder.detect_local(gray, tid, flow.corners if flow else corners)
                    if d is not None:
                        found[tid] = d
            if tid in found:
                d = found[tid]
                pts = self._points(gray, d.corners)
                if len(pts) >= self.cfg.min_points:
                    next_tracks[tid] = _Track(d.corners, pts, now, self.index)
                self.seeds[tid] = (d.corners, now)
            elif flow is not None and now - flow.decoded_at < self.cfg.max_decode_age:
                found[tid] = TagDetection(tid, flow.corners, "klt", now - flow.decoded_at)
                next_tracks[tid] = flow
                self.seeds[tid] = (flow.corners, flow.decoded_at)
        self.local_attempts = self.decoder.local_attempts
        self.tracks = next_tracks
        self.previous, self.previous_stamp = gray.copy(), now
        self.index += 1
        return list(found.values())
