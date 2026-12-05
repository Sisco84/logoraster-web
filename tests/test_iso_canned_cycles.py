import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from gcode_simulator import parse_gcode_text


def _source_moves(program, source_line):
    return [move for move in program.moves if move.source_line == source_line]


def test_g81_expands_to_rapid_approach_feed_drill_and_g98_return():
    source = (
        "G21 G90 G17 G94\n"
        "G0 X0 Y0 Z5\n"
        "G81 X10 Y10 Z-5 R2 F100\n"
        "G80\n"
        "M30"
    )
    program = parse_gcode_text(source)
    cycle_moves = _source_moves(program, 3)

    assert [move.code for move in cycle_moves] == [0, 0, 1, 0]
    assert cycle_moves[0].end == (10.0, 10.0, 5.0)
    assert cycle_moves[1].end == (10.0, 10.0, 2.0)
    assert cycle_moves[2].end == (10.0, 10.0, -5.0)
    assert cycle_moves[3].end == (10.0, 10.0, 5.0)
    assert program.line_count == 5
    assert any("G81" in warning and "expandidos" in warning for warning in program.warnings)


def test_g99_returns_to_r_plane_instead_of_initial_z():
    source = (
        "G21 G90 G17\n"
        "G0 X0 Y0 Z5\n"
        "G99 G81 X4 Y6 Z-3 R2 F120\n"
        "G80"
    )
    cycle_moves = _source_moves(parse_gcode_text(source), 3)
    assert cycle_moves[-1].end == (4.0, 6.0, 2.0)


def test_g83_pecks_with_full_retract_and_reentry_and_keeps_source_line():
    source = (
        "G21 G90 G17\n"
        "G0 X0 Y0 Z5\n"
        "G99 G83 X8 Y9 Z-5 R2 Q2 F90\n"
        "G80"
    )
    program = parse_gcode_text(source)
    cycle_moves = _source_moves(program, 3)
    feed_depths = [move.end[2] for move in cycle_moves if move.code == 1]

    assert feed_depths == [0.0, -2.0, -4.0, -5.0]
    assert any(move.code == 0 and move.end[2] == 2.0 for move in cycle_moves)
    assert all(move.source_line == 3 for move in cycle_moves)


def test_g73_uses_short_chip_break_retracts():
    source = (
        "G21 G90 G17\n"
        "G0 X0 Y0 Z5\n"
        "G99 G73 X8 Y9 Z-5 R2 Q2 F90\n"
        "G80"
    )
    program = parse_gcode_text(source)
    cycle_moves = _source_moves(program, 3)
    assert [move.end[2] for move in cycle_moves if move.code == 1] == [0.0, -2.0, -4.0, -5.0]
    rapid_depths = [move.end[2] for move in cycle_moves if move.code == 0]
    assert 0.254 in rapid_depths
    assert 2.0 in rapid_depths


def test_incremental_cycle_l_repeats_xy_delta_and_axis_only_blocks_repeat_cycle():
    source = (
        "G21 G90 G17\n"
        "G0 X0 Y0 Z5\n"
        "G91 G81 X10 Y0 Z-7 R-2 L3 F100\n"
        "X0 Y10\n"
        "G80"
    )
    program = parse_gcode_text(source)
    first_cycle = _source_moves(program, 3)
    continued_cycle = _source_moves(program, 4)

    assert [move.end[0] for move in first_cycle if move.code == 1] == [10.0, 20.0, 30.0]
    assert [move.end[0] for move in continued_cycle if move.code == 1] == [30.0]
    assert [move.end[1] for move in continued_cycle if move.code == 1] == [10.0]
    assert program.line_count == 5


def test_cycle_modal_mode_is_cancelled_by_g80_and_dwell_is_reported():
    source = (
        "G21 G90 G17\n"
        "G0 X0 Y0 Z5\n"
        "G82 X4 Y4 Z-2 R1 P1.5 F100\n"
        "G80\n"
        "G0 X20 Y20"
    )
    program = parse_gcode_text(source)
    assert not any(move.source_line == 5 and move.end[:2] == (4.0, 4.0) for move in program.moves)
    assert any("Pausa(s)" in warning or "pausa(s)" in warning for warning in program.warnings)
    assert any(move.source_line == 5 and move.end[:2] == (20.0, 20.0) for move in program.moves)


def test_cycle_expansion_does_not_replace_the_original_nc_source_lines():
    source = (
        "G21 G90\n"
        "(Taladrado de prueba)\n"
        "G0 X0 Y0 Z5\n"
        "G81 X10 Y10 Z-2 R1 F100\n"
        "G80\n"
        "M30"
    )
    program = parse_gcode_text(source)
    assert program.line_count == len(source.splitlines())
    assert _source_moves(program, 4)
    assert all(move.source_line == 4 for move in _source_moves(program, 4))

def test_cycle_can_start_at_current_xy_and_inherit_r_z_and_feed_on_next_block():
    source = (
        "G21 G90 G17 G94\n"
        "G0 X10 Y10 Z5\n"
        "G81 Z-5 R2 F100\n"
        "X30 Y10\n"
        "G80"
    )
    program = parse_gcode_text(source)
    first = _source_moves(program, 3)
    second = _source_moves(program, 4)

    assert first[-1].end == (10.0, 10.0, 5.0)
    assert [move.end for move in second if move.code == 1] == [(30.0, 10.0, -5.0)]
    assert second[-1].end == (30.0, 10.0, 5.0)


def test_g98_returns_to_initial_plane_even_when_initial_plane_is_below_r():
    source = (
        "G21 G90 G17\n"
        "G0 X0 Y0 Z5\n"
        "G98 G81 X10 Y10 Z-5 R7 F100\n"
        "G80"
    )
    program = parse_gcode_text(source)
    cycle_moves = _source_moves(program, 3)

    assert cycle_moves[-1].end == (10.0, 10.0, 5.0)
    assert any("G98 vuelve al nivel inicial" in warning for warning in program.warnings)

def test_unsupported_tapping_cycle_is_not_faked_as_a_linear_move():
    source = (
        "G21 G90 G17\n"
        "G0 X0 Y0 Z5\n"
        "G84 X10 Y10 Z-10 R2 F1.25\n"
        "X20 Y10\n"
        "G80\n"
        "G0 X30 Y30"
    )
    program = parse_gcode_text(source)

    assert not _source_moves(program, 3)
    assert not _source_moves(program, 4)
    assert any("G84 no se expande" in warning for warning in program.warnings)
    assert any(move.source_line == 6 and move.end[:2] == (30.0, 30.0) for move in program.moves)


def test_invalid_g83_parameters_are_suppressed_until_cycle_cancel():
    source = (
        "G21 G90 G17\n"
        "G0 X0 Y0 Z5\n"
        "G83 X10 Y10 Z-10 R2 Q0 F100\n"
        "X20 Y10\n"
        "G80\n"
        "G0 X30 Y30"
    )
    program = parse_gcode_text(source)

    assert not _source_moves(program, 3)
    assert not _source_moves(program, 4)
    assert any("Q positivo" in warning for warning in program.warnings)
    assert any(move.source_line == 6 and move.end[:2] == (30.0, 30.0) for move in program.moves)

def test_extreme_peck_count_is_capped_and_reported_without_hanging():
    source = (
        "G21 G90 G17\\n"
        "G0 X0 Y0 Z5\\n"
        "G83 X10 Y10 Z-10 R2 Q0.00001 F100\\n"
        "G80"
    )
    program = parse_gcode_text(source)

    assert not _source_moves(program, 3)
    assert any("5000 picoteos" in warning for warning in program.warnings)


def test_extreme_cycle_repeat_count_is_capped_and_reported():
    source = (
        "G21 G90 G17\\n"
        "G0 X0 Y0 Z5\\n"
        "G81 X10 Y10 Z-5 R2 L1001 F100\\n"
        "G80"
    )
    program = parse_gcode_text(source)

    assert not _source_moves(program, 3)
    assert any("1000 repeticiones" in warning for warning in program.warnings)
