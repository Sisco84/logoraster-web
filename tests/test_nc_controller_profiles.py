from pathlib import Path


def test_nc_library_has_explicit_controller_profiles():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    for profile in ("fagor", "fanuc", "grbl", "linuxcnc", "siemens"):
        assert profile + ":" in library
        assert f'value="{profile}"' in html
    assert "controllerMatches(item,profile)" in library
    assert 'id="ncLibraryProfileNote"' in html


def test_nc_library_distinguishes_real_simulation_coverage():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    for level in ("trajectory", "partial", "recognised", "warning", "reference"):
        assert f"id:'{level}'" in library or f"id: '{level}'" in library
    assert "engine/gcode_simulator.py" in library
    assert 'id="ncLibrarySupport"' in html
    assert "G17" in library and "G2" in library and "G3" in library
    assert "G90.1" in library and "G91.1" in library and "G92.1" in library


def test_siemens_profile_is_explicitly_unverified_in_current_catalogue():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    assert "no dispone de fichas con compatibilidad Siemens documentada" in library



def test_catalogue_marks_only_expanded_drilling_cycles_as_trajectory_support():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    for code in ("G73", "G81", "G82", "G83"):
        assert code in library
    assert "expande G73 a movimientos G0/G1" in library
    assert "expandido a movimientos G0/G1" in library
    assert "G84 X10 Y10 Z-10 R2 F1.25" in library
    assert "Ciclo no expandido ni sincronizado." in library
