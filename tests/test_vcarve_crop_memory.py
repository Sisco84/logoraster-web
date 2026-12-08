import numpy as np

from app import _mask_crop_bounds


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
