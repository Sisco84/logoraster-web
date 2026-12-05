from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from nc_analysis import analyze_nc_source


def test_valid_g17_arc_is_reported_as_approximated_by_the_trajectory_engine():
    source = (
        "G21 G90 G17\n"
        "G0 X10 Y0 Z5\n"
        "G1 Z-1 F200\n"
        "G2 X20 Y0 I5 J0 F300"
    )
    result = analyze_nc_source(source)
    arc = result.lines[-1]

    assert arc.move_kind == "G2 arco XY aproximado"
    assert "aproxima el arco XY con segmentos lineales" in arc.explanation
    assert "la cuerda, no la longitud real del arco" in arc.explanation
    assert not any("conserva el punto final" in message for _severity, message in arc.diagnostics)
    assert result.stats["g2_g3_count"] == 1


def test_g18_arc_is_reported_as_approximated_in_the_xz_plane():
    source = (
        "G21 G90 G18 G91.1\n"
        "G0 X10 Y0 Z0\n"
        "G2 X20 Z0 I5 K0 F300"
    )
    result = analyze_nc_source(source)
    arc = result.lines[-1]

    assert arc.move_kind == "G2 arco XZ aproximado"
    assert "aproxima el arco XZ con segmentos lineales" in arc.explanation
    assert not any("conserva el punto final" in message for _severity, message in arc.diagnostics)


def test_g19_arc_is_reported_as_approximated_in_the_yz_plane():
    source = (
        "G21 G90 G19 G91.1\n"
        "G0 X0 Y10 Z0\n"
        "G3 Y20 Z0 J5 K0 F300"
    )
    result = analyze_nc_source(source)
    arc = result.lines[-1]

    assert arc.move_kind == "G3 arco YZ aproximado"
    assert "aproxima el arco YZ con segmentos lineales" in arc.explanation


def test_g17_arc_without_ij_or_radius_reports_missing_center():
    source = "G21 G90 G17\nG0 X10 Y0 Z5\nG2 X20 Y0 F300"
    result = analyze_nc_source(source)
    arc = result.lines[-1]

    assert arc.move_kind == "G2 arco (sin simular)"
    assert any("falta definir el centro con I/J o el radio R" in message
               for _severity, message in arc.diagnostics)


def test_g17_arc_with_both_ij_and_radius_is_not_reported_as_supported():
    source = "G21 G90 G17\nG0 X10 Y0 Z5\nG2 X20 Y0 I5 J0 R5 F300"
    result = analyze_nc_source(source)
    arc = result.lines[-1]

    assert arc.move_kind == "G2 arco (sin simular)"
    assert any("no combines I/J y R" in message for _severity, message in arc.diagnostics)


def test_g90_1_and_g91_1_arc_center_modes_are_explained_and_exposed_in_state():
    absolute = analyze_nc_source("G21 G90 G17 G90.1\nG0 X10 Y0 Z5\nG2 X20 Y0 I15 J0 F300")
    incremental = analyze_nc_source("G21 G90 G17 G91.1\nG0 X10 Y0 Z5\nG2 X20 Y0 I5 J0 F300")

    assert "coordenadas absolutas del centro" in absolute.lines[0].explanation
    assert absolute.lines[-1].state["arc_center_mode"] == "Absoluto (G90.1)"
    assert "desplazamientos incrementales" in incremental.lines[0].explanation
    assert incremental.lines[-1].state["arc_center_mode"] == "Incremental (G91.1)"



def test_radius_defined_arc_description_does_not_claim_ij_center_values():
    result = analyze_nc_source("G21 G90 G17\nG0 X0 Y0 Z5\nG2 X10 Y0 R5 F300")
    arc = result.lines[-1]

    assert arc.move_kind == "G2 arco XY aproximado"
    assert "El radio R define la curva" in arc.explanation
    assert "I/J se interpretan" not in arc.explanation



def test_nc_analysis_explains_p_multiturn_extension_and_controller_caveat():
    source = "G21 G90 G17\nG0 X10 Y0 Z0\nG3 X10 Y0 I-10 J0 P2 F300"
    result = analyze_nc_source(source)
    arc = result.lines[-1]

    assert arc.move_kind == "G3 arco XY aproximado"
    assert "P2 solicita 2 vueltas totales" in arc.explanation
    assert "comprueba que el control físico" in arc.explanation


def test_nc_analysis_flags_invalid_multiturn_parameter():
    source = "G21 G90 G17\nG0 X10 Y0 Z0\nG3 X20 Y0 I5 J0 P1.5 F300"
    result = analyze_nc_source(source)
    arc = result.lines[-1]

    assert arc.move_kind == "G3 arco (sin simular)"
    assert any("P en G2/G3 debe ser un entero" in message for _severity, message in arc.diagnostics)
