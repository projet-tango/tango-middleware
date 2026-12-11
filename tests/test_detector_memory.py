"""Tags missed by the whole-image pass: cut by the image edge, or small and found again where they were."""
import cv2
import numpy as np

from tango_mw.config import DetectorConfig
from tango_mw.vision.detector import TagDetector, render_tag


def _scene(tag_id, side, x, y, size=(480, 640)):
    img = np.full(size, 170, np.uint8)
    t = render_tag("tag36h11", tag_id, side)
    h, w = t.shape[:2]
    y0, x0 = max(0, y), max(0, x)
    img[y0:y + h, x0:x + w] = t[y0 - y:h - max(0, y + h - size[0]), x0 - x:w - max(0, x + w - size[1])]
    return img, t.shape[0]


def test_a_tag_whose_margin_is_cut_by_the_image_edge_is_found():
    img, n = _scene(5, 90, 300, -10)  # its white margin runs off the top
    assert 5 in [d.id for d in TagDetector(DetectorConfig()).detect(img, now=0.0)]


def test_a_tag_missed_by_the_whole_image_is_found_where_it_was():
    img, n = _scene(7, 60, 200, 150)
    det = TagDetector(DetectorConfig())
    first = det.detect(img, now=0.0)
    truth = next(d for d in first if d.id == 7).corners
    whole = det._detect_gray
    det._detect_gray = lambda g, roi=False: whole(g, roi) if roi else []  # the whole-image pass now misses it
    again = det.detect(img, now=0.5)
    assert [d.id for d in again] == [7] and det.recovered == [7]
    assert np.abs(again[0].corners - truth).max() < 1.0  # back in full-image pixels
    # forgotten after a while: no search where nothing was seen for long
    det._detect_gray = lambda g, roi=False: []
    assert det.detect(img, now=0.5 + TagDetector.MEMORY_S + 0.1) == [] and not det._last
    det2 = TagDetector(DetectorConfig())
    det2._detect_gray = lambda g, roi=False: []
    assert det2.detect(img, now=0.0) == []  # never seen: nothing invented
