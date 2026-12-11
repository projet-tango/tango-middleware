"""Per-robot control loop: requests + observations -> controller -> calibration -> raw command."""
from __future__ import annotations

import logging
import math
import threading
import time
import traceback
from typing import Any, Callable, Dict, List, Optional

from ..config import AppConfig, RobotConfig
from ..frames import point_in_polygon, wrap_angle
from ..vision.tracker import RobotObservation, WorldSnapshot
from .base import BodyCommand, Controller, Request, RobotState
from .calibration import CalibrationJob
from .goal import Goal, drive_to
from .registry import ControllerRegistry
from .robot_model import RobotModel, raw_stop

log = logging.getLogger(__name__)

# velocity requests: how hard the measured heading is pulled back to where the asked turn rate leads (1/s)
TURN_TRACKING_GAIN = 2.0


class RobotRuntime:
    def __init__(self, cfg: RobotConfig):
        self.cfg = cfg
        self.controller: Optional[Controller] = None
        self.controller_error: Optional[str] = None
        self.generation = -1
        self.model = RobotModel(cfg.calibration, cfg.output.type)
        self.request: Optional[Request] = None
        self.request_source = ""
        self.job: Optional[CalibrationJob] = None
        self.last_job: Optional[dict] = None
        self.status = "idle"
        self.last_raw: Dict[str, Any] = raw_stop(cfg.output.type)
        self.last_compute = 0.0
        self.active = False  # was driving at the previous step
        self.goal: Optional[Goal] = None  # go-to-position, has priority over GAMA speed requests
        self.turn_ref: Optional[float] = None  # velocity requests: heading the asked turn rate leads to


def _light(job: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Job description without the bulky measurements, for the status polled twice a second."""
    if job is None:
        return None
    return {k: v for k, v in job.items() if k not in ("data", "track")}


class ControlManager:
    def __init__(self, cfg: AppConfig, registry: ControllerRegistry,
                 emit: Callable[[RobotConfig, Dict[str, Any]], None],
                 on_job_done: Callable[[str, Any], None]):
        self.cfg = cfg
        self.registry = registry
        self.emit = emit
        self.on_job_done = on_job_done
        self._lock = threading.RLock()
        self.estop = False
        self.robots: Dict[str, RobotRuntime] = {}
        self.place_queue: List[str] = []  # robots placed one after the other
        self.set_config(cfg)

    # ------------------------------------------------------------------ config
    def set_config(self, cfg: AppConfig) -> None:
        with self._lock:
            self.cfg = cfg
            new: Dict[str, RobotRuntime] = {}
            for r in cfg.robots:
                rt = self.robots.get(r.name)
                if rt is None:
                    rt = RobotRuntime(r)
                else:
                    if (rt.cfg.controller != r.controller or rt.cfg.output.type != r.output.type
                            or (rt.controller is None and rt.cfg.controller_params != r.controller_params)):
                        rt.generation = -1  # force a new controller instance
                    elif rt.controller is not None and rt.cfg.controller_params != r.controller_params:
                        try:
                            rt.controller.configure(r.controller_params)
                        except Exception as exc:
                            rt.controller_error = f"invalid parameters: {exc}"
                    rt.cfg = r
                    rt.model = RobotModel(r.calibration, r.output.type)
                    if rt.controller is not None:
                        rt.controller.calibration = r.calibration
                new[r.name] = rt
            for name, rt in self.robots.items():
                if name not in new and rt.active:
                    self.emit(rt.cfg, raw_stop(rt.cfg.output.type))
            self.robots = new

    def _ensure_controller(self, rt: RobotRuntime) -> None:
        if rt.generation == self.registry.generation and (rt.controller is not None or rt.controller_error):
            return
        rt.generation = self.registry.generation
        try:
            cls = self.registry.get(rt.cfg.controller)
            rt.controller = cls(rt.cfg.name, rt.cfg.controller_params, rt.cfg.calibration)
            rt.controller_error = None
        except Exception as exc:
            rt.controller = None
            rt.controller_error = f"{exc}"
            log.error("Robot %s: controller '%s' unavailable: %s", rt.cfg.name, rt.cfg.controller, exc)

    # ------------------------------------------------------------------ inputs
    def set_request(self, robot: str, req: Request, source: str = "") -> bool:
        with self._lock:
            rt = self.robots.get(robot)
            if rt is None:
                return False
            rt.request = req
            rt.request_source = source
            if req.stop and rt.goal is not None and rt.goal.active:
                self._end_goal(rt, "cancelled", "stop requested")
            return True

    # ------------------------------------------------------------------ go to position
    def set_goal(self, robot: str, goal: Optional[Goal]) -> bool:
        """Send a robot to a position (None cancels). Replaces any queued placement of that robot."""
        with self._lock:
            rt = self.robots.get(robot)
            if rt is None:
                return False
            if robot in self.place_queue:
                self.place_queue.remove(robot)
            if goal is None:
                if rt.goal is not None and rt.goal.active:
                    self._end_goal(rt, "cancelled", "cancelled")
                return True
            rt.goal = goal
            log.info("Robot %s: going to (%.3f, %.3f)%s", robot, goal.x, goal.y,
                     "" if goal.heading is None else f", heading {math.degrees(goal.heading):.0f} deg")
            return True

    def place(self, goals: Dict[str, Goal]) -> List[str]:
        """Place several robots, one after the other (no collisions between moving robots)."""
        with self._lock:
            names = [n for n in goals if n in self.robots]
            for n in names:
                g = goals[n]
                g.status = "queued"
                self.robots[n].goal = g
            self.place_queue = [n for n in self.place_queue if n not in names] + names
            log.info("Placing %d robot(s): %s", len(names), ", ".join(names))
            return names

    def _end_goal(self, rt: RobotRuntime, status: str, message: str = "") -> None:
        rt.goal.status, rt.goal.message = status, message
        rt.goal.ended = time.time()
        log.log(logging.WARNING if status == "failed" else logging.INFO, "Robot %s: go-to %s%s",
                rt.cfg.name, status, f" ({message})" if message else "")

    def _advance_queue(self, now: float) -> None:
        while self.place_queue:
            rt = self.robots.get(self.place_queue[0])
            if rt is None or rt.goal is None or not rt.goal.active:
                self.place_queue.pop(0)
                continue
            if rt.goal.status == "queued":
                rt.goal.status = "moving"
                rt.goal.started = now
            break

    def _step_goal(self, rt: RobotRuntime, now: float, obs: RobotObservation, age: float,
                   snap: WorldSnapshot) -> Dict[str, Any]:
        goal = rt.goal
        if goal.status == "queued":
            return self._stop(rt, "go-to: queued")
        if now - goal.started > self.cfg.goto.timeout:
            self._end_goal(rt, "failed", f"timeout ({self.cfg.goto.timeout:.0f} s)")
            return self._stop(rt, "go-to failed")
        if snap.H is None:
            goal.message = "no homography"
            return self._stop(rt, "go-to: no homography")
        if not obs.visible and age > self.cfg.safety.tag_lost_timeout:
            goal.message = "tag lost"
            return self._stop(rt, "go-to: tag lost")
        state = RobotState(name=rt.cfg.name, x=obs.x, y=obs.y, theta=obs.theta, visible=obs.visible)
        others = [RobotState(name=n, x=o.x, y=o.y, theta=o.theta) for n, o in snap.robots.items()
                  if n != rt.cfg.name and o.visible]
        body = drive_to(goal, state, self.cfg.goto, rt.cfg.calibration.max_linear, others)
        if body is None:
            self._end_goal(rt, "arrived")
            return self._stop(rt, "go-to: arrived")
        rt.active = False  # the controller is not used: reset it when GAMA takes over again
        rt.status = f"go-to: {goal.status}" + (f" ({goal.message})" if goal.message else "")
        return rt.model.to_raw(body)

    def set_estop(self, on: bool) -> None:
        with self._lock:
            if on and not self.estop:
                log.warning("EMERGENCY STOP engaged")
                for rt in self.robots.values():
                    if rt.job:
                        rt.job.cancel()
            self.estop = on

    def start_calibration(self, robot: str, procedure: str, options: Optional[dict] = None) -> CalibrationJob:
        with self._lock:
            rt = self.robots.get(robot)
            if rt is None:
                raise KeyError(robot)
            if self.estop:
                raise RuntimeError("emergency stop engaged")
            if rt.job and rt.job.status == "running":
                raise RuntimeError("a calibration is already running")
            rt.job = CalibrationJob(rt.cfg, procedure, options)
            return rt.job

    def start_identify(self, robot: str, options: Optional[dict] = None):
        from ..deploy import IdentifyJob

        with self._lock:
            rt = self.robots.get(robot)
            if rt is None:
                raise KeyError(robot)
            if self.estop:
                raise RuntimeError("emergency stop engaged")
            busy = [n for n, r in self.robots.items() if r.job and r.job.status == "running"]
            if busy:
                raise RuntimeError(f"a procedure is already running ({', '.join(busy)})")
            rt.job = IdentifyJob(rt.cfg, [t.id for t in self.cfg.world.tags], options)
            return rt.job

    def start_check(self, robot: str, options: Optional[dict] = None):
        """Motion test: a short move forward and a left turn, judged by the camera."""
        from ..deploy import MotionCheckJob

        with self._lock:
            rt = self.robots.get(robot)
            if rt is None:
                raise KeyError(robot)
            if self.estop:
                raise RuntimeError("emergency stop engaged")
            busy = [n for n, r in self.robots.items() if r.job and r.job.status == "running"]
            if busy:
                raise RuntimeError(f"a procedure is already running ({', '.join(busy)})")
            rt.job = MotionCheckJob(rt.cfg, options)
            return rt.job

    def cancel_calibration(self, robot: str) -> None:
        with self._lock:
            rt = self.robots.get(robot)
            if rt and rt.job:
                rt.job.cancel()

    # ------------------------------------------------------------------ loop
    def _in_bounds(self, x: float, y: float, bounds) -> bool:
        if not bounds or len(bounds) < 3:
            return True
        return point_in_polygon(x, y, bounds, self.cfg.safety.bounds_margin)

    def step(self, now: float, snap: WorldSnapshot) -> None:
        with self._lock:
            for rt in self.robots.values():
                if not rt.cfg.enabled:
                    if rt.active:
                        self.emit(rt.cfg, raw_stop(rt.cfg.output.type))
                        rt.active = False
                    rt.status = "disabled"
                    continue
                raw = self._step_robot(rt, now, snap)
                rt.last_raw = raw
                self.emit(rt.cfg, raw)
            self._advance_queue(now)

    def _stop(self, rt: RobotRuntime, why: str) -> Dict[str, Any]:
        rt.status = why
        if rt.active and rt.controller is not None:
            rt.controller.reset()
        rt.active = False
        return raw_stop(rt.cfg.output.type)

    def _step_robot(self, rt: RobotRuntime, now: float, snap: WorldSnapshot) -> Dict[str, Any]:
        safety = self.cfg.safety
        obs: RobotObservation = snap.robots.get(rt.cfg.name) or RobotObservation(rt.cfg.name, rt.cfg.tag_id)
        age = now - obs.last_seen if obs.ever_seen else math.inf
        inside = self._in_bounds(obs.x, obs.y, snap.bounds) if obs.ever_seen else True

        # --- calibration has priority over GAMA requests
        if rt.job is not None:
            job = rt.job
            if self.estop:
                job.cancel()
            elif job.status == "running" and job.kind != "identify" and safety.stop_out_of_bounds and not inside:
                job.fail("robot left the area")
            raw = job.step(now, obs, snap) if job.status == "running" else raw_stop(rt.cfg.output.type)
            if job.status != "running":
                rt.last_job = job.describe()
                rt.job = None
                if job.status == "done":
                    self.on_job_done(rt.cfg.name, job)
            rt.status = f"{ {'identify': 'identification', 'check': 'motion test'}.get(job.kind, 'calibration')} ({job.phase})"
            rt.active = False
            return raw

        if self.estop:
            if rt.goal is not None and rt.goal.active:
                self._end_goal(rt, "cancelled", "emergency stop")
            return self._stop(rt, "emergency stop")
        if rt.goal is not None and rt.goal.active:
            return self._step_goal(rt, now, obs, age, snap)
        req = rt.request
        if req is None:
            return self._stop(rt, "waiting for a request")
        if safety.request_timeout > 0 and now - req.stamp > safety.request_timeout:
            return self._stop(rt, "request expired")
        if req.stop:
            return self._stop(rt, "stop requested")
        if not obs.visible and age > safety.tag_lost_timeout:
            return self._stop(rt, "tag lost")
        if snap.H is None:
            return self._stop(rt, "no homography")
        velocity = req.turn_rate is not None
        if safety.stop_out_of_bounds and not inside:
            # only allow requests heading back towards the inside of the arena
            cx = sum(p[0] for p in snap.bounds) / len(snap.bounds)
            cy = sum(p[1] for p in snap.bounds) / len(snap.bounds)
            going = obs.theta if velocity else req.heading
            if math.cos(going) * (cx - obs.x) + math.sin(going) * (cy - obs.y) <= 0 or req.speed < 0:
                return self._stop(rt, "out of bounds")

        if not rt.active:
            rt.last_compute = now
            rt.turn_ref = None
        dt = max(1e-3, min(0.5, now - rt.last_compute))
        rt.last_compute = now
        if velocity:
            body = self._follow_turn_rate(rt, req, obs, dt)
        else:
            rt.turn_ref = None
            self._ensure_controller(rt)
            if rt.controller is None:
                return self._stop(rt, "controller error")
            if not rt.active:
                rt.controller.reset()
            state = RobotState(name=rt.cfg.name, x=obs.x, y=obs.y, theta=obs.theta, vx=obs.vx, vy=obs.vy,
                               omega=obs.omega, visible=obs.visible, age=age, stamp=obs.last_seen)
            try:
                body = rt.controller.compute(state, req, dt)
            except Exception:
                rt.controller_error = traceback.format_exc(limit=4)
                log.error("Controller %s (%s) raised an exception:\n%s", rt.cfg.controller, rt.cfg.name, rt.controller_error)
                rt.controller = None
                return self._stop(rt, "controller error")
        rt.active = True
        rt.status = "active"
        other = self._too_close_ahead(rt.cfg.name, obs, body.linear, snap)
        if other:
            body.linear = 0.0  # may still turn, or back away
            rt.status = f"keeping its distance from {other}"
        return rt.model.to_raw(body)

    def _follow_turn_rate(self, rt: RobotRuntime, req: Request, obs: RobotObservation, dt: float) -> BodyCommand:
        """Velocity request: the asked speed, and the asked turn rate corrected with the camera heading, so
        that the robot really turns by what was asked (calibration errors, a slipping wheel)."""
        if rt.turn_ref is None or not obs.visible:
            rt.turn_ref = obs.theta
        rt.turn_ref = wrap_angle(rt.turn_ref + req.turn_rate * dt)
        err = wrap_angle(rt.turn_ref - obs.theta)
        if abs(err) > 0.6:  # too far behind (blocked, picked up): follow from where it is
            rt.turn_ref, err = obs.theta, 0.0
        return BodyCommand(linear=req.speed, angular=req.turn_rate + TURN_TRACKING_GAIN * err)

    def _too_close_ahead(self, name: str, obs: RobotObservation, linear: float, snap: WorldSnapshot) -> Optional[str]:
        """Another robot closer than safety.min_distance, within 60 degrees of the way this one is going."""
        d_min = self.cfg.safety.min_distance
        if d_min <= 0 or abs(linear) < 1e-6:
            return None
        way = obs.theta if linear > 0 else obs.theta + math.pi
        for other, o in snap.robots.items():
            if other == name or not o.ever_seen:
                continue
            dx, dy = o.x - obs.x, o.y - obs.y
            d = math.hypot(dx, dy)
            if d < d_min and math.cos(way) * dx + math.sin(way) * dy > 0.5 * d:
                return other
        return None

    # ------------------------------------------------------------------ status
    def describe(self) -> Dict[str, Any]:
        with self._lock:
            out = {}
            for name, rt in self.robots.items():
                req = rt.request
                out[name] = {
                    "status": rt.status,
                    "controller": rt.cfg.controller,
                    "controller_error": rt.controller_error,
                    "controller_debug": (rt.controller.debug() if rt.controller else {}),
                    "request": None if req is None else {"speed": req.speed, "heading": req.heading,
                                                         "stamp": req.stamp, "stop": req.stop, "source": rt.request_source},
                    "command": rt.last_raw,
                    "calibration_job": _light(rt.job.describe() if rt.job else rt.last_job),
                    "goal": rt.goal.describe() if rt.goal else None,
                }
            return {"estop": self.estop, "robots": out, "place_queue": list(self.place_queue)}

    def job_details(self, name: str) -> Optional[Dict[str, Any]]:
        """Full description of the running or last job, measurements included (for the charts)."""
        with self._lock:
            rt = self.robots.get(name)
            if rt is None:
                raise KeyError(name)
            return rt.job.describe() if rt.job else rt.last_job

    def robot_names(self) -> List[str]:
        return list(self.robots)
