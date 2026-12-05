from pathlib import Path


def test_cam_image_import_uses_180mm_height_and_preserves_image_aspect_ratio():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert 'id="vHeight" value="180"' in html
    assert 'id="zHeight" value="180"' in html
    assert "$('vHeight').value='180';$('vWidth').value=(180*state.vAspect).toFixed(2)" in app
    assert "$('zHeight').value='180';$('zWidth').value=(180*state.zAspect).toFixed(2)" in app


def test_vbit_90_degrees_is_the_default_in_both_cam_modes():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert 'id="vAngle" value="90"' in html
    assert 'id="zAngle"><option>30</option><option>60</option><option selected>90</option>' in html
    assert 'id="vAngles"' in html and 'class="selected" data-angle="90"' in html
    assert "$('vAngle').value='90'" in app
    assert "$('zAngle').value='90'" in app


def test_workpiece_centre_remains_orange_when_machining_origin_changes():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "The orange point always identifies the geometric centre" in app
    assert "ctx.fillStyle='#ff9f43'" in app
    assert "A separate cyan target marks the active machining origin" in app
    assert "const sameAsCenter=Math.abs(ox-cx)<.5&&Math.abs(oy-cy)<.5" in app


def test_grid_shows_coordinate_references_from_selected_origin():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "const majorStep=50" in app
    assert "Coordinate labels every 50 mm, measured from the selected XY origin." in app
    assert "badge(label(n*majorStep),x+3,3)" in app
    assert "badge(label(n*majorStep),3,y+3)" in app
