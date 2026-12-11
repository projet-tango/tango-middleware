"""Velocity requests (ROS cmd_vel, e.g. GAMA's ros_moving skill) and the minimum distance between robots."""
import math
import time

import pytest

from tango_mw.app import App
from tango_mw.config import AppConfig
from tango_mw.control.manager import ControlManager
from tango_mw.vision.tracker import RobotObservation, WorldSnapshot


@pytest.fixture
def app(tmp_path):
    cfg = AppConfig(camera={"source": "synthetic"})
    cfg.ros.bus = "loopback"
    cfg.plugins.dirs = []
    cfg.camera.synthetic.randomize_dynamics = False
    a = App(cfg, tmp_path / "config.yaml", base_dir=tmp_path)
    a.start()
    deadline = time.time() + 5
    while time.time() < deadline and not a.snapshot.valid:
        time.sleep(0.05)
    yield a
    a.stop()


def test_velocity_request_turns_by_what_is_asked(app):
    th0 = app.snapshot.robots["robot1"].theta
    turned = 0.0
    prev = th0
    t_end = time.time() + 1.5
    while time.time() < t_end:
        app.handle_request("robot1", {"linear": 0.0, "angular": 1.0}, "test")  # 1 rad/s, ccw
        time.sleep(0.05)
        th = app.snapshot.robots["robot1"].theta
        turned += math.atan2(math.sin(th - prev), math.cos(th - prev))
        prev = th
    rt = app.manager.robots["robot1"]
    assert rt.request.turn_rate == 1.0 and rt.status == "active"
    assert app.bus.commands["robot1"]["angular"] > 0
    assert 0.8 < turned < 2.0  # about 1.5 rad in 1.5 s, minus the start-up


def test_velocity_request_drives_forward(app):
    o = app.snapshot.robots["robot2"]
    x0, y0 = o.x, o.y
    for _ in range(15):
        app.handle_request("robot2", {"linear": 0.08, "angular": 0.0}, "test")
        time.sleep(0.1)
    o = app.snapshot.robots["robot2"]
    assert math.hypot(o.x - x0, o.y - y0) > 0.05


def _obs(name, x, y, theta=0.0):
    return RobotObservation(name=name, tag_id=0, visible=True, x=x, y=y, theta=theta, ever_seen=True)


def test_min_distance_only_blocks_towards_the_other_robot():
    cfg = AppConfig(camera={"source": "synthetic"})
    cfg.safety.min_distance = 0.15
    m = ControlManager.__new__(ControlManager)  # only the geometry is tested
    m.cfg = cfg
    a = _obs("robot1", 0.0, 0.0, theta=0.0)
    snap = WorldSnapshot()
    snap.robots = {"robot1": a, "robot2": _obs("robot2", 0.10, 0.02)}
    assert m._too_close_ahead("robot1", a, 0.1, snap) == "robot2"     # driving into it
    assert m._too_close_ahead("robot1", a, -0.1, snap) is None        # backing away
    assert m._too_close_ahead("robot1", a, 0.0, snap) is None         # turning on the spot
    snap.robots["robot2"] = _obs("robot2", 0.0, 0.10)                 # beside: may pass
    assert m._too_close_ahead("robot1", a, 0.1, snap) is None
    snap.robots["robot2"] = _obs("robot2", 0.30, 0.0)                 # far enough
    assert m._too_close_ahead("robot1", a, 0.1, snap) is None
    cfg.safety.min_distance = 0.0
    snap.robots["robot2"] = _obs("robot2", 0.10, 0.0)
    assert m._too_close_ahead("robot1", a, 0.1, snap) is None
