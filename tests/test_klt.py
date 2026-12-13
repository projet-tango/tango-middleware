"""Image-based KLT checks with known motion; these are not real-camera performance claims."""
import json
import time

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tango_mw.app import App
from tango_mw.config import AppConfig, DetectorConfig
from tango_mw.vision.detector import TagDetector, render_tag
from tango_mw.vision.klt import KLTDetector
from tango_mw.vision.pipeline import VisionPipeline
from tango_mw.vision.quality import SetupChecks
from tango_mw.vision.synthetic import SyntheticSource
from tango_mw.vision.tracker import Tracker
from tango_mw.web.server import create_web_app


def scene(robot=10):
    gray = np.full((480, 640), 170, np.uint8)
    for tid, x, y, side in [(0, 30, 30, 60), (robot, 220, 200, 80)]:
        tag = render_tag("tag36h11", tid, side)
        gray[y:y + tag.shape[0], x:x + tag.shape[1]] = tag
    return gray


def moved(gray, frame):
    M = cv2.getRotationMatrix2D((280, 260), frame * 2.0, 1.0)
    M[:, 2] += (frame * 3, frame * 2)
    return cv2.warpAffine(gray, M, (gray.shape[1], gray.shape[0]), borderValue=170), M


def by_id(dets):
    return {d.id: d for d in dets}


def test_klt_measures_translation_rotation_and_preserves_corner_order():
    gray = scene()
    det = KLTDetector(DetectorConfig(mode="klt"), [10], [0])
    first = by_id(det.detect(gray, 0.0))
    assert first[10].source == "decoded"
    for k in range(1, 5):
        image, M = moved(gray, k)
        current = by_id(det.detect(image, k / 30))
        assert current[10].source == "klt"
        truth = cv2.transform(first[10].corners[None].astype(np.float32), M)[0]
        assert np.linalg.norm(current[10].corners - truth, axis=1).max() < 1.5
        assert current[10].decode_age == pytest.approx(k / 30)
        assert 0 not in current  # scheduled field checks are not invented between scans
        assert not det.global_search


def test_local_decoding_and_global_discovery_follow_their_own_intervals():
    det = KLTDetector(DetectorConfig(mode="klt", klt={"global_interval": 6, "redetect_interval": 3}), [10], [0])
    sources, globals_ = [], []
    for k in range(13):
        ds = by_id(det.detect(scene(), k / 30))
        sources.append(ds[10].source)
        globals_.append(det.global_search)
    assert [k for k, value in enumerate(globals_) if value] == [0, 6, 12]
    assert sources[3] == sources[9] == "local"
    assert sources[1] == "klt"
    assert det.world_sample


def test_field_is_checked_locally_and_skipped_frames_do_not_count_as_losses():
    cfg = AppConfig(camera={"source": "synthetic"}, detector={"mode": "klt"})
    frame = SyntheticSource(cfg).read()[1]
    pipeline = VisionPipeline(cfg.detector, [r.tag_id for r in cfg.robots], [t.id for t in cfg.world.tags])
    tracker = Tracker(cfg.world, cfg.camera, cfg.robots)
    checks = SetupChecks(window=12)
    for k in range(12):
        ds = pipeline.detect(frame, k / 30)
        snap = tracker.process(ds, k / 30, (frame.shape[1], frame.shape[0]), 30)
        if k == 5:
            assert by_id(ds)[0].source == "local"
        checks._next = 0.0
        checks.update(frame, ds, snap, cfg, 30, world_sample=pipeline.world_sample)
    field = next(c for c in checks.result["checks"] if c["id"] == "world_tags")
    assert field["status"] == "ok"
    assert len([h for h in checks.world_history if h is not None]) == 3


def test_occlusion_is_not_published_as_a_frozen_or_predicted_pose():
    gray = scene()
    det = KLTDetector(DetectorConfig(mode="klt"), [10], [0])
    det.detect(gray, 0.0)
    hidden = gray.copy()
    hidden[190:330, 210:350] = 170
    assert 10 not in by_id(det.detect(hidden, 1 / 30))
    recovered = by_id(det.detect(gray, 2 / 30))[10]
    assert recovered.source == "local"


def test_flow_expires_without_a_fresh_id_decode(monkeypatch):
    cfg = DetectorConfig(mode="klt", klt={"max_decode_age": 0.1})
    det = KLTDetector(cfg, [10], [0])
    det.detect(scene(), 0.0)
    monkeypatch.setattr(det.decoder, "_detect_gray", lambda *a, **kw: [])
    assert by_id(det.detect(scene(), 0.05))[10].source == "klt"
    assert 10 not in by_id(det.detect(scene(), 0.11))


def test_local_reacquisition_does_not_assign_another_tags_id():
    cfg = DetectorConfig(mode="klt", klt={"max_decode_age": 0.1})
    det = KLTDetector(cfg, [10], [0])
    det.detect(scene(), 0.0)
    assert 10 not in by_id(det.detect(scene(robot=11), 0.15))


def test_long_gap_and_nonincreasing_timestamps_reset_flow():
    det = KLTDetector(DetectorConfig(mode="klt"), [10], [0])
    for now in (0.0, 0.8, 0.7):
        ds = by_id(det.detect(scene(), now))
        assert det.global_search and ds[10].source == "decoded"


def test_global_pass_discovers_previously_unseen_robots():
    cfg = DetectorConfig(mode="klt", klt={"global_interval": 3})
    det = KLTDetector(cfg, [10], [0])
    hidden = scene()
    hidden[190:330, 210:350] = 170
    det.detect(hidden, 0.0)
    assert 10 not in by_id(det.detect(scene(), 1 / 30))
    assert 10 not in by_id(det.detect(scene(), 2 / 30))
    assert by_id(det.detect(scene(), 3 / 30))[10].source == "decoded"


@pytest.mark.parametrize("mode", ["detection", "klt"])
def test_comparison_is_independent_and_only_selected_output_is_used(mode):
    cfg = DetectorConfig(mode=mode, compare=True)
    pipe = VisionPipeline(cfg, [10], [0])
    for k in range(20):
        result = by_id(pipe.detect(scene(), k / 30))
        if k == 1:
            assert result[10].source == ("klt" if mode == "klt" else "decoded")
    report = pipe.report
    assert report["pipelines"]["detection"]["global_searches"] == 20
    assert report["pipelines"]["klt"]["global_searches"] == 2
    assert report["agreement"]["10"]["both"] == 20
    assert report["agreement"]["10"]["center_px"] < 1.0
    assert all(s["robots"]["10"]["coverage"] == 1 for s in report["pipelines"].values())
    json.dumps(report, allow_nan=False)


def test_shadow_detections_do_not_seed_klt(monkeypatch):
    pipe = VisionPipeline(DetectorConfig(mode="detection", compare=True), [10], [0])
    # Establish the context, then remove all KLT state and blind its decoder.
    pipe.detect(scene(), 0.0)
    klt = pipe.engines["klt"]
    klt.tracks.clear()
    klt.seeds.clear()
    monkeypatch.setattr(klt.decoder, "_detect_gray", lambda *a, **kw: [])
    for k in range(1, 10):
        assert 10 in by_id(pipe.detect(scene(), k / 30))
        assert not klt.tracks and not klt.seeds
    assert pipe.report["agreement"]["10"]["detection_only"] == 9


@pytest.mark.parametrize("mode", ["detection", "klt"])
def test_comparison_off_runs_only_one_engine(mode):
    pipe = VisionPipeline(DetectorConfig(mode=mode), [10], [0])
    assert set(pipe.engines) == {mode}
    pipe.detect(scene(), 0.0)
    assert set(pipe.report["pipelines"]) == {mode}


def test_crop_origin_and_frame_size_changes_reset_even_at_same_resolution():
    pipe = VisionPipeline(DetectorConfig(mode="klt"), [10], [0])
    pipe.detect(scene(), 0.0, context=(0, 0))
    assert by_id(pipe.detect(scene(), 1 / 30, context=(0, 0)))[10].source == "klt"
    assert by_id(pipe.detect(scene(), 2 / 30, context=(20, 0)))[10].source == "decoded"
    bigger = cv2.copyMakeBorder(scene(), 0, 10, 0, 10, cv2.BORDER_CONSTANT, value=170)
    assert by_id(pipe.detect(bigger, 3 / 30, context=(20, 0)))[10].source == "decoded"


def test_default_pipeline_matches_legacy_detector():
    gray = scene()
    expected = by_id(TagDetector(DetectorConfig()).detect(gray, 0.0))
    pipe = VisionPipeline(DetectorConfig(), [10], [0])
    actual = by_id(pipe.detect(gray, 0.0))
    assert actual.keys() == expected.keys()
    for tid in expected:
        np.testing.assert_array_equal(actual[tid].corners, expected[tid].corners)


def test_toggle_validation_persistence_and_camera_diagnostics(tmp_path):
    cfg = AppConfig(camera={"source": "synthetic"}, ros={"bus": "loopback"}, plugins={"dirs": []})
    app = App(cfg, tmp_path / "config.yaml", base_dir=tmp_path)
    client = TestClient(create_web_app(app))
    data = cfg.detector.model_dump()
    data.update(mode="klt", compare=True)
    assert client.patch("/api/config/detector?save=true", json=data).status_code == 200
    assert app.cfg.detector.mode == "klt" and app.cfg.detector.compare
    assert "mode: klt" in app.config_path.read_text()
    app.detector.detect(scene(), 0.0)
    report = client.get("/api/cameras/status").json()[0]["vision"]
    assert report["mode"] == "klt" and set(report["pipelines"]) == {"klt", "detection"}
    export = client.get("/api/vision/measurements")
    assert export.status_code == 200 and 'attachment;' in export.headers["content-disposition"]
    exported = export.json()["cameras"][0]["vision"]
    assert exported["settings"]["mode"] == "klt" and exported["settings"]["compare"]
    assert set(exported["pipelines"]) == {"klt", "detection"}
    data.update(mode="detection", compare=False)
    assert client.patch("/api/config/detector", json=data).status_code == 200
    assert set(app.detector.engines) == {"detection"}
    assert not app.detector.report["pipelines"]  # fresh comparison window after a toggle
    data["klt"]["global_interval"] = 0
    assert client.patch("/api/config/detector", json=data).status_code == 400
    with pytest.raises(ValidationError):
        DetectorConfig(klt={"max_decode_age": 0})


@pytest.mark.parametrize("compare", [False, True])
def test_live_camera_control_publication_and_hot_toggle(tmp_path, compare):
    cfg = AppConfig(camera={"source": "synthetic"}, ros={"bus": "loopback"}, plugins={"dirs": []},
                    detector={"mode": "klt", "compare": compare})
    app = App(cfg, base_dir=tmp_path)
    app.start()
    try:
        deadline = time.time() + 5
        observed_klt = False
        while time.time() < deadline:
            world = app.world_json()
            observed_klt |= any(r["observation_source"] == "klt" for r in world["robots"].values())
            if observed_klt and app.detector.frames >= 12:
                break
            time.sleep(0.01)
        assert observed_klt and app.snapshot.valid
        assert all(r.visible for r in app.snapshot.robots.values())
        report = app.cameras_status()[0]["vision"]
        assert report["mode"] == "klt" and report["compare"] == compare
        assert report["pipelines"]["klt"]["global_searches"] < report["pipelines"]["klt"]["frames"]
        # Cropping retains full-image poses and resets image-space flow.
        client = TestClient(create_web_app(app))
        assert client.post("/api/cameras/main/crop", json={"mode": "field"}).status_code == 200
        old_detector = app.detector
        data = app.cfg.detector.model_dump()
        data.update(mode="detection", compare=False)
        assert client.patch("/api/config/detector", json=data).status_code == 200
        assert app.detector is not old_detector
        deadline = time.time() + 3
        while time.time() < deadline and app.detector.frames < 3:
            time.sleep(0.01)
        assert app.detector.frames >= 3 and app.snapshot.valid
        assert all(r.observation_source != "klt" for r in app.snapshot.robots.values())
    finally:
        app.stop()
