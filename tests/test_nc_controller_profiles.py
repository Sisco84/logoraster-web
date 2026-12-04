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


def test_siements_profile_is_explicitly_unverified_in_current_catalogue():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    assert "no dispone de fichas con compatibilidad Siemens documentada" in library
