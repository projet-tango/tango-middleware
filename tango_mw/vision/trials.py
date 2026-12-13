"""Recorded, bounded vision trials; optional motion uses the existing safe go-to controller."""
from __future__ import annotations

from collections import deque
import json
import math
from pathlib import Path
import re
import threading
import time
import uuid
from typing import Literal, Optional

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ..control.goal import Goal
from ..frames import point_in_polygon
from ..projects import ProjectStore


class TrialOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    camera: str
    tag_id: int = Field(ge=0)
    duration: float = Field(20, ge=2, le=120)
    motion: Literal["manual", "stationary", "robot", "coverage"] = "manual"
    speed: Optional[float] = Field(None, ge=.02, le=2)


def summarise(rows, end, stationary=False):
    result = {}
    modes = sorted({m for r in rows for m in r["pipelines"]})
    for mode in modes:
        samples = [(r["t"], r["pipelines"][mode]) for r in rows if mode in r["pipelines"]]
        losses, interruptions, missing_start = 0, [], None
        seen_before, previous = False, False
        for t, sample in samples:
            visible = sample["observed"]
            if not visible and missing_start is None:
                missing_start = t
                losses += int(seen_before and previous)
            if visible:
                if missing_start is not None:
                    interruptions.append(max(0, t - missing_start))
                    missing_start = None
                seen_before = True
            previous = visible
        if missing_start is not None:
            interruptions.append(max(0, end - missing_start))
        ms = [s["ms"] for _, s in samples]
        points = [s["center_px"] for _, s in samples if s["observed"]]
        result[mode] = {"frames": len(samples), "observed_frames": len(points), "losses": losses,
                        "missed_fraction": 1 - len(points) / len(samples) if samples else None,
                        "longest_interruption_ms": max(interruptions, default=0) * 1000,
                        "recovered_interruptions": len(interruptions) - int(missing_start is not None),
                        "mean_ms": float(np.mean(ms)) if ms else None,
                        "p95_ms": float(np.percentile(ms, 95)) if ms else None,
                        "decoded_frames": sum(s["observed"] and s["source"] != "klt" for _, s in samples),
                        "klt_frames": sum(s["source"] == "klt" for _, s in samples),
                        "stationary_spread_px": float(np.sqrt(np.var(points, axis=0).sum()))
                        if stationary and len(points) > 1 else None}
    speeds = [r["speed_m_s"] for r in rows if r["speed_m_s"] is not None]
    gaps = [b["t"] - a["t"] for a, b in zip(rows, rows[1:])]
    if rows:
        gaps.extend((rows[0]["t"], max(0, end - rows[-1]["t"])))
    return {"pipelines": result, "measured_speed_mean_m_s": float(np.mean(speeds)) if speeds else None,
            "longest_frame_gap_ms": max(gaps, default=end) * 1000}


def trial_summary(rows, elapsed, motion):
    if motion != "coverage":
        return summarise(rows, elapsed, motion == "stationary")
    zones = sorted({row["zone"] for row in rows if row["zone"] is not None})
    losses = sum(a["fresh"] and not b["fresh"] for a, b in zip(rows, rows[1:]))
    return {"coverage": {"zones": zones, "losses": losses, "samples": len(rows),
                         "fresh_samples": sum(row["fresh"] for row in rows)}}


class VisionTrials:
    MAX_ROWS = 20000

    def __init__(self, app, root: Path):
        self.app, self.root = app, Path(root)
        self.lock = threading.RLock()
        self.active = None
        self.last = None
        self.event = threading.Event()
        try:
            self.index = json.loads((self.root / "index.json").read_text(encoding="utf-8"))
            if not isinstance(self.index, dict):
                self.index = {}
        except (OSError, ValueError):
            self.index = {}

    def _path(self, trial_id):
        if not re.fullmatch(r"[a-f0-9]{32}", trial_id):
            raise ValueError("invalid trial identifier")
        return self.root / f"{trial_id}.json"

    def list(self):
        with self.lock:
            return sorted((v for v in self.index.values() if isinstance(v, dict)
                           and v.get("project_id") == self.app.projects.active_id),
                          key=lambda t: t["started_at"], reverse=True)[:50]

    def get(self, trial_id):
        return json.loads(self._path(trial_id).read_text(encoding="utf-8"))

    def start(self, options: TrialOptions):
        app = self.app
        unit = app.unit(options.camera)
        if options.motion != "coverage" and (unit is None or app.unit_problem(unit)):
            raise ValueError("connect the selected camera before recording a trial")
        robot = next((r for r in app.cfg.robots if r.tag_id == options.tag_id), None)
        if robot is None:
            raise ValueError("assign this tag to a robot first; a hand-held or stationary trial does not need a motor driver")
        points = None
        if options.motion == "coverage":
            obs = app.snapshot.robots.get(robot.name)
            if not app.snapshot.valid or not app.snapshot.bounds or not obs or not obs.visible or unit is None:
                raise ValueError("locate the field and put this robot in view before recording coverage")
        if options.motion == "robot":
            synthetic_views = [c for c in app.cfg.all_cameras() if c.source.strip().lower() == "synthetic"]
            if synthetic_views and app.bus.kind != "loopback":
                raise ValueError("disable simulated cameras for a physical motion trial, or select the loopback bus for a virtual trial")
            if unit.cfg.source.strip().lower() != "synthetic":
                presence = app.bus.robot_presence(app.eff.robot(robot.name))
                if not presence.get("known") or not presence.get("online"):
                    raise ValueError("start this robot's ROS driver on the project domain before a controlled motion trial")
            if not robot or not robot.enabled or not robot.calibration.calibrated_at:
                raise ValueError("select an enabled, calibrated robot for a controlled motion trial")
            if app.manager.estop:
                raise ValueError("release Stop all before starting a motion trial")
            if any(r.job and r.job.status == "running" for r in app.manager.robots.values()):
                raise ValueError("finish or cancel the current robot procedure first")
            obs = app.snapshot.robots.get(robot.name)
            if not app.snapshot.valid or not obs or not obs.visible:
                raise ValueError("locate the field and show the robot tag before moving it")
            if not options.speed or options.speed > robot.calibration.max_linear:
                raise ValueError(f"choose a target speed from 0.02 to {robot.calibration.max_linear:g} m/s")
            if any(r.goal and r.goal.active for r in app.manager.robots.values()):
                raise ValueError("finish or cancel robot placement before starting a trial")
            if app.last_bus_request_time and time.time() - app.last_bus_request_time < 1:
                raise ValueError("stop GAMA requests before running a controlled trial")
            bounds = app.snapshot.bounds
            center = np.mean(bounds, axis=0)
            extent = np.ptp(np.asarray(bounds), axis=0)
            axis = int(np.argmax(extent))
            span = float(extent[axis]) * .25
            while span >= .1:
                a, b = center.copy(), center.copy()
                a[axis] -= span
                b[axis] += span
                if all(point_in_polygon(float(p[0]), float(p[1]), bounds, -.10) for p in (a, b)):
                    points = [(float(p[0]), float(p[1])) for p in (a, b)]
                    break
                span *= .75
            if points is None:
                raise ValueError("the located field is too small for a clear trial path")
        with self.lock:
            if self.active:
                raise ValueError("a vision trial is already recording")
            self.event = threading.Event()
            self.active = {"id": uuid.uuid4().hex, "project_id": app.projects.active_id,
                           "started_at": time.time(), "start": time.monotonic(), "status": "recording",
                           "protocol": options.model_dump(), "config": app.cfg.model_dump(mode="json"),
                           "settings": {"detector": app.cfg.detector.model_dump(mode="json"),
                                        "camera": unit.cfg.model_dump(mode="json")},
                           "synthetic": (any(c.source.strip().lower() == "synthetic" for c in app.cfg.all_cameras())
                                         if options.motion == "coverage" else unit.cfg.source.strip().lower() == "synthetic"),
                           "robot": robot.name,
                           "rows": deque(maxlen=self.MAX_ROWS), "total_frames": 0, "path": points}
            if options.motion == "coverage":
                cfg = self.active["config"]
                self.active["settings"]["installation"] = {
                    key: cfg[key] for key in ("camera", "cameras", "detector", "world")
                } | {"tag_id": robot.tag_id}
            result = self.status()
            threading.Thread(target=self._run, args=(self.active["id"],), daemon=True, name="vision-trial").start()
            return result

    def sample(self, camera, frame_results, snapshot):
        with self.lock:
            run = self.active
            if (not run or self.event.is_set() or run["protocol"]["motion"] == "coverage"
                    or run["protocol"]["camera"] != camera):
                return
            pipelines = {}
            for mode, data in frame_results.items():
                d = next((d for d in data["detections"] if d.id == run["protocol"]["tag_id"]), None)
                pipelines[mode] = {"observed": d is not None, "source": d.source if d else None,
                                   "center_px": d.center.tolist() if d else None, "ms": data["ms"]}
            obs = snapshot.robots.get(run["robot"])
            run["rows"].append({"t": time.monotonic() - run["start"], "pipelines": pipelines,
                                "speed_m_s": obs.speed if obs and obs.visible else None})
            run["total_frames"] += 1

    def _sample_coverage(self, run, snapshot):
        obs = snapshot.robots.get(run["robot"])
        fresh = bool(snapshot.valid and obs and obs.visible and time.time() - obs.last_seen <= .25)
        zone = None
        if fresh and snapshot.bounds:
            xs, ys = zip(*snapshot.bounds)
            width, height = max(xs) - min(xs), max(ys) - min(ys)
            if width > 0 and height > 0:
                x, y = (obs.x - min(xs)) / width, (max(ys) - obs.y) / height
                if 0 <= x <= 1 and 0 <= y <= 1:
                    zone = min(2, int(3 * x)) + 3 * min(2, int(3 * y))
        with self.lock:
            run["rows"].append({"t": time.monotonic() - run["start"], "fresh": fresh, "zone": zone})
            run["total_frames"] += 1

    def status(self):
        with self.lock:
            run = self.active
            if not run:
                return self.last if self.last and self.last.get("project_id") == self.app.projects.active_id else None
            elapsed = time.monotonic() - run["start"]
            return {k: run[k] for k in ("id", "status", "protocol", "synthetic", "robot", "total_frames")} | {
                "elapsed": elapsed, "summary": trial_summary(list(run["rows"]), elapsed, run["protocol"]["motion"])}

    def cancel(self, reason="cancelled"):
        with self.lock:
            if self.active:
                self.active["reason"] = reason
                self.event.set()

    def _run(self, trial_id):
        with self.lock:
            run = self.active
        app, options = self.app, run["protocol"]
        reason, index = "duration reached", 0
        try:
            while not self.event.wait(.05):
                if time.monotonic() - run["start"] >= options["duration"]:
                    break
                if options["motion"] == "coverage":
                    self._sample_coverage(run, app.snapshot)
                if options["motion"] == "robot":
                    if app.manager.estop:
                        reason = "emergency stop"
                        break
                    rt = app.manager.robots.get(run["robot"])
                    if not rt:
                        reason = "robot removed"
                        break
                    if rt.job and rt.job.status == "running":
                        reason = "another robot procedure started"
                        break
                    if rt.goal and rt.goal.source == f"vision-trial:{trial_id}" and rt.goal.status in ("failed", "cancelled"):
                        reason = rt.goal.message or rt.goal.status
                        break
                    if not rt.goal or not rt.goal.active:
                        x, y = run["path"][index % 2]
                        app.manager.set_goal(run["robot"], Goal(x, y, source=f"vision-trial:{trial_id}", speed_m_s=options["speed"]))
                        index += 1
        except Exception as exc:
            reason = str(exc)
        finally:
            if options["motion"] == "robot":
                app.manager.set_goal(run["robot"], None)
                app.handle_request(run["robot"], {"stop": True}, "vision-trial")
            with self.lock:
                elapsed = time.monotonic() - run["start"]
                report = {k: v for k, v in run.items() if k not in ("start", "rows")}
                report.update(status="complete" if reason == "duration reached" and not self.event.is_set() else "interrupted",
                              reason=run.get("reason", reason), elapsed=elapsed, ended_at=time.time(), rows=list(run["rows"]),
                              truncated=run["total_frames"] > self.MAX_ROWS)
                report["summary"] = trial_summary(report["rows"], elapsed, options["motion"])
                try:
                    ProjectStore._write(self._path(trial_id), report)
                    self.index[trial_id] = {k: v for k, v in report.items() if k not in ("rows", "config")}
                    ProjectStore._write(self.root / "index.json", self.index)
                except OSError as exc:
                    report["save_error"] = str(exc)
                self.last = {k: v for k, v in report.items() if k not in ("rows", "config")}
                self.active = None
