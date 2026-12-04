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
    assert "2 dedos: paneo y zoom" in html


def test_stock_3d_keeps_one_finger_orbit_and_desktop_pan_gesture():
    stock = Path("web/stock3d.js").read_text(encoding="utf-8")

    assert "point.mode==='pan'" in stock
    assert "yaw+=dx*.008" in stock
    assert "pitch=clamp(pitch+dy*.006,-.05,1.48)" in stock
    assert "e.button===1||e.button===2||e.shiftKey" in stock
    assert "wheel" in stock
