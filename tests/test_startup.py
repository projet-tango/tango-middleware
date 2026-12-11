"""What the operator sees must be true: no old image passed off as live, the configuration of the
clone whatever the folder, and why ROS 2 is missing."""
import os
import time
from pathlib import Path

import pytest

from tango_mw.__main__ import default_config_path
from tango_mw.app import App
from tango_mw.config import AppConfig


@pytest.fixture
def app(tmp_path):
    cfg = AppConfig(camera={"source": "synthetic"})
    cfg.ros.bus = "loopback"
    cfg.plugins.dirs = [str(tmp_path / "controllers")]
    a = App(cfg, tmp_path / "config.yaml", base_dir=tmp_path)
    a.start()
    deadline = time.time() + 5
    while time.time() < deadline and not a.snapshot.valid:
        time.sleep(0.05)
    yield a
    a.stop()


def test_switching_to_a_camera_without_frames_drops_the_old_view(app):
    assert app.snapshot.valid and app.health()["fps"] > 5
    assert app.snapshot.robots["robot1"].visible
    cfg = app.cfg.model_copy(deep=True)
    cfg.camera.source = "mobile"  # no phone will come
    app.apply_config(cfg)
    time.sleep(App.FRAME_STALE_AFTER + 1.0)
    h = app.health()
    assert not h["camera_ok"] and h["fps"] == 0.0 and not h["homography_valid"]
    assert not app.snapshot.valid
    assert not app.snapshot.robots["robot1"].visible  # never steered from where it was last seen
    assert app.snapshot.robots["robot1"].ever_seen      # but still known, for the "lost" alert
    if app.mobile:
        app.mobile.stop()


def test_default_config_is_the_clones_whatever_the_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = default_config_path()
    assert p == Path(__file__).resolve().parent.parent / "config" / "config.yaml"


def test_ros_problem_says_why(monkeypatch):
    from tango_mw.bus.ros2 import ros_problem

    msg = ros_problem()
    try:
        import rclpy  # noqa: F401
    except ImportError:
        assert msg and "not installed for this Python" in msg
        return
    monkeypatch.delenv("AMENT_PREFIX_PATH", raising=False)
    assert "AMENT_PREFIX_PATH" in ros_problem()


def test_explicit_ros2_without_ros_is_reported(tmp_path):
    from tango_mw.bus.ros2 import ros_problem

    if ros_problem() is None:
        pytest.skip("ROS 2 available here")
    cfg = AppConfig(camera={"source": "synthetic"})
    cfg.ros.bus = "ros2"
    cfg.camera.source = "synthetic"
    cfg.plugins.dirs = [str(tmp_path / "controllers")]
    a = App(cfg, None, base_dir=tmp_path)
    a._start_bus()
    st = a.status()
    assert st["bus"]["kind"] == "loopback" and st["bus"]["error"]


def test_the_default_camera_is_real():
    assert AppConfig().camera.source == "mobile"  # a simulation is chosen on purpose, never by default
