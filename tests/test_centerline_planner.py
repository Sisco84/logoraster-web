from pathlib import Path
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import lr_engine as E


def test_zhang_suen_skeleton_thins_a_stroke_without_leaving_target():
    mask = np.zeros((35, 55), dtype=bool)
    mask[12:23, 6:49] = True

    skeleton = E._zhang_suen_skeleton(mask)
    paths = E._trace_centerline_paths(skeleton)

    assert skeleton.any()
    assert skeleton.sum() < mask.sum()
    assert np.all(~skeleton | mask)
    assert paths
    assert all(len(path) >= 2 for path in paths)


def test_centerline_strategy_generates_real_nc_and_keeps_default_islands(tmp_path):
    source = tmp_path / "stroke.png"
    output = tmp_path / "centerline.nc"
    image = np.full((48, 96), 255, dtype=np.uint8)
    image[18:30, 12:84] = 0
    Image.fromarray(image, mode="L").save(source)

    result = E.png_to_gcode(
        str(source), str(output),
        size_x_mm=48, size_y_mm=24, keep_ratio=False, crop=True,
        threshold=128, depth_mm=0.8, step_mm=0.8,
        tool_angle=90, tool_diameter=6.35, tool_tip_diameter=0.2,
        tool_cut_length=6, feed_cut=600, feed_plunge=180, rapid=5000,
        z_safe=10, z_travel=1, spindle=10000, planner="centerline",
    )
    text = output.read_text(encoding="utf-8")

    assert result["planner"] == "centerline"
    assert result["chains"] >= 1
    assert "CONTORNEADO POR LINEA CENTRAL" in text
    assert "(planificador centerline" in text
    assert "G1" in text
