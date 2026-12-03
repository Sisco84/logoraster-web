import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gcode_simulator import parse_gcode_text, simulate_stock_removal
from lr_engine import build_raster_program


def _short_nc_with_remote_rapid(depth=-0.8):
    return "\n".join([
        "G21 G90 G17",
        "G0 X500 Y500 Z10",  # machine/home positioning: must not enlarge inferred stock
        "G0 X0 Y0 Z10",
        f"G1 Z{depth:g} F300",
        "G1 X10 Y0 F100",
        "G0 Z10",
        "M5",
        "M30",
    ])


def _stock_kwargs():
    return dict(tool_type="V-bit", diameter=3.0, angle=90.0,
                tip_diameter=0.2, tool_cut_length=5.0,
                grid_step=0.5, max_cells=20_000, frame_count=4)


def test_logoraster_area_header_sets_explicit_raw_stock_dimensions():
    source = """(LogoRaster V8.3)
(Area: 250x180 mm, centro X10 Y-5, Z0 superficie)
(LR_META:STOCK_THICKNESS=15)
G21 G90
G0 X0 Y0 Z10
G1 Z-0.5 F300
G1 X20 Y0 F800
M30
"""
    program = parse_gcode_text(source)
    assert program.metadata["STOCK_X"] == "250"
    assert program.metadata["STOCK_Y"] == "180"
    assert program.metadata["STOCK_CENTER_X"] == "10"
    assert program.metadata["STOCK_CENTER_Y"] == "-5"
    assert program.metadata["STOCK_THICKNESS"] == "15"


def test_area_header_does_not_invent_an_unknown_stock_thickness():
    from gcode_simulator import GCodeSimulationWindow
    program = parse_gcode_text("(Area: 250x250 mm, centro X0 Y0, Z0 superficie)\nG21 G90\nG0 Z10\nG1 Z-0.5 F300\n")
    blank = GCodeSimulationWindow._stock_blank_from_metadata(program.metadata)
    assert blank is not None
    assert blank["size_x"] == pytest.approx(250.0)
    assert blank["size_y"] == pytest.approx(250.0)
    assert blank["thickness"] is None
    assert blank["thickness_known"] is False


def test_inferred_stock_ignores_remote_g0_home_and_uses_cut_envelope():
    program = parse_gcode_text(_short_nc_with_remote_rapid())
    result = simulate_stock_removal(program.moves, **_stock_kwargs())
    assert result.width < 25
    assert result.height < 20
    assert result.x_min > -10
    assert result.x_min + result.width < 20
    assert result.removed_volume_mm3 > 0


def test_explicit_blank_dimensions_are_preserved_and_display_as_physical_block():
    program = parse_gcode_text(_short_nc_with_remote_rapid())
    result = simulate_stock_removal(program.moves, **_stock_kwargs(),
                                    stock_size=(100.0, 80.0),
                                    stock_center=(15.0, -5.0),
                                    stock_thickness=12.0)
    assert result.stock_thickness_mm == pytest.approx(12.0)
    assert result.width == pytest.approx(100.0, abs=result.step + 1e-6)
    assert result.height == pytest.approx(80.0, abs=result.step + 1e-6)
    assert result.x_min == pytest.approx(-35.0, abs=result.step + 1e-6)
    assert result.y_min == pytest.approx(-45.0, abs=result.step + 1e-6)
    assert result.removed_volume_mm3 > 0


def test_material_removal_is_clipped_to_physical_stock_thickness():
    program = parse_gcode_text(_short_nc_with_remote_rapid(depth=-15.0))
    wide_tool = dict(_stock_kwargs(), diameter=40.0, tool_cut_length=30.0)
    result = simulate_stock_removal(program.moves, **wide_tool, stock_thickness=10.0,
                                    stock_size=(100.0, 80.0), stock_center=(0.0, 0.0))
    assert result.minimum_z == pytest.approx(-10.0, abs=1e-5)
    assert any("espesor del bloque" in warning for warning in result.warnings)


def test_vcarve_cutting_segments_never_cross_white_gaps_and_keep_raster_row_order():
    n = 32
    mask = np.zeros((n, n), dtype=bool)
    mask[4:8, 3:8] = True
    mask[4:8, 22:28] = True
    mask[17:21, 5:12] = True
    mask[17:21, 20:27] = True
    safe_depth = np.where(mask, 0.60, 0.0).astype(np.float32)
    emitter, run_count = build_raster_program(
        mask, safe_depth, size_mm=32.0, step=1.0, depth_mm=0.60,
        adaptive=True, feed_cut=1000, feed_plunge=300, rapid=5000,
        z_safe=10, z_travel=1, spindle=10000, planner="rows")   # contrato del planificador por filas (V8.4)
    program = parse_gcode_text("\n".join(emitter.lines))
    cut_xy = [move for move in program.moves if move.cutting and move.xy_length > 1e-8]
    assert run_count == 16
    assert len(cut_xy) == 16

    half = 16.0
    visited_rows = []
    for move in cut_xy:
        visited_rows.append(move.start[1])
        # Sample each cutting segment: it must stay inside the exact active mask.
        for t in np.linspace(0.0, 1.0, 31):
            x = move.start[0] + (move.end[0] - move.start[0]) * float(t)
            y = move.start[1] + (move.end[1] - move.start[1]) * float(t)
            col = int(round((x + half) - 0.5))
            row = int(round((half - y) - 0.5))
            assert 0 <= row < n and 0 <= col < n
            assert mask[row, col], f"G1 cut crosses empty cell row={row}, col={col}"
    # The original row-scan is deliberate: it avoids large cross-logo rapids
    # caused by globally reordering rows by nearest Y.
    unique_rows = []
    for y in visited_rows:
        if not unique_rows or abs(y - unique_rows[-1]) > 1e-8:
            unique_rows.append(y)
    assert unique_rows == sorted(unique_rows, reverse=True)


def test_sparse_vcarve_island_ordering_scales_without_quadratic_scan():
    # One row with many tiny isolated islands exercises nearest endpoint order.
    n = 8000
    mask = np.zeros((1, n), dtype=bool)
    mask[0, ::3] = True
    safe_depth = np.where(mask, 0.5, 0.0).astype(np.float32)
    started = time.perf_counter()
    emitter, run_count = build_raster_program(
        mask, safe_depth, size_mm=float(n), step=1.0, depth_mm=0.5,
        adaptive=True, feed_cut=1000, feed_plunge=300, rapid=5000,
        z_safe=10, z_travel=1, spindle=10000)
    elapsed = time.perf_counter() - started
    assert run_count == int(mask.sum())
    assert elapsed < 3.0


def test_nc_studio_loads_async_and_builds_real_metadata_defined_stock(monkeypatch):
    import os
    if not os.environ.get("DISPLAY"):
        pytest.skip("Tk integration test requires a display (use xvfb-run on Linux).")
    import tkinter as tk
    import threading
    import nc_studio
    from nc_studio import NCStudioFrame

    parser_threads = []
    original_parser = nc_studio.parse_gcode_text
    def traced_parser(text):
        parser_threads.append(threading.get_ident())
        return original_parser(text)
    monkeypatch.setattr(nc_studio, "parse_gcode_text", traced_parser)

    source = """(LogoRaster NC test)
(Area: 60x40 mm, centro X10 Y-5, Z0 superficie)
(LR_META:STOCK_THICKNESS=12)
(LR_META:TOOL_TYPE=VBIT)
(LR_META:TOOL_DIAMETER=3)
(LR_META:TOOL_ANGLE=90)
(LR_META:TOOL_TIP_DIAMETER=0.2)
(LR_META:TOOL_CUT_LENGTH=8)
G21 G90 G17
G0 X500 Y500 Z10
G0 X10 Y-5 Z10
G1 Z-0.8 F300
G1 X20 Y-5 F800
G0 Z10
M5
M30
"""
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tkinter display is unavailable (use xvfb-run on Linux).")
    root.withdraw()
    tool = {"tool_type": "V-bit", "diameter": 3.175, "angle": 120.0,
            "tip_diameter": 0.2, "cut_length": 12.0,
            "shank_diameter": 3.175, "total_length": 38.0}
    frame = None
    try:
        frame = NCStudioFrame(root, tool_settings=tool)
        frame.pack(fill="both", expand=True)
        root.update()
        frame._set_text(source)
        frame._schedule_preview(0)
        # V8.6: el material 3D se calcula bajo demanda, al abrir esa pestaña.
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline and frame._loaded_source != source:
            root.update(); time.sleep(0.01)
        assert frame.simulator.stock_result is None
        frame.show_sim_tab("stock")
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            root.update()
            result = frame.simulator.stock_result
            if result is not None:
                break
            time.sleep(0.01)
        else:
            pytest.fail("NC Studio did not produce the asynchronous 3D stock preview")
        assert result.width == pytest.approx(60.0, abs=result.step + 1e-6)
        assert result.height == pytest.approx(40.0, abs=result.step + 1e-6)
        assert result.stock_thickness_mm == pytest.approx(12.0)
        assert result.removed_volume_mm3 > 0.0
        assert frame.simulator.stock_blank["source"] == "NC / metadatos"
        # LR_META from the NC must override the editor's initial/default tool.
        assert frame.simulator.tool["tool_type"] == "V-bit"
        assert frame.simulator.tool["angle"] == pytest.approx(90.0)
        assert frame.simulator.tool["diameter"] == pytest.approx(3.0)
        assert frame.simulator.tool["tip_diameter"] == pytest.approx(0.2)
        assert frame.simulator.tool["cut_length"] == pytest.approx(8.0)
        assert "90°" in frame.simulator.metadata_status
        assert parser_threads and all(thread_id != threading.get_ident() for thread_id in parser_threads), \
            "El parser NC debe ejecutarse fuera del hilo de interfaz Tk."
    finally:
        if frame is not None:
            frame.shutdown()
        root.destroy()
