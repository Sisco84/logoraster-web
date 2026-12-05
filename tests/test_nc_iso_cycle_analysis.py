import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from nc_analysis import analyze_nc_source


def test_analysis_explains_supported_drilling_cycles_and_marks_cycle_blocks():
    source = (
        "G21 G17 G90 G94\\n"
        "G0 X0 Y0 Z5\\n"
        "G81 Z-5 R2 F100\\n"
        "X20 Y10\\n"
        "G80\\n"
        "G1 X25 Y10 F300"
    )
    result = analyze_nc_source(source)

    cycle_line = result.lines[2]
    repeated_hole = result.lines[3]
    assert cycle_line.move_kind == "—"
    assert any("expande G81" in message for severity, message in cycle_line.diagnostics if severity == "info")
    assert any("ciclo fijo activo" in message for message in repeated_hole.explanation)
    assert result.lines[5].move_kind == "G1 avance/corte"


def test_analysis_distinguishes_supported_drilling_cycles_from_tapping_and_boring():
    supported = analyze_nc_source("G21 G17 G81 X10 Y10 Z-5 R2 F100")
    unsupported = analyze_nc_source("G21 G17 G84 X10 Y10 Z-5 R2 F1.25")

    assert any(severity == "info" for _, severity, _ in supported.diagnostics)
    assert any("no se expande" in message for _, severity, message in unsupported.diagnostics if severity == "aviso")
