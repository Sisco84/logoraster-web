"""Regression tests for the V8.1 V-bit stock simulator."""
from pathlib import Path
from types import SimpleNamespace
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gcode_simulator as G
from vbit_tool_model import build_vbit_mesh, vbit_profile


def _program(depth_sign: int):
    safe = -5.0 * depth_sign
    depth = 0.8 * depth_sign
    text = f"""G21 G90
G0 X-2 Y0 Z{safe}
G1 Z{depth} F300
G1 X2 Y0 F100
G0 Z{safe}
"""
    return G.parse_gcode_text(text)


@pytest.mark.parametrize("depth_sign", [-1, 1])
def test_parser_classifies_cut_and_retract_for_both_z_conventions(depth_sign):
    program = _program(depth_sign)
    assert G.infer_gcode_depth_sign(program.moves) == depth_sign
    assert G.infer_trajectory_z_direction(program.moves) == -depth_sign
    assert program.moves[0].code == 0 and not program.moves[0].cutting
    assert program.moves[1].cutting  # vertical plunge into the stock
    assert program.moves[2].cutting  # planar V-bit pass
    assert program.moves[3].code == 0 and not program.moves[3].cutting


def test_positive_and_negative_z_programs_produce_same_stock_envelope():
    negative = _program(-1)
    positive = _program(1)
    kwargs = dict(tool_type="V-bit", diameter=2.0, angle=90.0,
                  tip_diameter=0.2, tool_cut_length=5.0,
                  grid_step=0.25, max_cells=10_000, frame_count=5)
    rn = G.simulate_stock_removal(negative.moves, **kwargs)
    rp = G.simulate_stock_removal(positive.moves, **kwargs)
    assert rn.depth_sign == -1
    assert rp.depth_sign == 1
    assert rn.minimum_z == pytest.approx(-0.8, abs=1e-5)
    assert rp.minimum_z == pytest.approx(-0.8, abs=1e-5)
    np.testing.assert_allclose(rn.surface, rp.surface, atol=1e-6)
    assert rn.removed_volume_mm3 > 0
    assert rn.removed_volume_mm3 == pytest.approx(rp.removed_volume_mm3, rel=1e-6)


@pytest.mark.parametrize("depth_sign", [-1, 1])
def test_live_playback_reaches_same_surface_as_offline_solver(depth_sign):
    program = _program(depth_sign)
    result = G.simulate_stock_removal(program.moves, tool_type="V-bit", diameter=2.0,
        angle=90.0, tip_diameter=0.2, tool_cut_length=5.0,
        grid_step=0.25, max_cells=10_000, frame_count=5)
    timeline = G.move_timeline_seconds(result.moves)
    frame_times = G.frame_elapsed_seconds(result.moves, result.frame_move_indices)
    state = G.create_stock_playback_state(result)
    state, _position = G.advance_stock_playback(result, state, timeline[-1],
                                                 timeline=timeline, frame_times=frame_times)
    np.testing.assert_allclose(state.surface, result.surface, atol=1e-6)



def test_parser_approximates_g17_ij_arcs_clockwise_and_counterclockwise():
    cases = [
        ("G3 X0 Y10 I-10 J0 F600", 3, 10.0 * np.pi / 2.0),
        ("G2 X0 Y-10 I-10 J0 F600", 2, 10.0 * np.pi / 2.0),
    ]
    for block, source_motion, expected_length in cases:
        program = G.parse_gcode_text(
            "G21 G90 G17\nG0 X10 Y0 Z5\n" + block
        )
        arc_moves = [move for move in program.moves if move.source_motion == source_motion]
        assert len(arc_moves) > 10, program.warnings
        assert all(move.code == 1 for move in arc_moves)
        assert arc_moves[0].start == pytest.approx((10.0, 0.0, 5.0))
        assert arc_moves[-1].end == pytest.approx((0.0, 10.0 if source_motion == 3 else -10.0, 5.0))
        assert sum(move.length for move in arc_moves) == pytest.approx(expected_length, rel=5e-4)
        assert any("aproximado" in warning for warning in program.warnings)


def test_parser_supports_r_arcs_minor_and_major_solutions():
    paths = []
    for radius_word, expected_angle in ((10.0, np.pi / 2.0), (-10.0, 3.0 * np.pi / 2.0)):
        program = G.parse_gcode_text(
            f"G21 G90 G17\nG0 X10 Y0 Z5\nG3 X0 Y10 R{radius_word:g} F600"
        )
        arc_moves = [move for move in program.moves if move.source_motion == 3]
        paths.append(sum(move.length for move in arc_moves))
        assert arc_moves[-1].end == pytest.approx((0.0, 10.0, 5.0))
        assert paths[-1] == pytest.approx(10.0 * expected_angle, rel=5e-4), program.warnings
    assert paths[1] > paths[0] * 2.9


def test_parser_supports_incremental_and_absolute_arc_centres():
    incremental = G.parse_gcode_text(
        "G21 G90 G17\nG0 X10 Y0 Z5\nG91 G91.1\n"
        "G3 X-10 Y10 I-10 J0 F600"
    )
    absolute = G.parse_gcode_text(
        "G21 G90 G17 G90.1\nG0 X10 Y0 Z5\n"
        "G3 X0 Y10 I0 J0 F600"
    )
    for program in (incremental, absolute):
        arc_moves = [move for move in program.moves if move.source_motion == 3]
        assert len(arc_moves) > 10, program.warnings
        assert arc_moves[-1].end == pytest.approx((0.0, 10.0, 5.0))
        assert sum(move.length for move in arc_moves) == pytest.approx(10.0 * np.pi / 2.0, rel=5e-4)


def test_parser_supports_full_circle_and_helical_arc_interpolation():
    full_circle = G.parse_gcode_text(
        "G21 G90 G17\nG0 X10 Y0 Z5\nG3 I-10 J0 F600"
    )
    full = [move for move in full_circle.moves if move.source_motion == 3]
    assert len(full) > 60, full_circle.warnings
    assert full[-1].end == pytest.approx((10.0, 0.0, 5.0))
    assert sum(move.length for move in full) == pytest.approx(20.0 * np.pi, rel=5e-4)

    helix = G.parse_gcode_text(
        "G21 G90 G17\nG0 X10 Y0 Z5\nG1 Z-0.8 F300\n"
        "G3 X0 Y10 Z-1.8 I-10 J0 F600"
    )
    helical = [move for move in helix.moves if move.source_motion == 3]
    assert helical[0].start[2] == pytest.approx(-0.8)
    assert helical[-1].end == pytest.approx((0.0, 10.0, -1.8))
    assert min(move.end[2] for move in helical) < -1.7
    assert all(move.cutting for move in helix.moves if move.source_motion == 3)


def test_parser_warns_for_invalid_radius_arc_and_accepts_g18_helical_arc():
    invalid = G.parse_gcode_text(
        "G21 G90 G17\nG0 X10 Y0 Z5\nG2 X0 Y10 R1 F600\nG1 X-5 Y10 F300"
    )
    assert any("cuerda" in warning for warning in invalid.warnings)
    assert invalid.moves[-1].start == pytest.approx((0.0, 10.0, 5.0))
    assert invalid.moves[-1].end == pytest.approx((-5.0, 10.0, 5.0))

    xz_arc = G.parse_gcode_text(
        "G21 G90 G18\nG0 X10 Y0 Z5\nG3 X0 Z15 I-10 K0 F600\nG1 Y5 F300"
    )
    arc_moves = [move for move in xz_arc.moves if move.source_motion == 3]
    assert len(arc_moves) > 10
    assert any("G18" in warning for warning in xz_arc.warnings)
    assert xz_arc.moves[-1].start == pytest.approx((0.0, 0.0, 15.0))
    assert xz_arc.moves[-1].end == pytest.approx((0.0, 5.0, 15.0))


def test_arc_segments_are_used_by_the_stock_removal_solver():
    program = G.parse_gcode_text(
        "G21 G90 G17\nG0 X10 Y0 Z5\nG1 Z-0.8 F300\n"
        "G3 X0 Y10 I-10 J0 F100\nG0 Z5"
    )
    arc_moves = [move for move in program.moves if move.source_motion == 3]
    assert arc_moves and all(move.cutting for move in arc_moves)
    result = G.simulate_stock_removal(
        program.moves, tool_type="flat", diameter=1.0,
        grid_step=0.5, max_cells=20_000, frame_count=4,
        stock_size=(14.0, 14.0), stock_center=(5.0, 5.0),
        stock_thickness=5.0,
    )
    assert result.removed_volume_mm3 > 0


def test_vbit_mesh_matches_metadata_profile_and_is_smooth():
    settings = {"tool_type": "V-bit", "diameter": 3.175, "angle": 120,
                "tip_diameter": 0.2, "cut_length": 12,
                "shank_diameter": 3.175, "total_length": 38}
    vertices, indices, _bands, profile = build_vbit_mesh(settings, radial_segments=96)
    assert len(vertices) > 96 * 3
    assert len(indices) % 3 == 0
    assert profile["cone_height"] == pytest.approx((3.175/2-0.1)/np.tan(np.deg2rad(60)))
    assert np.max(np.hypot(vertices[:, 0], vertices[:, 1])) == pytest.approx(3.175/2)
    assert np.max(vertices[:, 2]) == pytest.approx(38.0)


def test_cpu_renderer_draws_real_vbit_without_fallback_geometry():
    program = _program(-1)
    result = G.simulate_stock_removal(program.moves, tool_type="V-bit", diameter=2.0,
        angle=90.0, tip_diameter=0.2, tool_cut_length=5.0,
        grid_step=0.25, max_cells=10_000, frame_count=4)
    image = G.render_stock_image(result, size=(520, 360), mesh_limit=72,
        tool_position=program.moves[2].end, tool_type="V-bit", tool_diameter=2.0,
        tool_angle=90.0, tool_tip_diameter=0.2, tool_cut_length=5.0,
        shank_diameter=2.0, tool_total_length=15.0)
    assert image.size == (520, 360)
    assert len(set(image.get_flattened_data())) > 20


def test_stock_simulator_rejects_unknown_tool_types():
    program = _program(-1)
    with pytest.raises(ValueError, match="Tipo de herramienta desconocido"):
        G.simulate_stock_removal(program.moves, tool_type="Laser", diameter=3.0,
            angle=90.0, tip_diameter=0.2, tool_cut_length=5.0,
            grid_step=0.5, max_cells=10_000, frame_count=4)


def test_single_click_starts_stock_playback_after_calculation(tmp_path):
    import os
    if not os.environ.get("DISPLAY") and sys.platform != "win32":
        pytest.skip("Tkinter integration test requires a display (use xvfb-run on Linux).")
    import time
    import tkinter as tk
    from gcode_simulator import GCodeSimulationWindow

    nc = tmp_path / "one_click.nc"
    lines = ["G21 G90", "G0 X-10 Y0 Z5", "G1 Z-0.8 F300"]
    for j in range(1, 81):
        lines.append(f"G1 X{-10+j*0.25:.3f} Y{(j%2)*2:.3f} F100")
    lines.extend(["G0 Z5", "M30"])
    nc.write_text("\n".join(lines), encoding="ascii")

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tkinter display is unavailable (use xvfb-run on Linux).")
    root.withdraw()
    win = None
    try:
        settings = {"tool_type": "V-bit", "diameter": 3.175, "angle": 120.0,
                    "tip_diameter": 0.2, "cut_length": 12.0,
                    "total_length": 38.0, "shank_diameter": 3.175}
        win = GCodeSimulationWindow(root, str(nc), settings, initial_tab="stock")
        root.update()
        win.stock_quality.set("Rápida")
        win.stock_play_btn.invoke()  # One user action must calculate and then play.
        deadline = time.monotonic() + 8.0
        started_at = None
        while time.monotonic() < deadline:
            root.update()
            if win.stock_playing and started_at is None:
                started_at = time.monotonic()
            if started_at is not None and time.monotonic()-started_at >= 0.65:
                break
            time.sleep(0.01)
        assert started_at is not None and win.stock_playing, (
            "Single click calculated the stock but did not keep playback running."
        )
        assert win.stock_play_time > 0.2
    finally:
        if win is not None:
            win.close()
        root.destroy()


def test_ugs_line_simulation_keeps_rapid_cut_and_z_batches():
    program = _program(-1)
    batches, _bounds = G.build_trajectory_batches(program.moves)
    assert batches["rapid"][1]  # XY/Z G0 moves remain in the rapid batch.
    assert batches["cut"][1]    # Planar G1 V-bit pass remains a cutting segment.
    assert batches["z_cut"][1]  # The plunge retains its dedicated Z-cut batch.
    assert len(batches["rapid"][0]) == 2 * len(batches["rapid"][1])
    assert len(batches["cut"][0]) == 2 * len(batches["cut"][1])



def test_g4_dwell_is_a_stationary_move_and_contributes_to_timeline():
    program = G.parse_gcode_text(
        "G21 G90 G17\nG0 X0 Y0 Z5\nG4 P2.5\nG1 X10 Y0 F600"
    )
    dwell = [move for move in program.moves if move.code == 4]

    assert len(dwell) == 1
    assert dwell[0].source_line == 3
    assert dwell[0].start == dwell[0].end == (0.0, 0.0, 5.0)
    assert dwell[0].dwell_seconds == pytest.approx(2.5)
    timeline = G.move_timeline_seconds(program.moves)
    dwell_index = program.moves.index(dwell[0])
    assert timeline[dwell_index + 1] - timeline[dwell_index] == pytest.approx(2.5)


def test_g4_rejects_missing_negative_or_overlong_pause():
    for block in ("G4", "G4 P-1", "G4 P3601", "G4 P1 X5"):
        program = G.parse_gcode_text("G21 G90\nG0 X0 Y0 Z5\n" + block)
        assert not [move for move in program.moves if move.code == 4]
        assert any("G4 requiere" in warning for warning in program.warnings)


def test_g82_p_dwell_is_inserted_into_timeline_before_retract():
    program = G.parse_gcode_text(
        "G21 G17 G90 G98\nG0 X0 Y0 Z5\nG82 X10 Y10 Z-5 R2 P1.25 F100\nG80"
    )
    dwell = [move for move in program.moves if move.code == 4]

    assert len(dwell) == 1
    assert dwell[0].source_line == 3
    assert dwell[0].dwell_seconds == pytest.approx(1.25)
    line_moves = [move for move in program.moves if move.source_line == 3]
    assert next(i for i, move in enumerate(line_moves) if move.code == 4) > next(
        i for i, move in enumerate(line_moves) if move.code == 1
    )


def test_stock_envelope_scans_cutting_endpoints_without_move_sized_lists():
    engine = Path("engine/gcode_simulator.py").read_text(encoding="utf-8")
    solver = engine.split("def simulate_stock_removal(", 1)[1]
    solver = solver.split("def ", 1)[0]
    assert "cut_move_count = 0" in solver
    assert "for move in moves:" in solver
    assert "for point in (move.start, move.end):" in solver
    assert "cut_moves = [m for m in moves if m.cutting]" not in solver
    assert "points = [p for m in cut_moves" not in solver
    assert "max_cut_depth = max(0.0, max_cut_depth)" in solver


@pytest.mark.parametrize("tool_type", ["V-bit", "fresa v", "flat", "ball"])
def test_tool_offsets_vectorized_footprints_preserve_cutter_geometry(tool_type):
    step = 0.25
    diameter = 2.0
    angle = 90.0
    tip_diameter = 0.2
    oy, ox, rise = G._tool_offsets(
        step, tool_type, diameter, angle, tip_diameter, 5.0
    )
    assert oy.dtype == np.int32
    assert ox.dtype == np.int32
    assert rise.dtype == np.float32
    assert len(oy) == len(ox) == len(rise) > 1
    radial = np.hypot(ox * step, oy * step)
    if tool_type == "flat":
        assert np.all(rise == 0)
        assert np.max(radial) <= diameter / 2 + step * 0.35 + 1e-6
    elif tool_type == "ball":
        expected = diameter / 2 - np.sqrt(
            np.maximum(0.0, (diameter / 2) ** 2 - np.minimum(radial, diameter / 2) ** 2)
        )
        np.testing.assert_allclose(rise, expected, atol=1e-6)
    else:
        profile = vbit_profile({"tool_type": "V-bit", "diameter": diameter,
            "angle": angle, "tip_diameter": tip_diameter, "cut_length": 5.0})
        expected = np.maximum(0.0, radial - profile["tip_radius"]) / profile["tan_half"]
        np.testing.assert_allclose(rise, expected, atol=1e-6)



def test_stock_playback_uses_requested_snapshot_count_without_duplicate_blank():
    program = _program(-1)
    requested_frames = 7
    targets = G._playback_checkpoint_targets(program.moves, 0.25, requested_frames)
    three_frame_targets = G._playback_checkpoint_targets(program.moves, 0.25, 3)
    total_samples = sum(G._move_sample_count(move, 0.25)
                        for move in program.moves if move.cutting)
    assert len(three_frame_targets) == 1
    assert three_frame_targets[0] == pytest.approx(total_samples / 2)
    assert len(targets) == requested_frames - 2
    assert np.all(np.diff(targets) > 0)
    assert targets[0] > 0 and targets[-1] < total_samples

    result = G.simulate_stock_removal(
        program.moves, tool_type="V-bit", diameter=2.0, angle=90.0,
        tip_diameter=0.2, tool_cut_length=5.0, grid_step=0.25,
        max_cells=10_000, frame_count=requested_frames,
    )
    assert len(result.frames) == requested_frames
    assert result.frame_move_indices[0] == -1
    assert result.frame_move_indices[-1] == len(program.moves) - 1
    assert result.frame_elapsed_times[0] == 0.0
    assert np.all(np.diff(result.frame_elapsed_times) > 0)
    assert not np.any(result.frames[0])
    np.testing.assert_allclose(result.frames[-1], result.surface, atol=1e-3)



def test_short_stock_paths_do_not_create_redundant_playback_checkpoints():
    move = G.Move(0, 1, 1, (0.0, 0.0, -0.5), (0.1, 0.0, -0.5), 300.0, True)
    targets = G._playback_checkpoint_targets([move], 1.0, 240)
    assert len(targets) == 0

    result = G.simulate_stock_removal(
        [move], tool_type="flat", diameter=1.0, tool_cut_length=5.0,
        grid_step=1.0, max_cells=10_000, frame_count=240,
        stock_size=(10.0, 10.0), stock_thickness=3.0,
    )
    assert len(result.frames) == 2
    assert result.frame_elapsed_times[0] == 0.0
    assert result.frame_elapsed_times[1] > 0.0
    assert any("2 estados de simulación de los 240 solicitados" in warning
               for warning in result.warnings)



def test_stock_simulation_reuses_existing_parsed_move_list():
    program = _program(-1)
    result = G.simulate_stock_removal(
        program.moves, tool_type="V-bit", diameter=2.0, angle=90.0,
        tip_diameter=0.2, tool_cut_length=5.0, grid_step=0.5,
        max_cells=10_000, frame_count=4,
    )
    assert result.moves is program.moves



def test_frame_elapsed_seconds_reuses_existing_move_list(monkeypatch):
    moves = _program(-1).moves
    seen = {}

    def fake_timeline(received, **_kwargs):
        seen["same_list"] = received is moves
        return [float(index) for index in range(len(moves) + 1)]

    monkeypatch.setattr(G, "move_timeline_seconds", fake_timeline)
    times = G.frame_elapsed_seconds(moves, [-1, len(moves) - 1])
    assert seen["same_list"]
    assert times == [0.0, float(len(moves))]



def test_cutter_footprint_can_be_clipped_to_finite_stock_without_geometry_change():
    args = (0.25, "V-bit", 20.0, 90.0, 0.2, 8.0)
    full_y, full_x, full_rise = G._tool_offsets(*args)
    clipped_y, clipped_x, clipped_rise = G._tool_offsets(
        *args, max_x_offset=3, max_y_offset=2
    )

    expected = (
        (np.abs(full_y) <= 2) & (np.abs(full_x) <= 3)
    )
    assert np.array_equal(clipped_y, full_y[expected])
    assert np.array_equal(clipped_x, full_x[expected])
    assert np.allclose(clipped_rise, full_rise[expected])
    assert clipped_y.min() >= -2 and clipped_y.max() <= 2
    assert clipped_x.min() >= -3 and clipped_x.max() <= 3
    assert len(clipped_y) < len(full_y) // 10



def test_stock_sweep_in_place_masking_matches_boolean_index_scatter_at_edges():
    result = SimpleNamespace(
        step=0.25, depth_sign=-1, x_min=0.0, y_min=0.0,
        height=4.75, width=4.75, tool_max_depth=3.0,
        stock_thickness_mm=3.0,
    )
    move = G.Move(0, 1, 1, (-1.0, -1.0, -1.0), (5.0, 5.0, -2.0), 600.0, True)
    offsets = G._tool_offsets(0.25, "flat", 1.0, 90.0, 0.2)
    oy, ox, rise = offsets
    samples = G._move_sample_count(move, result.step)
    expected = np.zeros((20, 20), dtype=np.float32)

    js = np.arange(samples + 1, dtype=np.float64)
    t = js / float(samples)
    xs = move.start[0] + (move.end[0] - move.start[0]) * t
    ys = move.start[1] + (move.end[1] - move.start[1]) * t
    machine_z = move.start[2] + (move.end[2] - move.start[2]) * t
    centers_x = np.rint((xs - result.x_min) / result.step).astype(np.int32)
    centers_y = np.rint((result.y_min + result.height - ys) / result.step).astype(np.int32)
    rr = centers_y[:, None] + oy[None, :]
    cc = centers_x[:, None] + ox[None, :]
    valid = (rr >= 0) & (rr < 20) & (cc >= 0) & (cc < 20)
    cut_surface = np.maximum(-float(result.depth_sign) * machine_z[:, None] + rise[None, :], -result.tool_max_depth)
    cut_surface = np.maximum(cut_surface, -result.stock_thickness_mm)
    np.minimum.at(expected, (rr[valid], cc[valid]), cut_surface[valid])

    actual = np.zeros_like(expected)
    G._apply_move_sample_range(actual, result, move, offsets, 0, samples)
    assert np.array_equal(actual, expected)



def test_move_timeline_uses_compact_float64_storage_and_supports_array_lookup():
    program = _program(-1)
    timeline = G.move_timeline_seconds(program.moves)
    assert isinstance(timeline, np.ndarray)
    assert timeline.dtype == np.float64
    assert timeline.shape == (len(program.moves) + 1,)
    assert timeline[0] == 0.0
    index, progress, position = G.position_at_time(
        program.moves, timeline, timeline[-1]
    )
    assert index == len(program.moves) - 1
    assert progress == 1.0
    np.testing.assert_allclose(position, program.moves[-1].end)



def test_move_records_use_slots_to_reduce_large_nc_program_memory():
    move = G.Move(0, 1, 1, (0.0, 0.0, 0.0), (1.0, 0.0, -1.0), 300.0, True)
    assert not hasattr(move, "__dict__")
    assert move.start == (0.0, 0.0, 0.0)
    assert move.end == (1.0, 0.0, -1.0)
    assert move.length == pytest.approx(2 ** 0.5)



def test_trajectory_batches_preallocate_float32_buffers_and_keep_decimation_endpoints():
    program = _program(-1)
    moves = [
        G.Move(i, move.source_line, move.code, move.start, move.end,
               move.feed, move.cutting, move.source_motion, move.dwell_seconds)
        for i, move in enumerate(program.moves * 2)
    ]
    batches, _bounds = G.build_trajectory_batches(moves, max_segments=4)
    selected = []
    for vertices, indices in batches.values():
        assert isinstance(vertices, np.ndarray)
        assert vertices.dtype == np.float32
        assert vertices.shape == (2 * len(indices), 3)
        assert vertices.flags.c_contiguous
        selected.extend(indices)
    selected.sort()
    assert len(selected) == 4
    assert selected[0] == moves[0].index
    assert selected[-1] == moves[-1].index



def test_g0_timing_uses_dominant_axis_and_g93_uses_inverse_time_per_block():
    rapid_program = G.parse_gcode_text("G21 G90 G0 X3000 Y4000 Z0")
    rapid_timeline = G.move_timeline_seconds(rapid_program.moves)
    assert rapid_timeline[-1] == pytest.approx(48.0)

    inverse_program = G.parse_gcode_text(
        "G21 G90 G93 G1 X10 Y0 F2\nG1 X20 Y0 F4"
    )
    durations = [G.move_duration_seconds(move) for move in inverse_program.moves]
    assert durations == pytest.approx([30.0, 15.0])
    assert G.move_timeline_seconds(inverse_program.moves)[-1] == pytest.approx(45.0)


def test_g93_arc_segments_share_one_block_duration_instead_of_multiplying_it():
    program = G.parse_gcode_text(
        "G21 G90 G17 G0 X10 Y0 Z0\nG93 G3 X0 Y10 I-10 J0 F2"
    )
    arc_moves = [move for move in program.moves if move.source_motion == 3]
    assert len(arc_moves) > 10
    assert all(move.feed_mode == "G93" for move in arc_moves)
    assert sum(G.move_duration_seconds(move) for move in arc_moves) == pytest.approx(30.0)



def test_g93_f_is_per_block_and_does_not_replace_modal_g94_feed():
    program = G.parse_gcode_text(
        "G21 G90 G94 G1 X10 Y0 F600\n"
        "G93 G1 X20 Y0 F2\n"
        "G94 G1 X30 Y0"
    )
    durations = [G.move_duration_seconds(move) for move in program.moves]
    assert durations == pytest.approx([1.0, 30.0, 1.0])


def test_g0_remains_rapid_even_while_g93_is_active():
    program = G.parse_gcode_text("G21 G90 G93 G0 X10 Y0 Z0 F2")
    assert len(program.moves) == 1
    assert G.move_duration_seconds(program.moves[0]) == pytest.approx(0.12)



def test_stock_simulation_timestamps_use_optional_per_axis_max_rates():
    program = G.parse_gcode_text(
        "G21 G90 G94\\nG0 X5 Y5 Z1\\nG1 Z-0.5 F100\\nG1 X10 Y5 F600\\nG0 Z2"
    )
    rates = {"X": 300.0, "Y": 600.0, "Z": 60.0}
    result = G.simulate_stock_removal(
        program.moves, tool_type="flat", diameter=2.0, tool_cut_length=5.0,
        grid_step=1.0, max_cells=10_000, frame_count=4,
        stock_size=(20, 20), stock_center=(0, 0), stock_thickness=5,
        axis_max_rates=rates,
    )
    timeline = G.move_timeline_seconds(program.moves, axis_max_rates=rates)
    assert result.frame_elapsed_times[-1] == pytest.approx(timeline[-1])
