"""A camera that sees only 2-3 of the world tags still finds the field, from their corners."""
import math

import numpy as np
import pytest

from tango_mw.config import AppConfig
from tango_mw.frames import apply_h
from tango_mw.vision.detector import TagDetection
from tango_mw.vision.tracker import Tracker

# a camera looking at the field at an angle: world (m) -> image (px)
H_TRUE = np.array([[420.0, -180.0, 300.0], [60.0, 160.0, 500.0], [0.05, -0.35, 1.0]])
YAWS = {0: 0.0, 1: math.pi / 2, 2: math.pi, 3: 0.3}  # laid in every direction, one askew
SIDE = 0.12  # the real tags are larger than the configured 0.10


def _det(tid, x, y):
    W = Tracker._tag_corners_world(x, y, YAWS[tid], SIDE)
    Hi = np.linalg.inv(np.linalg.inv(H_TRUE))  # image = H_TRUE(world)
    return TagDetection(tid, apply_h(Hi, np.array(W)))


def _tracker():
    cfg = AppConfig()
    return Tracker(cfg.world, cfg.camera, []), {t.id: (t.x, t.y) for t in cfg.world.tags}


def _field_error(snap, pos):
    Hw = np.linalg.inv(H_TRUE)  # image -> world, the truth
    pts = apply_h(H_TRUE, np.array([[0.2, 0.3], [1.2, 1.1], [0.75, 0.75]]))
    return float(np.max(np.linalg.norm(apply_h(snap.H, pts) - apply_h(Hw, pts), axis=1)))


def test_three_tags_laid_in_any_direction_give_the_field():
    tr, pos = _tracker()
    snap = tr.process([_det(i, *pos[i]) for i in (1, 2, 3)], 1.0, (1280, 960))
    assert snap.H is not None and tr.partial
    assert _field_error(snap, pos) < 0.02  # m


def test_shapes_measured_with_four_tags_then_two_are_enough():
    tr, pos = _tracker()
    tr.process([_det(i, *pos[i]) for i in (0, 1, 2, 3)], 1.0, (1280, 960))
    assert tr.tag_shapes[1][0] == pytest.approx(math.pi / 2, abs=0.01) and tr.tag_shapes[2][1] == pytest.approx(SIDE, rel=0.02)
    other, _ = _tracker()
    other.tag_shapes = dict(tr.tag_shapes)  # what the app shares between cameras
    snap = other.process([_det(i, *pos[i]) for i in (2, 3)], 1.0, (1280, 960))
    assert snap.H is not None and _field_error(snap, pos) < 0.02


def test_two_unknown_tags_are_not_enough():
    tr, pos = _tracker()
    snap = tr.process([_det(i, *pos[i]) for i in (2, 3)], 1.0, (1280, 960))
    assert snap.H is None
