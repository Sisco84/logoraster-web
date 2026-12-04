from pathlib import Path

def test_nc_trajectory_supports_mobile_pinch_zoom_and_pan():
    app = Path("web/app.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert "trajectory2dPointers=new Map()" in app
    assert "trajectory2dPinch={distance" in app
    assert "state.trajectory2d.panX+=(mid.x-trajectory2dPinch.midpoint.x)*dpr" in app
    assert "trajectory2dCanvas.addEventListener('pointercancel'" in app
    assert "trajectory3dPointers=new Map()" in app
    assert "state.trajectory3d.zoom=Math.max(.35,Math.min(12,state.trajectory3d.zoom*distance/trajectory3dPinch.distance))" in app
    assert "trajectory3dCanvas.addEventListener('pointercancel'" in app
    assert "pinza: zoom" in html
    assert 'id="trajectory3dZoomIn"' in html
    assert 'id="trajectory3dZoomOut"' in html
    assert "function setTrajectory3DZoom(nextZoom)" in app
    assert ".trajectory-gesture-help" in css
    assert ".trajectory-zoom-btn{width:42px;height:40px" in css
