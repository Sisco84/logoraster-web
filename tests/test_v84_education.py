import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nc_analysis import analyze_nc_source
from gcode_simulator import parse_gcode_text, GCodeSimulationWindow
from lr_engine import embed_logoraster_metadata


def test_fagor_dgwz_comment_is_parsed_as_stock_geometry_and_thickness():
    source = """(Area: 250x250 mm, centro X0 Y0, Z0 superficie)
(LR_META:STOCK_X=)
(LR_META:STOCK_Y=)
G21
(#DGWZ RECT [-125,125,-125,125,-12.5,0])
G90
G0 Z10
G1 Z-0.8 F300
G1 X20 Y0 F1000
"""
    program = parse_gcode_text(source)
    blank = GCodeSimulationWindow._stock_blank_from_metadata(program.metadata)
    assert blank["size_x"] == pytest.approx(250)
    assert blank["size_y"] == pytest.approx(250)
    assert blank["center_x"] == pytest.approx(0)
    assert blank["center_y"] == pytest.approx(0)
    assert blank["thickness"] == pytest.approx(12.5)
    assert blank["source"] == "NC / #DGWZ"


def test_fagor_dgwz_is_emitted_after_metric_units_and_can_be_activated_by_removing_parentheses(tmp_path):
    path = tmp_path / "sample.nc"
    path.write_text("(LogoRaster test)\nG21\nG90\nG0 Z10\nG1 Z-1 F300\nM30\n", encoding="utf-8")
    embed_logoraster_metadata(path, {
        "tool_type": "V-bit", "diameter": 3.175, "angle": 120,
        "tip_diameter": 0.2, "cut_length": 12,
        "stock_x": 80, "stock_y": 60,
        "stock_center_x": 10, "stock_center_y": -5,
        "stock_depth": 2.5,
    })
    lines = path.read_text(encoding="utf-8").splitlines()
    dgwz_index = next(i for i, line in enumerate(lines) if "#DGWZ RECT" in line)
    g21_index = max(i for i, line in enumerate(lines[:dgwz_index]) if line.strip().upper() == "G21")
    assert g21_index < dgwz_index
    assert lines[dgwz_index] == "(#DGWZ RECT [-30.000,50.000,-35.000,25.000,-12.500,0.000])"
    active = path.read_text(encoding="utf-8").replace("(#DGWZ RECT [", "#DGWZ RECT [").replace("])\n", "]\n")
    parsed = parse_gcode_text(active)
    blank = GCodeSimulationWindow._stock_blank_from_metadata(parsed.metadata)
    assert blank["size_x"] == pytest.approx(80)
    assert blank["size_y"] == pytest.approx(60)
    assert blank["thickness"] == pytest.approx(12.5)


def test_area_header_fills_blank_lr_meta_values_in_older_files():
    program = parse_gcode_text("""(Area: 100x80 mm, centro X5 Y-2, Z0 superficie)
(LR_META:STOCK_X=)
(LR_META:STOCK_Y=)
G21 G90
G0 Z10
G1 Z-0.5 F300
""")
    blank = GCodeSimulationWindow._stock_blank_from_metadata(program.metadata)
    assert blank["size_x"] == pytest.approx(100)
    assert blank["size_y"] == pytest.approx(80)
    assert blank["center_x"] == pytest.approx(5)
    assert blank["center_y"] == pytest.approx(-2)


def test_nc_education_inspector_tracks_modal_state_and_explains_blocks():
    source = """G21 G90 G17 G94
G54
S12000 M3
G0 X10 Y5 Z10
G1 Z-1 F300
G1 X30 Y5 F900
M5
"""
    analysis = analyze_nc_source(source)
    assert analysis.lines[0].state["units"] == "milímetros"
    assert analysis.lines[3].state["distance_mode"] == "Absolutas (G90)"
    assert analysis.lines[4].state["feed_mm_min"] == pytest.approx(300)
    assert analysis.lines[5].state["feed_mm_min"] == pytest.approx(900)
    assert analysis.lines[5].move_kind == "G1 avance/corte"
    assert "Interpolación lineal" in analysis.lines[5].explanation
    assert analysis.lines[6].state["spindle"].startswith("Parado")
    assert analysis.stats["g0_count"] == 1
    assert analysis.stats["g1_count"] == 2
    assert analysis.stats["max_depth_mm"] == pytest.approx(1.0)


def test_nc_education_inspector_approximates_xy_arcs_but_warns_about_cycles_and_low_rapids():
    source = """G21 G90
G0 Z-1
G2 X10 Y0 I5 J0 F400
G81 X10 Y10 Z-2 R1 F100
"""
    analysis = analyze_nc_source(source)
    flattened = " ".join(message for _line, _severity, message in analysis.diagnostics)
    arc = analysis.lines[2]
    assert "G0" in flattened and "Z0" in flattened
    assert arc.move_kind == "G2 arco XY aproximado"
    assert "aproxima el arco XY con segmentos lineales" in arc.explanation
    assert "todavía no representa la curva real" not in flattened
    assert "G81" in flattened and "ciclo fijo" in flattened
    assert analysis.stats["g2_g3_count"] == 1


def test_dgwz_line_is_explained_in_educational_inspector_even_when_commented():
    analysis = analyze_nc_source("G21\n(#DGWZ RECT [-10,10,-10,10,-15,0])\n")
    assert "#DGWZ" in analysis.lines[1].explanation


def test_async_file_reader_reads_off_tk_thread_and_applies_latest_document(tmp_path, monkeypatch):
    import os
    import threading
    import time
    import tkinter as tk
    if not os.environ.get("DISPLAY"):
        pytest.skip("Tk integration test requires a display (use xvfb-run on Linux).")
    from nc_studio import NCStudioFrame

    target = tmp_path / "alumno.nc"
    target.write_text("G21 G90\nG0 Z10\nG1 Z-0.5 F300\nM30\n", encoding="utf-8")
    read_threads = []
    original_read_text = Path.read_text

    def traced_read_text(self, *args, **kwargs):
        if self == target:
            read_threads.append(threading.get_ident())
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", traced_read_text)
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tkinter display unavailable (use xvfb-run on Linux).")
    root.geometry("1200x820")
    frame = NCStudioFrame(root)
    frame.pack(fill="both", expand=True)
    try:
        root.update()
        main_thread = threading.get_ident()
        frame._load_file_async(target)
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            root.update()
            if frame.current_path == str(target.resolve()) and frame.get_text().startswith("G21 G90"):
                break
            time.sleep(0.01)
        assert frame.current_path == str(target.resolve())
        assert frame.get_text().startswith("G21 G90")
        assert read_threads and read_threads[0] != main_thread
    finally:
        frame.shutdown()
        root.destroy()


def test_nc_editor_auto_follow_only_scrolls_during_active_playback():
    import os
    import time
    import tkinter as tk
    if not os.environ.get("DISPLAY"):
        pytest.skip("Tk integration test requires a display (use xvfb-run on Linux).")
    from nc_studio import NCStudioFrame

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tkinter display unavailable (use xvfb-run on Linux).")
    root.geometry("1200x820")
    frame = NCStudioFrame(root)
    frame.pack(fill="both", expand=True)
    try:
        frame._set_text("\n".join(f"G1 X{i % 100} Y{i // 100} F500" for i in range(1, 1501)))
        root.update()
        frame.auto_follow_var.set(True)
        frame.simulator.path_playing = False
        frame.code.yview_moveto(0.0)
        before = frame.code.yview()[0]
        frame._auto_scroll_to_line(1200)
        paused_after = frame.code.yview()[0]
        assert paused_after == pytest.approx(before, abs=1e-4)

        frame.simulator.path_playing = True
        frame._auto_scroll_to_line(1200)
        active_after = frame.code.yview()[0]
        assert active_after > 0.1
        assert frame.code.dlineinfo("1200.0") is not None

        frame.simulator.path_playing = False
        frame.auto_follow_var.set(False)
        frame.code.yview_moveto(0.0)
        before_disabled = frame.code.yview()[0]
        frame.simulator.path_playing = True
        frame._auto_scroll_to_line(1100)
        assert frame.code.yview()[0] == pytest.approx(before_disabled, abs=1e-4)
    finally:
        frame.simulator.path_playing = False
        frame.shutdown()
        root.destroy()


def test_analyzer_marks_controller_defaults_as_provisional_when_file_omits_modal_codes():
    analysis = analyze_nc_source("X10 Y10\nG1 Z-0.5 F300\n")
    first = analysis.lines[0]
    assert first.state["units"].startswith("mm (provisional")
    assert first.state["distance_mode"].startswith("Sin declarar")
    assert first.state["motion"].startswith("Sin declarar")
    assert first.state["work_offset"].startswith("Sin declarar")
    joined = " ".join(message for _line, _severity, message in analysis.diagnostics)
    assert "G20/G21" in joined
    assert "G90/G91" in joined
    assert "G54-G59" in joined
