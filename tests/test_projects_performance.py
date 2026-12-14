import time

import pytest
from fastapi.testclient import TestClient

from tango_mw.app import App
from tango_mw.config import AppConfig
from tango_mw.control.base import RobotState
from tango_mw.control.goal import Goal, drive_to
from tango_mw.projects import ProjectStore
from tango_mw.vision.performance import CameraPerformance, ScenePerformance
from tango_mw.vision.tracker import RobotObservation, WorldSnapshot
from tango_mw.vision.trials import summarise
from tango_mw.web.server import create_web_app


@pytest.fixture
def installation(tmp_path):
    cfg = AppConfig(camera={"source": "synthetic"}, ros={"bus": "loopback"}, plugins={"dirs": []})
    app = App(cfg, tmp_path / "config.yaml", base_dir=tmp_path)
    app.start()
    deadline = time.time() + 5
    while not app.snapshot.valid and time.time() < deadline:
        time.sleep(.05)
    assert app.snapshot.valid
    yield app, TestClient(create_web_app(app))
    app.stop()


def test_project_roundtrip_progress_calibration_and_safe_load(installation, tmp_path):
    app, client = installation
    project = client.post("/api/projects", json={"name": "Test arena"}).json()
    pid = project["id"]
    assert client.patch(f"/api/projects/{pid}", json={"step": "recognition", "preparation": {"robot1": {"driver": True}}}).status_code == 200
    cfg = app.cfg.model_copy(deep=True)
    cfg.robots[0].calibration.calibrated_at = "test-calibration"
    app.apply_config(cfg)
    app.save()
    app.handle_request("robot1", {"linear": .1, "angular": 0})
    result = client.post(f"/api/projects/{pid}/load")
    assert result.status_code == 200
    assert app.manager.estop and app.manager.robots["robot1"].request.stop
    export = client.get(f"/api/projects/{pid}/export").json()
    assert export["config"]["robots"][0]["calibration"]["calibrated_at"] == "test-calibration"
    assert export["step"] == "recognition" and export["preparation"]["robot1"]["driver"]
    reopened = ProjectStore(tmp_path / "projects")
    assert reopened.active_id == pid and reopened.get(pid)["step"] == "recognition"
    assert client.patch(f"/api/projects/{pid}", json={"step": "made-up"}).status_code == 400
    assert client.get("/api/projects/invalid").status_code == 400


def test_empty_robot_project_preserves_camera_field_and_recognition(installation):
    app, client = installation
    cfg = app.cfg.model_copy(deep=True)
    cfg.detector.decimate = 1.5
    cfg.world.pose_smoothing = .45
    app.apply_config(cfg)
    result = client.post("/api/projects", json={"name": "New robots", "empty": True})
    assert result.status_code == 200
    assert app.cfg.robots == []
    assert app.cfg.camera == cfg.camera and app.cfg.world == cfg.world
    assert app.cfg.detector == cfg.detector


def test_field_patch_preserves_background_calibration(installation):
    app, client = installation
    cfg = app.cfg.model_copy(deep=True)
    cfg.robots[0].calibration.linear_gain = 2.5
    app.apply_config(cfg)
    response = client.patch("/api/config/values", json={"changes": [{"path": ["detector", "decimate"], "value": 2}]})
    assert response.status_code == 200
    assert app.cfg.robots[0].calibration.linear_gain == 2.5
    assert client.patch("/api/config/values", json={"changes": [{"path": ["world", "min_tags"], "value": 1}]}).status_code == 400
    assert app.cfg.world.min_tags >= 4
    assert client.post("/api/robots", json={"name": "robot3", "tag_id": 0}).status_code == 400


def test_rates_use_processed_frames_and_complete_scene_cycles():
    camera = CameraPerformance()
    camera.add(10, True, 0, now=0)
    camera.add(20, False, 1, now=.1)
    info = camera.describe(now=.1)
    assert info["processed_fps"] == pytest.approx(10)
    assert camera.describe(now=.15)["processed_fps"] == pytest.approx(10)
    assert info["work_mean_ms"] == pytest.approx(15)
    assert info["global_search_hz"] == 0  # no global search in the measured interval
    assert camera.describe(now=4)["processed_fps"] is None
    scene = ScenePerformance(["a", "b"])
    snap = WorldSnapshot(robots={"a": RobotObservation("a", 10, visible=True, last_seen=1)})
    scene.add(snap, now=0)
    assert scene.describe(now=0)["scene_hz"] is None
    snap.robots["b"] = RobotObservation("b", 11, visible=True, last_seen=1)
    scene.add(snap, now=.1)
    snap.robots["a"].last_seen = 2
    scene.add(snap, now=.2)
    snap.robots["b"].last_seen = 2
    scene.add(snap, now=.3)
    assert scene.describe(now=.3)["scene_hz"] == pytest.approx(5)
    scene.add(snap, now=.4)  # republishing the same observations does not add a fresh scene cycle
    assert scene.describe(now=.4)["scene_hz"] < 5
    snap.robots["a"].last_seen = 1  # an older view must not be counted as a fresh observation
    scene.add(snap, now=.45)
    assert len(scene.times["a"]) == 2


def test_losses_are_events_not_missing_frames():
    rows = []
    for t, observed in [(0, True), (.1, False), (.2, False), (.4, True), (.5, False)]:
        rows.append({"t": t, "speed_m_s": None, "pipelines": {"klt": {"observed": observed,
                     "source": "klt" if observed else None, "center_px": [10, 20] if observed else None, "ms": 2}}})
    result = summarise(rows, .8)["pipelines"]["klt"]
    assert result["losses"] == 2
    assert result["missed_fraction"] == pytest.approx(.6)
    assert result["longest_interruption_ms"] == pytest.approx(300)
    assert result["recovered_interruptions"] == 1


def test_corner_reads_count_misses_only_on_boundary_checks():
    camera = CameraPerformance()
    camera.add(4, True, 0, now=1, corners=[1, 2])
    camera.add(4, False, 0, now=1.1)  # optical flow frame, no boundary check
    camera.add(4, True, 0, now=1.2, corners=[2])
    camera.add(4, True, 0, now=1.3, corners=[1, 2])
    reads = camera.describe_corners([1, 2], now=2)
    assert reads["samples"] == 3
    assert reads["tags"][1] == {"seen": 2, "latest": True, "losses": 1}
    assert reads["tags"][2] == {"seen": 3, "latest": True, "losses": 0}
    assert camera.describe_corners([1], now=6)["samples"] == 0


def test_robot_coverage_report_does_not_infer_unvisited_areas(installation):
    app, client = installation
    started = client.post("/api/vision/trials", json={
        "camera": "main", "tag_id": 10, "duration": 2, "motion": "coverage",
    })
    assert started.status_code == 200, started.text
    deadline = time.monotonic() + 5
    while app.trials.active and time.monotonic() < deadline:
        time.sleep(.05)
    report = client.get(f'/api/vision/trials/{started.json()["id"]}').json()
    assert report["status"] == "complete" and report["synthetic"]
    coverage = report["summary"]["coverage"]
    assert len(coverage["zones"]) == 1
    assert coverage["fresh_samples"] > 0
    assert report["settings"]["installation"]["tag_id"] == 10


def test_web_driving_does_not_count_as_simulation_traffic(installation):
    app, client = installation
    move = client.post("/api/robots/robot1/request", json={"linear": .08, "angular": 0})
    assert move.status_code == 200
    assert client.get("/api/status").json()["gama"]["last_request_age"] is None
    app.bus.inject_request('{"robot":"robot1","linear":0,"angular":0}')
    assert client.get("/api/status").json()["gama"]["last_request_age"] is not None


def test_trial_records_real_frames_and_marks_changed_settings(installation):
    app, client = installation
    assert client.post("/api/vision/trials", json={"camera": "missing", "tag_id": 10}).status_code == 409
    assert client.post("/api/vision/trials", json={"camera": "main", "tag_id": 0}).status_code == 409
    started = client.post("/api/vision/trials", json={"camera": "main", "tag_id": 10, "duration": 2, "motion": "stationary"})
    assert started.status_code == 200, started.text
    assert client.post("/api/vision/trials", json={"camera": "main", "tag_id": 10}).status_code == 409
    time.sleep(.3)
    client.patch("/api/config/values", json={"changes": [{"path": ["detector", "decimate"], "value": 1.5}]})
    deadline = time.time() + 3
    while app.trials.active and time.time() < deadline:
        time.sleep(.05)
    report = client.get(f'/api/vision/trials/{started.json()["id"]}').json()
    assert report["status"] == "interrupted" and "settings changed" in report["reason"]
    assert report["synthetic"] and report["total_frames"] > 0
    assert report["config"]["detector"]["decimate"] == 1
    assert client.get("/api/vision/trials").json()["trials"][0]["id"] == report["id"]


def test_controlled_trial_requires_calibration_and_stops_on_cancel(installation):
    app, client = installation
    body = {"camera": "main", "tag_id": 10, "duration": 2, "motion": "robot", "speed": .1}
    assert client.post("/api/vision/trials", json=body).status_code == 409
    cfg = app.cfg.model_copy(deep=True)
    cfg.robots[0].calibration.calibrated_at = "test"
    app.apply_config(cfg)
    time.sleep(.15)
    response = client.post("/api/vision/trials", json=body)
    assert response.status_code == 200, response.text
    time.sleep(.2)
    client.delete("/api/vision/trials/current")
    deadline = time.time() + 3
    while app.trials.active and time.time() < deadline:
        time.sleep(.05)
    assert app.trials.last["status"] == "interrupted"
    assert not app.manager.robots["robot1"].goal.active
    assert app.manager.robots["robot1"].request.stop


def test_trial_goal_never_exceeds_requested_speed():
    cfg = AppConfig()
    state = RobotState("robot1", x=0, y=0, theta=0)
    result = drive_to(Goal(1, 0, speed_m_s=.05), state, cfg.goto, .5)
    assert result is not None and 0 < result.linear <= .05
