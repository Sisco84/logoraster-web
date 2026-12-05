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


def test_workpiece_centre_and_active_origin_use_visible_dom_markers():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "v-origin-marker-layer" in app
    assert "makeMarker('center',cx,cy" in app
    assert "makeMarker('origin',ox,oy,'X0 Y0')" in app
    assert "background:#ff941f" in app
    assert "width:9px;height:9px" in app
    assert "width:15px;height:15px" in app
    assert "width:21px;height:1px" in app
    assert "overflow:visible" in app
    assert "markerX(x)=>x*(drawW/width)" in app
    assert "markerY(y)=>y*(drawH/height)" in app
    assert "const sameAsCenter=Math.abs(ox-cx)<.5&&Math.abs(oy-cy)<.5" in app


def test_active_origin_y_is_converted_from_image_coordinates_to_cnc_coordinates():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "const oy=(1-fy)*crop.sourceHeight-crop.y" in app
    assert "const oy=fy*crop.sourceHeight-crop.y" not in app


def test_origin_markers_are_not_clipped_to_the_cropped_image_bounds():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "markerLayer.style.cssText='position:absolute;inset:0;overflow:visible" in app
    assert "if(ox>=0&&ox<=width&&oy>=0&&oy<=height)" not in app
    assert "if(cx>=0&&cx<=width&&cy>=0&&cy<=height)" not in app


def test_grid_shows_coordinate_references_from_selected_origin():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "const majorStep=50" in app
    assert "originY=(1-fy)*crop.sourceHeight-crop.y" in app
    assert "Coordinate labels every 50 mm, measured from the selected XY origin." in app
    assert "badge(label(n*majorStep),x+3,3)" in app
    assert "badge(label(n*majorStep),3,y+3)" in app


def test_mobile_cam_preview_controls_do_not_cover_the_workpiece():
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/cam-mobile-fixes.css").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert 'href="/assets/cam-mobile-fixes.css"' in html
    assert "#vStage .v-preview-switch" in css
    assert "position: relative" in css
    assert "stage.clientHeight-switchPanel.offsetHeight-24" in app


def test_centre_and_origin_markers_are_rendered_after_the_toolpath():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert app.index("drawVToolpath(ctx,width,height,crop);") < app.index("v-origin-marker-layer")
    assert app.index("v-origin-marker-layer") < app.index("makeMarker('center',cx,cy")



def test_cam_marker_script_url_is_versioned_to_force_mobile_cache_refresh():
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert '<script src="/assets/app.js?v=cam-markers-2"></script>' in html
