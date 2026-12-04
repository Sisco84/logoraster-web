from pathlib import Path


def test_stock_3d_quality_presets_cover_fast_balanced_and_fine_detail():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert 'id="ncGridPreset"' in html
    assert 'value="1.2">Rápida' in html
    assert 'value="0.8" selected>Equilibrada' in html
    assert 'value="0.4">Detalle fino' in html
    assert 'value="custom">Personalizada' in html
    assert "gridPresets={'1.2':1.2,'0.8':.8,'0.4':.4}" in app
    assert "$('ncGridPreset').addEventListener('change'" in app
    assert "$('ncGridStep').addEventListener('input'" in app


def test_stock_3d_reports_effective_resolution_after_max_cell_limit():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    backend = Path("app.py").read_text(encoding="utf-8")
    engine = Path("engine/gcode_simulator.py").read_text(encoding="utf-8")

    assert 'id="ncGridResolutionNote"' in html
    assert "effectiveStep=Number(s.grid_step||result.heightfield_frame?.step||requestedStep)" in app
    assert "límite de 150.000 celdas aumentó el paso solicitado" in app
    assert '"grid_step": result.step' in backend
    assert "grid_step=float(payload.grid_step), max_cells=150_000" in backend
    assert "math.sqrt(width_nominal*height_nominal/int(max_cells))" in engine


def test_stock_3d_mesh_quality_preset_is_saved_with_project_parameters():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "'ncGridPreset','ncGridStep','ncToolType'" in app
