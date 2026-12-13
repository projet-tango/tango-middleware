"""Selectable vision pipelines and bounded, same-frame comparison statistics.

Comparison is a shadow run: its results never enter control or seed the selected pipeline.
Pixel residuals measure continuity, not ground-truth accuracy (real motion contributes too).
"""
from __future__ import annotations

import math
import time
from collections import deque

import numpy as np

from .detector import TagDetector
from .klt import KLTDetector


class _Measurements:
    WINDOW = 300

    def __init__(self, robot_ids):
        self.ids = sorted(robot_ids)
        self.rows = deque(maxlen=self.WINDOW)
        self.previous = {}
        self.frames = 0

    def add(self, dets, now, elapsed, global_search, local_attempts):
        by_id = {d.id: d for d in dets if d.id in self.ids}
        robots = {}
        for tid in self.ids:
            d, prev = by_id.get(tid), self.previous.get(tid)
            residual = None
            turn_residual = None
            if d is not None:
                v = d.top_mid - d.center
                angle = math.atan2(v[1], v[0])
                velocity, omega = None, None
                if prev is not None and 0 < now - prev[1] <= 0.25:
                    dt = now - prev[1]
                    if prev[2] is not None:
                        residual = float(np.linalg.norm(d.center - (prev[0] + prev[2] * dt)))
                        turn = angle - (prev[3] + prev[4] * dt)
                        turn_residual = abs(math.degrees(math.atan2(math.sin(turn), math.cos(turn))))
                    velocity = (d.center - prev[0]) / dt
                    turn = angle - prev[3]
                    omega = math.atan2(math.sin(turn), math.cos(turn)) / dt
                self.previous[tid] = (d.center, now, velocity, angle, omega)
            else:
                self.previous.pop(tid, None)
            robots[tid] = {"visible": d is not None, "lost": d is None and prev is not None,
                           "source": d.source if d is not None else None, "residual": residual,
                           "turn_residual": turn_residual}
        self.rows.append((elapsed, int(global_search), local_attempts, robots))
        self.frames += 1

    def describe(self):
        rows = list(self.rows)
        if not rows:
            return None
        ms = [r[0] for r in rows]
        robots = {}
        for tid in self.ids:
            rr = [r[3][tid] for r in rows]
            residuals = [r["residual"] for r in rr if r["residual"] is not None]
            turns = [r["turn_residual"] for r in rr if r["turn_residual"] is not None]
            robots[str(tid)] = {
                "coverage": sum(r["visible"] for r in rr) / len(rr),
                "losses": sum(r["lost"] for r in rr),
                "klt_frames": sum(r["source"] == "klt" for r in rr),
                "motion_residual_px": float(np.mean(residuals)) if residuals else None,
                "heading_residual_deg": float(np.mean(turns)) if turns else None,
                "residual_samples": len(residuals),
            }
        return {"frames": len(rows), "total_frames": self.frames, "mean_ms": float(np.mean(ms)),
                "p95_ms": float(np.percentile(ms, 95)), "global_searches": sum(r[1] for r in rows),
                "local_searches": sum(r[2] for r in rows), "robots": robots}


class VisionPipeline:
    def __init__(self, cfg, robot_ids, world_ids):
        self.cfg = cfg
        self.robot_ids = set(robot_ids) - set(world_ids)
        self.robot_ids = {i for i in self.robot_ids if i >= 0}
        self.world_ids = set(world_ids)
        self.context = None
        self._reset()

    def _reset(self):
        # Build only the pipelines requested by the operator; no shadow cost when comparison is off.
        self.engines = {}
        if self.cfg.mode == "detection" or self.cfg.compare:
            self.engines["detection"] = TagDetector(self.cfg)
        if self.cfg.mode == "klt" or self.cfg.compare:
            self.engines["klt"] = KLTDetector(self.cfg, self.robot_ids, self.world_ids)
        self.measurements = {m: _Measurements(self.robot_ids) for m in self.engines}
        self.pairs = deque(maxlen=_Measurements.WINDOW)
        self.frames = 0
        self.report = {"mode": self.cfg.mode, "compare": self.cfg.compare, "pipelines": {}, "agreement": {}}
        self.last_frame = {}

    @property
    def backend(self):
        engine = self.engines[self.cfg.mode]
        return engine.backend if isinstance(engine, TagDetector) else engine.decoder.backend

    @property
    def world_sample(self):
        return self.cfg.mode == "detection" or self.engines["klt"].world_sample

    def detect(self, image, now=None, context=None):
        now = time.monotonic() if now is None else now
        key = (image.shape, context)
        if key != self.context:
            self.context = key
            self._reset()
        outputs = {}
        frame_results = {}
        # Alternate ordering to reduce systematic cache/warm-up bias in shadow timing.
        modes = list(self.engines)
        if self.frames % 2:
            modes.reverse()
        for mode in modes:
            engine = self.engines[mode]
            start = time.perf_counter()
            outputs[mode] = engine.detect(image, now)
            elapsed = (time.perf_counter() - start) * 1000
            frame_results[mode] = {"detections": outputs[mode], "ms": elapsed}
            global_search = mode == "detection" or engine.global_search
            self.measurements[mode].add(outputs[mode], now, elapsed, global_search, engine.local_attempts)
        if len(outputs) == 2:
            a, b = ({d.id: d for d in outputs[m]} for m in ("detection", "klt"))
            pair = {}
            for tid in self.robot_ids:
                da, db = a.get(tid), b.get(tid)
                item = {"both": da is not None and db is not None,
                        "detection_only": da is not None and db is None,
                        "klt_only": db is not None and da is None}
                if item["both"]:
                    item["center_px"] = float(np.linalg.norm(da.center - db.center))
                    va, vb = da.top_mid - da.center, db.top_mid - db.center
                    diff = math.atan2(vb[1], vb[0]) - math.atan2(va[1], va[0])
                    item["heading_deg"] = abs(math.degrees(math.atan2(math.sin(diff), math.cos(diff))))
                pair[str(tid)] = item
            self.pairs.append(pair)
        self.frames += 1
        self.last_frame = frame_results
        # Diagnostics are published at most every 10 frames; all measurements still enter the window.
        if self.frames == 1 or self.frames % 10 == 0:
            agreement = {}
            for tid in self.robot_ids:
                rr = [p[str(tid)] for p in self.pairs]
                if not rr:
                    continue
                common = [r for r in rr if r["both"]]
                agreement[str(tid)] = {
                    "both": len(common), "detection_only": sum(r["detection_only"] for r in rr),
                    "klt_only": sum(r["klt_only"] for r in rr),
                    "center_px": float(np.mean([r["center_px"] for r in common])) if common else None,
                    "heading_deg": float(np.mean([r["heading_deg"] for r in common])) if common else None,
                }
            self.report = {"mode": self.cfg.mode, "compare": self.cfg.compare,
                           "settings": self.cfg.model_dump(mode="json"),
                           "pipelines": {m: stats.describe() for m, stats in self.measurements.items()},
                           "agreement": agreement}
        return outputs[self.cfg.mode]
