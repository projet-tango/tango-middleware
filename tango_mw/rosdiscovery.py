"""Continuous discovery of the robots present on the ROS network.

A robot shows up on ROS as a node *subscribed* to a command topic: ``/<name>/cmd_vel``
(geometry_msgs/Twist) or ``/<name>/wheels`` (std_msgs/Float64MultiArray), ``<name>`` being
its namespace. From the ROS graph alone the middleware can therefore tell, without any
configuration:

* which robots are running, and how they want to be driven (output type and topic);
* for each configured robot, whether its driver listens where the configuration sends the
  commands, listens somewhere else (wrong topic or message type), or is absent;
* drivers started without a namespace (``/cmd_vel``), which would all receive the same commands.

`classify` is a pure function of the graph and the configuration (tested without ROS);
`RosDiscovery` keeps the last result and turns changes into events.
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

from .config import AppConfig, RobotConfig

# message type (as the ROS graph names it) -> middleware output type
WATCH_TYPES = {
    "geometry_msgs/msg/Twist": "twist",
    "std_msgs/msg/Float64MultiArray": "wheels",
}
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*$")


def resolve(topic: str) -> str:
    """Topics of the middleware's node, which has no namespace, resolve from the root."""
    return topic if topic.startswith("/") else "/" + topic


def configured_topic(robot: RobotConfig) -> str:
    return resolve(robot.output.topic.replace("{name}", robot.name))


def _split(topic: str) -> Tuple[List[str], str]:
    parts = [p for p in topic.split("/") if p]
    return parts[:-1], (parts[-1] if parts else "")


def _endpoint(ep: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Interpret a graph endpoint as a robot command input, or None."""
    ns, leaf = _split(ep["topic"])
    out_type = WATCH_TYPES.get(ep.get("type", ""))
    if out_type is None and ep.get("type", "").endswith("std_msgs/msg/String"):
        out_type = "json"
    row = {"topic": ep["topic"], "type": ep.get("type", ""), "output_type": out_type, "nodes": list(ep.get("nodes", []))}
    if not ns:
        row.update(name=None, template=None)
        return row
    name = ns[-1]
    if not _NAME.match(name):
        return None
    row.update(name=name, template="/" + "/".join(ns[:-1] + ["{name}", leaf]))
    return row


def effective_config(cfg: AppConfig, chosen: Dict[str, Dict[str, str]]) -> AppConfig:
    """`cfg` with every 'auto' output replaced by what was found on ROS (`chosen`, by robot name), or by
    the configured topic as Twist while nothing was found. Control, bus and simulation use this one."""
    if not any(r.output.type == "auto" for r in cfg.robots):
        return cfg
    eff = cfg.model_copy(deep=True)
    for r in eff.robots:
        if r.output.type == "auto":
            c = chosen.get(r.name)
            r.output.type, r.output.topic = (c["type"], c["topic"]) if c else ("twist", r.output.topic)
    return eff


def _suggest(endpoints: List[Dict[str, Any]], prefer_type: Optional[str] = None) -> Optional[Dict[str, str]]:
    usable = [e for e in endpoints if e["output_type"] and e["template"]]
    if not usable:
        return None
    rank = {prefer_type: 0, "wheels": 1, "twist": 2, "json": 3}
    best = sorted(usable, key=lambda e: rank.get(e["output_type"], 9))[0]
    return {"type": best["output_type"], "topic": best["template"]}


def classify(endpoints: Optional[List[Dict[str, Any]]], cfg: AppConfig) -> Dict[str, Any]:
    """`endpoints`: topics with their subscriber nodes (the middleware excluded), as returned by
    `Bus.graph_endpoints`, or None when the bus cannot see a ROS graph."""
    rc = cfg.ros
    if endpoints is None:
        return {"available": False, "robots": [], "unnamespaced": [], "watch": list(rc.discovery_topics)}
    own_ns = "/" + rc.namespace.strip("/") + "/" if rc.namespace.strip("/") else None
    watch = set(rc.discovery_topics)
    wanted = {configured_topic(r) for r in cfg.robots}
    by_name: Dict[str, List[Dict[str, Any]]] = {}
    unnamespaced: List[Dict[str, Any]] = []
    by_topic: Dict[str, Dict[str, Any]] = {}
    for raw in endpoints:
        topic = raw["topic"]
        if not raw.get("nodes"):
            continue  # nobody listens: not a robot
        if own_ns and topic.startswith(own_ns):
            continue  # the middleware's own interface
        ep = _endpoint(raw)
        if ep is None:
            continue
        by_topic[topic] = ep
        _, leaf = _split(topic)
        if leaf not in watch and topic not in wanted:
            continue
        if ep["output_type"] is None:
            continue
        if ep["name"] is None:
            unnamespaced.append(ep)
        else:
            by_name.setdefault(ep["name"], []).append(ep)

    robots = []
    configured = {r.name for r in cfg.robots}
    for r in cfg.robots:
        topic = configured_topic(r)
        eps = by_name.get(r.name, [])
        hit = by_topic.get(topic)
        row = {"name": r.name, "configured": True, "enabled": r.enabled,
               "output": {"type": r.output.type, "topic": r.output.topic, "resolved": topic},
               "endpoints": eps, "suggestion": None, "nodes": [], "auto": None}
        if r.output.type == "auto":
            pick = _suggest(eps)
            if pick:
                row["auto"] = pick
                row["output"]["resolved"] = resolve(pick["topic"].replace("{name}", r.name))
                row["output"]["resolved_type"] = pick["type"]
                row["nodes"] = sorted({n for e in eps for n in e["nodes"]})
                row["status"] = "listening"
            else:
                row["status"] = "offline"
            robots.append(row)
            continue
        if hit and hit["nodes"]:
            row["nodes"] = hit["nodes"]
            if hit["output_type"] and hit["output_type"] != r.output.type:
                # someone listens on the right topic but with another message type
                row["status"] = "type_mismatch"
                row["suggestion"] = {"type": hit["output_type"], "topic": r.output.topic}
            else:
                row["status"] = "listening"
        elif eps:
            row["status"] = "mismatch"
            row["suggestion"] = _suggest(eps, r.output.type)
            row["nodes"] = sorted({n for e in eps for n in e["nodes"]})
        else:
            row["status"] = "offline"
        robots.append(row)
    for name, eps in sorted(by_name.items()):
        if name in configured:
            continue
        robots.append({"name": name, "configured": False,
                       "status": "ignored" if name in rc.discovery_ignore else "new",
                       "endpoints": eps, "suggestion": _suggest(eps),
                       "nodes": sorted({n for e in eps for n in e["nodes"]})})
    return {"available": True, "robots": robots, "unnamespaced": unnamespaced, "watch": sorted(watch)}


_WORDS = {
    "listening": "listening",
    "mismatch": "listening on another topic",
    "type_mismatch": "listening with another message type",
    "offline": "not on ROS",
}


class RosDiscovery:
    """Last discovery result, and the events derived from its changes."""

    def __init__(self):
        self.snapshot: Dict[str, Any] = {"available": False, "robots": [], "unnamespaced": [], "watch": []}
        self.stamp = 0.0
        self._prev: Optional[Dict[str, str]] = None
        self._since: Dict[str, float] = {}
        self.error: Optional[str] = None

    def update(self, endpoints: Optional[List[Dict[str, Any]]], cfg: AppConfig, now: Optional[float] = None) -> List[Tuple[str, str]]:
        """Recompute; returns the events as (level, message)."""
        now = time.time() if now is None else now
        snap = classify(endpoints, cfg)
        cur = {r["name"]: r["status"] for r in snap["robots"]}
        cur.update({"/" + e["topic"].strip("/"): "unnamespaced" for e in snap["unnamespaced"]})
        events: List[Tuple[str, str]] = []
        if snap["available"] and self._prev is not None:
            rows = {r["name"]: r for r in snap["robots"]}
            for key, st in cur.items():
                old = self._prev.get(key)
                if old == st:
                    continue
                self._since[key] = now
                r = rows.get(key)
                if st == "unnamespaced":
                    events.append(("warning", f"A node listens on {key} without a namespace: every robot would get the same commands"))
                elif st == "new":
                    s = r["suggestion"] or {}
                    events.append(("info", f"New robot on ROS: {key} ({s.get('type', '?')} on {r['endpoints'][0]['topic']})"))
                elif r and r["configured"]:
                    if st == "listening":
                        events.append(("info", f"{key}: driver listening ({', '.join(r['nodes']) or 'node'})"))
                    elif old == "listening" or old is None:
                        events.append(("warning", f"{key}: driver {_WORDS.get(st, st)}"))
                    elif st in ("mismatch", "type_mismatch"):
                        events.append(("warning", f"{key}: driver {_WORDS[st]}"))
            for key, old in self._prev.items():
                if key not in cur and old in ("new", "unnamespaced", "ignored"):
                    events.append(("info", f"{key} left ROS"))
        for key in cur:
            self._since.setdefault(key, now)
        for r in snap["robots"]:
            r["since"] = self._since.get(r["name"])
        if snap["available"]:
            self._prev = cur
        snap["stamp"] = now
        self.snapshot, self.stamp = snap, now
        return events

    def suggestion(self, name: str) -> Optional[Dict[str, Any]]:
        return next((r for r in self.snapshot.get("robots", []) if r["name"] == name), None)
