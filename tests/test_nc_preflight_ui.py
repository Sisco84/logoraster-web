from pathlib import Path


def test_nc_preflight_groups_severity_and_shows_program_metrics():
    app = Path("web/app.js").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert "NC STUDIO · PRECHECK" in app
    assert "Peligros" in app and "Avisos" in app
    assert "Rápidos G0" in app and "Avances G1" in app and "Bloques G2/G3" in app
    assert "Distancia rápida" in app and "Profundidad Z máx." in app and "Extensión XY" in app
    assert "no certifica seguridad física" in app
    assert ".nc-preflight-counts" in css
    assert ".nc-preflight-caution" in css


def test_nc_preflight_diagnostic_rows_jump_to_the_original_nc_line():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "function jumpToNcLine(lineNumber)" in app
    assert 'data-nc-line="' in app
    assert "querySelectorAll('[data-nc-line]')" in app
    assert "t.setSelectionRange(start,end)" in app
    assert "t.scrollTop=Math.max(0,(line-4)*19)" in app


def test_nc_preflight_reports_full_estimated_time_and_timing_basis():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "Tiempo NC estimado:" in app
    assert "Corte y avance:" in app
    assert "Entradas Z:" in app
    assert "Rápidos G0:" in app
    assert "time.basis" in app
    assert "No disponible" in app
    assert "result.stats||{}" in app


def test_nc_studio_exposes_optional_local_grbl_axis_rate_profile_and_dump_import():
    page = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert 'id="ncMachineProfile"' in page
    assert 'id="ncAxisMaxX"' in page and 'id="ncAxisMaxY"' in page and 'id="ncAxisMaxZ"' in page
    assert 'id="ncGrblDump"' in page and 'id="ncGrblImport"' in page
    assert 'id="ncMachineProfileApply"' in page and 'id="ncMachineProfileClear"' in page
    assert "logoraster.nc.machine-profile.v1" in app
    assert "machine_profile:getNcMachineProfilePayload()" in app
    assert "$110" in page and "$111" in page and "$112" in page
    assert "Los datos se guardan solo en este navegador" in page
