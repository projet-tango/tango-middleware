from __future__ import annotations

import logging

from ..config import AppConfig
from .base import Bus
from .loopback import LoopbackBus

log = logging.getLogger(__name__)


def make_bus(cfg: AppConfig) -> Bus:
    kind = cfg.ros.bus
    if kind in ("auto", "ros2"):
        from .ros2 import Ros2Bus, ros_problem

        problem = ros_problem()
        if problem is None:
            return Ros2Bus(cfg)
        if kind == "ros2":
            raise RuntimeError(problem)
        log.warning("No ROS 2, using the loopback bus (no ROS communication): %s", problem)
    return LoopbackBus(cfg)


__all__ = ["Bus", "LoopbackBus", "make_bus"]
