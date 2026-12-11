"""Camera crop: detections come back in full-image pixels, so the world mapping ignores the crop."""
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tango_mw.app import App
from tango_mw.config import AppConfig, CameraConfig
from tango_mw.vision.camera import apply_crop, crop_box
from tango_mw.web.server import create_web_app


def test_crop_box_and_offset():
    assert crop_box((640, 480), None) is None
    assert crop_box((640, 480), [0.0, 0.0, 1.0, 1.0]) is None
    assert crop_box((640, 480), [0.25, 0.5, 0.75, 1.0]) == (160, 240, 480, 480)
    frame = np.arange(480 * 640, dtype=np.uint32).reshape(480, 640)
    view, off = apply_crop(frame, [0.25, 0.5, 0.75, 1.0])
    assert off == (160, 240) and view.shape == (240, 320)
    assert view[0, 0] == frame[240, 160]


def test_crop_validation():
    CameraConfig(crop=[0.1, 0.0, 0.9, 1.0])
    for bad in ([0.5, 0.0, 0.4, 1.0], [0.0, 0.0, 1.2, 1.0], [0.0, 0.0, 0.02, 1.0], [0.0, 0.0, 1.0]):
        with pytest.raises(ValidationError):
            CameraConfig(crop=bad)


@pytest.fixture
def app(tmp_path):
    cfg = AppConfig(camera={"source": "synthetic"})
    cfg.ros.bus = "loopback"
    cfg.plugins.dirs = []
    a = App(cfg, tmp_path / "config.yaml", base_dir=tmp_path)
    a.start()
    deadline = time.time() + 5
    while time.time() < deadline and not a.snapshot.valid:
        time.sleep(0.05)
    yield a
    a.stop()


def _wait_valid(app, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if app.snapshot.valid and all(r.visible for r in app.snapshot.robots.values()):
            return True
        time.sleep(0.05)
    return False


def test_crop_to_field_keeps_positions(app):
    assert _wait_valid(app)
    before = {n: (r.x, r.y) for n, r in app.snapshot.robots.items()}
    c = TestClient(create_web_app(app))
    r = c.post("/api/cameras/main/crop", json={"mode": "field"})
    assert r.status_code == 200, r.text
    crop = r.json()["crop"]
    assert app.cfg.camera.crop == crop and crop[2] - crop[0] <= 1.0
    # the shown frame is the cropped one, positions are unchanged (same full-image homography)
    deadline = time.time() + 3
    while time.time() < deadline and app.main.crop_offset == (0, 0) and crop[:2] != [0.0, 0.0]:
        time.sleep(0.05)
    time.sleep(0.3)
    assert _wait_valid(app)
    for n, (x, y) in before.items():
        o = app.snapshot.robots[n]
        assert abs(o.x - x) < 0.01 and abs(o.y - y) < 0.01
    assert c.get("/api/snapshot.jpg").status_code == 200
    # back to the whole image
    assert c.post("/api/cameras/main/crop", json={"mode": "none"}).json()["crop"] is None
    assert app.cfg.camera.crop is None
    assert c.post("/api/cameras/nope/crop", json={"mode": "none"}).status_code == 404


def test_safety_patch(app):
    c = TestClient(create_web_app(app))
    s = dict(app.cfg.safety.model_dump(), request_timeout=2.5)
    assert c.patch("/api/config/safety?save=true", json=s).status_code == 200
    assert app.cfg.safety.request_timeout == 2.5
