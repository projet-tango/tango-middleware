"""World/robot tracking: homography from boundary tags and robot poses.

The homography ``H`` maps (undistorted) image pixels to the physical world
plane (metres).  It is estimated from the boundary tags whose world positions
are configured; robots are located by mapping their tag's center and top-edge
midpoint through ``H``.
"""
from __future__ import annotations

import itertools
import logging
import math
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from ..config import CameraConfig, RobotConfig, WorldConfig
from ..frames import apply_h, convex_hull, wrap_angle
from .camera_pose import CameraPose, estimate_camera_pose
from .detector import TagDetection

log = logging.getLogger(__name__)


@dataclass
class RobotObservation:
    name: str
    tag_id: int
    visible: bool = False
    x: float = 0.0
    y: float = 0.0
    theta: float = 0.0  # robot heading (tag heading + calibration offset), rad, ccw
    tag_x: float = 0.0  # raw tag position (before calibration offsets)
    tag_y: float = 0.0
    tag_theta: float = 0.0  # raw tag heading (before calibration offset)
    vx: float = 0.0
    vy: float = 0.0
    omega: float = 0.0
    last_seen: float = 0.0
    image_center: Tuple[float, float] = (0.0, 0.0)
    ever_seen: bool = False
    floor_x: float = 0.0  # tag centre projected on the floor as if the tag were on it (no parallax correction)
    floor_y: float = 0.0
    px: float = 0.0       # tag side in pixels at the last detection (how precisely it is seen)
    observation_source: str = "decoded"  # decoded | local | klt
    decode_age: float = 0.0

    @property
    def speed(self) -> float:
        return math.hypot(self.vx, self.vy)

    def forward_speed(self) -> float:
        """Signed speed along the robot heading."""
        return self.vx * math.cos(self.theta) + self.vy * math.sin(self.theta)

    def copy(self) -> "RobotObservation":
        return RobotObservation(**self.__dict__)


@dataclass
class WorldSnapshot:
    stamp: float = 0.0
    frame_index: int = 0
    H: Optional[np.ndarray] = None  # image -> world
    reprojection_error: Optional[float] = None
    homography_stamp: float = 0.0
    homography_locked: bool = False
    camera_moved_at: float = 0.0  # last time a locked homography no longer matched the tags
    camera: Optional[CameraPose] = None  # camera position estimated from the homography
    world_tags_visible: List[int] = field(default_factory=list)
    bounds: List[Tuple[float, float]] = field(default_factory=list)
    robots: Dict[str, RobotObservation] = field(default_factory=dict)
    detections: List[TagDetection] = field(default_factory=list)
    held: List[TagDetection] = field(default_factory=list)  # boundary tags missed in this frame, kept from memory
    unknown_tags: List[int] = field(default_factory=list)
    fps: float = 0.0
    image_size: Tuple[int, int] = (0, 0)

    @property
    def valid(self) -> bool:
        return self.H is not None


class Tracker:
    def __init__(self, world: WorldConfig, camera: CameraConfig, robots: List[RobotConfig]):
        self._lock = threading.Lock()
        self.world = world
        self.camera = camera
        self._H: Optional[np.ndarray] = None
        self._H_err: Optional[float] = None
        self._H_stamp = 0.0
        self._locked = False
        self._mismatch = 0  # consecutive frames where the locked H disagrees with the tags
        self._cam: Optional[CameraPose] = None
        self._cam_for: Optional[np.ndarray] = None  # the H the camera pose was computed for
        self._moved_at = 0.0
        self._robots: Dict[str, RobotObservation] = {}
        self._robot_cfg: Dict[int, RobotConfig] = {}
        # tag heights measured by triangulation (several cameras), used when none is configured
        self.height_override: Dict[str, float] = {}
        # orientation (rad) and side (m) of each world tag on the floor, measured whenever the field is found:
        # with them, the corners of 2-3 tags give the field when the camera does not see 4 tags
        self.tag_shapes: Dict[int, Tuple[float, float]] = {}
        self.partial = False  # the last homography came from fewer tags than min_tags, through their corners
        # boundary tags last seen: (detection, stamp). A fixed tag missed in one frame (too few pixels to decode
        # reliably, noise decides) is used at its last place for world.tag_hold seconds, unless the camera moved
        self._held: Dict[int, Tuple[TagDetection, float]] = {}
        self.held: List[int] = []  # boundary tags of the last frame that came from memory
        self.set_robots(robots)
        self.bounds = convex_hull((t.x, t.y) for t in world.tags)

    # ------------------------------------------------------------------ config
    def set_robots(self, robots: List[RobotConfig]) -> None:
        with self._lock:
            self._robot_cfg = {r.tag_id: r for r in robots}
            new = {}
            for r in robots:
                old = self._robots.get(r.name)
                if old is not None and old.tag_id == r.tag_id:
                    new[r.name] = old
                else:
                    new[r.name] = RobotObservation(name=r.name, tag_id=r.tag_id)
            self._robots = new

    def set_world(self, world: WorldConfig, camera: CameraConfig) -> None:
        with self._lock:
            self.world = world
            self.camera = camera
            self.bounds = convex_hull((t.x, t.y) for t in world.tags)
            self._H = None
            self._locked = False
            self._cam = self._cam_for = None
            self.tag_shapes = {}

    def relock(self) -> None:
        with self._lock:
            self._locked = False

    # ------------------------------------------------------------------ helpers
    def _undistort(self, pts: np.ndarray) -> np.ndarray:
        cam = self.camera
        if not cam.camera_matrix:
            return pts
        K = np.asarray(cam.camera_matrix, dtype=np.float64)
        D = np.asarray(cam.dist_coeffs or [0, 0, 0, 0, 0], dtype=np.float64)
        out = cv2.undistortPoints(pts.reshape(-1, 1, 2).astype(np.float64), K, D, P=K)
        return out.reshape(-1, 2)

    def _world_points_for(self, det: TagDetection, x: float, y: float):
        if not self.world.use_tag_corners:
            return [det.center], [(x, y)]
        s = self.world.tag_size / 2.0
        img = [det.center] + list(det.corners)
        wld = [(x, y), (x - s, y + s), (x + s, y + s), (x + s, y - s), (x - s, y - s)]
        return img, wld

    def _estimate_h(self, dets: Dict[int, TagDetection]) -> Tuple[Optional[np.ndarray], Optional[float], List[int]]:
        src, dst, seen = [], [], []
        for t in self.world.tags:
            d = dets.get(t.id)
            if d is None:
                continue
            seen.append(t.id)
            i, w = self._world_points_for(d, t.x, t.y)
            src.extend(i)
            dst.extend(w)
        if len(seen) < self.world.min_tags or len(src) < 4:
            H, err = self._estimate_h_corners(dets, seen)
            self.partial = H is not None
            return H, err, seen
        src_a = self._undistort(np.asarray(src, dtype=np.float64))
        dst_a = np.asarray(dst, dtype=np.float64)
        method = cv2.RANSAC if len(src_a) > 4 else 0
        H, _ = cv2.findHomography(src_a, dst_a, method, self.world.ransac_threshold)
        if H is None or not np.all(np.isfinite(H)) or abs(H[2, 2]) < 1e-12:
            return None, None, seen
        H = H / H[2, 2]
        err = float(np.mean(np.linalg.norm(apply_h(H, src_a) - dst_a, axis=1)))
        if err <= self.world.max_reprojection_error:
            self._learn_shapes(H, dets, seen)
        self.partial = False
        return H, err, seen

    # ------------------------------------------------------------------ fewer than min_tags world tags
    @staticmethod
    def _tag_corners_world(x: float, y: float, yaw: float, side: float) -> List[Tuple[float, float]]:
        """World corners of a tag, in the detector's order (top-left, top-right, bottom-right, bottom-left of the
        printed tag); yaw 0 = the tag's top towards +y."""
        s, c, n = side / 2.0, math.cos(yaw), math.sin(yaw)
        return [(x + c * lx - n * ly, y + n * lx + c * ly) for lx, ly in ((-s, s), (s, s), (s, -s), (-s, -s))]

    def _shape_from_h(self, H: np.ndarray, det: TagDetection) -> Tuple[float, float]:
        w = apply_h(H, self._undistort(np.asarray(det.corners, dtype=np.float64)))
        top = w[1] - w[0]  # top-left -> top-right: the tag's +x
        side = float(np.mean(np.linalg.norm(np.roll(w, -1, 0) - w, axis=1)))
        return math.atan2(top[1], top[0]), side

    def _learn_shapes(self, H: np.ndarray, dets: Dict[int, TagDetection], seen: List[int]) -> None:
        for i in seen:
            yaw, side = self._shape_from_h(H, dets[i])
            old = self.tag_shapes.get(i)
            if old is not None:  # smoothed; the angle through its unit vector
                a = 0.8
                yaw = math.atan2(a * math.sin(old[0]) + (1 - a) * math.sin(yaw), a * math.cos(old[0]) + (1 - a) * math.cos(yaw))
                side = a * old[1] + (1 - a) * side
            self.tag_shapes[i] = (yaw, side)

    def _estimate_h_corners(self, dets: Dict[int, TagDetection], seen: List[int]) -> Tuple[Optional[np.ndarray], Optional[float]]:
        """The field from the corners of 2-3 world tags. Their orientation on the floor is the one measured
        earlier (any camera); otherwise each quarter turn is tried, then refined (tags are seldom laid askew,
        never mirrored). Needs 3 tags, or 2 whose shape is known."""
        known = {i: self.tag_shapes[i] for i in seen if i in self.tag_shapes}
        if len(seen) < 2 or (len(seen) < 3 and len(known) < len(seen)):
            return None, None
        pos = {t.id: (t.x, t.y) for t in self.world.tags}
        img = {i: self._undistort(np.vstack([dets[i].center, dets[i].corners]).astype(np.float64)) for i in seen}

        def solve(shapes):
            src = np.vstack([img[i] for i in seen])
            dst = np.array([w for i in seen for w in [pos[i]] + self._tag_corners_world(*pos[i], *shapes[i])], dtype=np.float64)
            H, _ = cv2.findHomography(src, dst, 0)
            if H is None or not np.all(np.isfinite(H)) or abs(H[2, 2]) < 1e-12:
                return None, float("inf")
            H = H / H[2, 2]
            return H, float(np.mean(np.linalg.norm(apply_h(H, src) - dst, axis=1)))

        unknown = [i for i in seen if i not in known]
        side = float(self.world.tag_size)
        best = (None, float("inf"), None)
        for combo in itertools.product((0.0, math.pi / 2, math.pi, -math.pi / 2), repeat=len(unknown)):
            shapes = {**known, **{i: (a, side) for i, a in zip(unknown, combo)}}
            H, err = solve(shapes)
            if err < best[1]:
                best = (H, err, shapes)
        H, err, shapes = best
        for _ in range(2):  # refine the guessed orientations and sizes from the field found
            if H is None or not unknown:
                break
            shapes = {**shapes, **{i: self._shape_from_h(H, dets[i]) for i in unknown}}
            H2, err2 = solve(shapes)
            if err2 >= err:
                break
            H, err = H2, err2
        if H is None:
            return None, None
        # the centres alone must agree too: a wrong orientation can fit the corners and bend the field
        c = np.array([img[i][0] for i in seen])
        cerr = float(np.mean(np.linalg.norm(apply_h(H, c) - np.array([pos[i] for i in seen]), axis=1)))
        return H, max(err, cerr)

    def _update_camera(self, image_size) -> None:
        """Camera position from the homography, smoothed; recomputed only when H changes."""
        if self._H is None or (self._cam_for is not None and np.array_equal(self._cam_for, self._H)):
            return
        self._cam_for = self._H.copy()
        cam = estimate_camera_pose(self._H, image_size, self.camera.camera_matrix, self.world.parallax.fov_deg)
        if cam is None:
            return
        old = self._cam
        if old is not None and old.source == cam.source:
            a = 0.8
            cam = CameraPose(a * old.x + (1 - a) * cam.x, a * old.y + (1 - a) * cam.y,
                             a * old.height + (1 - a) * cam.height, a * old.tilt + (1 - a) * cam.tilt,
                             a * old.focal_px + (1 - a) * cam.focal_px, cam.source)
        self._cam = cam

    def _camera_used(self) -> Optional[CameraPose]:
        """The camera position in use: estimated, or the one entered by hand (auto_camera off)."""
        px = self.world.parallax
        if px.auto_camera:
            return self._cam
        tilt = self._cam.tilt if self._cam is not None else 0.0
        return CameraPose(px.camera_x, px.camera_y, px.camera_height, tilt, 0.0, "manual")

    def camera_position(self) -> Optional[tuple]:
        """(x, y, height) used for the parallax correction, or None."""
        px = self.world.parallax
        if px.auto_camera:
            return (self._cam.x, self._cam.y, self._cam.height) if self._cam is not None else None
        return (px.camera_x, px.camera_y, px.camera_height)

    def _parallax(self, p: np.ndarray, tag_height: float) -> np.ndarray:
        px = self.world.parallax
        cam = self.camera_position() if px.enabled and tag_height > 0 else None
        if cam is None or cam[2] <= tag_height:
            return p
        c = np.array(cam[:2])
        return c + (p - c) * (1.0 - tag_height / cam[2])

    # ------------------------------------------------------------------ main
    def process(self, detections: List[TagDetection], stamp: float, image_size=(0, 0), fps: float = 0.0) -> WorldSnapshot:
        with self._lock:
            by_id: Dict[int, TagDetection] = {}
            for d in detections:
                by_id.setdefault(d.id, d)  # ignore duplicates
            self._hold_world_tags(by_id, stamp)

            # --- homography
            if not (self.world.homography_mode == "locked" and self._locked and self._H is not None):
                H, err, seen = self._estimate_h(by_id)
                if H is not None and err is not None and err <= self.world.max_reprojection_error:
                    a = self.world.smoothing
                    if self._H is not None and a > 0:
                        H = a * self._H + (1 - a) * H
                        H = H / H[2, 2]
                    self._H, self._H_err, self._H_stamp = H, err, stamp
                    if self.world.homography_mode == "locked":
                        self._locked = True
            else:
                seen = [t.id for t in self.world.tags if t.id in by_id]
                self._check_locked(by_id, seen, stamp)

            self._update_camera(image_size)

            # --- robots
            H = self._H
            world_ids = {t.id for t in self.world.tags}
            for name, obs in self._robots.items():
                d = by_id.get(obs.tag_id)
                if d is None or H is None:
                    obs.visible = False
                    continue
                cfg = self._robot_cfg.get(obs.tag_id)
                cal = cfg.calibration if cfg else None
                img = self._undistort(np.array([d.center, d.top_mid]))
                wc, wt = apply_h(H, img)
                floor = (float(wc[0]), float(wc[1]))
                th = cal.tag_height if cal and cal.tag_height > 0 else self.height_override.get(name, 0.0)
                wc, wt = self._parallax(wc, th), self._parallax(wt, th)
                tag_theta = math.atan2(wt[1] - wc[1], wt[0] - wc[0])
                theta = wrap_angle(tag_theta + (cal.heading_offset if cal else 0.0))
                ox, oy = (cal.tag_offset_x, cal.tag_offset_y) if cal else (0.0, 0.0)
                x = wc[0] + ox * math.cos(tag_theta) - oy * math.sin(tag_theta)
                y = wc[1] + ox * math.sin(tag_theta) + oy * math.cos(tag_theta)
                self._update_obs(obs, x, y, theta, float(wc[0]), float(wc[1]), tag_theta, stamp)
                obs.image_center = (float(d.center[0]), float(d.center[1]))
                obs.floor_x, obs.floor_y = floor
                obs.px = float(np.mean(np.linalg.norm(np.roll(d.corners, -1, 0) - d.corners, axis=1)))
                obs.observation_source, obs.decode_age = d.source, d.decode_age

            known = world_ids | {o.tag_id for o in self._robots.values()}
            return WorldSnapshot(
                stamp=stamp,
                H=None if self._H is None else self._H.copy(),
                reprojection_error=self._H_err,
                homography_stamp=self._H_stamp,
                homography_locked=self._locked,
                camera_moved_at=self._moved_at,
                camera=self._camera_used(),
                world_tags_visible=seen,
                bounds=list(self.bounds),
                robots={n: o.copy() for n, o in self._robots.items()},
                detections=detections,
                held=[by_id[i] for i in self.held],
                unknown_tags=sorted(i for i in by_id if i not in known),
                fps=fps,
                image_size=image_size,
            )

    def _hold_world_tags(self, by_id: Dict[int, TagDetection], stamp: float) -> None:
        """Adds to `by_id` the boundary tags missed in this frame but seen less than tag_hold ago. If the tags seen
        now are no longer where they were (the camera moved), the memory is dropped."""
        world_ids = {t.id for t in self.world.tags}
        now = {i: d for i, d in by_id.items() if i in world_ids}
        if now and self._held:
            shifts = [float(np.linalg.norm(d.center - self._held[i][0].center)) for i, d in now.items() if i in self._held]
            sides = [float(np.mean(np.linalg.norm(np.roll(d.corners, -1, 0) - d.corners, axis=1))) for d in now.values()]
            if shifts and np.median(shifts) > max(3.0, 0.25 * float(np.median(sides))):
                self._held = {}  # moved: positions in memory no longer hold
        for i, d in now.items():
            self._held[i] = (d, stamp)
        self.held = []
        hold = self.world.tag_hold
        for i, (d, t) in list(self._held.items()):
            if i in by_id:
                continue
            if stamp - t > hold:
                del self._held[i]
            else:
                by_id[i] = d
                self.held.append(i)

    def _check_locked(self, by_id: Dict[int, TagDetection], seen: List[int], stamp: float) -> None:
        """Locked mode: if the boundary tags no longer land where the locked H says, the camera
        (or the tags) moved: unlock so that H is recomputed on the next frame."""
        if not self.world.relock_on_move or len(seen) < self.world.min_tags:
            return  # tags hidden (e.g. a robot over a corner): nothing reliable to compare
        pos = {t.id: (t.x, t.y) for t in self.world.tags}
        img = self._undistort(np.array([by_id[i].center for i in seen], dtype=np.float64))
        err = float(np.mean(np.linalg.norm(apply_h(self._H, img) - np.array([pos[i] for i in seen]), axis=1)))
        self._mismatch = self._mismatch + 1 if err > self.world.max_reprojection_error else 0
        if self._mismatch >= 5:  # a few frames, so that one bad detection does not unlock
            log.warning("Camera moved (boundary tags off by %.0f mm): recomputing the locked homography", err * 1000)
            self._locked = False
            self._mismatch = 0
            self._moved_at = stamp

    def _update_obs(self, obs: RobotObservation, x, y, theta, tx, ty, tag_theta, stamp) -> None:
        dt = stamp - obs.last_seen
        fresh = obs.ever_seen and 0 < dt < 0.5
        a = self.world.pose_smoothing if fresh else 0.0
        nx = a * obs.x + (1 - a) * x
        ny = a * obs.y + (1 - a) * y
        nth = wrap_angle(obs.theta + (1 - a) * wrap_angle(theta - obs.theta)) if fresh else theta
        if fresh:
            b = self.world.velocity_smoothing
            obs.vx = b * obs.vx + (1 - b) * (nx - obs.x) / dt
            obs.vy = b * obs.vy + (1 - b) * (ny - obs.y) / dt
            obs.omega = b * obs.omega + (1 - b) * wrap_angle(nth - obs.theta) / dt
        else:
            obs.vx = obs.vy = obs.omega = 0.0
        obs.x, obs.y, obs.theta = nx, ny, nth
        obs.tag_x, obs.tag_y, obs.tag_theta = tx, ty, tag_theta
        obs.visible = True
        obs.ever_seen = True
        obs.last_seen = stamp
