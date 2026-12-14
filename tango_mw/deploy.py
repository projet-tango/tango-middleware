"""Fast deployment helpers: scan visible tags, propose the world frame, discover
robots on ROS and identify each robot's tag by making it move.

Nothing here modifies the configuration by itself: helpers return *proposals*
that the UI writes into the editable draft, so the manual path always remains.
"""
from __future__ import annotations

import math
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .config import AppConfig, RobotConfig
from .frames import apply_h, wrap_angle
from .vision.tracker import RobotObservation, WorldSnapshot

# --------------------------------------------------------------------------- scan


def scan_tags(app, duration: float = 1.0, camera: Optional[str] = None) -> Dict[str, Any]:
    """Accumulate detections over `duration` seconds for stable results."""
    stats: Dict[int, Dict[str, Any]] = {}
    frames = 0
    unit = app.unit(camera)
    last_seq = unit.frame_seq
    t_end = time.time() + max(0.1, duration)
    while time.time() < t_end:
        if unit.frame_seq != last_seq:
            last_seq = unit.frame_seq
            snap: WorldSnapshot = unit.snapshot
            frames += 1
            for d in snap.detections:
                if d.source == "klt":
                    continue
                s = stats.setdefault(d.id, {"n": 0, "centers": [], "sides": [], "angles": [], "corners": []})
                s["n"] += 1
                s["corners"].append(np.asarray(d.corners, dtype=np.float64))
                s["centers"].append(d.center)
                s["sides"].append(float(np.mean(np.linalg.norm(np.roll(d.corners, -1, 0) - d.corners, axis=1))))
                v = d.top_mid - d.center
                s["angles"].append(math.atan2(v[1], v[0]))
        time.sleep(0.02)
    cfg: AppConfig = app.cfg
    world_ids = {t.id for t in cfg.world.tags}
    robots = {r.tag_id: r.name for r in cfg.robots}
    snap = unit.snapshot
    H = snap.H
    tags = []
    for tid, s in sorted(stats.items()):
        c = np.mean(s["centers"], axis=0)
        row = {
            "id": tid,
            "seen": s["n"] / max(frames, 1),
            "u": float(c[0]),
            "v": float(c[1]),
            "side_px": float(np.mean(s["sides"])),
            "image_angle": math.degrees(math.atan2(np.mean(np.sin(s["angles"])), np.mean(np.cos(s["angles"])))),
            "corners": np.mean(s["corners"], axis=0).round(3).tolist(),  # averaged: used to estimate the field size
            "role": "world" if tid in world_ids else ("robot" if tid in robots else "unknown"),
            "robot": robots.get(tid),
        }
        if H is not None:
            x, y = apply_h(H, unit.tracker._undistort(np.array([c])))[0]
            row["world"] = [float(x), float(y)]
        tags.append(row)
    return {"frames": frames, "tags": tags, "homography_valid": H is not None, "image_size": list(snap.image_size),
            "camera": unit.name, "crop_offset": list(unit.crop_offset),
            "preview_size": [unit.frame.shape[1], unit.frame.shape[0]] if unit.frame is not None else [0, 0]}


# --------------------------------------------------------------------------- world


def propose_world_corners(tags: List[Dict[str, Any]], width: float, height: float,
                          rotation: int = 0, mirror: bool = False,
                          ids: Optional[List[int]] = None, ordered: bool = False) -> List[Dict[str, Any]]:
    """Pick the 4 tags closest to the image corners and give them world coordinates.

    Assumes the camera looks down with image "up" ~ world +y. `rotation`
    (0/90/180/270) and `mirror` fix other camera mountings.
    """
    cand = [t for t in tags if (ids is None or t["id"] in ids)]
    if ids is None:
        cand = [t for t in cand if t["role"] != "robot"]
    if len(cand) < 4:
        raise ValueError(f"at least 4 non-robot tags must be visible, {len(cand)} found")
    pts = {t["id"]: (t["u"], t["v"]) for t in cand}
    pick = ids if ordered and ids is not None else [
        min(pts, key=lambda i: pts[i][0] + pts[i][1]),   # image top-left
        max(pts, key=lambda i: pts[i][0] - pts[i][1]),   # image top-right
        max(pts, key=lambda i: pts[i][0] + pts[i][1]),   # image bottom-right
        min(pts, key=lambda i: pts[i][0] - pts[i][1]),   # image bottom-left
    ]
    if len(pick) != 4 or len(set(pick)) != 4:
        raise ValueError("cannot identify 4 distinct corners (tags too aligned?)")
    world = [(0.0, height), (width, height), (width, 0.0), (0.0, 0.0)]
    k = (int(rotation) // 90) % 4
    world = world[k:] + world[:k]
    if mirror:
        world = [(width - x, y) for x, y in world]
    return [{"id": i, "x": round(w[0], 6), "y": round(w[1], 6)} for i, w in zip(pick, world)]


def estimate_field(scan: Dict[str, Any], tag_size: float, rotation: int = 0, mirror: bool = False,
                   ids: Optional[List[int]] = None, ordered: bool = False) -> Dict[str, Any]:
    """Width and height of the field from the printed size of the corner tags (no measuring)."""
    from .survey import field_size

    unit = propose_world_corners(scan["tags"], 1.0, 1.0, rotation, mirror, ids, ordered)
    corners_world = {t["id"]: (t["x"], t["y"]) for t in unit}
    obs = {t["id"]: np.asarray(t["corners"]) for t in scan["tags"] if t["id"] in corners_world and t.get("corners")}
    w, h, rms = field_size(obs, tag_size, corners_world)
    return {"width": round(w, 3), "height": round(h, 3), "rms_px": round(rms, 2), "tag_size": tag_size}


def estimate_quadrilateral(scan: Dict[str, Any], tag_size: float,
                           ids: Optional[List[int]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Survey the selected corners in TL, TR, BR, BL order, using the bottom edge as +x."""
    from .survey import survey

    if ids is None:
        ids = [t["id"] for t in propose_world_corners(scan["tags"], 1.0, 1.0)]
    if len(ids) != 4 or len(set(ids)) != 4:
        raise ValueError("Choose four different corner tags")
    observations = {t["id"]: np.asarray(t["corners"]) for t in scan["tags"]
                    if t["id"] in ids and t.get("corners")}
    if len(observations) != 4:
        raise ValueError("Show all four selected corner tags in one camera to estimate this layout")
    result = survey(observations, dict.fromkeys(ids, tag_size), [ids[3], ids[2]])
    tags = [{"id": i, "x": round(result.positions[i][0], 4), "y": round(result.positions[i][1], 4)} for i in ids]
    return tags, {"rms_px": round(result.rms_px, 2), "tag_size": tag_size}


def measure_tags(scan: Dict[str, Any], ids: Optional[List[int]] = None) -> List[Dict[str, Any]]:
    """World positions of scanned tags (needs a valid homography)."""
    if not scan.get("homography_valid"):
        raise ValueError("invalid homography: configure at least 4 world tags first")
    out = []
    for t in scan["tags"]:
        if "world" not in t:
            continue
        if ids is not None and t["id"] not in ids:
            continue
        if ids is None and t["role"] != "unknown":
            continue
        out.append({"id": t["id"], "x": round(t["world"][0], 4), "y": round(t["world"][1], 4)})
    return out


# --------------------------------------------------------------------------- ROS discovery


def discover_robots(network: Dict[str, Any], template: str, cfg: AppConfig) -> Dict[str, Any]:
    """Find robot names from ROS topics matching the output template (e.g. /{name}/cmd_vel)."""
    if not network.get("available"):
        return {"available": False, "reason": network.get("reason") or "ROS 2 indisponible", "robots": []}
    if "{name}" not in template:
        raise ValueError("the topic template must contain {name}")
    pre, post = template.split("{name}", 1)
    rx = re.compile("^" + re.escape(pre) + r"([A-Za-z][A-Za-z0-9_]*)" + re.escape(post) + "$")
    known = {r.name for r in cfg.robots}
    found = []
    for t in network.get("topics", []):
        m = rx.match(t["name"])
        if not m:
            continue
        found.append({
            "name": m.group(1),
            "topic": t["name"],
            "types": t["types"],
            "subscribers": t["subscribers"],
            "publishers": t["publishers"],
            "configured": m.group(1) in known,
        })
    return {"available": True, "robots": found}


def next_unassigned_tag(cfg_robots: List[Dict[str, Any]]) -> int:
    used = [r["tag_id"] for r in cfg_robots if r["tag_id"] < 0]
    return min(used + [0]) - 1


# --------------------------------------------------------------------------- identification


class IdentifyJob:
    """Moves one robot (spin in place by default) and finds which tag moved.

    Works in image space, so it needs neither a homography nor a correct tag_id.
    """

    kind = "identify"
    procedure = "identify"

    def __init__(self, robot: RobotConfig, exclude_ids: List[int], options: Optional[Dict[str, Any]] = None):
        from .control.robot_model import raw_primitive, raw_stop

        self._prim, self._stop = raw_primitive, raw_stop
        self._cal = robot.calibration
        self.robot = robot.name
        self.output_type = robot.output.type
        o = {"motion": "turn", "raw": None, "duration": 1.2, "pause": 0.4,
             "min_rotation_deg": 20.0, "min_displacement_px": 12.0}
        o.update(options or {})
        if o["raw"] is None:
            o["raw"] = (1.0 if self.output_type != "wheels" else 0.15) if o["motion"] == "turn" else 0.15
        self.opt = o
        self.exclude = set(exclude_ids)
        self.status, self.phase, self.error = "running", "start", None
        self.result: Dict[str, Any] = {}
        self.log: List[str] = []
        self._t0: Optional[float] = None
        self._before: Dict[int, List[Tuple[float, float, float]]] = {}
        self._after: Dict[int, List[Tuple[float, float, float]]] = {}

    def _record(self, store, snap: Optional[WorldSnapshot]) -> None:
        if snap is None:
            return
        for d in snap.detections:
            if d.id in self.exclude:
                continue
            v = d.top_mid - d.center
            store.setdefault(d.id, []).append((float(d.center[0]), float(d.center[1]), math.atan2(v[1], v[0])))

    def step(self, now: float, obs: RobotObservation, snap: Optional[WorldSnapshot] = None) -> Dict[str, Any]:
        if self.status != "running":
            return self._stop(self.output_type)
        if self._t0 is None:
            self._t0 = now
        t = now - self._t0
        p, d = self.opt["pause"], self.opt["duration"]
        u = float(self.opt["raw"])
        kind = "turn" if self.opt["motion"] == "turn" else "forward"
        if t < p:
            self.phase = "reference"
            self._record(self._before, snap)
            return self._stop(self.output_type)
        if t < p + d:
            self.phase = "motion"
            return self._prim(self.output_type, kind, u, self._cal)
        if t < 2 * p + d:
            self.phase = "measure"
            if t > p + d + p / 2:
                self._record(self._after, snap)
            return self._stop(self.output_type)
        if t < 2 * p + 2 * d:
            if self.phase != "return":
                self._decide()
            self.phase = "return"
            return self._prim(self.output_type, kind, -u, self._cal)
        if self.status == "running" and self.phase == "return":
            self.status = "done" if "tag_id" in self.result else "failed"
            self.phase = "done"
        return self._stop(self.output_type)

    def _decide(self) -> None:
        scores = []
        for tid, before in self._before.items():
            after = self._after.get(tid)
            if not after or len(before) < 2:
                continue
            b, a = np.array(before), np.array(after)
            if self.opt["motion"] == "turn":
                rb = math.atan2(np.mean(np.sin(b[:, 2])), np.mean(np.cos(b[:, 2])))
                ra = math.atan2(np.mean(np.sin(a[:, 2])), np.mean(np.cos(a[:, 2])))
                score = abs(math.degrees(wrap_angle(ra - rb)))
                thr = self.opt["min_rotation_deg"]
            else:
                score = float(np.linalg.norm(a[:, :2].mean(0) - b[:, :2].mean(0)))
                thr = self.opt["min_displacement_px"]
            scores.append((score, tid))
        scores.sort(reverse=True)
        self.result["scores"] = {str(t): round(s, 2) for s, t in scores[:6]}
        unit = "°" if self.opt["motion"] == "turn" else " px"
        self.log.append("measured motions: " + (", ".join(f"#{t}: {s:.1f}{unit}" for s, t in scores[:6]) or "no tag"))
        if not scores or scores[0][0] < thr:
            self.error = "no tag moved: robot off, wrong topic, or command too weak (raw option)"
            self.log.append("failed: " + self.error)
            return
        if len(scores) > 1 and scores[1][0] > max(thr, scores[0][0] / 3):
            self.error = f"ambiguous: #{scores[0][1]} and #{scores[1][1]} both moved"
            self.log.append("failed: " + self.error)
            return
        self.result["tag_id"] = scores[0][1]
        self.log.append(f"tag identified: #{scores[0][1]}")

    def cancel(self) -> None:
        if self.status == "running":
            self.status = "cancelled"
            self.log.append("cancelled")

    def fail(self, msg: str) -> None:
        self.status, self.error = "failed", msg
        self.log.append("failed: " + msg)

    def describe(self) -> Dict[str, Any]:
        return {"robot": self.robot, "procedure": "identify", "status": self.status, "phase": self.phase,
                "result": self.result, "error": self.error, "log": self.log[-20:]}


# --------------------------------------------------------------------------- motion test


class MotionCheckJob:
    """Short forward move then a left turn, measured by the camera, to check the whole chain before a
    demo: the driver obeys, the tag is the right way round, the wheels are not swapped or reversed.

    Uses the robot's own commands (its output and the wheel inversions/imbalance already calibrated), and
    brings the robot back where it started. Needs the field located and the robot's tag seen.
    """

    kind = "check"
    procedure = "check"

    def __init__(self, robot: RobotConfig, options: Optional[Dict[str, Any]] = None):
        from .control.robot_model import raw_primitive, raw_stop

        self._prim, self._stop = raw_primitive, raw_stop
        self._cal = c = robot.calibration
        self.robot = robot.name
        self.output_type = robot.output.type
        wheels = self.output_type == "wheels"
        o = {"duration": 0.7, "pause": 0.5, "min_move": 0.02, "min_turn_deg": 8.0,
             "forward": min(0.8, max(0.4, c.wheel_deadband + 0.15)) if wheels else c.linear_deadband + 0.12,
             "turn": min(0.8, max(0.45, (c.wheel_turn_deadband if c.wheel_turn_deadband is not None else c.wheel_deadband) + 0.15))
             if wheels else c.angular_deadband + 1.0}
        o.update(options or {})
        self.opt = o
        self.status, self.phase, self.error = "running", "start", None
        self.result: Dict[str, Any] = {}
        self.log: List[str] = []
        self._t0: Optional[float] = None
        self._samples: Dict[str, List[Tuple[float, float, float]]] = {}
        # (phase, duration, motion kind or None, sign)
        p, d = o["pause"], o["duration"]
        self._plan = [("ref0", p, None, 0), ("forward", d, "forward", 1), ("ref1", p, None, 0),
                      ("turn", d, "turn", 1), ("ref2", p, None, 0), ("unturn", d, "turn", -1),
                      ("back", d, "forward", -1), ("end", p, None, 0)]

    def step(self, now: float, obs, snap=None) -> Dict[str, Any]:
        if self.status != "running":
            return self._stop(self.output_type)
        if self._t0 is None:
            self._t0 = now
            if not obs.visible:
                self.fail("the robot's tag is not seen: assign its tag and put it in view first")
                return self._stop(self.output_type)
        t = now - self._t0
        for name, dur, kind, sign in self._plan:
            if t < dur:
                if name != self.phase:
                    if self.phase == "ref1":
                        self._judge_forward()
                    if self.phase == "ref2":
                        self._judge_turn()
                    self.phase = name
                if kind is None:
                    if obs.visible and t > dur / 2:
                        self._samples.setdefault(name, []).append((obs.x, obs.y, obs.theta))
                    return self._stop(self.output_type)
                u = self.opt["forward" if kind == "forward" else "turn"]
                return self._prim(self.output_type, kind, sign * u, self._cal)
            t -= dur
        self._finish()
        return self._stop(self.output_type)

    def _mean(self, name: str):
        s = self._samples.get(name)
        if not s:
            return None
        a = np.array(s)
        return a[:, 0].mean(), a[:, 1].mean(), math.atan2(np.sin(a[:, 2]).mean(), np.cos(a[:, 2]).mean())

    def _judge_forward(self) -> None:
        a, b = self._mean("ref0"), self._mean("ref1")
        if a is None or b is None:
            self.result["forward"] = {"ok": False, "problem": "tag not seen during the test"}
            return
        dx, dy = b[0] - a[0], b[1] - a[1]
        along = dx * math.cos(a[2]) + dy * math.sin(a[2])
        side = -dx * math.sin(a[2]) + dy * math.cos(a[2])
        dth = math.degrees(wrap_angle(b[2] - a[2]))
        r = {"along_m": round(along, 3), "side_m": round(side, 3), "turned_deg": round(dth, 1)}
        dist = math.hypot(dx, dy)
        if dist < self.opt["min_move"] and abs(dth) >= self.opt["min_turn_deg"]:
            r["problem"] = "spun instead of going forward: one wheel is wired backwards (calibration fixes it)"
        elif dist < self.opt["min_move"]:
            r["problem"] = "did not move: driver not running, wrong topic, or command below the dead zone (calibrate)"
        elif along < -0.5 * dist:
            r["problem"] = "went backwards: the tag's FRONT arrow points to the back of the robot, or both wheels are wired backwards"
        elif abs(side) > abs(along):
            r["problem"] = "went sideways: the tag is turned by 90° on the robot (FRONT arrow towards the front)"
        elif abs(dth) > 25:
            r["problem"] = "curved strongly: one wheel much weaker than the other (calibration fixes it)"
        r["ok"] = "problem" not in r
        self.result["forward"] = r
        self.log.append("forward: " + (r.get("problem") or f"ok, {along * 100:.0f} cm"))

    def _judge_turn(self) -> None:
        a, b = self._mean("ref1"), self._mean("ref2")
        if a is None or b is None:
            self.result["turn"] = {"ok": False, "problem": "tag not seen during the test"}
            return
        dth = math.degrees(wrap_angle(b[2] - a[2]))
        r = {"turned_deg": round(dth, 1)}
        if abs(dth) < self.opt["min_turn_deg"]:
            r["problem"] = "did not turn: command below the dead zone for turning in place (calibrate)"
        elif dth < 0:
            r["problem"] = "turned right when asked to turn left: left and right wheels swapped (wiring or pins)"
        r["ok"] = "problem" not in r
        self.result["turn"] = r
        self.log.append("turn: " + (r.get("problem") or f"ok, {dth:.0f}°"))

    def _finish(self) -> None:
        if "forward" not in self.result:
            self._judge_forward()
        if "turn" not in self.result:
            self._judge_turn()
        self.result["problems"] = [x["problem"] for x in (self.result["forward"], self.result["turn"]) if x.get("problem")]
        self.result["ok"] = not self.result["problems"]
        self.status, self.phase = "done", "done"

    def cancel(self) -> None:
        if self.status == "running":
            self.status = "cancelled"
            self.log.append("cancelled")

    def fail(self, msg: str) -> None:
        self.status, self.error = "failed", msg
        self.log.append("failed: " + msg)

    def describe(self) -> Dict[str, Any]:
        return {"robot": self.robot, "procedure": "check", "status": self.status, "phase": self.phase,
                "result": self.result, "error": self.error, "log": self.log[-20:]}
