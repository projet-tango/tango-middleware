"""Per-robot calibration model: physical body command -> raw actuator command."""
from __future__ import annotations

import math
from typing import Dict, List, Optional

from ..config import CalibrationData
from .base import BodyCommand


def _map(v: float, gain: float, dead: float, max_raw: float) -> float:
    if abs(v) < 1e-9:
        return 0.0
    raw = math.copysign(dead + gain * abs(v), v)
    return max(-max_raw, min(max_raw, raw))


class RobotModel:
    def __init__(self, cal: CalibrationData, output_type: str):
        self.cal = cal
        self.output_type = output_type

    def to_raw(self, cmd: BodyCommand) -> Dict[str, object]:
        c = self.cal
        v = max(-c.max_linear, min(c.max_linear, cmd.linear))
        vy = max(-c.max_linear, min(c.max_linear, cmd.lateral))
        w = cmd.angular - c.drift_per_meter * v  # cancel straight-line drift
        w = max(-c.max_angular, min(c.max_angular, w))
        if c.invert_linear:
            v, vy = -v, -vy
        if c.invert_angular:
            w = -w
        out: Dict[str, object] = {"body": {"linear": v, "angular": w, "lateral": vy}}
        if self.output_type == "wheels":
            spin = abs(w) * c.wheel_base / 2
            vl, vr = v - spin * math.copysign(1.0, w), v + spin * math.copysign(1.0, w)
            dead = _wheel_deadband(c, abs(v), spin)
            out["wheels"] = _wheel_signs(c, [
                _map(vl, c.wheel_gain, dead, c.max_raw),
                _map(vr, c.wheel_gain * c.right_wheel_scale, dead, c.max_raw),
            ])
        else:
            out["linear"] = _map(v, c.linear_gain, c.linear_deadband, c.max_raw)
            out["lateral"] = _map(vy, c.linear_gain, c.linear_deadband, c.max_raw)
            out["angular"] = _map(w, c.angular_gain, c.angular_deadband, c.max_raw)
        if cmd.extra:
            out["extra"] = cmd.extra
        return out


def _wheel_deadband(c: CalibrationData, straight: float, spin: float) -> float:
    """Turning in place needs more torque than driving straight: blend the two dead zones by how much of the
    motion is rotation (spin = wheel speed due to rotation, straight = common forward speed)."""
    if c.wheel_turn_deadband is None or straight + spin < 1e-9:
        return c.wheel_deadband
    return c.wheel_deadband + (c.wheel_turn_deadband - c.wheel_deadband) * spin / (straight + spin)


def _wheel_signs(c: Optional[CalibrationData], wheels: List[float]) -> List[float]:
    if c is None:
        return wheels
    return [-wheels[0] if c.invert_left else wheels[0], -wheels[1] if c.invert_right else wheels[1]]


def raw_stop(output_type: str) -> Dict[str, object]:
    if output_type == "wheels":
        return {"wheels": [0.0, 0.0], "body": {"linear": 0.0, "angular": 0.0, "lateral": 0.0}}
    return {"linear": 0.0, "angular": 0.0, "lateral": 0.0, "body": {"linear": 0.0, "angular": 0.0, "lateral": 0.0}}


def raw_primitive(output_type: str, kind: str, u: float, cal: Optional[CalibrationData] = None) -> Dict[str, object]:
    """Raw commands used by calibration and identification: 'forward' or 'turn' with raw amplitude u, and for a
    'wheels' output 'left' / 'right' (that wheel alone). With 'cal', a 'wheels' output already applies what is
    known of the wheels (inversion, right/left imbalance), so that 'forward' goes straight."""
    if output_type == "wheels":
        w = {"forward": [u, u], "turn": [-u, u], "left": [u, 0.0], "right": [0.0, u]}[kind]
        if cal is not None:
            w[1] *= cal.right_wheel_scale
        return {"wheels": _wheel_signs(cal, w)}
    if kind == "forward":
        return {"linear": u, "angular": 0.0, "lateral": 0.0}
    return {"linear": 0.0, "angular": u, "lateral": 0.0}
