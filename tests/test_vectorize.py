import io
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import vectorize as V

ezdxf = pytest.importorskip("ezdxf")


def drawing(px=400):
    k = 8
    im = Image.new("L", (px * k, px * k), 255)
    d, u = ImageDraw.Draw(im), px * k / 100
    d.rectangle((10 * u, 10 * u, 50 * u - 1, 30 * u - 1), fill=0)
    d.ellipse((60 * u, 10 * u, 90 * u, 40 * u), fill=0)
    d.ellipse((70 * u, 20 * u, 80 * u, 30 * u), fill=255)
    d.polygon([(10 * u, 90 * u), (30 * u, 45 * u), (50 * u, 90 * u)], fill=0)
    return np.asarray(im.resize((px, px), Image.BOX))


@pytest.mark.parametrize("px", [400, 1200])
def test_known_shapes_keep_size_corners_and_holes(px):
    art = V.vectorize(drawing(px), 80)
    assert art.stats["contours"] == 4 and art.stats["holes"] == 1
    tolerance = 0.5 * art.stats["mm_per_px"]
    square, ring, hole, triangle = (
        min(art.contours, key=lambda c: abs(c.area - area)) for area in (800, 706.9, 78.5, 900))
    assert (square.corners, len(square.segments)) == (4, 4)
    assert (triangle.corners, len(triangle.segments)) == (3, 3)
    assert ring.corners == hole.corners == 0
    assert hole.hole and not ring.hole
    for contour, size in ((square, (40, 20)), (ring, (30, 30)), (hole, (10, 10)), (triangle, (40, 45))):
        points = V.flatten(contour.segments, 0.002)
        assert np.ptp(points, axis=0) == pytest.approx(size, abs=2 * tolerance)


def test_exports_are_closed_and_in_millimetres():
    art = V.vectorize(drawing(), 80)
    for contour in art.contours:
        for before, after in zip(contour.segments, contour.segments[1:] + contour.segments[:1]):
            assert np.array_equal(before[-1], after[0])
    svg = V.to_svg(art)
    assert 'width="80.0000mm"' in svg and svg.count("Z") == 4 and not re.search("nan|inf", svg)
    doc = ezdxf.read(io.StringIO(V.to_dxf(art)))
    assert not doc.audit().errors and doc.units == ezdxf.units.MM
    assert len(doc.modelspace()) == sum(len(c.segments) for c in art.contours)


def test_inverted_image_gives_the_same_outline():
    a, b = V.vectorize(drawing(), 80), V.vectorize(255 - drawing(), 80, threshold=128, invert=True)
    assert sorted(c.area for c in a.contours) == pytest.approx(sorted(c.area for c in b.contours), rel=0.01)


@pytest.mark.parametrize("kwargs", [{"width_mm": 0}, {"width_mm": float("nan")}, {"width_mm": 80, "threshold": 0}])
def test_invalid_parameters_are_rejected(kwargs):
    with pytest.raises(ValueError):
        V.vectorize(drawing(), **kwargs)


def test_blank_image_is_rejected():
    with pytest.raises(ValueError, match="ninguna forma"):
        V.vectorize(np.full((50, 50), 255, np.uint8), 80)
