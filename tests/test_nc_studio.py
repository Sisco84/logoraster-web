import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nc_studio import STARTER_NC, syntax_spans
from gcode_simulator import parse_gcode_text


def test_nc_editor_highlights_g_and_m_codes_axes_parameters_and_comments():
    source = "G1 X12.5 Y-2 Z0.2 F300 M3 ; G0 X999\n(Tool T1)"
    spans = syntax_spans(source)
    grouped = {}
    for tag, start, end in spans:
        grouped.setdefault(tag, []).append(source[start:end])
    assert "G1" in grouped["gcode"]
    assert "M3" in grouped["mcode"]
    assert "X12.5" in grouped["axis"]
    assert "F300" in grouped["parameter"]
    # Text inside comments must not be re-coloured as active G-code.
    assert "G0" not in grouped.get("gcode", [])
    assert any(value.startswith(";") for value in grouped["comment"])
    assert any(value.startswith("(") for value in grouped["comment"])


def test_starter_nc_is_parseable_and_uses_real_source_line_numbers():
    program = parse_gcode_text(STARTER_NC)
    assert len(program.moves) >= 5
    assert program.moves[0].source_line == 4
    assert "G54" not in STARTER_NC
    assert all(move.source_line > 0 for move in program.moves)


def test_editing_nc_text_changes_parsed_toolpath_without_regeneration():
    changed = STARTER_NC.replace("G1 X20.000 Y0.000 F1000", "G1 X25.000 Y0.000 F1000")
    original_program = parse_gcode_text(STARTER_NC)
    changed_program = parse_gcode_text(changed)
    original = next(move for move in original_program.moves if move.source_line == 8)
    edited = next(move for move in changed_program.moves if move.source_line == 8)
    assert original.end[0] == 20.0
    assert edited.end[0] == 25.0
    assert len(original_program.moves) == len(changed_program.moves)
