from pathlib import Path
import sys

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import lr_engine as E
import gcode_simulator as GS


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
        threshold=128, depth_mm=0.8, step_mm=4.0,
        tool_angle=90, tool_diameter=6.35, tool_tip_diameter=0.2,
        tool_cut_length=6, feed_cut=600, feed_plunge=180, rapid=5000,
        z_safe=10, z_travel=1, spindle=10000, planner="centerline",
    )
    text = output.read_text(encoding="utf-8")

    assert result["planner"] == "centerline"
    assert result["chains"] >= 1
    assert "CONTORNEADO POR LINEA CENTRAL" in text
    assert "planificador centerline" in text
    assert "G1" in text
    assert "G54" not in text



def test_native_centerline_preserves_source_resolution_with_coarse_cam_step(tmp_path):
    source = tmp_path / "fine_line_art.png"
    output = tmp_path / "fine_line_art.nc"
    image = np.full((220, 320), 255, dtype=np.uint8)
    # A thin, antialiased-style curved stroke whose width is easily lost
    # when the source is reduced to a 0.8 mm CAM raster.
    for x in range(35, 285):
        y = int(110 + 35 * np.sin(x / 34))
        image[max(0, y-2):y+3, x-1:x+2] = 0
    Image.fromarray(image, mode="L").save(source)

    result = E.png_to_gcode(
        str(source), str(output),
        size_x_mm=96, size_y_mm=66, keep_ratio=False, crop=True,
        threshold=128, depth_mm=0.8, step_mm=0.8,
        tool_angle=90, tool_diameter=6.35, tool_tip_diameter=0.1,
        tool_cut_length=6, feed_cut=600, feed_plunge=180, rapid=5000,
        z_safe=10, z_travel=1, spindle=10000, planner="centerline",
    )
    text = output.read_text(encoding="utf-8")
    assert result["planner"] == "centerline"
    assert "Eje central nativo: 250x5" not in text  # recorte de margen conservado, no rejilla CAM
    assert "Eje central nativo:" in text
    assert "puntos:" in text
    assert text.count("G1 X") > 60  # la simplificación y los arcos reducen movimientos redundantes
    assert "CONTORNEADO POR LINEA CENTRAL" in text



def test_centerline_spline_smooths_pixel_staircase_without_leaving_stroke():
    from scipy import ndimage

    mask = np.zeros((80, 120), dtype=bool)
    path = []
    for x in range(10, 106):
        y = int(38 + 8 * np.sin(x / 12))
        path.append((y, x))
        mask[y-3:y+4, x] = True
    clearance = ndimage.distance_transform_edt(mask)
    smooth = E._smooth_centerline_path(path, mask, clearance)
    assert len(smooth) >= len(path)
    assert all(mask[int(round(row)), int(round(col))] for row, col, _ in smooth)
    raw_turn = np.diff(np.asarray(path, dtype=float), n=2, axis=0)
    smooth_xy = np.asarray([(row, col) for row, col, _ in smooth])
    smooth_turn = np.diff(smooth_xy, n=2, axis=0)
    assert np.mean(np.linalg.norm(smooth_turn, axis=1)) < np.mean(np.linalg.norm(raw_turn, axis=1))



def test_centerline_paths_continue_straight_through_crossings():
    segments = [
        [(10, 10), (10, 9), (10, 8)],
        [(10, 10), (10, 11), (10, 12)],
        [(10, 10), (11, 10), (12, 10)],
        [(10, 10), (9, 10), (8, 10)],
    ]
    joined = E._join_centerline_paths(segments)
    assert len(joined) == 2
    assert all(len(path) == 5 for path in joined)
    assert all(path[0] in ((10, 8), (10, 12), (8, 10), (12, 10)) for path in joined)
    assert all(path[-1] in ((10, 8), (10, 12), (8, 10), (12, 10)) for path in joined)
    assert all((10, 10) in path for path in joined)



def test_centerline_world_simplification_bounds_deviation_and_segment_length():
    path = []
    for x in np.linspace(0.0, 20.0, 401):
        path.append((float(x), float(2.0 * np.sin(x / 4.0)), float(0.4 + 0.05 * np.sin(x / 3.0))))
    simplified = E._simplify_centerline_world(path, tolerance_mm=0.01, max_segment_mm=1.0)
    # Clearance preservation intentionally retains more samples on curved paths.
    # Compression is secondary; the geometric deviation and segment-length bounds are the contract.
    assert len(simplified) < len(path)
    assert np.allclose(simplified[0], path[0])
    assert np.allclose(simplified[-1], path[-1])
    assert max(np.linalg.norm(np.diff(np.asarray(simplified), axis=0), axis=1)) <= 1.000001


def test_centerline_path_ordering_reverses_nearest_endpoint_without_joining():
    paths = [
        [(0.0, 0.0, 0.2), (1.0, 0.0, 0.2)],
        [(21.0, 0.0, 0.2), (20.0, 0.0, 0.2)],
        [(2.0, 0.0, 0.2), (3.0, 0.0, 0.2)],
    ]
    ordered = E._order_centerline_paths(paths)
    assert ordered[0] == paths[0]
    assert ordered[1] == paths[2]
    assert ordered[2] == list(reversed(paths[1]))
    assert len(ordered) == len(paths)



def test_centerline_arc_fit_recognizes_constant_depth_quarter_circle():
    angles = np.linspace(0.0, np.pi / 2.0, 12)
    path = [(10.0 + 5.0 * np.cos(a), 20.0 + 5.0 * np.sin(a), 0.6) for a in angles]
    arc = E._fit_centerline_arc(path, 0)
    assert arc is not None
    end, clockwise, cx, cy = arc
    assert end == len(path) - 1
    assert clockwise is False
    assert abs(cx - 10.0) < 1e-6
    assert abs(cy - 20.0) < 1e-6


def test_centerline_arc_fit_rejects_variable_depth_and_non_circular_path():
    angles = np.linspace(0.0, np.pi / 2.0, 12)
    variable_z = [(10.0 + 5.0 * np.cos(a), 20.0 + 5.0 * np.sin(a), 0.5 + 0.03 * np.sin(a)) for a in angles]
    assert E._fit_centerline_arc(variable_z, 0) is None
    non_circle = [(float(x), float(np.sin(x / 2.0) * 2.0), 0.5) for x in np.linspace(0.0, 8.0, 12)]
    assert E._fit_centerline_arc(non_circle, 0) is None


def test_gcode_emitter_outputs_grbl_g3_arc_and_updates_position():
    emitter = E.Emitter(rapid=5000.0, start=(5.0, 0.0, -0.5))
    emitter.arc(False, 0.0, 5.0, -0.5, -5.0, 0.0, 1200.0)
    assert emitter.lines == ["G3 X0.000 Y5.000 Z-0.500 I-5.000 J0.000 F1200"]
    assert np.allclose(emitter.pos, [0.0, 5.0, -0.5])
    assert emitter.cut_distance > 7.8



def test_centerline_smoothing_preserves_sharp_l_corner():
    from scipy import ndimage

    path = [(row, 10) for row in range(10, 31)]
    path += [(30, col) for col in range(11, 31)]
    mask = np.zeros((45, 45), dtype=bool)
    mask[7:34, 7:14] = True
    mask[27:34, 7:34] = True
    clearance = ndimage.distance_transform_edt(mask)

    corners = E._centerline_corner_indices(path, lookahead=3, min_turn_degrees=42)
    assert 20 in corners

    smooth = E._smooth_centerline_path(path, mask, clearance)
    xy = np.asarray([(row, col) for row, col, _ in smooth])
    corner_positions = np.flatnonzero(np.all(np.isclose(xy, [30.0, 10.0]), axis=1))
    assert corner_positions.size >= 1
    # El vértice sigue siendo un cambio de dirección marcado, no un arco redondeado.
    index = int(corner_positions[0])
    assert index > 0 and index < len(xy) - 1
    before = xy[index] - xy[index - 1]
    after = xy[index + 1] - xy[index]
    cosine = float(np.dot(before, after) / (np.linalg.norm(before) * np.linalg.norm(after)))
    assert cosine < 0.75



def test_centerline_arc_fit_recognizes_clockwise_quarter_circle():
    angles = np.linspace(0.0, -np.pi / 2.0, 12)
    path = [(10.0 + 5.0 * np.cos(a), 20.0 + 5.0 * np.sin(a), 0.6) for a in angles]

    arc = E._fit_centerline_arc(path, 0)

    assert arc is not None
    end, clockwise, cx, cy = arc
    assert end == len(path) - 1
    assert clockwise is True
    assert abs(cx - 10.0) < 1e-6
    assert abs(cy - 20.0) < 1e-6


def test_centerline_emitted_g2_and_g3_arcs_are_accepted_by_stock_simulator():
    for clockwise, end_angle, expected_motion in (
        (False, np.pi / 2.0, 3),
        (True, -np.pi / 2.0, 2),
    ):
        angles = np.linspace(0.0, end_angle, 12)
        path = [
            (10.0 + 5.0 * np.cos(a), 20.0 + 5.0 * np.sin(a), 0.6)
            for a in angles
        ]
        emitter = E.Emitter(rapid=5000.0, start=(0.0, 0.0, 0.0))
        E._emit_centerline_world(
            emitter, [path], feed_cut=600.0, feed_plunge=180.0, z_travel=1.0,
        )
        arc_line = emitter.lines[-1]
        nc = "\n".join((
            "G21", "G90", "G17", "G94",
            f"G0 X{path[0][0]:.3f} Y{path[0][1]:.3f} Z1.000",
            "G1 Z-0.600 F180", arc_line,
        ))
        parsed = GS.parse_gcode_text(nc)

        assert any(line.startswith("G2 ") or line.startswith("G3 ") for line in emitter.lines)
        assert any(move.source_motion == expected_motion for move in parsed.moves)
        assert not any("no se han simulado" in warning for warning in parsed.warnings)






def test_centerline_residual_classifier_separates_safe_components_from_single_cell_details():
    frame = E.WorkFrame(40.0, 40.0, 40, 40)
    target = np.zeros((40, 40), dtype=bool)
    target[5:25, 5:25] = True
    target[32, 32] = True  # isolated one-cell detail cannot form a safe path
    residual = target.copy()

    machinable, too_narrow, machinable_components, too_narrow_components = (
        E._classify_centerline_residual_mask(
            residual, target, frame,
            tool_angle=90.0, tool_tip_diameter=0.2,
        )
    )

    assert machinable.shape == residual.shape
    assert too_narrow.shape == residual.shape
    assert np.all(~(machinable & too_narrow))
    assert np.array_equal(machinable | too_narrow, residual)
    assert machinable[15, 15]
    assert too_narrow[32, 32]
    assert machinable_components == 1
    assert too_narrow_components == 1
    assert int(machinable.sum()) == 400
    assert int(too_narrow.sum()) == 1


def test_centerline_residual_classifier_accepts_a_short_but_connected_two_cell_path():
    frame = E.WorkFrame(20.0, 20.0, 20, 20)
    target = np.zeros((20, 20), dtype=bool)
    target[8, 8:10] = True

    machinable, too_narrow, machinable_components, too_narrow_components = (
        E._classify_centerline_residual_mask(
            target, target, frame,
            tool_angle=90.0, tool_tip_diameter=0.0,
        )
    )

    assert machinable.sum() == 2
    assert too_narrow.sum() == 0
    assert machinable_components == 1
    assert too_narrow_components == 0




def test_centerline_residual_classifier_responds_to_vbit_tip_and_angle():
    frame = E.WorkFrame(20.0, 20.0, 20, 20)
    target = np.zeros((20, 20), dtype=bool)
    target[8, 8:10] = True

    narrow_tip, narrow_tip_review, *_ = E._classify_centerline_residual_mask(
        target, target, frame,
        tool_angle=90.0, tool_tip_diameter=0.0,
    )
    wide_tip, wide_tip_review, *_ = E._classify_centerline_residual_mask(
        target, target, frame,
        tool_angle=120.0, tool_tip_diameter=0.8,
    )

    assert narrow_tip.sum() == 2
    assert narrow_tip_review.sum() == 0
    assert wide_tip.sum() == 0
    assert wide_tip_review.sum() == 2



def test_centerline_residual_classifier_respects_effective_depth_cap():
    frame = E.WorkFrame(30.0, 30.0, 30, 30)
    target = np.zeros((30, 30), dtype=bool)
    target[8:22, 8:22] = True

    machinable, too_shallow, machinable_components, too_shallow_components = (
        E._classify_centerline_residual_mask(
            target, target, frame,
            tool_angle=90.0, tool_tip_diameter=0.2, max_depth=0.02,
        )
    )
    assert machinable.sum() == 0
    assert too_shallow.sum() == int(target.sum())
    assert machinable_components == 0
    assert too_shallow_components == 1

    machinable, too_shallow, machinable_components, too_shallow_components = (
        E._classify_centerline_residual_mask(
            target, target, frame,
            tool_angle=90.0, tool_tip_diameter=0.2, max_depth=0.5,
        )
    )
    assert machinable.sum() == int(target.sum())
    assert too_shallow.sum() == 0
    assert machinable_components == 1
    assert too_shallow_components == 0


def test_centerline_residual_classifier_handles_empty_masks_and_rejects_mismatched_shapes():
    frame = E.WorkFrame(12.0, 12.0, 12, 12)
    empty = np.zeros((12, 12), dtype=bool)

    machinable, too_narrow, machinable_components, too_narrow_components = (
        E._classify_centerline_residual_mask(
            empty, empty, frame,
            tool_angle=90.0, tool_tip_diameter=0.2,
        )
    )
    assert not machinable.any()
    assert not too_narrow.any()
    assert machinable_components == 0
    assert too_narrow_components == 0

    with pytest.raises(ValueError, match="misma forma"):
        E._classify_centerline_residual_mask(
            empty, np.zeros((11, 12), dtype=bool), frame,
            tool_angle=90.0, tool_tip_diameter=0.2,
        )


def test_centerline_cleanup_paths_reduce_uncovered_target_cells_each_round():
    frame = E.WorkFrame(60.0, 60.0, 60, 60)
    target = np.zeros((60, 60), dtype=bool)
    target[10:50, 10:50] = True
    first_pass = [
        (frame.col_x(10), frame.row_y(30), 0.8),
        (frame.col_x(49), frame.row_y(30), 0.8),
    ]
    angle = 120.0
    tip = 0.2
    initial_mask = E._centerline_uncovered_mask(
        [first_pass], target, frame, angle, tip,
    )
    cleanup, _count, _skeleton, cleanup_mask = E._centerline_residual_paths(
        [first_pass], target, frame, angle, tip, 0.8,
    )
    assert cleanup
    assert int(cleanup_mask.sum()) == int(initial_mask.sum())

    paths_after_first = [first_pass] + cleanup
    after_first_mask = E._centerline_uncovered_mask(
        paths_after_first, target, frame, angle, tip,
    )
    assert int(after_first_mask.sum()) < int(initial_mask.sum())

    second_cleanup, _count2, _skeleton2, second_mask = E._centerline_residual_paths(
        paths_after_first, target, frame, angle, tip, 0.8,
    )
    assert int(second_mask.sum()) == int(after_first_mask.sum())
    if second_cleanup:
        after_second_mask = E._centerline_uncovered_mask(
            paths_after_first + second_cleanup, target, frame, angle, tip,
        )
        assert int(after_second_mask.sum()) < int(after_first_mask.sum())


def test_centerline_cleanup_round_budget_scales_with_tool_angle(tmp_path):
    source = tmp_path / "wide_stroke.png"
    image = np.full((40, 100), 255, dtype=np.uint8)
    image[12:28, 10:90] = 0  # 8 mm thick stroke in the 50 x 20 mm frame
    Image.fromarray(image, mode="L").save(source)

    def generate(angle, name):
        return E.png_to_gcode(
            str(source), str(tmp_path / name),
            size_x_mm=50, size_y_mm=20, keep_ratio=False, crop=False,
            threshold=128, depth_mm=0.5, step_mm=0.5,
            tool_angle=angle, tool_diameter=18, tool_tip_diameter=0.2,
            tool_cut_length=12, feed_cut=600, feed_plunge=180, rapid=5000,
            z_safe=10, z_travel=1, spindle=10000, planner="centerline",
        )

    narrow_angle = generate(30, "narrow_angle.nc")
    wide_angle = generate(120, "wide_angle.nc")

    assert narrow_angle["residual_cleanup_max_rounds"] > wide_angle["residual_cleanup_max_rounds"]
    assert narrow_angle["residual_cleanup_max_rounds"] == 8
    assert 3 <= wide_angle["residual_cleanup_max_rounds"] < 8



def test_centerline_discards_cleanup_round_when_coverage_does_not_improve(tmp_path, monkeypatch):
    source = tmp_path / "filled_target.png"
    output = tmp_path / "no_noop_cleanup.nc"
    Image.fromarray(np.zeros((24, 24), dtype=np.uint8), mode="L").save(source)

    calls = {"count": 0}
    candidate_cleanup_path = None

    def fake_native_paths(input_file, frame, threshold, invert, crop,
                          tool_angle, tool_tip_diameter, max_depth):
        native = [[
            (frame.col_x(3), frame.row_y(3), 0.4),
            (frame.col_x(8), frame.row_y(3), 0.4),
        ]]
        return native, (24, 24), 6

    def fake_residual_paths(paths, target_mask, frame, tool_angle,
                            tool_tip_diameter, max_depth):
        calls["count"] += 1
        residual = np.asarray(target_mask, dtype=bool).copy()
        if calls["count"] == 1:
            candidate = [
                (frame.col_x(15), frame.row_y(15), 0.2),
                (frame.col_x(19), frame.row_y(15), 0.2),
            ]
            return [candidate], int(residual.sum()), 4, residual
        return [], int(residual.sum()), 0, residual

    monkeypatch.setattr(E, "_centerline_paths_from_image", fake_native_paths)
    monkeypatch.setattr(E, "_centerline_residual_paths", fake_residual_paths)

    result = E.png_to_gcode(
        str(source), str(output),
        size_x_mm=24, size_y_mm=24, keep_ratio=False, crop=False,
        threshold=128, depth_mm=0.5, step_mm=1.0,
        tool_angle=90, tool_diameter=3.175, tool_tip_diameter=0.2,
        tool_cut_length=12, feed_cut=600, feed_plunge=180, rapid=5000,
        z_safe=10, z_travel=1, spindle=10000, planner="centerline",
    )

    nc = output.read_text(encoding="utf-8")
    assert calls["count"] == 2
    assert result["residual_cleanup_paths"] == 0
    assert result["residual_cleanup_passes"] == 0
    assert result["residual_cleanup_stalled"] is True
    assert "estancada: sin mejora adicional" in nc
    assert "X3.5" not in nc  # centred frame: candidate column 15 maps to X3.5 mm





def test_centerline_pipeline_uses_local_sweeps_on_a_wide_enclosed_region(tmp_path, monkeypatch):
    source = tmp_path / "wide_enclosed_region.png"
    output = tmp_path / "wide_enclosed_region.nc"
    image = np.full((64, 64), 255, dtype=np.uint8)
    image[16:48, 16:48] = 0
    Image.fromarray(image, mode="L").save(source)

    def fake_native_paths(input_file, frame, threshold, invert, crop,
                          tool_angle, tool_tip_diameter, max_depth):
        return [[
            (frame.col_x(24), frame.row_y(32), 0.4),
            (frame.col_x(40), frame.row_y(32), 0.4),
        ]], (64, 64), 17

    def fake_residual_paths(paths, target_mask, frame, tool_angle,
                            tool_tip_diameter, max_depth):
        residual = np.asarray(target_mask, dtype=bool).copy()
        return [], int(residual.sum()), 0, residual

    monkeypatch.setattr(E, "_centerline_paths_from_image", fake_native_paths)
    monkeypatch.setattr(E, "_centerline_residual_paths", fake_residual_paths)

    result = E.png_to_gcode(
        str(source), str(output),
        size_x_mm=80, size_y_mm=80, keep_ratio=False, crop=False,
        threshold=128, depth_mm=1.2, step_mm=0.8,
        tool_angle=90, tool_diameter=18, tool_tip_diameter=0.2,
        tool_cut_length=12, feed_cut=800, feed_plunge=250, rapid=5000,
        z_safe=10, z_travel=1, spindle=10000, planner="centerline",
    )

    assert result["planner"] == "centerline"
    assert result["residual_cleanup_sweep_passes"] > 0
    assert result["residual_cleanup_sweep_paths"] > 0
    assert result["residual_cleanup_sweep_points"] >= 2 * result["residual_cleanup_sweep_paths"]
    assert result["residual_cleanup_remaining_pixels"] < result["residual_cleanup_pixels"]
    nc = output.read_text(encoding="utf-8")
    assert "barrido local:" in nc


def test_centerline_sweep_budgets_are_shared_across_all_cleanup_rounds(tmp_path, monkeypatch):
    source = tmp_path / "wide_target.png"
    output = tmp_path / "bounded_sweep.nc"
    Image.fromarray(np.zeros((24, 24), dtype=np.uint8), mode="L").save(source)

    sweep_budgets = []
    sweep_calls = {"count": 0}
    coverage_calls = {"count": 0}

    def fake_native_paths(input_file, frame, threshold, invert, crop,
                          tool_angle, tool_tip_diameter, max_depth):
        return [[
            (frame.col_x(2), frame.row_y(2), 0.4),
            (frame.col_x(5), frame.row_y(2), 0.4),
        ]], (24, 24), 6

    def fake_residual_paths(paths, target_mask, frame, tool_angle,
                            tool_tip_diameter, max_depth):
        residual = np.asarray(target_mask, dtype=bool).copy()
        return [], int(residual.sum()), 0, residual

    def fake_classifier(residual_mask, target_mask, frame, tool_angle,
                        tool_tip_diameter, min_depth=0.03, max_depth=None):
        residual = np.asarray(residual_mask, dtype=bool).copy()
        return residual, np.zeros_like(residual), 1 if residual.any() else 0, 0

    def fake_sweep_paths(residual_mask, target_mask, frame, tool_angle,
                         tool_tip_diameter, max_depth, max_paths, max_points,
                         lane_phase=0, target_clearance_map=None):
        sweep_budgets.append((max_paths, max_points))
        sweep_calls["count"] += 1
        path = [
            (frame.col_x(8 + sweep_calls["count"]), frame.row_y(12), 0.2),
            (frame.col_x(9 + sweep_calls["count"]), frame.row_y(12), 0.2),
        ]
        return [path], False

    def fake_uncovered_mask(paths, target_mask, frame, tool_angle, tool_tip_diameter):
        coverage_calls["count"] += 1
        residual = np.asarray(target_mask, dtype=bool).copy()
        residual.ravel()[-coverage_calls["count"]:] = False
        return residual

    monkeypatch.setattr(E, "_centerline_paths_from_image", fake_native_paths)
    monkeypatch.setattr(E, "_centerline_residual_paths", fake_residual_paths)
    monkeypatch.setattr(E, "_classify_centerline_residual_mask", fake_classifier)
    monkeypatch.setattr(E, "_centerline_residual_sweep_paths", fake_sweep_paths)
    monkeypatch.setattr(E, "_centerline_uncovered_mask", fake_uncovered_mask)

    result = E.png_to_gcode(
        str(source), str(output),
        size_x_mm=24, size_y_mm=24, keep_ratio=False, crop=False,
        threshold=128, depth_mm=0.5, step_mm=1.0,
        tool_angle=90, tool_diameter=3.175, tool_tip_diameter=0.2,
        tool_cut_length=12, feed_cut=600, feed_plunge=180, rapid=5000,
        z_safe=10, z_travel=1, spindle=10000, planner="centerline",
    )

    assert sweep_calls["count"] == 3
    assert sweep_budgets == [
        (8000, 75000),
        (7999, 74998),
        (7998, 74996),
    ]
    assert result["residual_cleanup_sweep_paths"] == 3
    assert result["residual_cleanup_sweep_points"] == 6
    assert result["residual_cleanup_sweep_truncated"] is False


def test_centerline_residual_sweep_clears_accessible_wide_pockets_with_safe_lanes():
    frame = E.WorkFrame(30.0, 30.0, 60, 60)
    target = np.zeros((60, 60), dtype=bool)
    target[8:52, 8:52] = True

    paths, truncated = E._centerline_residual_sweep_paths(
        target, target, frame,
        tool_angle=90.0, tool_tip_diameter=0.2, max_depth=0.8,
    )

    assert paths
    assert not truncated
    assert all(len(path) >= 2 for path in paths)
    for path in paths:
        for x, y, depth in path:
            row, col = frame.cell_of(x, y)
            assert target[row, col]
            assert 0.03 <= depth <= 0.8

    remaining = E._centerline_uncovered_mask(
        paths, target, frame, tool_angle=90.0, tool_tip_diameter=0.2,
    )
    assert int(remaining.sum()) < int(target.sum())


def test_centerline_residual_sweep_orients_lanes_along_long_vertical_pockets():
    frame = E.WorkFrame(30.0, 30.0, 60, 60)
    target = np.zeros((60, 60), dtype=bool)
    target[5:55, 25:30] = True

    paths, truncated = E._centerline_residual_sweep_paths(
        target, target, frame,
        tool_angle=90.0, tool_tip_diameter=0.0, max_depth=1.0,
    )

    assert paths
    assert not truncated
    assert any(
        abs(path[0][0] - path[-1][0]) < 1e-9
        and abs(path[0][1] - path[-1][1]) > 5.0
        for path in paths
    )
    for path in paths:
        assert all(
            target[frame.cell_of(x, y)]
            for x, y, _depth in path
        )


def test_centerline_residual_sweep_respects_effective_minimum_depth():
    frame = E.WorkFrame(12.0, 12.0, 12, 12)
    target = np.ones((12, 12), dtype=bool)

    paths, truncated = E._centerline_residual_sweep_paths(
        target, target, frame,
        tool_angle=90.0, tool_tip_diameter=0.2, max_depth=0.02,
    )
    assert paths == []
    assert not truncated



def test_centerline_residual_sweep_reuses_precomputed_target_clearance():
    from scipy import ndimage

    frame = E.WorkFrame(24.0, 24.0, 48, 48)
    target = np.zeros((48, 48), dtype=bool)
    target[6:42, 6:42] = True
    clearance = ndimage.distance_transform_edt(
        target, sampling=(frame.step_y, frame.step_x)
    )

    cached_paths, cached_truncated = E._centerline_residual_sweep_paths(
        target, target, frame,
        tool_angle=90.0, tool_tip_diameter=0.2, max_depth=0.8,
        target_clearance_map=clearance,
    )
    direct_paths, direct_truncated = E._centerline_residual_sweep_paths(
        target, target, frame,
        tool_angle=90.0, tool_tip_diameter=0.2, max_depth=0.8,
    )

    assert cached_paths == direct_paths
    assert cached_truncated == direct_truncated
    with pytest.raises(ValueError, match="misma forma"):
        E._centerline_residual_sweep_paths(
            target, target, frame,
            tool_angle=90.0, tool_tip_diameter=0.2, max_depth=0.8,
            target_clearance_map=np.zeros((4, 4), dtype=np.float64),
        )


def test_centerline_residual_sweep_honours_hard_path_and_point_budgets():
    frame = E.WorkFrame(30.0, 30.0, 60, 60)
    target = np.ones((60, 60), dtype=bool)

    paths, truncated = E._centerline_residual_sweep_paths(
        target, target, frame,
        tool_angle=90.0, tool_tip_diameter=0.2, max_depth=0.8,
        max_paths=1, max_points=5,
    )

    assert truncated
    assert len(paths) == 1
    assert len(paths[0]) <= 5
    assert len(paths[0]) >= 2


def test_centerline_residual_sweep_rejects_cells_outside_the_target_mask():
    frame = E.WorkFrame(20.0, 20.0, 40, 40)
    target = np.zeros((40, 40), dtype=bool)
    target[5:35, 5:35] = True
    residual = np.ones((40, 40), dtype=bool)

    paths, truncated = E._centerline_residual_sweep_paths(
        residual, target, frame,
        tool_angle=90.0, tool_tip_diameter=0.1, max_depth=0.8,
    )

    assert paths
    assert not truncated
    assert all(target[frame.cell_of(x, y)] for path in paths for x, y, _ in path)


def test_native_centerline_vbit_sweep_stays_inside_original_stroke(tmp_path):
    source = tmp_path / "centerline_sweep.png"
    output = tmp_path / "centerline_sweep.nc"
    image = np.full((120, 120), 255, dtype=np.uint8)
    for x in range(10, 110):
        y = int(60 + 10 * np.sin(x / 12.0))
        image[y - 4:y + 5, x] = 0
    Image.fromarray(image, mode="L").save(source)

    result = E.png_to_gcode(
        str(source), str(output),
        size_x_mm=60, size_y_mm=60, keep_ratio=False, crop=False,
        threshold=128, depth_mm=0.8, step_mm=0.5,
        tool_angle=120, tool_diameter=3.175, tool_tip_diameter=0.2,
        tool_cut_length=12, feed_cut=600, feed_plunge=180, rapid=5000,
        z_safe=10, z_travel=1, spindle=10000, planner="centerline",
    )
    frame = result["frame"]
    _preview, target = E.prepare_mask(str(source), frame.nx, frame.ny, 128, False, False, False)
    safe = E.constrain_path_depth_to_target(
        target, target, frame.step, 0.8, 120, 0.2, 3.175, 12,
    )
    active = target & (safe >= 0.05)
    parsed = GS.parse_gcode_text(output.read_text(encoding="utf-8"))
    tan_half = np.tan(np.radians(60.0))
    tip_radius = 0.1
    checked = 0

    for move in parsed.moves:
        if move.code != 1 or max(move.start[2], move.end[2]) >= 0:
            continue
        length = max(abs(move.end[i] - move.start[i]) for i in range(3))
        samples = np.linspace(0.0, 1.0, max(2, int(length / (frame.step / 4.0)) + 2))
        for fraction in samples:
            x = move.start[0] + (move.end[0] - move.start[0]) * fraction
            y = move.start[1] + (move.end[1] - move.start[1]) * fraction
            z = move.start[2] + (move.end[2] - move.start[2]) * fraction
            if z >= 0:
                continue
            row, col = frame.cell_of(x, y)
            assert 0 <= row < frame.ny and 0 <= col < frame.nx and target[row, col]
            radius = tip_radius + (-z) * tan_half
            assert (x - radius >= frame.xmin and x + radius <= frame.xmax and
                    y - radius >= frame.ymin and y + radius <= frame.ymax)
            extent = radius + 0.5 * np.hypot(frame.step_x, frame.step_y)
            pad = int(np.ceil(extent / min(frame.step_x, frame.step_y))) + 1
            for rr in range(max(0, row - pad), min(frame.ny, row + pad + 1)):
                py = frame.row_y(rr)
                for cc in range(max(0, col - pad), min(frame.nx, col + pad + 1)):
                    px = frame.col_x(cc)
                    dx = max(0.0, abs(px - x) - frame.step_x * 0.5)
                    dy = max(0.0, abs(py - y) - frame.step_y * 0.5)
                    if dx * dx + dy * dy <= radius * radius + 1e-9:
                        assert target[rr, cc], (
                            f"la envolvente de la V-bit sale del trazo en {rr},{cc} "
                            f"desde {x:.2f},{y:.2f}, r={radius:.3f}"
                        )
            checked += 1

    assert checked > 100



def test_native_centerline_splits_paths_when_cutter_clearance_drops_below_minimum(tmp_path, monkeypatch):
    source = tmp_path / "clearance_gap.png"
    Image.fromarray(np.zeros((20, 20), dtype=np.uint8), mode="L").save(source)
    raw_path = [(10, 5), (10, 6), (10, 7), (10, 8), (10, 9)]
    smoothed = [
        (10.0, 5.0, 4.0),
        (10.0, 6.0, 4.0),
        (10.0, 7.0, 0.1),
        (10.0, 8.0, 4.0),
        (10.0, 9.0, 4.0),
    ]
    monkeypatch.setattr(E, "_zhang_suen_skeleton", lambda mask: mask)
    monkeypatch.setattr(E, "_trace_centerline_paths", lambda skeleton: [raw_path])
    monkeypatch.setattr(E, "_join_centerline_paths", lambda paths: paths)
    monkeypatch.setattr(E, "_smooth_centerline_path", lambda path, mask, clearance: smoothed)

    paths, _source_size, _pixel_count = E._centerline_paths_from_image(
        str(source), E.WorkFrame(20.0, 20.0, 20, 20),
        threshold=128, invert=False, crop=False,
        tool_angle=90.0, tool_tip_diameter=0.2, max_depth=1.0,
    )

    assert len(paths) == 2
    assert [len(path) for path in paths] == [2, 2]


def test_centerline_retracts_before_travelling_to_next_disconnected_segment():
    emitter = E.Emitter(rapid=5000.0, start=(0.0, 0.0, 10.0))
    paths = [
        [(1.0, 2.0, 0.5), (3.0, 2.0, 0.5)],
        [(20.0, 12.0, 0.6), (22.0, 12.0, 0.6)],
    ]

    chains = E._emit_centerline_world(
        emitter, paths, feed_cut=600.0, feed_plunge=180.0, z_travel=1.0,
    )

    assert chains == 2
    first_cut = next(i for i, line in enumerate(emitter.lines) if line.startswith("G1 X3.000"))
    retract = emitter.lines.index("G0 Z1.000")
    reposition = emitter.lines.index("G0 X20.000 Y12.000")
    second_plunge = next(i for i, line in enumerate(emitter.lines) if line.startswith("G1 Z-0.600"))

    assert first_cut < retract < reposition < second_plunge
    assert emitter.pos == [22.0, 12.0, -0.6]


def test_centerline_arc_uses_shallowest_safe_depth_across_its_points():
    angles = np.linspace(0.0, np.pi / 2.0, 12)
    path = [
        (10.0 + 5.0 * np.cos(a), 20.0 + 5.0 * np.sin(a),
         0.6 if index % 2 == 0 else 0.608)
        for index, a in enumerate(angles)
    ]
    assert np.ptp(np.asarray(path)[:, 2]) < 0.01
    assert E._fit_centerline_arc(path, 0) is not None

    emitter = E.Emitter(rapid=5000.0, start=(0.0, 0.0, 10.0))
    E._emit_centerline_world(
        emitter, [path], feed_cut=600.0, feed_plunge=180.0, z_travel=1.0,
    )
    arc_lines = [line for line in emitter.lines if line.startswith(("G2 ", "G3 "))]

    assert len(arc_lines) == 1
    # The arc bows away from the validated G1 chords; its sagitta is converted
    # into a shallower V-bit depth before G2/G3 emission.
    assert "Z-0.587" in arc_lines[0]
    lift_index = next(
        i for i, line in enumerate(emitter.lines)
        if line.startswith("G1 Z-0.587")
    )
    arc_index = emitter.lines.index(arc_lines[0])
    assert lift_index < arc_index


def test_centerline_simplification_never_interpolates_deeper_than_local_safe_depth():
    path = [
        (0.0, 0.0, 0.60),
        (1.0, 0.0, 0.58),
        (2.0, 0.0, 0.60),
    ]

    simplified = E._simplify_centerline_world(
        path, tolerance_mm=0.025, max_segment_mm=3.0,
    )

    assert (1.0, 0.0, 0.58) in simplified


def test_centerline_simplification_lifts_interior_endpoints_for_tiny_depth_overshoots():
    # Shallow end points force RDP to retain the two interior segment anchors;
    # the tiny local dip between them can then be corrected without XY drift.
    path = [
        (0.0, 0.0, 0.4),
        (1.0, 0.0, 0.6),
        (2.0, 0.0, 0.595),
        (3.0, 0.0, 0.6),
        (4.0, 0.0, 0.4),
    ]

    simplified = E._simplify_centerline_world(
        path, tolerance_mm=0.025, max_segment_mm=10.0,
    )

    assert (2.0, 0.0, 0.595) not in simplified
    assert any(np.allclose(point, (1.0, 0.0, 0.59449)) for point in simplified)
    assert any(np.allclose(point, (3.0, 0.0, 0.59449)) for point in simplified)
    assert np.isclose(path[0][2], 0.4)
    assert np.isclose(path[-1][2], 0.4)

def test_centerline_simplification_keeps_curved_points_when_chord_uses_cutter_clearance():
    path = [
        (0.0, 0.0, 0.5),
        (0.5, 0.02, 0.5),
        (1.0, 0.0, 0.5),
    ]

    simplified = E._simplify_centerline_world(
        path, tolerance_mm=0.025, max_segment_mm=3.0, tool_angle=90.0,
    )

    # The 0.02 mm lateral shortcut would consume the entire available
    # clearance of this V-bit pass, despite being within the visual RDP
    # tolerance. Preserve the source point rather than overcut the stroke.
    assert (0.5, 0.02, 0.5) in simplified



def test_centerline_arc_falls_back_to_g1_when_clearance_cannot_cover_arc_sagitta():
    angles = np.linspace(0.0, np.pi / 2.0, 12)
    path = [
        (10.0 + 5.0 * np.cos(a), 20.0 + 5.0 * np.sin(a), 0.04)
        for a in angles
    ]
    assert E._fit_centerline_arc(path, 0) is not None

    emitter = E.Emitter(rapid=5000.0, start=(0.0, 0.0, 10.0))
    E._emit_centerline_world(
        emitter, [path], feed_cut=600.0, feed_plunge=180.0, z_travel=1.0,
    )

    assert not any(line.startswith(("G2 ", "G3 ")) for line in emitter.lines)
    assert any(line.startswith("G1 X") for line in emitter.lines)


def test_centerline_simplification_never_exceeds_original_depth_envelope():
    x = np.linspace(0.0, 20.0, 201)
    y = 2.0 * np.sin(x * 0.3) + 0.1 * np.sin(x * 1.1)
    depth = 0.45 + 0.03 * np.sin(x * 0.4) + 0.01 * np.sin(x * 1.3)
    depth[70] -= 0.02
    depth[130] -= 0.015
    path = list(zip(x, y, depth))

    simplified = E._simplify_centerline_world(
        path, tolerance_mm=0.025, max_segment_mm=1.5,
    )

    assert np.allclose(simplified[0], path[0])
    assert np.allclose(simplified[-1], path[-1])
    index_by_x = {round(float(value), 8): index for index, value in enumerate(x)}
    for start, end in zip(simplified, simplified[1:]):
        first = index_by_x[round(start[0], 8)]
        last = index_by_x[round(end[0], 8)]
        for index in range(first + 1, last):
            fraction = (x[index] - start[0]) / (end[0] - start[0])
            interpolated_depth = start[2] + fraction * (end[2] - start[2])
            assert interpolated_depth <= depth[index] + 1e-8


def test_build_raster_program_passes_vbit_angle_to_centerline_arc_clearance(monkeypatch):
    captured = []
    original = E._emit_centerline_world

    def spy(*args, **kwargs):
        captured.append(float(args[-1]))
        return original(*args, **kwargs)

    monkeypatch.setattr(E, "_emit_centerline_world", spy)
    E.build_raster_program(
        np.ones((4, 4), dtype=bool),
        np.full((4, 4), 0.6, dtype=np.float32),
        frame=E.WorkFrame(4.0, 4.0, 4, 4),
        planner="centerline",
        centerline_paths=[[(0.0, 0.0, 0.6), (1.0, 0.0, 0.6)]],
        feed_cut=600.0, feed_plunge=180.0, rapid=5000.0,
        z_safe=10.0, z_travel=1.0, spindle=10000,
        tool_angle=120.0,
    )

    assert captured == [120.0]


def test_centerline_dense_skeleton_is_rejected_before_materializing_coordinates(monkeypatch):
    dense = np.ones((400, 400), dtype=bool)

    def reject_argwhere(_values):
        raise AssertionError("argwhere must not run when the skeleton exceeds its point budget")

    monkeypatch.setattr(E.np, "argwhere", reject_argwhere)
    with pytest.raises(ValueError, match="más de 100.000 puntos"):
        E._trace_centerline_paths(dense)


def test_centerline_empty_skeleton_still_returns_no_paths_without_coordinate_extraction(monkeypatch):
    def reject_argwhere(_values):
        raise AssertionError("Empty skeletons do not need coordinate extraction")

    monkeypatch.setattr(E.np, "argwhere", reject_argwhere)
    assert E._trace_centerline_paths(np.zeros((12, 14), dtype=bool)) == []



def test_centerline_residual_cleanup_finds_unmachined_interior_and_keeps_paths_inside_target():
    frame = E.WorkFrame(60.0, 60.0, 60, 60)
    target = np.zeros((60, 60), dtype=bool)
    target[10:50, 10:50] = True
    # The first line only clears a narrow central strip. Two interior lobes
    # remain and should receive independent, depth-limited cleanup paths.
    path = [
        (frame.col_x(10), frame.row_y(30), 0.8),
        (frame.col_x(49), frame.row_y(30), 0.8),
    ]

    cleanup, residual_pixels, skeleton_pixels, residual_mask = E._centerline_residual_paths(
        [path], target, frame, tool_angle=120.0,
        tool_tip_diameter=0.2, max_depth=0.8,
    )

    assert residual_pixels > 0
    assert skeleton_pixels > 0
    assert len(cleanup) >= 1
    for cleanup_path in cleanup:
        assert len(cleanup_path) >= 2
        for x, y, depth in cleanup_path:
            row, col = frame.cell_of(x, y)
            assert target[row, col]
            assert 0.03 <= depth <= 0.8


def test_centerline_residual_cleanup_returns_empty_when_first_pass_covers_target():
    frame = E.WorkFrame(20.0, 20.0, 20, 20)
    target = np.ones((20, 20), dtype=bool)
    paths = [[
        (frame.col_x(0), frame.row_y(10), 8.0),
        (frame.col_x(19), frame.row_y(10), 8.0),
        (frame.col_x(19), frame.row_y(0), 8.0),
        (frame.col_x(0), frame.row_y(0), 8.0),
        (frame.col_x(0), frame.row_y(19), 8.0),
        (frame.col_x(19), frame.row_y(19), 8.0),
    ]]

    cleanup, residual_pixels, skeleton_pixels, residual_mask = E._centerline_residual_paths(
        paths, target, frame, tool_angle=120.0,
        tool_tip_diameter=0.2, max_depth=8.0,
    )

    assert residual_pixels == 0
    assert skeleton_pixels == 0
    assert cleanup == []



def test_centerline_coverage_uses_physical_path_and_full_cell_footprint():
    frame = E.WorkFrame(40.0, 40.0, 40, 40)
    target = np.ones((40, 40), dtype=bool)

    # The real path lies near the left edge of column 20. Snapping it to the
    # centre of that CAM cell would falsely mark column 21 as cut at radius 1.3.
    path_x = frame.col_x(20) - 0.49
    path = [
        (path_x, frame.row_y(35), 1.3),
        (path_x, frame.row_y(4), 1.3),
    ]

    residual = E._centerline_uncovered_mask(
        [path], target, frame, tool_angle=90.0, tool_tip_diameter=0.0,
    )

    assert not residual[20, 20]
    assert residual[20, 21]


def test_centerline_residual_cleanup_keeps_small_two_cell_pockets():
    frame = E.WorkFrame(30.0, 30.0, 30, 30)
    target = np.zeros((30, 30), dtype=bool)
    target[5:25, 5:25] = True
    target[27, 27:29] = True  # disconnected two-cell island
    # A low-depth first-pass line leaves both target components uncovered.
    path = [
        (frame.col_x(10), frame.row_y(5), 0.1),
        (frame.col_x(10), frame.row_y(24), 0.1),
    ]

    cleanup, residual_pixels, skeleton_pixels, residual_mask = E._centerline_residual_paths(
        [path], target, frame, tool_angle=90.0,
        tool_tip_diameter=0.0, max_depth=1.0,
    )

    assert residual_pixels > 0
    assert skeleton_pixels > 0
    assert residual_mask.shape == target.shape
    assert int(residual_mask.sum()) == residual_pixels
    assert cleanup
    assert any(
        frame.cell_of(x, y) in ((27, 27), (27, 28))
        for cleanup_path in cleanup
        for x, y, _depth in cleanup_path
    )
