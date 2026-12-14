"""Orchestrator: camera -> detection -> tracking -> publication, and the control loop."""
from __future__ import annotations

import collections
import dataclasses
import json
import logging
import math
import os
import threading
import time
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

import cv2
import numpy as np

from .bus import Bus, LoopbackBus, make_bus
from .bus.base import PLACE
from .config import AppConfig, RobotConfig, load_config, save_config
from .control.base import Request
from .control.calibration import apply_result
from .control.goal import Goal
from .control.manager import ControlManager
from .control.registry import ControllerRegistry
from .frames import LogicalFrame, apply_h
from .rosdiscovery import RosDiscovery, effective_config
from .projects import ProjectStore
from .vision.performance import CameraPerformance, ScenePerformance
from .vision.trials import VisionTrials
from .vision.camera import FrameSource, OpenCVSource, apply_crop, postprocess
from .vision.pipeline import VisionPipeline
from .vision.mobile import MobileHub, MobileSource, new_pairing_code
from .vision.quality import SetupChecks
from .vision.fusion import FusionInfo, View, fuse
from .vision.synthetic import SimWorld, SyntheticSource
from .vision.tracker import Tracker, WorldSnapshot

log = logging.getLogger(__name__)


class LogBuffer(logging.Handler):
    def __init__(self, size: int = 400):
        super().__init__(logging.INFO)
        self.records: Deque[dict] = collections.deque(maxlen=size)
        self.counter = 0

    def emit(self, record: logging.LogRecord) -> None:
        self.counter += 1
        self.records.append({"id": self.counter, "t": record.created, "level": record.levelname,
                             "name": record.name, "msg": record.getMessage()})


class _Rate:
    def __init__(self, hz: float):
        self.period = 1.0 / max(hz, 1e-3)
        self.next = time.time()

    def sleep(self) -> None:
        self.next += self.period
        d = self.next - time.time()
        if d > 0:
            time.sleep(d)
        else:
            self.next = time.time()


class CameraUnit:
    """Everything that belongs to one camera: source, detector, tracker (its own homography and
    camera position), setup checks, last frame. Runs in its own thread."""

    def __init__(self, cam_cfg, app_cfg: AppConfig):
        self.name = cam_cfg.name
        self.cfg = cam_cfg
        self.tracker = Tracker(app_cfg.world, cam_cfg, app_cfg.robots)
        self.detector = VisionPipeline(app_cfg.detector, [r.tag_id for r in app_cfg.robots],
                                       [t.id for t in app_cfg.world.tags])
        self.checks = SetupChecks()
        self.source: Optional[FrameSource] = None
        self.error: Optional[str] = None
        self.next_open = 0.0
        self.snapshot = WorldSnapshot()
        self.frame: Optional[np.ndarray] = None
        self.crop_offset = (0, 0)  # where the shown frame starts in the full image (crop)
        self.full_size: Optional[tuple] = None  # (w, h) of the full image, before the crop
        self.frame_seq = 0
        self.fps = 0.0
        self.last_frame_time = 0.0
        self.performance = CameraPerformance()
        self.running = False
        self.thread: Optional[threading.Thread] = None

    def close_source(self) -> None:
        if self.source is not None:
            try:
                self.source.close()
            except Exception:  # pragma: no cover
                pass
            self.source = None
        self.next_open = 0.0


class App:
    def __init__(self, cfg: AppConfig, config_path: Optional[Path] = None, base_dir: Optional[Path] = None):
        self.cfg = cfg
        self.config_path = Path(config_path) if config_path else None
        self.base_dir = Path(base_dir or (self.config_path.parent.parent if self.config_path else Path.cwd()))
        self.projects = ProjectStore(self._data_dir() / "projects")
        self.performance = ScenePerformance([r.name for r in cfg.robots if r.enabled])
        self.trials = VisionTrials(self, self._data_dir() / "vision-trials")
        self.logs = LogBuffer()
        logging.getLogger().addHandler(self.logs)
        self.started_at = time.time()

        self.registry = ControllerRegistry(cfg.plugins.dirs, base_dir=self.base_dir)
        self.logical = LogicalFrame(cfg.logical, cfg.world)
        self.bus: Bus = LoopbackBus(cfg)
        self.bus_error: Optional[str] = None
        self._auto: Dict[str, Dict[str, str]] = {}  # robot -> output found on ROS, for outputs set to 'auto'
        self.eff = effective_config(cfg, self._auto)  # cfg with 'auto' outputs resolved: what control and ROS use
        self.manager = ControlManager(self.eff, self.registry, self._emit, self._job_done)
        self.discovery = RosDiscovery()
        self.sequence: Dict[str, Any] = {}  # pairing check / motion test, robot after robot
        self.sequences: Dict[str, Dict[str, Any]] = {}  # the last one of each kind
        self._host = self.host_info()
        self._discovery_t = 0.0

        self._src_lock = threading.RLock()
        self.mobile: Optional[MobileHub] = None  # phone receiver, created when a camera's source is 'mobile'
        self.sim: Optional[SimWorld] = None       # simulated robots, shared by every synthetic camera
        self.units: Dict[str, CameraUnit] = {}
        self.snapshot = WorldSnapshot()           # fused view of every camera: what control and GAMA use
        self.fusion: Dict[str, FusionInfo] = {}
        self.measured_heights: Dict[str, Deque[float]] = {}
        self.history: Dict[str, Deque[tuple]] = {}  # per robot, last minute of poses at 10 Hz (charts)
        self._history_t = 0.0
        self._fuse_lock = threading.Lock()
        self._sync_units(cfg)
        self.last_bus_request_time = 0.0
        self._running = False
        self._threads = []
        self._dirty = False  # config changed but not saved

    # ================================================================== cameras
    @property
    def main(self) -> CameraUnit:
        return next(iter(self.units.values()))

    # the main camera, for code that deals with one camera (scan, stream, single-camera setups)
    tracker = property(lambda self: self.main.tracker)
    detector = property(lambda self: self.main.detector)
    source = property(lambda self: self.main.source)
    frame = property(lambda self: self.main.frame)
    frame_seq = property(lambda self: self.main.frame_seq)
    checks = property(lambda self: self.main.checks)
    camera_error = property(lambda self: self.main.error)
    last_frame_time = property(lambda self: self.main.last_frame_time)

    def unit(self, name: Optional[str]) -> CameraUnit:
        return self.units.get(name) if name else self.main

    def _sync_units(self, cfg: AppConfig) -> None:
        """Create / update / remove camera units to match the configuration."""
        wanted = cfg.all_cameras()
        names = [c.name for c in wanted]
        for name in [n for n in self.units if n not in names]:
            u = self.units.pop(name)
            u.running = False
            u.close_source()
        units: Dict[str, CameraUnit] = {}
        for cam in wanted:
            u = self.units.get(cam.name)
            if u is None:
                u = CameraUnit(cam, cfg)
                if getattr(self, "_running", False):
                    self._start_unit(u)
            elif u.cfg != cam and cam.model_copy(update={"crop": u.cfg.crop}) == u.cfg:
                u.cfg = cam  # only the crop changed: the next frame uses it, nothing to reopen or re-measure
            elif u.cfg != cam:
                u.cfg = cam
                u.close_source()
                u.tracker.set_world(cfg.world, cam)
            units[cam.name] = u
        self.units = units  # keeps the configuration order: main camera first

    def _start_unit(self, u: CameraUnit) -> None:
        u.running = True
        u.thread = threading.Thread(target=self._unit_loop, args=(u,), name=f"vision-{u.name}", daemon=True)
        u.thread.start()

    # ================================================================== lifecycle
    def _ensure_pairing_code(self, cfg: AppConfig, persist: bool) -> None:
        if any(c.is_mobile for c in cfg.all_cameras()) and not cfg.camera.mobile.pairing_code:
            cfg.camera.mobile.pairing_code = self.cfg.camera.mobile.pairing_code or new_pairing_code()
            if persist:
                self._persist_pairing_code()

    def start(self) -> None:
        self._ensure_pairing_code(self.cfg, persist=True)
        self._start_bus()
        self._running = True
        for u in self.units.values():
            self._start_unit(u)
        for name, fn in (("control", self._control_loop), ("publish", self._publish_loop)):
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        threading.Thread(target=lambda: self._host.__setitem__("firewall", self.check_firewall()), name="firewall", daemon=True).start()
        log.info("Middleware started (bus: %s, camera(s): %s)", self.bus.kind, ", ".join(self.units))

    def stop(self) -> None:
        self.trials.cancel("middleware stopped")
        # send a last stop to every robot
        self.manager.set_estop(True)
        snap = self.snapshot
        try:
            self.manager.step(time.time(), snap)
        except Exception:
            pass
        self._running = False
        for u in self.units.values():
            u.running = False
        for t in self._threads + [u.thread for u in self.units.values() if u.thread]:
            t.join(timeout=2.0)
        with self._src_lock:
            for u in self.units.values():
                u.close_source()
            if self.mobile:
                self.mobile.stop()
                self.mobile = None
        self.bus.stop()

    def _start_bus(self) -> None:
        try:
            bus = make_bus(self.eff)
            bus.on_request = self._handle_bus_request
            bus.on_estop = self.manager.set_estop
            bus.start()
            self.bus, self.bus_error = bus, None
        except Exception as exc:
            log.error("Bus ROS indisponible: %s — repli loopback", exc)
            self.bus_error = str(exc)
            self.bus = LoopbackBus(self.eff)
            self.bus.on_request = self._handle_bus_request
            self.bus.on_estop = self.manager.set_estop

    # ================================================================== vision
    def _open_source(self, u: CameraUnit) -> None:
        cam = u.cfg
        try:
            if cam.source.strip().lower() == "synthetic":
                if self.sim is None:
                    self.sim = SimWorld(self.eff)
                u.source = SyntheticSource(self.eff, cam, self.sim)
            elif cam.is_mobile:
                if self.mobile is None:
                    hub = MobileHub(self.cfg, self._data_dir())
                    hub.start()
                    self.mobile = hub
                u.source = MobileSource(self.mobile, cam.name)
            else:
                u.source = OpenCVSource(cam)
            u.error = None
        except Exception as exc:
            u.source = None
            if u.error != str(exc):
                log.error("Camera %s: %s", u.name, exc)
            u.error = str(exc)
            u.next_open = time.time() + 2.0

    FRAME_STALE_AFTER = 1.0  # s without a frame: what this camera saw is no longer true

    def _drop_stale(self, u: CameraUnit) -> None:
        """No frame for a while (phone gone, source switched, camera unplugged): forget what the camera saw,
        so nobody steers robots, locates the field or reports fps from an old image."""
        if u.snapshot.stamp == 0.0 and u.fps == 0.0 and u.frame is None:
            return
        if time.time() - u.last_frame_time < self.FRAME_STALE_AFTER:
            return
        old = u.snapshot
        robots = {n: dataclasses.replace(o, visible=False, vx=0.0, vy=0.0, omega=0.0) for n, o in old.robots.items()}
        u.snapshot = WorldSnapshot(stamp=0.0, robots=robots, image_size=old.image_size)
        u.fps, u.frame = 0.0, None
        log.warning("Camera %s: no image for %.0f s, its view is dropped", u.name, self.FRAME_STALE_AFTER)
        self._fuse()

    def _unit_loop(self, u: CameraUnit) -> None:
        last = time.time()
        failures = 0
        while self._running and u.running:
            with self._src_lock:
                if u.source is None and time.time() >= u.next_open:
                    self._open_source(u)
                src, det, cam = u.source, u.detector, u.cfg
            if src is None:
                if u.checks.history:
                    u.checks.reset()
                self._drop_stale(u)
                time.sleep(0.1)
                continue
            ok, frame, stamp = src.read()
            if not u.running:
                break
            if not ok or frame is None:
                failures += 1
                self._drop_stale(u)
                if failures == 10 and u.checks.history:  # ~5 s without frames for a phone
                    u.checks.reset()
                if failures > 30 and src.reopen_on_failure:
                    log.warning("Camera %s: no more frames, reopening", u.name)
                    with self._src_lock:
                        if u.source is src:
                            u.close_source()
                    failures = 0
                time.sleep(0.02)
                continue
            failures = 0
            work_start = time.perf_counter()
            frame = postprocess(frame, cam)
            full_size = (frame.shape[1], frame.shape[0])
            frame, off = apply_crop(frame, cam.crop)
            dt = stamp - last
            last = stamp
            if dt > 0:
                u.fps = 0.9 * u.fps + 0.1 / dt if u.fps else 1.0 / dt
            try:
                local = det.detect(frame, stamp, context=(id(src), full_size, off, cam.rotate, cam.flip))
                # back to full-image pixels: the homography and the camera pose ignore the crop
                dets = [dataclasses.replace(d, corners=d.corners + off) for d in local] if off != (0, 0) else local
                snap = u.tracker.process(dets, stamp, full_size, u.fps)
            except Exception as exc:  # pragma: no cover
                log.exception("Detection error (%s): %s", u.name, exc)
                continue
            # what one camera measured of the world tags (orientation, size) lets the others find the field
            # from fewer tags
            for o in list(self.units.values()):
                if o is not u:
                    for tid, shape in list(u.tracker.tag_shapes.items()):
                        o.tracker.tag_shapes.setdefault(tid, shape)
            u.snapshot = snap
            u.frame = frame
            u.crop_offset, u.full_size = off, full_size
            u.frame_seq += 1
            u.last_frame_time = time.time()
            self._fuse()
            stats = src.phone_stats() if hasattr(src, "phone_stats") else None
            u.checks.update(frame, local, snap, self.cfg, u.fps, stats, camera=cam,
                            single_camera=len(self.units) == 1, measured_heights=self.tag_heights_measured(),
                            world_sample=det.world_sample)
            engine = det.engines[det.cfg.mode]
            u.performance.add((time.perf_counter() - work_start) * 1000,
                              det.cfg.mode == "detection" or engine.global_search, engine.local_attempts,
                              corners=(d.id for d in local if d.source != "klt") if det.world_sample else None)
            self.trials.sample(u.name, det.last_frame, snap)

    def _fuse(self) -> None:
        """Rebuild the shared snapshot from every camera."""
        units = list(self.units.values())
        if len(units) == 1:
            self.snapshot = units[0].snapshot
            self.performance.add(self.snapshot)
            return
        with self._fuse_lock:
            snap, info = fuse([View(u.name, u.snapshot) for u in units], units[0].name, time.time())
            for name, fi in info.items():
                if fi.height is not None:
                    dq = self.measured_heights.setdefault(name, collections.deque(maxlen=300))
                    dq.append(fi.height)
            heights = self.tag_heights_measured()
            for u in units:
                u.tracker.height_override = heights
            self.fusion = info
            self.snapshot = snap
            self.performance.add(snap)

    def tag_heights_measured(self) -> Dict[str, float]:
        """Tag heights measured by triangulation (median), for robots seen by several cameras."""
        return {n: float(np.median(d)) for n, d in self.measured_heights.items() if len(d) >= 10}

    # ================================================================== control
    def _emit(self, robot: RobotConfig, raw: Dict[str, Any]) -> None:
        try:
            self.bus.publish_command(robot, raw)
            self.bus.errors.pop(f"cmd:{robot.name}", None)
        except Exception as exc:
            self.bus.errors[f"cmd:{robot.name}"] = repr(exc)
        if self.sim is not None:
            self.sim.on_command(robot.name, raw)

    def _control_loop(self) -> None:
        rate = _Rate(self.cfg.ros.control_rate)
        last_reload = 0.0
        while self._running:
            now = time.time()
            if self.cfg.plugins.auto_reload and now - last_reload > 1.0:
                last_reload = now
                try:
                    if self.registry.reload():
                        log.info("Controllers reloaded")
                except Exception:  # pragma: no cover
                    log.exception("controller reload")
            try:
                self.manager.step(now, self.snapshot)
            except Exception:  # pragma: no cover
                log.exception("control loop")
            if now - self._history_t >= 0.1:
                self._history_t = now
                self._record_history(now)
            rate.period = 1.0 / self.cfg.ros.control_rate
            rate.sleep()

    def _record_history(self, now: float) -> None:
        snap = self.snapshot
        for name, o in list(snap.robots.items()):
            rt = self.manager.robots.get(name)
            req = rt.request if rt is not None else None
            dq = self.history.setdefault(name, collections.deque(maxlen=600))
            dq.append((round(now, 2), bool(o.visible), float(o.x), float(o.y), float(o.theta), float(o.speed),
                       None if req is None or req.stop else float(req.speed),
                       None if req is None or req.stop else float(req.heading)))

    def robot_history(self, name: str, seconds: float = 60.0) -> Dict[str, Any]:
        """Recent poses of a robot, with the requested heading and speed, to chart tracking errors."""
        if name not in self.history and self.cfg.robot(name) is None:
            raise KeyError(name)
        now = time.time()
        rows = [r for r in self.history.get(name, ()) if now - r[0] <= seconds]
        out = {"now": now, "t": [], "visible": [], "x": [], "y": [], "theta": [], "speed": [],
               "request_speed": [], "request_heading": [], "heading_error": []}
        for t, vis, x, y, th, sp, rs, rh in rows:
            out["t"].append(round(t - now, 2))
            out["visible"].append(vis)
            out["x"].append(x)
            out["y"].append(y)
            out["theta"].append(th)
            out["speed"].append(sp)
            out["request_speed"].append(rs)
            out["request_heading"].append(rh)
            out["heading_error"].append(None if rh is None or not vis else
                                        math.atan2(math.sin(rh - th), math.cos(rh - th)))
        return out

    def _handle_bus_request(self, robot: str, fields: Dict[str, Any], source: str) -> bool:
        # Web commands also use handle_request, but only bus traffic indicates a live simulation.
        self.last_bus_request_time = time.time()
        return self.handle_request(robot, fields, source)

    def handle_request(self, robot: str, fields: Dict[str, Any], source: str = "") -> bool:
        """Entry point for GAMA (and UI) requests."""
        try:
            now = time.time()
            frame = fields.get("frame") or ("logical" if self.cfg.logical.requests_in_logical else "physical")
            if robot == PLACE:
                return bool(self.place(fields.get("place"), frame, source))
            if "goto" in fields:
                return self.goto(robot, fields["goto"], frame, source)
            stop = bool(fields.get("stop", False))
            if "linear" in fields or "angular" in fields:
                # velocity request, always physical: m/s forward, rad/s counter-clockwise (ROS cmd_vel)
                obs = self.snapshot.robots.get(robot)
                extra = {k: v for k, v in fields.items() if k not in ("robot", "linear", "angular", "stop", "frame")}
                req = Request(speed=float(fields.get("linear", 0.0)), heading=obs.theta if obs else 0.0,
                              turn_rate=float(fields.get("angular", 0.0)), stamp=now, stop=stop, extra=extra)
                return self.manager.set_request(robot, req, source)
            speed = float(fields.get("speed", 0.0))
            heading = fields.get("heading")
            prev = self.manager.robots.get(robot)
            if heading is None:
                if prev and prev.request:
                    h = prev.request.heading
                else:
                    obs = self.snapshot.robots.get(robot)
                    h = obs.theta if obs else 0.0
                if frame == "logical":
                    s, _ = self.logical.speed_heading_to_physical(speed, 0.0)
                    speed = s
                heading_phys = h
            elif frame == "logical":
                speed, heading_phys = self.logical.speed_heading_to_physical(speed, float(heading))
            else:
                heading_phys = float(heading)
            extra = {k: v for k, v in fields.items() if k not in ("robot", "speed", "heading", "stop", "frame")}
            ok = self.manager.set_request(robot, Request(speed=speed, heading=heading_phys, stamp=now, stop=stop, extra=extra), source)
            if not ok:
                log.debug("request for an unknown robot: %s", robot)
            return ok
        except Exception as exc:
            log.warning("invalid request for %s: %s", robot, exc)
            return False

    # ------------------------------------------------------------------ go to position
    def make_goal(self, spec: Any, frame: str = "logical", source: str = "") -> Goal:
        """{"x", "y", "heading"?} or [x, y, heading?], in GAMA units (frame='logical') or m / rad."""
        if isinstance(spec, (list, tuple)):
            spec = dict(zip(("x", "y", "heading"), spec))
        if not isinstance(spec, dict) or "x" not in spec or "y" not in spec:
            raise ValueError("goto needs x and y")
        x, y = float(spec["x"]), float(spec["y"])
        h = spec.get("heading")
        if frame == "logical":
            x, y = self.logical.point_to_physical(x, y)
            h = None if h is None else self.logical.heading_to_physical(float(h))
        else:
            h = None if h is None else float(h)
        bounds = self.snapshot.bounds or self.tracker.bounds
        if not self.manager._in_bounds(x, y, bounds):
            raise ValueError(f"target ({x:.2f}, {y:.2f}) m is outside the area")
        return Goal(x=x, y=y, heading=h, source=source)

    def goto(self, robot: str, spec: Any, frame: str = "logical", source: str = "") -> bool:
        """Send one robot to a position; spec None cancels."""
        try:
            goal = None if spec is None else self.make_goal(spec, frame, source)
        except ValueError as exc:
            log.warning("go-to for %s refused: %s", robot, exc)
            return False
        return self.manager.set_goal(robot, goal)

    def place(self, spec: Any, frame: str = "logical", source: str = "") -> List[str]:
        """Place robots one after the other. spec = "home" (configured homes) or {robot: pose}."""
        if spec == "home" or spec is None:
            spec = {r.name: r.home.model_dump() for r in self.cfg.robots if r.home is not None and r.enabled}
            frame = "logical"
            if not spec:
                log.warning("Place robots: no robot has a home position configured")
                return []
        goals = {}
        for name, pose in dict(spec).items():
            try:
                goals[name] = self.make_goal(pose, frame, source)
            except ValueError as exc:
                log.warning("Place %s refused: %s", name, exc)
        return self.manager.place(goals)

    def _job_done(self, robot: str, job) -> None:
        if job.kind == "identify":
            self.assign_tag(robot, int(job.result["tag_id"]))
        elif job.kind == "check":
            log.info("Motion test of %s: %s", robot, "ok" if job.result.get("ok") else "; ".join(job.result.get("problems", [])))
        else:
            self._save_calibration_record(robot, job.describe())
            self._calibration_done(robot, dict(job.result))

    def _calibration_file(self, robot: str) -> Path:
        return self._data_dir() / "calibrations" / f"{robot}.json"

    def _save_calibration_record(self, robot: str, record: Dict[str, Any]) -> None:
        """Keep the measurements of the last calibration so the charts survive a restart."""
        try:
            path = self._calibration_file(robot)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(record), encoding="utf-8")
        except Exception as exc:  # pragma: no cover
            log.warning("Calibration measurements of %s not saved: %s", robot, exc)

    def calibration_details(self, robot: str) -> Optional[Dict[str, Any]]:
        job = self.manager.job_details(robot)  # KeyError for an unknown robot
        if job is not None and job.get("procedure") != "identify":
            return job
        path = self._calibration_file(robot)
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # pragma: no cover
                return None
        return None

    def assign_tag(self, robot: str, tag_id: int) -> None:
        """Give `tag_id` to `robot`; a robot that already had it gets the old tag (swap)."""
        cfg = self.cfg.model_copy(deep=True)
        r = cfg.robot(robot)
        if r is None:
            return
        if tag_id in {t.id for t in cfg.world.tags}:
            raise ValueError(f"tag #{tag_id} is a world tag")
        other = next((o for o in cfg.robots if o.tag_id == tag_id and o.name != robot), None)
        old = r.tag_id
        r.tag_id = -10_000  # temporary, keeps tag ids unique during the swap
        if other is not None:
            other.tag_id = old if old != tag_id else min([x.tag_id for x in cfg.robots] + [0]) - 1
            log.warning("Tag #%d taken from %s (given to %s), %s gets #%d", tag_id, other.name, robot, other.name, other.tag_id)
        r.tag_id = tag_id
        cfg = AppConfig.model_validate(cfg.model_dump())
        log.info("Robot %s assigned to tag #%d", robot, tag_id)
        self.apply_config(cfg)
        if self.config_path:
            self.save()

    def _calibration_done(self, robot: str, result: Dict[str, Any]) -> None:
        cfg = self.cfg.model_copy(deep=True)
        r = cfg.robot(robot)
        if r is None:
            return
        r.calibration = apply_result(r.calibration, result)
        log.info("Calibration of %s applied: %s", robot, result)
        self.apply_config(cfg)
        if self.config_path:
            self.save()

    # ================================================================== publication
    def robot_json(self, name: str, snap: WorldSnapshot, now: float) -> Dict[str, Any]:
        o = snap.robots[name]
        return {
            "name": name,
            "tag_id": o.tag_id,
            "visible": o.visible,
            "ever_seen": o.ever_seen,
            "age": (now - o.last_seen) if o.ever_seen else None,
            "observation_source": o.observation_source if o.visible else None,
            "decode_age": o.decode_age + max(0.0, now - o.last_seen) if o.ever_seen else None,
            "x": o.x, "y": o.y, "theta": o.theta,
            "vx": o.vx, "vy": o.vy, "omega": o.omega, "speed": o.speed,
            "logical": self.logical.pose_to_logical(o.x, o.y, o.theta, o.vx, o.vy),
            "goal": self._goal_json(name),
        }

    def _goal_json(self, name: str) -> Optional[Dict[str, Any]]:
        rt = self.manager.robots.get(name)
        if rt is None or rt.goal is None:
            return None
        g = rt.goal.describe()
        lx, ly = self.logical.point_to_logical(g["x"], g["y"])
        g["logical"] = {"x": lx, "y": ly,
                        "heading": None if g["heading"] is None else self.logical.heading_to_logical(g["heading"])}
        return g

    def world_json(self, snap: Optional[WorldSnapshot] = None) -> Dict[str, Any]:
        snap = snap or self.snapshot
        now = time.time()
        H = snap.H
        HL = (self.logical.M @ H) if H is not None else None
        return {
            "stamp": now,
            "frame_stamp": snap.stamp,
            "valid": H is not None,
            "frame_id": self.cfg.ros.frame_id,
            "fps": snap.fps,
            "image_size": list(snap.image_size),
            "homography": H.tolist() if H is not None else None,
            "homography_logical": HL.tolist() if HL is not None else None,
            "physical_to_logical": self.logical.matrix(),
            "reprojection_error": snap.reprojection_error,
            "homography_age": (now - snap.homography_stamp) if H is not None else None,
            "homography_locked": snap.homography_locked,
            "camera_moved_age": (now - snap.camera_moved_at) if snap.camera_moved_at else None,
            "camera": snap.camera.as_dict() if snap.camera else None,
            "world_tags_expected": [t.id for t in self.cfg.world.tags],
            "world_tags_visible": snap.world_tags_visible,
            "unknown_tags": snap.unknown_tags,
            "bounds": [list(p) for p in snap.bounds],
            "bounds_logical": self.logical.physical_polygon_to_logical(snap.bounds),
            "logical": {"width": self.cfg.logical.width, "height": self.cfg.logical.height,
                        "origin": self.cfg.logical.origin, "heading_unit": self.cfg.logical.heading_unit},
            "robots": {n: self.robot_json(n, snap, now) for n in snap.robots},
        }

    def unit_problem(self, u: CameraUnit) -> Optional[str]:
        if u.error:
            return u.error
        src = u.source
        if src is None:
            return "camera closed"
        reason = src.status_error()
        if reason:
            return reason
        if time.time() - u.last_frame_time > 3.0:
            return "no frame for more than 3 s"
        return None

    def camera_problem(self) -> Optional[str]:
        problems = [(u.name, self.unit_problem(u)) for u in self.units.values()]
        problems = [(n, p) for n, p in problems if p]
        if not problems:
            return None
        if len(self.units) == 1:
            return problems[0][1]
        return "; ".join(f"{n}: {p}" for n, p in problems)

    def checks_result(self) -> Dict[str, Any]:
        """Setup checks of every camera (prefixed with its name when there are several)."""
        units = list(self.units.values())
        if len(units) == 1:
            return units[0].checks.result
        rank = {"ok": 0, "unknown": 0, "warn": 1, "bad": 2}
        checks, overall = [], "unknown"
        for u in units:
            r = u.checks.result
            for c in r["checks"]:
                checks.append({**c, "id": f"{u.name}.{c['id']}", "label": f"{u.name}: {c['label']}", "camera": u.name})
            if r["overall"] != "unknown" and (overall == "unknown" or rank[r["overall"]] > rank[overall]):
                overall = r["overall"]
        return {"overall": overall, "checks": checks, "stamp": max((u.checks.result["stamp"] for u in units), default=0.0)}

    def cameras_status(self) -> List[Dict[str, Any]]:
        out = []
        for u in self.units.values():
            snap = u.snapshot
            out.append({
                "name": u.name, "source": u.cfg.source, "error": self.unit_problem(u), "fps": u.fps,
                "homography_valid": snap.H is not None, "reprojection_error": snap.reprojection_error,
                "world_tags_visible": snap.world_tags_visible,
                "camera": snap.camera.as_dict() if snap.camera else None,
                "robots_visible": [n for n, o in snap.robots.items() if o.visible],
                "tags_visible": sorted({d.id for d in snap.detections}),
                "image_size": list(snap.image_size), "info": u.source.info() if u.source else {},
                "vision": u.detector.report,
                "detector_backend": u.detector.backend,
                "processed_size": [u.frame.shape[1], u.frame.shape[0]] if u.frame is not None else None,
                "checks": u.checks.result,
                "performance": u.performance.describe(),
                "corner_reads": u.performance.describe_corners(t.id for t in self.cfg.world.tags),
            })
        return out

    def health(self) -> Dict[str, Any]:
        snap = self.snapshot
        ctrl = self.manager.describe()
        problem = self.camera_problem()
        return {
            "stamp": time.time(),
            "uptime": time.time() - self.started_at,
            "bus": self.bus.kind,
            "camera_ok": problem is None,
            "camera_error": problem,
            "fps": snap.fps,
            "homography_valid": snap.H is not None,
            "setup_checks": self.checks_result()["overall"],
            "estop": ctrl["estop"],
            "robots": {n: {"status": r["status"], "visible": snap.robots[n].visible if n in snap.robots else False}
                       for n, r in ctrl["robots"].items()},
        }

    def _publish_loop(self) -> None:
        rate = _Rate(self.cfg.ros.publish_rate)
        last_status = 0.0
        while self._running:
            try:
                snap = self.snapshot
                state = self.world_json(snap)
                H = snap.H
                self.bus.publish_world(state, H, (self.logical.M @ H) if H is not None else None, snap.bounds)
                for name, rs in state["robots"].items():
                    if rs["ever_seen"]:
                        self.bus.publish_robot(name, rs)
                now = time.time()
                if now - last_status > 1.0:
                    last_status = now
                    self.bus.publish_status(self.health())
                if now - self._discovery_t > 1.0:
                    self.discovery_tick(now)
            except Exception:  # pragma: no cover
                log.exception("publication")
            rate.period = 1.0 / self.cfg.ros.publish_rate
            rate.sleep()

    # ================================================================== host
    def host_info(self) -> Dict[str, Any]:
        """The machine running the middleware, so the commands shown in the interface default to it."""
        import platform
        import sys

        osname = {"Windows": "windows", "Darwin": "macos"}.get(platform.system(), "linux")
        prefix = Path(sys.prefix)
        pixi = next((p.parent for p in [prefix, *prefix.parents] if p.name == ".pixi"), None)
        prefixes = [p for p in os.environ.get("AMENT_PREFIX_PATH", "").split(os.pathsep) if p]
        return {
            "os": osname,
            "ros_distro": os.environ.get("ROS_DISTRO"),
            "ros_prefix": prefixes[-1] if prefixes else None,  # the underlay: /opt/ros/jazzy, C:\dev\ros2_jazzy…
            "python": sys.executable,
            "venv": sys.prefix if sys.prefix != getattr(sys, "base_prefix", sys.prefix) and not pixi else None,
            "pixi": str(pixi) if pixi else None,  # pixi workspace (ROS 2 from RoboStack) holding this Python
            "cwd": str(Path.cwd()),
            "mw_dir": str(Path(__file__).resolve().parent.parent),  # where `python -m tango_mw` finds this code
        }

    def check_firewall(self) -> Optional[Dict[str, Any]]:
        """Windows: may this Python receive from the network it is on? A rule made by clicking through the
        firewall prompt often covers Public networks only, while the lab Wi-Fi is Private (or the reverse):
        the phone and the robots' ROS 2 traffic are then dropped without a word. None elsewhere."""
        import platform
        import subprocess
        import sys

        if platform.system() != "Windows":
            return None
        exe = sys.executable.replace("'", "''")
        script = (
            "$cats=@(Get-NetConnectionProfile | ForEach-Object { $_.NetworkCategory.ToString() });"
            "$prof=@(Get-NetFirewallProfile | ForEach-Object { @{name=$_.Name; enabled=[bool]$_.Enabled; inbound=$_.DefaultInboundAction.ToString()} });"
            f"$rules=@(Get-NetFirewallApplicationFilter | Where-Object {{ $_.Program -ieq '{exe}' }} | Get-NetFirewallRule |"
            " Where-Object { $_.Enabled -eq 'True' -and $_.Direction -eq 'Inbound' } |"
            " ForEach-Object { @{action=$_.Action.ToString(); profile=$_.Profile.ToString()} });"
            "@{categories=$cats; profiles=$prof; rules=$rules} | ConvertTo-Json -Compress -Depth 4"
        )
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                 capture_output=True, text=True, timeout=30,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            data = json.loads(out or "{}")
        except Exception as exc:
            return {"ok": None, "error": repr(exc)}
        as_list = lambda v: v if isinstance(v, list) else ([v] if v else [])
        cats = [{"DomainAuthenticated": "Domain"}.get(c, c) for c in as_list(data.get("categories"))]
        profiles = {p["name"]: p for p in as_list(data.get("profiles"))}
        rules = as_list(data.get("rules"))
        covers = lambda r, c: r["profile"] == "Any" or c in [x.strip() for x in r["profile"].split(",")]
        blocked = []
        for c in cats:
            p = profiles.get(c, {})
            if p and not p.get("enabled"):
                continue  # firewall off for this kind of network
            block = any(r["action"] == "Block" and covers(r, c) for r in rules)  # a Block rule wins
            allow = any(r["action"] == "Allow" and covers(r, c) for r in rules) or p.get("inbound") == "Allow"
            if block or not allow:
                blocked.append(c)
        allowed = sorted({x.strip() for r in rules if r["action"] == "Allow" for x in r["profile"].split(",")})
        res = {"ok": not blocked, "python": sys.executable, "categories": cats, "blocked": blocked, "allowed": allowed}
        if blocked:
            res["message"] = (f"The Windows firewall drops what the phone and the robots send to this Python on your "
                              f"{' and '.join(blocked)} network" + (f" (it is allowed on {', '.join(allowed)} only)" if allowed else "") + ".")
            log.warning("%s Python: %s", res["message"], sys.executable)
        return res

    # ================================================================== ROS discovery
    def discovery_tick(self, now: Optional[float] = None) -> Dict[str, Any]:
        """Look at the ROS graph again (about once a second, from the publication loop)."""
        self._discovery_t = time.time() if now is None else now
        endpoints = None
        if self.cfg.ros.discovery:
            try:
                endpoints = self.bus.graph_endpoints([r.output.topic.replace("{name}", r.name) for r in self.cfg.robots])
                self.discovery.error = None
            except Exception as exc:  # the graph API may fail while a node comes or goes
                self.discovery.error = repr(exc)
                return self.discovery.snapshot
        for level, msg in self.discovery.update(endpoints, self.cfg, self._discovery_t):
            getattr(log, level)("ROS: %s", msg)
        # 'auto' outputs follow the driver; a driver that left keeps its last output (sticky)
        auto = dict(self._auto)
        for row in self.discovery.snapshot.get("robots", []):
            if row.get("auto"):
                auto[row["name"]] = row["auto"]
        if auto != self._auto:
            for n, out in auto.items():
                if self._auto.get(n) != out:
                    log.info("%s: commands go to %s on %s (found on ROS)", n, out["type"], out["topic"].replace("{name}", n))
            self._auto = auto
            self._apply_effective()
        return self.discovery.snapshot

    def _apply_effective(self) -> None:
        eff = self.eff = effective_config(self.cfg, self._auto)
        with self._src_lock:
            for u in self.units.values():
                if isinstance(u.source, SyntheticSource):
                    u.source.app_cfg = eff
            if self.sim is not None:
                self.sim.app_cfg = eff
                self.sim.sync_robots(eff.robots)
        self.manager.set_config(eff)
        self.bus.cfg = eff
        self.bus.sync_robots(eff.robots)

    def _change_config(self, edit) -> None:
        cfg = self.cfg.model_copy(deep=True)
        edit(cfg)
        cfg = AppConfig.model_validate(cfg.model_dump())
        self.apply_config(cfg)
        if self.config_path:
            self.save()
        self.discovery_tick()

    def adopt_robot(self, name: str, output: Optional[Dict[str, str]] = None) -> RobotConfig:
        """Create a robot from a driver found on ROS, its output on 'auto' (it follows the driver).
        Its tag stays unassigned: Identify finds it."""
        if self.cfg.robot(name) is not None:
            raise ValueError(f"{name} is already configured")
        row = self.discovery.suggestion(name)
        found = (row or {}).get("suggestion")
        if not output and not found:
            raise ValueError(f"no driver named {name} found on ROS")
        if found:
            self._auto[name] = found
        template = self.cfg.robots[0] if self.cfg.robots else None

        def edit(cfg: AppConfig) -> None:
            tag = min([r.tag_id for r in cfg.robots] + [0]) - 1
            cfg.robots.append(RobotConfig(
                name=name, tag_id=tag,
                controller=template.controller if template else "heading_pid",
                controller_params=dict(template.controller_params) if template else {},
                output=output or {"type": "auto"}))
            if name in cfg.ros.discovery_ignore:
                cfg.ros.discovery_ignore.remove(name)

        self._change_config(edit)
        log.info("Robot %s added from ROS (%s on %s)", name, *(lambda o: (o["type"], o["topic"]))(output or found))
        return self.cfg.robot(name)

    def fix_robot_output(self, name: str) -> Dict[str, str]:
        """Let a robot follow what its driver listens to: its output goes to 'auto'."""
        if self.cfg.robot(name) is None:
            raise ValueError(f"unknown robot {name}")
        row = self.discovery.suggestion(name)
        if not row or not row.get("suggestion"):
            raise ValueError(f"nothing to fix for {name}: its driver was not found on ROS")
        out = row["suggestion"]
        self._auto[name] = out

        def edit(cfg: AppConfig) -> None:
            cfg.robot(name).output.type = "auto"

        self._change_config(edit)
        log.info("Robot %s now follows its driver: %s on %s", name, out["type"], out["topic"])
        return out

    def ignore_on_ros(self, name: str, ignore: bool = True) -> None:
        def edit(cfg: AppConfig) -> None:
            lst = cfg.ros.discovery_ignore
            if ignore and name not in lst:
                lst.append(name)
            if not ignore and name in lst:
                lst.remove(name)

        self._change_config(edit)

    # ================================================================== robot after robot
    def start_sequence(self, kind: str, robots: Optional[List[str]] = None) -> Dict[str, Any]:
        """Run 'identify' (check or fix every robot <-> tag pairing) or 'check' (motion test) on each
        robot in turn, in the background. Progress and results: `self.sequence` (in the status)."""
        if kind not in ("identify", "check"):
            raise ValueError("kind must be identify or check")
        if self.sequence.get("status") == "running":
            raise RuntimeError("a sequence is already running")
        names = robots or [r.name for r in self.cfg.robots if r.enabled]
        for n in names:
            if self.cfg.robot(n) is None:
                raise ValueError(f"unknown robot {n}")
        if not names:
            raise ValueError("no robot to test")
        seq = {"kind": kind, "status": "running", "robots": names, "current": None, "results": {},
               "started": time.time(), "id": int(time.time() * 1000)}
        self.sequence = self.sequences[kind] = seq
        threading.Thread(target=self._run_sequence, args=(seq,), name="sequence", daemon=True).start()
        return seq

    def cancel_sequence(self) -> None:
        seq = self.sequence
        if seq.get("status") == "running":
            seq["status"] = "cancelled"
            if seq.get("current"):
                self.manager.cancel_calibration(seq["current"])

    def _run_sequence(self, seq: Dict[str, Any]) -> None:
        for name in seq["robots"]:
            if seq["status"] != "running":
                break
            seq["current"] = name
            before = self.cfg.robot(name).tag_id if self.cfg.robot(name) else None
            row: Dict[str, Any] = {"status": "running", "tag_before": before}
            seq["results"][name] = row
            try:
                job = (self.manager.start_identify(name, {}) if seq["kind"] == "identify"
                       else self.manager.start_check(name, {}))
            except Exception as exc:
                row.update(status="failed", error=str(exc))
                continue
            deadline = time.time() + 30
            while job.status == "running" and time.time() < deadline and seq["status"] == "running":
                time.sleep(0.1)
            if job.status == "running":
                job.cancel()
            time.sleep(0.3)  # let _job_done assign the tag
            d = job.describe()
            row.update(status=d["status"], error=d["error"], result=d["result"], log=d["log"])
            if seq["kind"] == "identify":
                after = self.cfg.robot(name).tag_id if self.cfg.robot(name) else None
                row["tag_after"] = after
                row["verdict"] = ("failed" if d["status"] != "done" else
                                  "confirmed" if after == before else "assigned" if before is None or before < 0 else "changed")
            else:
                row["verdict"] = "ok" if d["status"] == "done" and d["result"].get("ok") else "problem" if d["status"] == "done" else "failed"
            time.sleep(0.5)
        if seq["status"] == "running":
            seq["status"] = "done"
        seq["current"] = None
        seq["ended"] = time.time()
        bad = [n for n, r in seq["results"].items() if r.get("verdict") in ("failed", "problem")]
        log.info("%s finished: %s", "Pairing check" if seq["kind"] == "identify" else "Motion test",
                 "all good" if not bad else "to look at: " + ", ".join(bad))

    # ================================================================== config
    def _data_dir(self) -> Path:
        return self.config_path.parent if self.config_path else self.base_dir / "config"

    def apply_config(self, new: AppConfig) -> None:
        old = self.cfg
        vision_changed = (old.camera != new.camera or old.cameras != new.cameras or old.detector != new.detector
                          or old.world != new.world or old.robots != new.robots)
        if vision_changed:
            self.trials.cancel("camera, recognition or installation settings changed")
            self.performance.reset([r.name for r in new.robots if r.enabled])
            for unit in self.units.values():
                unit.performance.reset()
        self._ensure_pairing_code(new, persist=False)
        self.cfg = new
        self._auto = {k: v for k, v in self._auto.items() if new.robot(k) is not None}
        eff = self.eff = effective_config(new, self._auto)
        with self._src_lock:
            if old.world != new.world or old.detector.family != new.detector.family:
                # the simulated field changed: rebuild the simulated world and its camera views
                if self.sim is not None:
                    self.sim = None
                    for u in self.units.values():
                        if isinstance(u.source, SyntheticSource):
                            u.close_source()
            self._sync_units(new)
            for u in self.units.values():
                if (old.detector != new.detector
                        or {r.tag_id for r in old.robots} != {r.tag_id for r in new.robots}
                        or {t.id for t in old.world.tags} != {t.id for t in new.world.tags}):
                    u.detector = VisionPipeline(new.detector, [r.tag_id for r in new.robots],
                                               [t.id for t in new.world.tags])
                    u.checks.reset()
                if old.world != new.world:
                    u.tracker.set_world(new.world, u.cfg)
                u.tracker.set_robots(new.robots)
                if isinstance(u.source, SyntheticSource):
                    u.source.app_cfg = eff
            if self.sim is not None:
                self.sim.app_cfg = eff
                self.sim.sync_robots(eff.robots)
            if self.mobile is not None:
                if not any(c.is_mobile for c in new.all_cameras()):
                    self.mobile.stop()
                    self.mobile = None
                else:
                    try:
                        self.mobile.update_config(new)
                    except Exception as exc:
                        log.error("Phone receiver: %s", exc)
                        self.mobile = None
                        for u in self.units.values():
                            if u.cfg.is_mobile:
                                u.close_source()
                                u.next_open = time.time() + 2.0
        self.logical = LogicalFrame(new.logical, new.world)
        if old.plugins.dirs != new.plugins.dirs:
            self.registry.set_dirs(new.plugins.dirs)
        self.manager.set_config(eff)
        ros_keys = ("bus", "node_name", "namespace", "domain_id", "qos_depth", "publish_per_robot_topics")
        if any(getattr(old.ros, k) != getattr(new.ros, k) for k in ros_keys):
            log.info("ROS configuration changed: restarting the bus")
            self.bus.stop()
            self._start_bus()
        else:
            self.bus.cfg = eff
            self.bus.sync_robots(eff.robots)
        self._dirty = True

    def save(self, path: Optional[Path] = None) -> Path:
        path = Path(path or self.config_path or (self.base_dir / "config" / "config.yaml"))
        save_config(self.cfg, path)
        self.projects.save_active(self.cfg)
        self.config_path = path
        self._dirty = False
        log.info("Configuration saved to %s", path)
        return path

    def _persist_pairing_code(self) -> None:
        """Write only the pairing code to the YAML (the code must survive restarts, otherwise
        paired phones are lost; command line overrides such as --camera must not be saved)."""
        if not (self.config_path and self.config_path.exists()):
            return
        try:
            on_disk = load_config(self.config_path)
            on_disk.camera.mobile.pairing_code = self.cfg.camera.mobile.pairing_code
            save_config(on_disk, self.config_path)
        except Exception as exc:  # pragma: no cover
            log.warning("Pairing code not saved: %s", exc)

    def new_pairing_code(self) -> str:
        """Generate a new phone pairing code (connected phones must pair again) and save it."""
        cfg = self.cfg.model_copy(deep=True)
        cfg.camera.mobile.pairing_code = new_pairing_code()
        self.apply_config(cfg)
        if self.config_path:
            self.save()
        log.info("New phone pairing code: %s", cfg.camera.mobile.pairing_code)
        return cfg.camera.mobile.pairing_code

    def crop_to_field(self, camera: Optional[str] = None, margin: float = 0.08) -> List[float]:
        """Crop that keeps the field plus a margin (fraction of the field's size in the image), from
        the current homography. Raises ValueError when the field is not located in this camera."""
        u = self.unit(camera)
        snap = u.snapshot if u else None
        if u is None or snap is None or snap.H is None or len(snap.bounds) < 3 or not u.full_size:
            raise ValueError("the field is not located in this camera yet: it needs at least 4 boundary tags in view")
        w, h = u.full_size
        pts = apply_h(np.linalg.inv(snap.H), np.array(snap.bounds, dtype=np.float64))
        x0, y0 = pts.min(axis=0)
        x1, y1 = pts.max(axis=0)
        mx, my = (x1 - x0) * margin, (y1 - y0) * margin
        c = [max(0.0, (x0 - mx) / w), max(0.0, (y0 - my) / h), min(1.0, (x1 + mx) / w), min(1.0, (y1 + my) / h)]
        c = [round(v, 4) for v in c]
        if c[2] - c[0] < 0.05 or c[3] - c[1] < 0.05:
            raise ValueError("the field looks too small in the image to crop to it")
        return c

    def relock_homography(self) -> None:
        for u in self.units.values():
            u.tracker.relock()

    # ================================================================== UI helpers
    def status(self) -> Dict[str, Any]:
        presence = {}
        for r in self.eff.robots:
            try:
                presence[r.name] = self.bus.robot_presence(r)
            except Exception as exc:
                presence[r.name] = {"known": False, "error": repr(exc)}
        info = {}
        with self._src_lock:
            if self.source is not None:
                info = self.source.info()
        heights = self.tag_heights_measured()
        return {
            "health": self.health(),
            "world": self.world_json(),
            "control": self.manager.describe(),
            "presence": presence,
            "discovery": self.discovery.snapshot,
            "sequence": self.sequence,
            "host": self._host,
            "sequences": self.sequences,
            "outputs": {r.name: r.output.model_dump() for r in self.eff.robots},  # 'auto' resolved
            "ros_domain_id": self.cfg.ros.domain_id if self.cfg.ros.domain_id is not None else int(os.environ.get("ROS_DOMAIN_ID") or 0),
            "gama": {
                "publishers_on_requests": self.bus.requests_publishers(),
                "last_request_age": (time.time() - self.last_bus_request_time) if self.last_bus_request_time else None,
            },
            "bus": {"kind": self.bus.kind, "errors": dict(self.bus.errors), "error": self.bus_error},
            "camera": {"error": self.camera_problem(), "info": info, "source": self.cfg.camera.source},
            "cameras": self.cameras_status(),
            "performance": self.performance.describe(),
            "project_id": self.projects.active_id,
            "fusion": {n: {"cameras": f.cameras, "method": f.method, "tag_height_measured": heights.get(n)}
                       for n, f in self.fusion.items()},
            "mobile": self.mobile.describe() if self.mobile else None,
            "checks": self.checks_result(),
            "registry_errors": dict(self.registry.errors),
            "config_dirty": self._dirty,
            "config_path": str(self.config_path) if self.config_path else None,
        }

    def annotated_jpeg(self, quality: Optional[int] = None, camera: Optional[str] = None,
                       raw: bool = False) -> Optional[bytes]:
        u = self.unit(camera)
        if u is None or u.frame is None:
            return None
        frame, own = u.frame, u.snapshot
        if raw:
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, int(quality or self.cfg.web.jpeg_quality)])
            return buf.tobytes() if ok else None
        # this camera's tags and homography; the robots as fused from every camera
        snap = WorldSnapshot(stamp=own.stamp, H=own.H, reprojection_error=own.reprojection_error, bounds=own.bounds,
                             detections=own.detections, held=own.held, fps=u.fps, robots=self.snapshot.robots)
        img = frame.copy()
        sh = np.array(u.crop_offset, dtype=np.float64)  # full-image pixels -> shown (cropped) pixels
        world_ids = {t.id for t in self.cfg.world.tags}
        robot_ids = {r.tag_id: r.name for r in self.cfg.robots}
        thick = max(1, img.shape[1] // 600)
        for d in snap.detections:
            color = (0, 200, 0) if d.id in world_ids else (255, 140, 0) if d.id in robot_ids else (0, 0, 255)
            cv2.polylines(img, [(d.corners - sh).astype(np.int32)], True, color, thick, cv2.LINE_AA)
            c = (d.center - sh).astype(int)
            label = robot_ids.get(d.id, str(d.id))
            cv2.putText(img, label, (c[0] + 6, c[1] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45 * thick, color, thick, cv2.LINE_AA)
        for d in snap.held:  # boundary tags not decoded in this frame, kept at their last place: dashed
            pts = (d.corners - sh)
            for k in range(4):
                p0, p1 = pts[k], pts[(k + 1) % 4]
                for f in np.arange(0.0, 1.0, 0.25):
                    q0, q1 = p0 + (p1 - p0) * f, p0 + (p1 - p0) * min(1.0, f + 0.125)
                    cv2.line(img, tuple(int(v) for v in q0), tuple(int(v) for v in q1), (0, 200, 0), thick, cv2.LINE_AA)
        if snap.H is not None:
            Hi = np.linalg.inv(snap.H)
            if len(snap.bounds) >= 3:
                pts = (apply_h(Hi, np.array(snap.bounds)) - sh).astype(np.int32)
                cv2.polylines(img, [pts], True, (0, 220, 220), thick, cv2.LINE_AA)
            # logical grid (10 divisions)
            L = self.logical
            for i in range(1, 10):
                for a, b in (((L.cfg.width * i / 10, 0), (L.cfg.width * i / 10, L.cfg.height)),
                             ((0, L.cfg.height * i / 10), (L.cfg.width, L.cfg.height * i / 10))):
                    pa, pb = L.point_to_physical(*a), L.point_to_physical(*b)
                    q = (apply_h(Hi, np.array([pa, pb])) - sh).astype(int)
                    cv2.line(img, tuple(q[0]), tuple(q[1]), (200, 200, 120), 1, cv2.LINE_AA)
            for name, o in snap.robots.items():
                if not o.visible:
                    continue
                L_arrow = 0.08
                p = (apply_h(Hi, np.array([[o.x, o.y], [o.x + L_arrow * math.cos(o.theta), o.y + L_arrow * math.sin(o.theta)]])) - sh).astype(int)
                cv2.arrowedLine(img, tuple(p[0]), tuple(p[1]), (255, 0, 255), thick + 1, cv2.LINE_AA, tipLength=0.3)
                rt = self.manager.robots.get(name)
                if rt and rt.request and rt.status == "active":
                    h = rt.request.heading
                    q = (apply_h(Hi, np.array([[o.x, o.y], [o.x + L_arrow * math.cos(h), o.y + L_arrow * math.sin(h)]])) - sh).astype(int)
                    cv2.arrowedLine(img, tuple(q[0]), tuple(q[1]), (0, 255, 255), thick, cv2.LINE_AA, tipLength=0.3)
        txt = (f"{u.name}  " if len(self.units) > 1 else "") + f"{snap.fps:4.1f} fps  H:{'ok' if snap.H is not None else '--'}"
        if snap.reprojection_error is not None:
            txt += f" err {snap.reprojection_error * 1000:.1f}mm"
        if self.manager.estop:
            txt += "  EMERGENCY STOP"
        (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
        cv2.rectangle(img, (4, 4), (16 + tw, 14 + th), (30, 30, 30), -1)  # readable on any background
        cv2.putText(img, txt, (10, 9 + th), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(quality or self.cfg.web.jpeg_quality)])
        return buf.tobytes() if ok else None
