"""Demo preparation: pairing check and motion test, robot after robot (synthetic camera + simulated robots)."""
import time

import pytest
from fastapi.testclient import TestClient

from tango_mw.app import App
from tango_mw.config import AppConfig
from tango_mw.web.server import create_web_app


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


def wait(app, timeout=40):
    deadline = time.time() + timeout
    while app.sequence.get("status") == "running" and time.time() < deadline:
        time.sleep(0.1)
    return app.sequence


def test_pairing_check_finds_swapped_tags(app):
    # the configuration says robot1 carries #11 and robot2 #10: the robots on the floor say otherwise
    app.assign_tag("robot1", 11)
    assert (app.cfg.robot("robot1").tag_id, app.cfg.robot("robot2").tag_id) == (11, 10)
    app.sim.robots["robot1"].tag_id, app.sim.robots["robot2"].tag_id = 10, 11  # what is really stuck on them
    c = TestClient(create_web_app(app))
    assert c.post("/api/sequence", json={"kind": "identify"}).status_code == 200
    assert c.post("/api/sequence", json={"kind": "check"}).status_code == 400  # one at a time
    seq = wait(app)
    assert seq["status"] == "done", seq
    r = seq["results"]
    assert r["robot1"]["verdict"] == "changed" and r["robot1"]["tag_after"] == 10
    assert r["robot2"]["verdict"] == "confirmed" and r["robot2"]["tag_after"] == 11
    assert (app.cfg.robot("robot1").tag_id, app.cfg.robot("robot2").tag_id) == (10, 11)


def test_motion_test_ok_then_tag_backwards(app):
    seq = app.start_sequence("check", ["robot1"])
    seq = wait(app)
    res = seq["results"]["robot1"]
    assert res["verdict"] == "ok", res
    assert res["result"]["forward"]["along_m"] > 0.02 and res["result"]["turn"]["turned_deg"] > 8

    app.sim.robots["robot1"].tag_mount += 3.14159  # tag stuck the wrong way round
    time.sleep(0.5)
    app.start_sequence("check", ["robot1"])
    res = wait(app)["results"]["robot1"]
    assert res["verdict"] == "problem"
    assert "backwards" in res["result"]["forward"]["problem"]


def test_motion_test_needs_the_tag_seen(app):
    app.sim.robots["robot1"].tag_id = 42  # the robot carries another tag than the configured one
    time.sleep(1.0)
    app.start_sequence("check", ["robot1"])
    res = wait(app)["results"]["robot1"]
    assert res["verdict"] == "failed" and "not seen" in res["error"]
