"""A fixed boundary tag decoded in one frame out of two must not make the field flicker."""
import numpy as np

from tango_mw.vision.detector import TagDetection
from test_partial_field import _det, _tracker


def test_tag_missed_every_other_frame_is_held():
    tr, pos = _tracker()
    seen = []
    for k in range(20):
        ids = (1, 2, 3) if k % 2 == 0 else (2, 3)  # tag 1 is decoded half the time
        snap = tr.process([_det(i, *pos[i]) for i in ids], 1.0 + k / 30, (1280, 960))
        seen.append(snap.world_tags_visible)
        assert snap.H is not None
    assert all(1 in s for s in seen)  # never flickers
    assert snap.held and snap.held[0].id == 1  # the last frame used it from memory, and says so


def test_held_tag_expires():
    tr, pos = _tracker()
    tr.process([_det(i, *pos[i]) for i in (1, 2, 3)], 1.0, (1280, 960))
    snap = tr.process([_det(i, *pos[i]) for i in (2, 3)], 1.0 + tr.world.tag_hold + 0.1, (1280, 960))
    assert 1 not in snap.world_tags_visible and not snap.held


def test_memory_dropped_when_the_camera_moves():
    tr, pos = _tracker()
    tr.process([_det(i, *pos[i]) for i in (1, 2, 3)], 1.0, (1280, 960))
    moved = [TagDetection(d.id, d.corners + np.array([40.0, 0.0])) for d in (_det(i, *pos[i]) for i in (2, 3))]
    snap = tr.process(moved, 1.1, (1280, 960))
    assert 1 not in snap.world_tags_visible and not snap.held
