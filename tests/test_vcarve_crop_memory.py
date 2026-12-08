import numpy as np

from app import _mask_crop_bounds
from PIL import Image
import lr_engine as E


def test_vcarve_crop_bounds_match_full_foreground_extent_without_2d_nonzero(monkeypatch):
    mask = np.zeros((7, 11), dtype=bool)
    mask[2:6, 3:9] = True
    original_nonzero = np.nonzero

    def guarded_nonzero(values):
        assert np.asarray(values).ndim == 1, "No full-image coordinate extraction is allowed"
        return original_nonzero(values)

    monkeypatch.setattr(np, "nonzero", guarded_nonzero)

    assert _mask_crop_bounds(mask) == (3, 2, 9, 6)


def test_vcarve_crop_bounds_return_none_for_empty_masks_and_cover_inversion():
    empty = np.zeros((5, 8), dtype=bool)
    assert _mask_crop_bounds(empty) is None

    mask = np.zeros((5, 8), dtype=bool)
    mask[1:4, 2:7] = True
    inverted = ~mask

    assert _mask_crop_bounds(mask) == (2, 1, 7, 4)
    assert _mask_crop_bounds(inverted) == (0, 0, 8, 5)



def test_vcarve_engine_crop_uses_reduced_bounds_without_2d_nonzero(monkeypatch):
    image = Image.new("L", (11, 7), 255)
    pixels = image.load()
    for y in range(2, 6):
        for x in range(3, 9):
            pixels[x, y] = 0

    original_nonzero = np.nonzero

    def guarded_nonzero(values):
        assert np.asarray(values).ndim == 1, "The V-Carve engine must not expand all foreground coordinates"
        return original_nonzero(values)

    monkeypatch.setattr(E.np, "nonzero", guarded_nonzero)

    cropped = E._cropped(image, 128, False, True)
    assert cropped.size == (6, 4)
    assert cropped.getpixel((0, 0)) == 0


def test_vcarve_engine_crop_preserves_empty_and_inverted_mask_semantics():
    blank = Image.new("L", (9, 6), 255)
    assert E._cropped(blank, 128, False, True).size == blank.size

    black = Image.new("L", (9, 6), 0)
    assert E._cropped(black, 128, True, True).size == black.size

    image = Image.new("L", (9, 6), 255)
    for y in range(1, 4):
        for x in range(2, 7):
            image.putpixel((x, y), 0)
    assert E._cropped(image, 128, True, True).size == (9, 6)



def test_zdepth_heightmap_aspect_uses_reduced_crop_bounds(monkeypatch):
    gray = Image.new("L", (11, 7), 0)
    for y in range(2, 6):
        for x in range(3, 9):
            gray.putpixel((x, y), 255)

    original_nonzero = np.nonzero

    def guarded_nonzero(values):
        assert np.asarray(values).ndim == 1, "Heightmap aspect must not materialize full coordinate arrays"
        return original_nonzero(values)

    monkeypatch.setattr(E.np, "nonzero", guarded_nonzero)

    assert E.heightmap_aspect(gray, invert=False, crop_black=True, black_threshold=0) == (6, 4)
    assert E.heightmap_aspect(gray, invert=True, crop_black=True, black_threshold=0) == gray.size


def test_vcarve_fabricability_and_generated_metrics_use_shared_mask_bounds():
    source = E._mask_crop_bounds(np.pad(np.ones((4, 6), dtype=bool), ((2, 1), (3, 2))))
    assert source == (3, 2, 9, 6)
    assert (source[2] - source[0], source[3] - source[1]) == (6, 4)
