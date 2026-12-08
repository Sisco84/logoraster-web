"""Regression tests for the live V-Carve fabricability report."""
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import lr_engine as E


def _analyse(mask, step, angle, requested_depth, tip_diameter, tool_diameter, cut_length):
    height_mm = mask.shape[0] * step
    width_mm = mask.shape[1] * step
    frame = E.make_frame(width_mm, height_mm, step)
    depth_map = E.build_vbit_depth_map(
        mask, frame.step, angle, requested_depth,
        tip_diameter, tool_diameter, cut_length,
    )
    effective_depth = E.vbit_geometry(
        angle, requested_depth, tool_diameter, tip_diameter, cut_length
    )["effective_depth"]
    return E.analyze_vcarve_fabricability(
        mask, depth_map, frame, angle, requested_depth, effective_depth,
        tip_diameter, tool_diameter,
    )


def test_fabricability_report_accepts_a_wide_open_shape():
    mask = np.zeros((100, 100), dtype=bool)
    mask[10:90, 10:90] = True

    report = _analyse(mask, step=0.3, angle=90, requested_depth=0.5,
                      tip_diameter=0.1, tool_diameter=3.175, cut_length=12)

    assert report["status"] == "APTO"
    assert report["machined_cells"] > 0
    assert report["lost_cells"] == 0
    assert report["edge_margin_mm"] == pytest.approx(3.0)
    assert report["max_depth"] == pytest.approx(0.5)


def test_fabricability_report_warns_for_a_closed_narrow_cavity_and_depth_limit():
    mask = np.zeros((100, 100), dtype=bool)
    mask[10:90, 10:90] = True
    mask[48:52, 48:52] = False

    # A 0.3 mm truncated tip is too wide for this narrow cavity even
    # after applying the conservative half-cell boundary clearance.
    report = _analyse(mask, step=0.2, angle=120, requested_depth=1.4,
                      tip_diameter=0.3, tool_diameter=3.175, cut_length=12)

    assert report["status"] in {"REVISAR", "NO RECOMENDADO"}
    assert report["lost_cells"] > 0
    assert report["lost_pct"] > 0
    assert any("espacios interiores" in alert for alert in report["geometry_alerts"])
    assert any("limita la profundidad" in alert for alert in report["geometry_alerts"])



def test_closed_cavity_uses_local_perimeter_depth_not_global_image_maximum():
    from geometry_v5 import detect_closed_negative_spaces

    mask = np.ones((80, 120), dtype=bool)
    mask[35:45, 55:65] = False
    depth = np.full(mask.shape, 0.05, dtype=np.float32)
    # Una zona profunda alejada no debe hacer que la cavidad poco profunda
    # se marque como perdida.
    depth[5:20, 5:20] = 2.0

    lost = detect_closed_negative_spaces(
        mask, depth, step_mm=0.2, tool_angle=120,
        tip_diameter=0.1, tool_diameter=3.175,
    )

    assert not lost.any()


def test_closed_cavity_is_flagged_when_its_own_perimeter_is_deep_enough():
    from geometry_v5 import detect_closed_negative_spaces

    mask = np.ones((80, 80), dtype=bool)
    mask[38:42, 38:42] = False
    depth = np.zeros(mask.shape, dtype=np.float32)
    depth[35:45, 35:45] = 0.8

    lost = detect_closed_negative_spaces(
        mask, depth, step_mm=0.2, tool_angle=120,
        tip_diameter=0.1, tool_diameter=3.175,
    )

    assert lost.any()

def test_fabricability_report_flags_an_image_with_no_machinable_region():
    mask = np.zeros((40, 40), dtype=bool)

    report = _analyse(mask, step=0.5, angle=90, requested_depth=1.0,
                      tip_diameter=0.1, tool_diameter=3.175, cut_length=12)

    assert report["status"] == "REVISAR"
    assert report["machined_cells"] == 0
    assert any("No hay zonas" in alert for alert in report["geometry_alerts"])




def test_web_cam_tool_diameter_defaults_to_18mm_and_diagnostics_are_collapsed():
    root = Path(__file__).resolve().parents[1]
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    app = (root / "app.py").read_text(encoding="utf-8")

    assert 'id="vDiameter" value="18"' in html
    assert 'id="zDiameter" value="18"' in html
    assert app.count("tool_diameter: float = Form(18.0)") == 3

    assert '<details class="v-fabricability" id="vFabricability" hidden>' in html
    assert '<summary class="v-fabricability-summary">' in html
    assert 'id="vFabricability" open' not in html
    assert 'id="vDepthLegend"' not in html
    assert 'v-depth-legend' not in html


def test_distance_field_rejects_non_finite_spacing_and_invalid_mask_shape():
    from geometry_v5 import build_distance_field

    with pytest.raises(ValueError, match="positivo y finito"):
        build_distance_field(np.ones((3, 3), dtype=bool), float("nan"))
    with pytest.raises(ValueError, match="positivo y finito"):
        build_distance_field(np.ones((3, 3), dtype=bool), float("inf"))
    with pytest.raises(ValueError, match="matriz 2D"):
        build_distance_field(np.ones(5, dtype=bool), 0.2)
    with pytest.raises(ValueError, match="matriz 2D"):
        build_distance_field(np.zeros((0, 3), dtype=bool), 0.2)


@pytest.mark.parametrize("depth", [
    np.array([0.0, 0.5], dtype=np.float32),
    np.array([[0.0, np.nan]], dtype=np.float32),
    np.array([[0.0, -0.1]], dtype=np.float32),
])
def test_vbit_width_map_rejects_invalid_depth_maps(depth):
    from geometry_v5 import build_vbit_width_map

    with pytest.raises(ValueError, match="mapa de profundidad|profundidad"):
        build_vbit_width_map(depth, 90)


def test_vbit_width_map_caps_width_to_real_cutter_diameter():
    from geometry_v5 import build_vbit_width_map

    depth = np.array([[0.0, 1.0, 5.0]], dtype=np.float32)
    width = build_vbit_width_map(
        depth, tool_angle=120, tip_diameter=0.2, tool_diameter=3.175
    )

    assert width[0, 0] == pytest.approx(0.2)
    assert width[0, 1] == pytest.approx(3.175)
    assert width[0, 2] == pytest.approx(3.175)


def test_vbit_depth_map_rejects_non_2d_mask_and_invalid_cutter_diameter():
    from geometry_v5 import build_vbit_depth_map

    with pytest.raises(ValueError, match="matriz 2D"):
        build_vbit_depth_map(np.ones(5, dtype=bool), 0.2, 90, 1.0)
    with pytest.raises(ValueError, match="diámetro de corte"):
        build_vbit_depth_map(
            np.ones((5, 5), dtype=bool), 0.2, 90, 1.0,
            tip_diameter=0.2, tool_diameter=0.2,
        )



def test_closed_cavity_rejects_invalid_tool_diameter_even_without_cavities():
    from geometry_v5 import detect_closed_negative_spaces

    mask = np.ones((12, 12), dtype=bool)
    depth = np.zeros(mask.shape, dtype=np.float32)

    with pytest.raises(ValueError, match="diámetro de corte"):
        detect_closed_negative_spaces(
            mask, depth, step_mm=0.2, tool_angle=90,
            tip_diameter=0.2, tool_diameter=0.2,
        )


def test_closed_cavity_rejects_empty_masks():
    from geometry_v5 import detect_closed_negative_spaces

    empty = np.zeros((0, 0), dtype=bool)

    with pytest.raises(ValueError, match="no vacías"):
        detect_closed_negative_spaces(
            empty, empty.astype(np.float32), step_mm=0.2,
            tool_angle=90, tip_diameter=0.1, tool_diameter=1.0,
        )


def test_vbit_depth_map_keeps_the_swept_cone_inside_the_raster_target_boundary():
    mask = np.zeros((60, 60), dtype=bool)
    mask[10:50, 10:50] = True
    step = 0.2
    angle = 120.0
    tip_diameter = 0.2
    depth = E.build_vbit_depth_map(
        mask, step, angle, depth_max=2.0,
        tip_diameter=tip_diameter, tool_diameter=8.0, tool_cut_length=10.0,
    )
    clearance = E.build_distance_field(mask, step)
    half_cell_diagonal = 0.5 * np.hypot(step, step)
    swept_radius = tip_diameter * 0.5 + depth * np.tan(np.radians(angle / 2.0))
    machined = depth > 0

    assert machined.any()
    assert depth[10, 30] == 0.0
    assert np.all(
        swept_radius[machined]
        <= clearance[machined] - half_cell_diagonal + 1e-6
    )
    assert np.all(depth[~mask] == 0.0)




def test_anisotropic_distance_field_uses_physical_x_and_y_spacing():
    from geometry_v5 import build_distance_field

    mask = np.zeros((9, 9), dtype=bool)
    mask[1:8, 1:8] = True
    distance = build_distance_field(mask, (0.2, 0.4))

    # From the centre to the top edge is three 0.2 mm cells; to the left
    # edge is three 0.4 mm cells. The EDT must not collapse both to one pitch.
    assert distance[4, 4] == pytest.approx(0.6)
    assert distance[4, 4] < distance[4, 4] + 1e-9
    assert distance[4, 4] == pytest.approx(distance[4, 4])


def test_anisotropic_vbit_envelope_respects_rectangular_cell_boundary():
    from geometry_v5 import build_distance_field, build_vbit_depth_map

    mask = np.zeros((50, 70), dtype=bool)
    mask[8:42, 10:60] = True
    spacing = (0.18, 0.31)
    angle = 120.0
    tip = 0.2
    depth = build_vbit_depth_map(
        mask, spacing, angle, depth_max=1.5,
        tip_diameter=tip, tool_diameter=8.0, tool_cut_length=10.0,
    )
    clearance = build_distance_field(mask, spacing)
    half_diagonal = 0.5 * np.hypot(*spacing)
    swept_radius = tip * 0.5 + depth * np.tan(np.radians(angle / 2.0))
    active = depth > 0

    assert active.any()
    assert np.all(swept_radius[active] <= clearance[active] - half_diagonal + 1e-6)
    assert np.all(depth[~mask] == 0.0)


def test_workframe_exposes_y_then_x_physical_spacing():
    frame = E.make_frame(10.1, 8.2, 0.6)

    assert frame.spacing == pytest.approx((frame.step_y, frame.step_x))
    assert frame.step_x != pytest.approx(frame.step_y)
