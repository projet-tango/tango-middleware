"""In-process bus used without ROS (tests, offline development)."""
from __future__ import annotations

import threading
from typing import Any, Dict, List

from ..config import RobotConfig
from .base import Bus, env_info, output_topic


class LoopbackBus(Bus):
    kind = "loopback"

    def __init__(self, cfg):
        super().__init__(cfg)
        self._lock = threading.Lock()
        self.last: Dict[str, Any] = {}
        self.commands: Dict[str, Dict[str, Any]] = {}
        self.fake_graph = None  # tests: a list of endpoints to pretend a ROS graph exists

    def publish_world(self, state, H, H_logical, bounds):
        with self._lock:
            self.last["world"] = state

    def publish_robot(self, name, state):
        with self._lock:
            self.last[f"robot:{name}"] = state

    def publish_status(self, status):
        with self._lock:
            self.last["status"] = status

    def publish_command(self, robot: RobotConfig, raw):
        with self._lock:
            self.commands[robot.name] = raw
            self.last[output_topic(robot)] = raw

    def inject_request(self, text: str) -> None:
        self._handle_request_text(text, "loopback")

    def graph_endpoints(self, extra_topics):
        return None if self.fake_graph is None else [dict(e) for e in self.fake_graph]

    def network_info(self):
        return {
            "available": False,
            "reason": "loopback bus (ROS 2 not used)",
            "env": env_info(),
            "nodes": [],
            "topics": [],
        }
