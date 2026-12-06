from pathlib import Path


def test_vcarve_zoom_gestures_and_histogram_are_available():
    app = Path("web/app.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert "function zoomVAt(" in app
    assert "state.vCamera.pointers" in app
    assert "state.vCamera.pinch" in app
    assert 'id="vZoomIn"' in html
    assert 'id="vZoomOut"' in html
    assert 'id="vZoomFit"' in html
    assert "buildVHistogram" in app
    assert 'id="vHistogram"' in html
    assert ".threshold-histogram" in css


def test_3d_trajectory_supports_mouse_and_touch_pan():
    app = Path("web/app.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert "trajectory3d.panX" in app
    assert "trajectory3d.panY" in app
    assert "e.button===2" in app
    assert "trajectory3dPinch={distance:Math.max(1,pointerDistance(a,b)),midpoint:pointerMidpoint(a,b)}" in app
    assert "contextmenu" in app
    assert "2 dedos: zoom y paneo" not in html
    assert "window.LogoRasterOrbit" in app
    stock = Path("web/stock3d.js").read_text(encoding="utf-8")
    assert "window.LogoRasterOrbit" in stock


def test_cam_time_estimate_stays_visible_without_switching_to_nc_studio():
    app = Path("web/app.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    generate = app[app.index("  async function generate(prefix) {"):app.index("  $('vGenerate').onclick=")]

    assert "status.textContent='Calculando trayectorias y estimación de tiempo…'" in generate
    assert "setMode('nc')" not in generate
    assert "vCalcStatus" in html
    assert "zCalcStatus" in html
    assert "G-code generado · abre NC Studio cuando quieras simularlo" in generate
