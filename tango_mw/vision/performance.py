"""Wall-clock throughput and fresh observations; never inferred from requested FPS."""
from collections import deque
import threading
import time

import numpy as np


def sample_rate(times, now, window=3.0, *, through_now=False):
    recent = [t for t in times if now - t <= window]
    if len(recent) < 2 or now - recent[-1] > 1.0:
        return None
    # Camera rates use observed inter-frame intervals. Scene rates also decay as observations age.
    end = now if through_now else recent[-1]
    return (len(recent) - 1) / max(1e-6, end - recent[0])


class CameraPerformance:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        with self.lock:
            self.rows = deque(maxlen=900)
            self.corner_samples = deque(maxlen=900)

    def add(self, work_ms, global_search, local_attempts, now=None, *, corners=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            self.rows.append((now, work_ms, bool(global_search), int(local_attempts)))
            if corners is not None:
                self.corner_samples.append((now, frozenset(corners)))

    def describe_corners(self, ids, now=None):
        """Measure actual boundary checks, excluding homography memory and skipped frames."""
        now = time.monotonic() if now is None else now
        with self.lock:
            recent = [(t, seen) for t, seen in self.corner_samples if now - t <= 4]
        return {
            "samples": len(recent),
            "age_s": now - recent[-1][0] if recent else None,
            "tags": {tag: {
                "seen": sum(tag in seen for _, seen in recent),
                "latest": bool(recent and tag in recent[-1][1]),
                "losses": sum(tag in before and tag not in after
                              for (_, before), (_, after) in zip(recent, recent[1:])),
            } for tag in ids},
        }

    def describe(self, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            rows = [r for r in self.rows if now - r[0] <= 3]
        times = [r[0] for r in rows]
        span = now - times[0] if times else 0
        fresh = bool(rows) and now - times[-1] <= 1
        work = [r[1] for r in rows]
        return {"processed_fps": sample_rate(times, now), "samples": len(rows), "window_s": span,
                "settling": len(rows) < 10 or span < 1, "stale": not fresh,
                "work_mean_ms": float(np.mean(work)) if work and fresh else None,
                "work_p95_ms": float(np.percentile(work, 95)) if work and fresh else None,
                "global_search_hz": sum(r[2] for r in rows[1:]) / span if span > 0 and fresh and len(rows) > 1 else None,
                "local_attempts_hz": sum(r[3] for r in rows[1:]) / span if span > 0 and fresh and len(rows) > 1 else None}


class ScenePerformance:
    def __init__(self, names):
        self.lock = threading.Lock()
        self.reset(names)

    def reset(self, names):
        with self.lock:
            self.times = {n: deque(maxlen=900) for n in names}
            self.seen = {}
            self.fresh_at = {}
            self.pending = set()
            self.cycles = deque(maxlen=900)

    def add(self, snapshot, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            for name in self.times:
                obs = snapshot.robots.get(name)
                if obs and obs.visible and obs.last_seen > self.seen.get(name, float("-inf")):
                    self.seen[name] = obs.last_seen
                    self.fresh_at[name] = now
                    self.times[name].append(now)
                    self.pending.add(name)
            if self.times and self.pending == set(self.times):
                self.cycles.append(now)
                self.pending.clear()

    def describe(self, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            robots = {n: {"fresh_hz": sample_rate(ts, now, through_now=True), "age_ms": (now - self.fresh_at[n]) * 1000
                          if n in self.fresh_at else None} for n, ts in self.times.items()}
            # A complete cycle requires a fresh observation of every configured enabled robot.
            return {"scene_hz": sample_rate(self.cycles, now, through_now=True), "robots": robots,
                    "oldest_age_ms": max(r["age_ms"] for r in robots.values())
                    if robots and all(r["age_ms"] is not None for r in robots.values()) else None,
                    "definition": "one cycle includes a fresh observation of every enabled robot"}
