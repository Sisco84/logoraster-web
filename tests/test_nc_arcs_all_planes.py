import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from gcode_simulator import parse_gcode_text


def _arc_moves(program, source_line):
    return [move for move in program.moves if move.source_line == source_line and move.source_motion in (2, 3)]


def test_g18_clockwise_arc_uses_xz_offsets_and_positive_y_view_direction():
    source = (
        "G21 G90 G18 G91.1\n"
        "G0 X10 Y0 Z0\n"
        "G2 X20 Z0 I5 K0 F300"
    )
    program = parse_gcode_text(source)
    arc = _arc_moves(program, 3)

    assert len(arc) > 10
    assert all(move.code == 1 for move in arc)
    assert all(move.source_motion == 2 for move in arc)
    assert min(min(move.start[2], move.end[2]) for move in arc) < -4.9
    assert arc[-1].end == (20.0, 0.0, 0.0)
    assert any("G18" in warning for warning in program.warnings)


def test_g18_counterclockwise_helical_arc_interpolates_y_axis():
    source = (
        "G21 G90 G18 G91.1\n"
        "G0 X10 Y0 Z0\n"
        "G3 X20 Y-4 Z0 I5 K0 F300"
    )
    program = parse_gcode_text(source)
    arc = _arc_moves(program, 3)

    assert len(arc) > 10
    assert max(max(move.start[2], move.end[2]) for move in arc) > 4.9
    assert arc[0].start[1] == 0.0
    assert arc[-1].end == (20.0, -4.0, 0.0)
    assert any(move.start[1] != move.end[1] for move in arc)


def test_g19_clockwise_arc_uses_yz_offsets_and_positive_x_view_direction():
    source = (
        "G21 G90 G19 G91.1\n"
        "G0 X0 Y10 Z0\n"
        "G2 Y20 Z0 J5 K0 F300"
    )
    program = parse_gcode_text(source)
    arc = _arc_moves(program, 3)

    assert len(arc) > 10
    assert all(move.source_motion == 2 for move in arc)
    assert max(max(move.start[2], move.end[2]) for move in arc) > 4.9
    assert arc[-1].end == (0.0, 20.0, 0.0)
    assert any("G19" in warning for warning in program.warnings)


def test_g19_radius_arc_can_be_helical_on_x_axis():
    source = (
        "G21 G90 G19\n"
        "G0 X0 Y0 Z0\n"
        "G3 X-2 Y10 Z0 R10 F250"
    )
    program = parse_gcode_text(source)
    arc = _arc_moves(program, 3)

    assert len(arc) > 5
    assert arc[-1].end == (-2.0, 10.0, 0.0)
    assert any(move.start[0] != move.end[0] for move in arc)


def test_each_plane_rejects_the_wrong_center_offset_letter():
    cases = (
        ("G17", "G2 X20 Y0 I5 J0 K1 F300"),
        ("G18", "G2 X20 Z0 I5 K0 J1 F300"),
        ("G19", "G2 Y20 Z0 J5 K0 I1 F300"),
    )
    starts = {
        "G17": "G0 X10 Y0 Z0",
        "G18": "G0 X10 Y0 Z0",
        "G19": "G0 X0 Y10 Z0",
    }
    for plane, arc_block in cases:
        source = f"G21 G90 {plane}\n{starts[plane]}\n{arc_block}"
        program = parse_gcode_text(source)
        assert not _arc_moves(program, 3)
        assert any("no pertenece a un arco del plano" in warning for warning in program.warnings)


def test_g17_xy_arc_behaviour_remains_unchanged_after_other_plane_support():
    source = (
        "G21 G90 G17 G91.1\n"
        "G0 X10 Y0 Z0\n"
        "G3 X20 Y0 I5 J0 F300"
    )
    program = parse_gcode_text(source)
    arc = _arc_moves(program, 3)

    assert len(arc) > 10
    assert min(min(move.start[1], move.end[1]) for move in arc) < -4.9
    assert arc[-1].end == (20.0, 0.0, 0.0)
