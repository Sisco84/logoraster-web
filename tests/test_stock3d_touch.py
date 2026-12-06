from pathlib import Path


def test_stock_3d_supports_two_finger_pinch_zoom_and_midpoint_pan():
    stock = Path("web/stock3d.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert "pointers = new Map(), pinch = null" in stock
    assert "const pointerDistance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y)" in stock
    assert "pinch.distance/nextDistance" in stock
    assert "panPixels(midpoint.x-pinch.midpoint.x,midpoint.y-pinch.midpoint.y)" in stock
    assert "pointerup',end" in stock
    assert "pointercancel',end" in stock
    assert "lostpointercapture',end" in stock
    assert "1 dedo orbita, 2 dedos panean y acercan" in html


def test_stock_3d_keeps_one_finger_orbit_and_desktop_pan_gesture():
    stock = Path("web/stock3d.js").read_text(encoding="utf-8")

    assert "point.mode==='pan'" in stock
    assert "window.LogoRasterOrbit" in stock
    assert "yaw+dx*.009" in stock
    assert "pitch+dy*.008" in stock
    assert "e.button===1||e.button===2||e.shiftKey" in stock
    assert "wheel" in stock


def test_stock_3d_falls_back_to_an_interactive_canvas_renderer():
    stock = Path("web/stock3d.js").read_text(encoding="utf-8")

    assert "canvas.getContext('2d'" in stock
    assert "function buildSoftwareStock(data)" in stock
    assert "function renderSoftware()" in stock
    assert "bindCameraControls()" in stock
    assert "pointerup',end" in stock
    assert "wheel" in stock


def test_stock_3d_exposes_camera_zoom_and_block_size_controls():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")

    assert 'id="ncStockX"' in html and 'id="ncStockY"' in html and 'id="ncStockZ"' in html
    assert 'class="nc-stock-size-quick"' in html and 'id="stockBlockApply"' in html
    assert 'id="stockZoomOut"' in html and 'id="stockZoomIn"' in html
    assert 'id="stockZoomRange"' in html and 'id="stockZoomLabel"' in html
    assert "$('stockBlockApply').onclick=calculateStock" in app
    assert "stock_x:readOptional('ncStockX')" in app
    assert "stock_y:readOptional('ncStockY')" in app
    assert "stock_thickness:readOptional('ncStockZ')" in app
    assert "zoomBy" in app and "setZoomPercent" in app
    assert "#mode-nc .sim-toolbar>.transport" in css
    assert "flex:0 0 52px;width:52px" in css
    assert "height:44px;min-height:44px;max-height:44px" in css
    assert ".aether-time-estimate-panel" in css
