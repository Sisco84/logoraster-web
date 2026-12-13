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


def test_exactly_one_small_orange_marker_tracks_the_selected_xy_origin():
    app = Path("web/app.js").read_text(encoding="utf-8")
    start = app.index("// A single marker follows the selected XY origin.")
    end = app.index("wrap.style.transform=", start)
    marker_code = app[start:end]

    assert "markerLayer.replaceChildren()" in marker_code
    assert "const ox=fx*width,oy=(1-fy)*height" in marker_code
    assert "width:10px;height:10px" in marker_code
    assert "background:#ff941f" in marker_code
    assert "tag.textContent='X0 Y0'" in marker_code
    assert "makeMarker('center'" not in marker_code
    assert "cx,cy" not in marker_code


def test_depth_preview_crop_preserves_full_workpiece_coordinate_frame():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "canvas.width=source.width;canvas.height=source.height" in app
    assert "ctx.drawImage(source,minX,minY,crop.width,crop.height,minX,minY,crop.width,crop.height)" in app
    assert "const crop={x:0,y:0,width,height,sourceWidth:width,sourceHeight:height}" in app
    assert "state.vDepthGray=new Uint8Array(crop.width*crop.height)" in app


def test_depth_hover_maps_screen_coordinates_back_into_the_cropped_depth_array():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "const sourceX=Math.floor((event.clientX-rect.left)/Math.max(1,rect.width)*crop.sourceWidth)" in app
    assert "const px=sourceX-crop.x,py=sourceY-crop.y" in app
    assert "state.vDepthGray[py*crop.width+px]" in app


def test_grid_labels_and_lines_keep_css_pixel_size_at_any_image_resolution():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "const cssScale=width/Math.max(1,drawW)" in app
    assert "const fontSize=fontCss*cssScale" in app
    assert "fontCss=window.matchMedia('(max-width:720px)').matches?10:11" in app
    assert "cssScale*1.35" in app


def test_histogram_composites_transparency_and_scales_bins_across_canvas():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "ctx.fillStyle='#fff';ctx.fillRect(0,0,sampleW,sampleH)" in app
    assert "const alpha=pixels[i+3]/255" in app
    assert "const binWidth=w/256" in app
    assert "Math.sqrt(bins[x]/max)" in app
    assert "const thresholdX=(threshold/255)*w" in app


def test_cam_status_and_header_stepper_follow_actual_workflow_state():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "Imagen cargada · vista previa lista" in app
    assert "Trayectoria calculada · NC disponible" in app
    assert "function updateWorkflowSteps()" in app
    assert "const generated=!!state.lastOutput&&state.lastMode===prefix" in app
    assert "updateWorkflowSteps()" in app


def test_mobile_cam_preview_controls_do_not_cover_the_workpiece():
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/cam-mobile-fixes.css").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert 'href="/assets/cam-mobile-fixes.css"' in html
    assert "#vStage .v-preview-switch" in css
    assert "position: relative" in css
    assert "stage.clientHeight-switchPanel.offsetHeight-24" in app


def test_opening_nc_resets_cursor_and_scroll_to_file_start():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "$('ncCode').setSelectionRange(0,0);$('ncCode').scrollTop=0" in app
    assert "$('ncGutter').scrollTop=0;$('ncHighlight').scrollTop=0" in app


def test_single_warning_uses_singular_spanish_label():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "warningCount===1?'1 aviso'" in app
    assert "`${warningCount} avisos`" in app


def test_mobile_nc_workspace_prioritizes_simulation_and_groups_secondary_toolbar_actions():
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert 'class="nc-toolbar-more"' in html
    assert 'id="ncDownload"' in html and 'id="ncLibraryOpen"' in html
    assert ".nc-layout>.sim-panel{order:1}" in css
    assert ".nc-layout>.editor-panel{order:2}" in css
    assert ".nc-toolbar-more[open]>.nc-toolbar-more-menu" in css


def test_aether_foundation_provides_minimum_touch_targets_and_readable_control_sizes():
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert "--aether-label-size:11px" in css
    assert ".origin-grid{grid-template-columns:repeat(3,44px);grid-template-rows:repeat(3,44px)" in css
    assert ".origin-dot{min-width:44px;min-height:44px" in css
    assert ".field input,.field select,.nc-library-search input,.nc-library-search select{height:44px" in css
    assert "@media(prefers-reduced-motion:reduce)" in css


def test_webgl_fallback_and_accessible_control_names_are_improved():
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert 'id="ncGridPreset" aria-label="Calidad de malla 3D"' in html
    assert 'id="ncToolType" aria-label="Tipo de herramienta para la simulación"' in html
    assert ".stock-webgl-fallback{box-sizing:border-box;padding:12px 12px 58px" in css


def test_mobile_script_and_stylesheet_are_versioned_to_force_fresh_assets():
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert 'href="/assets/style.css?v=centerline-residual-lane-sweep-zdepth-black-mask-1"' in html
    assert '<script src="/assets/app.js?v=zdepth-linear-bottom-up-large-nc-1"></script>' in html
    assert '<script src="/assets/stock3d.js?v=stock-half-lut-1"></script>' in html
    assert '<script src="/assets/ui-aether.js?v=nc-editor-icons-2"></script>' in html
    assert 'href="/assets/ui-aether.css?v=aula-control-states-7"' in html



def test_vcarve_color_preview_uses_same_cropped_physical_frame_as_nc(tmp_path):
    from PIL import Image, ImageDraw
    from app import _vcarve_aligned_color_preview

    source = Image.new("RGB", (100, 60), "white")
    ImageDraw.Draw(source).rectangle((20, 10, 79, 49), fill="black")
    path = tmp_path / "aligned-preview.png"
    source.save(path)
    preview = _vcarve_aligned_color_preview(
        str(path), 200, 100, threshold=128, invert=False, crop=True, keep_ratio=True
    )

    assert preview.size == (200, 100)
    # Cropped source (60x40) is centred in a 2:1 stock frame, exactly as NC.
    assert preview.getpixel((5, 50)) == (255, 255, 255)
    assert preview.getpixel((100, 50)) == (0, 0, 0)


def test_vcarve_uses_the_aligned_preview_when_overlaying_generated_nc():
    backend = Path("app.py").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "def _vcarve_aligned_color_preview(" in backend
    assert '"aligned_preview_png": aligned_preview' in backend
    assert "await useVAlignedPreview(result.aligned_preview_png)" in app
    assert "img.dataset.sourceUrl=url" in app
    assert "function restoreVOriginalPreview()" in app


def test_nc_play_button_keeps_svg_icon_and_transport_controls_are_uniform():
    app = Path("web/app.js").read_text(encoding="utf-8")
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert "button.innerHTML=state.playing" in app
    assert 'button.dataset.playing=String(state.playing)' in app
    assert "if ($('playBtn') && !$('playBtn').dataset.playing)" in ui
    assert ".sim-toolbar .transport" in css
    assert "flex:0 0 52px!important" in css
    assert ".sim-toolbar .transport svg" in css


def test_stock3d_webgl_failure_replaces_canvas_for_interactive_2d_fallback():
    stock = Path("web/stock3d.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert "function activateSoftwareCanvas()" in stock
    assert "const previous=canvas,replacement=canvas.cloneNode(false)" in stock
    assert "return activateSoftwareCanvas()" in stock
    assert "function bindCameraControls()" in stock
    assert "canvas.addEventListener('wheel'" in stock
    assert 'id="stock3dCanvas"' in html


def test_3d_trajectory_and_stock_canvas_accept_pointer_gestures():
    app = Path("web/app.js").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert "trajectory3dCanvas.addEventListener('pointerdown'" in app
    assert "trajectory3dCanvas.addEventListener('wheel'" in app
    assert "trajectory3dCanvas.setPointerCapture(e.pointerId)" in app
    assert "#trajectory3dCanvas,#stock3dCanvas{touch-action:none;cursor:grab}" in css


def test_aula_theme_toggle_has_explicit_action_label_and_full_light_nc_editor():
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")

    assert "const label = chosen === 'aula' ? 'Modo oscuro' : 'Modo claro'" in ui
    assert "toggle.setAttribute('aria-label', 'Cambiar a ' + label.toLowerCase())" in ui
    assert "setTheme(document.body.dataset.theme || 'dark')" in ui
    assert "body[data-theme=\"aula\"] .code-content pre{background:#f7f9fc!important;color:#26394d!important" in css
    assert "body[data-theme=\"aula\"] .code-content textarea{background:transparent!important;color:transparent!important;caret-color:#20374c!important}" in css
    assert "code-editor,body[data-theme=\"aula\"] .line-gutter" in css


def test_repaired_frontend_assets_have_fresh_cache_versions():
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert 'href="/assets/style.css?v=centerline-residual-lane-sweep-zdepth-black-mask-1"' in html
    assert 'href="/assets/ui-aether.css?v=aula-control-states-7"' in html
    assert '<script src="/assets/stock3d.js?v=stock-half-lut-1"></script>' in html
    assert '<script src="/assets/app.js?v=zdepth-linear-bottom-up-large-nc-1"></script>' in html
    assert '<script src="/assets/ui-aether.js?v=nc-editor-icons-2"></script>' in html


def test_aula_theme_styles_learning_preflight_and_tool_library_panels_light():
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert 'href="/assets/ui-aether.css?v=aula-control-states-7"' in html
    assert 'body[data-theme="aula"] .nc-exercise-card' in css
    assert 'body[data-theme="aula"] .nc-preflight' in css
    assert 'body[data-theme="aula"] .nc-tool-material-profile' in css
    assert 'body[data-theme="aula"] .nc-tutorial-detail' in css
    assert 'body[data-theme="aula"] .nc-library-profile-note' in css
    assert 'body[data-theme="aula"] .nc-support-pill.level-warning' in css


def test_vcarve_threshold_histogram_is_attached_to_live_preview_not_settings():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")

    switch_start = html.index('id="vPreviewSwitch"')
    histogram_at = html.index('id="vHistogram"')
    depth_status_at = html.index('id="vDepthStatus"')
    settings_at = html.index('id="mode-vcarve"')
    z_depth_settings_at = html.index('id="vOriginGrid"')

    assert switch_start < histogram_at < depth_status_at
    assert histogram_at < z_depth_settings_at
    assert html.count('id="vHistogram"') == 1
    assert html.count('id="vThreshold"') == 1
    assert 'grid-template-areas:"heading histogram" "slider slider" "scale scale"' in css
    assert "scheduleVDepthPreview(180)" in app
    assert "drawVHistogram();" in app


def test_mobile_cam_has_one_settings_entry_point_and_no_conflicting_click_handlers():
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")

    assert "const settings = button('aether-mobile-secondary', 'Ajustes');" in ui
    assert "secondary.onclick = () =>" in ui
    assert "const settings = button('aether-mobile-secondary', 'Ajustes', () =>" not in ui
    assert ".aether-cam-steps{display:none!important}" in css

def test_mobile_image_upload_stays_on_live_preview_until_settings_are_requested():
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")

    assert "setCamStep(prefix, isMobile() ? 'image' : 'settings')" in ui
    assert "// On phones, keep the uploaded workpiece visible." in ui


def test_aula_theme_lightens_the_entire_cam_shell_and_preview_stage():
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")

    assert "--bg:#eef2f6;--bg2:#f6f8fb;--panel:#fff" in css
    assert 'body[data-theme="aula"] .app-shell' in css
    assert 'body[data-theme="aula"] .main-area' in css
    assert 'body[data-theme="aula"] .image-stage' in css
    assert 'body[data-theme="aula"] .input-unit' in css
    assert 'body[data-theme="aula"] .preview-footer' in css


def test_cam_mobile_light_fix_busts_frontend_cache():
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert 'href="/assets/ui-aether.css?v=aula-control-states-7"' in html
    assert '<script src="/assets/app.js?v=zdepth-linear-bottom-up-large-nc-1"></script>' in html
    assert '<script src="/assets/ui-aether.js?v=nc-editor-icons-2"></script>' in html



def test_stock3d_webgl_mesh_descriptor_initializes_cutter_fields_for_every_tool_family():
    stock = Path("web/stock3d.js").read_text(encoding="utf-8")
    build = stock[stock.index("function buildStockUnsafe(data)"):stock.index("function buildStock(data)")]

    # The returned mesh descriptor is used for V-bit, flat and ball tools.
    # These fields must be initialized outside the V-bit-only branch.
    declaration = build.index("let cutterHeight=cutLength,maxRadius=radius,coneH=0,radiusTop=radius")
    flat_branch = build.index("if(kind==='flat'||kind==='endmill'||kind==='plana')")
    vbit_branch = build.index("}else{", flat_branch)
    cone_assignment = build.index("coneH=coneMm/maxDim*verticalScale")
    descriptor = build.index("return {top,sides,toolMesh,grid,frame,stats,cx,cy,maxDim,verticalScale,coneH,radiusTop")

    assert declaration < flat_branch < vbit_branch < cone_assignment < descriptor
    assert "const coneH=coneMm/maxDim*verticalScale" not in build
    assert "const radiusTop=diameter*.5/maxDim" not in build


def test_stock3d_mesh_descriptor_uses_safe_defaults_for_non_vbit_tools():
    stock = Path("web/stock3d.js").read_text(encoding="utf-8")
    build = stock[stock.index("function buildStockUnsafe(data)"):stock.index("function buildStock(data)")]

    assert "coneH=0,radiusTop=radius" in build
    assert "radiusTop=diameter*.5/maxDim;" in build
    assert "coneH=coneMm/maxDim*verticalScale;" in build
    assert "return {top,sides,toolMesh,grid,frame,stats,cx,cy,maxDim,verticalScale,coneH,radiusTop" in build


def test_light_theme_preview_switches_have_high_contrast_checked_and_unchecked_states():
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert 'id="vKeepRatio" checked' in html
    assert 'id="vCrop" checked' in html
    assert "preview-footer .toggle-line input.aether-switch-input:checked" in css
    assert "background:#007b78!important" in css
    assert 'content:"✓"' in css
    assert 'content:"–"' in css
    assert "width:46px!important" in css
    assert "color:#203b52!important" in css
