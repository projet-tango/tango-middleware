"""Automatic per-robot calibration procedures driven by camera tracking.

Each procedure sends raw open-loop commands to one robot, records its tag
trajectory, and fits the parameters of the robot model:

* ``wheels``         : 'wheels' outputs only: each wheel alone, to find a wheel wired backwards
                       (invert_left / invert_right) and the left/right imbalance (right_wheel_scale).
* ``heading_offset`` : angle between the tag "up" direction and the direction of travel.
* ``linear``         : raw-command -> speed gain + deadband (forward/backward runs),
                       plus straight-line angular drift.
* ``angular``        : raw-command -> rotation-rate gain + deadband (spins both ways).
                       For differential 'wheels' outputs this yields the effective wheel base and the
                       dead zone of turning in place (wheel_turn_deadband).
* ``full``           : all of the above, in that order ('wheels' first, for a 'wheels' output).

Runs alternate directions so the robot ends roughly where it started.
"""
from __future__ import annotations

import datetime as _dt
import math
from typing import Any, Dict, Generator, List, Optional, Tuple

import numpy as np

from ..config import CalibrationData, RobotConfig
from ..frames import wrap_angle
from ..vision.tracker import RobotObservation
from .robot_model import raw_primitive, raw_stop

PROCEDURES = {
    "wheels": "'wheels' output: direction of each wheel + left/right imbalance",
    "heading_offset": "Angular offset of the tag (forward/backward)",
    "linear": "Gain + dead zone in linear speed, straight-line drift",
    "angular": "Gain + dead zone in rotation (or wheel base for 'wheels')",
    "full": "All of the above, in order",
}

DEFAULT_OPTIONS: Dict[str, Any] = {
    "forward_raw": 0.2,
    "wheel_raw": 0.3,
    "linear_levels": [0.1, 0.2, 0.3],
    "angular_levels": [0.5, 1.0, 2.0],
    "duration": 1.5,
    "pause": 0.5,
    "settle": 0.3,
    "pause_after": 0.3,  # tag unseen this long: the robot waits (stopped, clock frozen) until it is seen again
    "lost_timeout": 5.0,  # unseen this long: the run fails
}

Sample = Tuple[float, float, float, float]  # t, x, y, tag_theta


def _fit_line(x: List[float], y: List[float]) -> Tuple[float, float]:
    if len(x) == 1:
        return (y[0] / x[0] if abs(x[0]) > 1e-9 else 0.0), 0.0
    a, b = np.polyfit(np.asarray(x), np.asarray(y), 1)
    return float(a), float(b)


def _circular_mean(angles: List[float]) -> float:
    return math.atan2(sum(math.sin(a) for a in angles), sum(math.cos(a) for a in angles))


class CalibrationError(RuntimeError):
    pass


class CalibrationJob:
    kind = "calibration"

    def __init__(self, robot: RobotConfig, procedure: str, options: Optional[Dict[str, Any]] = None):
        if procedure not in PROCEDURES:
            raise ValueError(f"unknown procedure: {procedure}")
        self.robot = robot.name
        self.output_type = robot.output.type
        self.cal = robot.calibration.model_copy()
        self.procedure = procedure
        self.opt = {**DEFAULT_OPTIONS, **(options or {})}
        self.status = "running"
        self.phase = "start"
        self.log: List[str] = []
        self.result: Dict[str, Any] = {}
        # raw measurements per phase, for the charts of the web UI (points, fits, residuals)
        self.data: Dict[str, Any] = {}
        self.track: List[Tuple[float, float]] = []  # tag positions during the run (m), downsampled
        self._track_t = -1.0
        self.started_at = _dt.datetime.now().isoformat(timespec="seconds")
        self.error: Optional[str] = None
        self.now = 0.0
        self.obs: Optional[RobotObservation] = None
        self._gen = self._run()
        self._last_seen = None
        self._clock_off = 0.0  # time spent paused, left out of the procedure's clock
        self._paused_at: Optional[float] = None

    # ------------------------------------------------------------------ driving
    def step(self, now: float, obs: RobotObservation, snap: Any = None) -> Dict[str, Any]:
        """Advance the procedure; returns the raw command to send."""
        if self.status != "running":
            return raw_stop(self.output_type)
        self.obs = obs
        if obs.visible:
            self._last_seen = now
            if now - self._track_t >= 0.1 and len(self.track) < 3000:
                self._track_t = now
                self.track.append((round(float(obs.tag_x), 4), round(float(obs.tag_y), 4)))
        elif self._last_seen is None:
            self._last_seen = now
        lost = now - self._last_seen
        if lost > self.opt["lost_timeout"]:
            self.fail(f"robot tag not seen for {lost:.0f} s: is the robot in the camera view, and the field "
                      "(boundary tags) found?")
            return raw_stop(self.output_type)
        if lost > self.opt["pause_after"]:
            # a short loss of the tag (blur, reflection) pauses the procedure instead of ending it: the robot stops
            # and the procedure's clock stops with it, so its measurements do not count the pause
            if self._paused_at is None:
                self._paused_at = now
                self._say("tag not seen: paused")
            return raw_stop(self.output_type)
        if self._paused_at is not None:
            self._clock_off += now - self._paused_at
            self._paused_at = None
        self.now = now - self._clock_off
        try:
            return next(self._gen)
        except StopIteration:
            self.status = "done"
            self.phase = "done"
            self.result["calibrated_at"] = _dt.datetime.now().isoformat(timespec="seconds")
            self._say("done: " + ", ".join(f"{k}={v:.4g}" for k, v in self.result.items() if isinstance(v, float)))
        except CalibrationError as exc:
            self.fail(str(exc))
        except Exception as exc:  # pragma: no cover
            self.fail(f"internal error: {exc!r}")
        return raw_stop(self.output_type)

    def cancel(self) -> None:
        if self.status == "running":
            self.status = "cancelled"
            self._say("cancelled")

    def fail(self, msg: str) -> None:
        self.status = "failed"
        self.error = msg
        self._say("failed: " + msg)

    def describe(self) -> dict:
        return {
            "robot": self.robot,
            "procedure": self.procedure,
            "status": self.status,
            "phase": self.phase,
            "result": self.result,
            "error": self.error,
            "log": self.log[-20:],
            "started_at": self.started_at,
            "data": self.data,
            "track": self.track,
        }

    def _say(self, msg: str) -> None:
        self.log.append(msg)

    # ------------------------------------------------------------------ primitives
    def _hold(self, raw: Dict[str, Any], duration: float, record: Optional[List[Sample]] = None) -> Generator:
        t0 = None
        while True:
            if t0 is None:
                t0 = self.now
            if record is not None and self.obs is not None and self.obs.visible:
                record.append((self.now - t0, self.obs.tag_x, self.obs.tag_y, self.obs.tag_theta))
            if self.now - t0 >= duration:
                return
            yield raw

    def _pause(self) -> Generator:
        yield from self._hold(raw_stop(self.output_type), self.opt["pause"])

    def _trim(self, rec: List[Sample]) -> List[Sample]:
        out = [s for s in rec if s[0] >= self.opt["settle"]]
        if len(out) < 4:
            raise CalibrationError("not enough measurements (robot not visible or duration too short)")
        return out

    @staticmethod
    def _velocity(rec: List[Sample]) -> Tuple[float, float, float]:
        """(vx, vy, omega) by least squares over a recording."""
        t = np.array([s[0] for s in rec])
        vx = np.polyfit(t, [s[1] for s in rec], 1)[0]
        vy = np.polyfit(t, [s[2] for s in rec], 1)[0]
        th = np.unwrap([s[3] for s in rec])
        w = np.polyfit(t, th, 1)[0]
        return float(vx), float(vy), float(w)

    def _robot_heading(self, tag_theta: float) -> float:
        return wrap_angle(tag_theta + self.cal.heading_offset)

    # ------------------------------------------------------------------ procedures
    def _run(self) -> Generator:
        if self.procedure == "full":
            steps = (["wheels"] if self.output_type == "wheels" else []) + ["heading_offset", "linear", "angular"]
        else:
            steps = [self.procedure]
        yield from self._pause()
        for s in steps:
            yield from getattr(self, "_proc_" + s)()
        yield raw_stop(self.output_type)

    def _proc_wheels(self) -> Generator:
        """Each wheel alone pivots the robot around the other one: a left wheel going forward turns it clockwise
        (omega < 0), a right one counter-clockwise. The sign tells a wheel wired backwards, and the ratio of the
        two rates the imbalance, whatever the gain, the dead zone (same raw command) and the wheel base."""
        self.phase = "wheels"
        if self.output_type != "wheels":
            raise CalibrationError(
                f"the 'wheels' procedure needs a 'wheels' output, and {self.robot}'s commands are {self.output_type}: "
                "its driver takes a body velocity (Twist), so it applies its own wheel model. Run the 'full' procedure, "
                "or start a driver that takes [left, right] (alphabot2_wheels.py)")
        # the command starts at wheel_raw and goes up on its own until both wheels turn the robot: finding
        # the level is the procedure's job, not the user's
        start = min(1.0, max(0.05, float(self.opt["wheel_raw"])))
        ladder = [start] + [u for u in (0.5, 0.75, 1.0) if u > start + 1e-9]
        rates: Dict[str, float] = {}
        for k, u in enumerate(ladder):
            rates, still = {}, None
            for side, expected in (("left", -1.0), ("right", 1.0)):
                measured = []
                for sign in (1.0, -1.0):  # back again, to end where it started
                    rec: List[Sample] = []
                    cmd = raw_primitive(self.output_type, side, sign * u)  # nothing applied yet: the bare wheel
                    yield from self._hold(cmd, self.opt["duration"], rec)
                    yield from self._pause()
                    rec = self._trim(rec)
                    _, _, w = self._velocity(rec)
                    self._say(f"{side} wheel {sign * u:+.3g} -> ω={w:+.3f} rad/s")
                    measured.append(w * sign)
                    if abs(w) < 0.05 and sign > 0:
                        break  # this wheel does not move at this level: no need to try backwards
                w = float(np.mean(measured))
                if abs(w) < 0.05 or len(measured) < 2:
                    still = side
                    break
                if measured[0] * measured[1] < 0:
                    raise CalibrationError(f"the {side} wheel gives inconsistent rotations, check its wiring")
                self.data.setdefault("wheels", {"raw": u, "rates": {}})["rates"][side] = [float(m) for m in measured]
                rates[side] = w * expected  # signed: negative when the wheel is wired backwards
            if still is None:
                self.data["wheels"]["raw"] = u
                break
            if k + 1 < len(ladder):
                self._say(f"{still} wheel: no rotation at {u:.2g}, trying {ladder[k + 1]:.2g}")
            elif not rates:
                raise CalibrationError(
                    f"{self.robot} does not move, even at full power (±1 on each wheel), although its tag is seen. "
                    "The commands do not reach the motors: on the robot, the driver prints 'no command for 0.5 s: "
                    "stopped' after each test when it receives them. If it prints nothing, the messages do not arrive "
                    "(same ROS_DOMAIN_ID? both on the same network?); if it does, the motors get no power (battery, "
                    "power switch, GPIO access from a container)")
            else:
                raise CalibrationError(f"the {still} wheel does not turn the robot even at full power, the other one does: "
                                       "check this motor, its wiring and the battery")
        for side in ("left", "right"):
            inverted = rates[side] < 0
            self.result["invert_" + side] = inverted
            setattr(self.cal, "invert_" + side, inverted)
            if inverted:
                self._say(f"{side} wheel inverted")
        rates = {k: abs(v) for k, v in rates.items()}
        # right_wheel_scale multiplies the right command: a right wheel twice as strong gets half of it
        scale = rates["left"] / rates["right"]
        if not 0.33 < scale < 3.0:
            raise CalibrationError(f"the two wheels differ too much (ratio {scale:.2f}): check the motors and the battery")
        self.result["right_wheel_scale"] = scale
        self.cal.right_wheel_scale = scale
        self._say(f"right_wheel_scale = {scale:.3f}")

    def _proc_heading_offset(self) -> Generator:
        self.phase = "heading_offset"
        u = float(self.opt["forward_raw"])
        estimates = []
        for sign in (1.0, -1.0):
            rec: List[Sample] = []
            yield from self._hold(raw_primitive(self.output_type, "forward", sign * u, self.cal), self.opt["duration"], rec)
            yield from self._pause()
            rec = self._trim(rec)
            dx, dy = rec[-1][1] - rec[0][1], rec[-1][2] - rec[0][2]
            if math.hypot(dx, dy) < 0.03:
                raise CalibrationError(f"the robot did not move (command {sign * u:+.3g}), increase forward_raw")
            motion = math.atan2(dy, dx) if sign > 0 else math.atan2(-dy, -dx)
            estimates.append(wrap_angle(motion - _circular_mean([s[3] for s in rec])))
        off = _circular_mean(estimates)
        self.data["heading_offset"] = {"estimates_deg": [math.degrees(e) for e in estimates], "value_deg": math.degrees(off)}
        self.cal.heading_offset = off
        self.result["heading_offset"] = off
        self._say(f"heading_offset = {math.degrees(off):.1f}°")

    def _proc_linear(self) -> Generator:
        self.phase = "linear"
        us, speeds, drifts = [], [], []
        for u in self.opt["linear_levels"]:
            for sign in (1.0, -1.0):
                rec: List[Sample] = []
                yield from self._hold(raw_primitive(self.output_type, "forward", sign * u, self.cal), self.opt["duration"], rec)
                yield from self._pause()
                rec = self._trim(rec)
                vx, vy, w = self._velocity(rec)
                head = self._robot_heading(_circular_mean([s[3] for s in rec]))
                v = vx * math.cos(head) + vy * math.sin(head)  # signed forward speed
                self._say(f"u={sign * u:+.3g} -> v={v:+.3f} m/s, ω={w:+.3f} rad/s")
                self.data.setdefault("linear", {"points": []})["points"].append(
                    {"u": sign * u, "v": v, "omega": w, "used": abs(v) > 0.01})
                if abs(v) > 0.01:
                    us.append(abs(u))
                    speeds.append(abs(v))
                    drifts.append(w / v)
                    if v * sign < 0:
                        self._say("warning: the robot moves backward for a positive command (invert_linear?)")
        if not us:
            raise CalibrationError("no motion detected, increase linear_levels")
        k, b = _fit_line(us, speeds)
        if k <= 1e-6:
            raise CalibrationError("invalid fit (zero or negative gain)")
        dead = max(0.0, -b / k)
        drift = float(np.median(drifts))
        self.data["linear"].update(fit={"k": float(k), "b": float(b), "deadband": dead},
                                   residuals=[float(sp - (k * uu + b)) for uu, sp in zip(us, speeds)],
                                   drifts=[float(d) for d in drifts])
        if self.output_type == "wheels":
            self.result.update(wheel_gain=1.0 / k, wheel_deadband=dead)
            self.cal.wheel_gain, self.cal.wheel_deadband = 1.0 / k, dead
        else:
            self.result.update(linear_gain=1.0 / k, linear_deadband=dead)
            self.cal.linear_gain, self.cal.linear_deadband = 1.0 / k, dead
        self.result["drift_per_meter"] = drift
        self.cal.drift_per_meter = drift
        self._k_lin = k

    def _proc_angular(self) -> Generator:
        self.phase = "angular"
        us, rates = [], []
        for u in self.opt["angular_levels"]:
            for sign in (1.0, -1.0):
                rec: List[Sample] = []
                yield from self._hold(raw_primitive(self.output_type, "turn", sign * u, self.cal), self.opt["duration"], rec)
                yield from self._pause()
                rec = self._trim(rec)
                _, _, w = self._velocity(rec)
                self._say(f"u={sign * u:+.3g} -> ω={w:+.3f} rad/s")
                self.data.setdefault("angular", {"points": []})["points"].append(
                    {"u": sign * u, "omega": w, "used": abs(w) > 0.05})
                if abs(w) > 0.05:
                    us.append(abs(u))
                    rates.append(abs(w))
                    if w * sign < 0:
                        self._say("warning: rotation reversed (invert_angular?)")
        if not us:
            raise CalibrationError("no rotation detected, increase angular_levels")
        k, b = _fit_line(us, rates)
        if k <= 1e-6:
            raise CalibrationError("invalid fit (zero or negative gain)")
        dead = max(0.0, -b / k)
        self.data["angular"].update(fit={"k": float(k), "b": float(b), "deadband": dead},
                                    residuals=[float(r - (k * uu + b)) for uu, r in zip(us, rates)])
        if self.output_type == "wheels":
            k_lin = getattr(self, "_k_lin", 1.0 / max(self.cal.wheel_gain, 1e-9))
            base = 2.0 * k_lin / k
            self.result.update(wheel_base=base, wheel_turn_deadband=dead)
            self.cal.wheel_base, self.cal.wheel_turn_deadband = base, dead
        else:
            self.result.update(angular_gain=1.0 / k, angular_deadband=dead)
            self.cal.angular_gain, self.cal.angular_deadband = 1.0 / k, dead


def apply_result(cal: CalibrationData, result: Dict[str, Any]) -> CalibrationData:
    data = cal.model_dump()
    data.update({k: v for k, v in result.items() if k in data})
    return CalibrationData.model_validate(data)
