from pathlib import Path
import re


def test_aether_ui_assets_and_core_user_proposals_are_wired():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")

    assert 'href="/assets/ui-aether.css?v=aula-control-states-7"' in html
    assert '<script src="/assets/ui-aether.js?v=nc-editor-icons-2"></script>' in html
    assert '<script src="/assets/stock3d.js?v=stock-half-lut-1"></script>' in html
    assert '<script src="/assets/nc-library.js?v=unified-tool-manager-1"></script>' in html
    assert '<script src="/assets/app.js?v=grbl-axis-rate-profile-1"></script>' in html
    assert 'option value="centerline"' in html
    assert "setNcLayout" in ui and "aether-nc-divider" in ui
    assert "aether-bottom-nav" in ui and "aetherMobileSpeed" in ui
    assert ".aether-time-suggestions" in ui or "renderTimeSuggestions" in ui
    assert "setTheme" in ui and "aether-lesson-diagrams" in ui
    assert "aether-time-estimate-panel" in ui
    assert "TIEMPO TOTAL ESTIMADO" in ui
    assert "Transcurrido" in ui and "Restante" in ui
    assert "addCameraPresets" not in ui and "aether-view-cube" not in ui
    assert "aetherInspectorStats" in ui and "aetherInspectorTime" in ui
    assert "Diagnóstico CNC" in ui and "Metadatos de herramienta" in ui
    assert "makeWarningInteractive" in ui
    assert "aetherInspectorStats" in ui and "aetherInspectorTime" in ui
    assert "data-inspector-tab" in ui
    assert "updateEditorSelectionMarkers" in app
    assert "getSimulationSnapshot" in app
    assert "getPreflightSnapshot" in app
    assert "100dvh" in css and "safe-area-inset-bottom" in css
    assert "body[data-theme=\"aula\"]" in css
    assert "aether-nc-layout-controls" in css
    assert '.nc-layout[data-aether-layout="split"]>.sim-panel{order:0}' in css



def test_centerline_residual_stock_overlay_is_returned_aligned_and_toggleable():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    backend = Path("app.py").read_text(encoding="utf-8")
    engine = Path("engine/lr_engine.py").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert 'id="vResidualToggle"' in html and 'id="vShowResidual"' in html
    assert "residual_preview_png" in backend and "_residual_mask_preview" in backend
    assert '"residual_cleanup_mask": residual_cleanup_mask' in engine
    assert "def _centerline_residual_sweep_paths" in engine
    assert "residual_cleanup_sweep_paths" in backend and "residual_cleanup_sweep_passes" in backend
    assert "residual_cleanup_sweep_truncated" in backend
    assert "sweepTruncated" in app and "límite de barrido alcanzado" in app
    assert "sweepNote" in app
    assert "def _classify_centerline_residual_mask" in engine
    assert "residual_cleanup_machinable_mask" in engine and "residual_cleanup_too_narrow_mask" in engine
    assert "residual_cleanup_machinable_pixels" in backend and "residual_cleanup_too_narrow_pixels" in backend
    assert "Sin eje seguro" in html and "path-narrow" in html
    assert "function setVResidualPreview(encoded,planner)" in app
    assert "function drawVResidualPreview(ctx,width,height)" in app
    assert "$('vShowResidual').addEventListener('change',renderVWorkpiece)" in app
    assert ".v-residual-toggle" in css and ".path-residual" in css


def test_centerline_and_time_breakdown_are_real_backend_features():
    engine = Path("engine/lr_engine.py").read_text(encoding="utf-8")
    backend = Path("app.py").read_text(encoding="utf-8")
    timing = Path("engine/nc_time.py").read_text(encoding="utf-8")

    assert "def _zhang_suen_skeleton" in engine
    assert "def _trace_centerline_paths" in engine
    assert 'planner == "centerline"' in engine
    assert "CONTORNEADO POR LINEA CENTRAL" in engine
    assert "estimate_time_breakdown(parsed.moves, axis_max_rates=axis_max_rates)" in backend
    assert "time_breakdown" in backend
    assert "entry_seconds" in timing and "rapid_seconds" in timing


def test_all_static_html_ids_are_unique_and_listed_in_the_ui_contract():
    html = Path("web/index.html").read_text(encoding="utf-8")
    contract = Path("docs/ui-contract.md").read_text(encoding="utf-8")
    ids = re.findall(r'\bid="([^"]+)"', html)

    assert len(ids) == len(set(ids)), "HTML IDs must remain unique"
    for item in ids:
        assert f"- `{item}`" in contract, f"Missing ID contract entry: {item}"


def test_mobile_uses_only_the_fixed_bottom_mode_navigation():
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")

    assert ".sidebar{display:none!important}" in css
    assert "grid-template-rows:58px minmax(0,1fr)!important" in css
    assert ".main-area{grid-column:1!important;grid-row:2!important}" in css
    assert ".aether-bottom-nav{position:fixed" in css
    assert "@media(max-width:820px)" in css


def test_desktop_cam_uses_one_preview_toolbar_and_one_command_dock():
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert "function organizeDesktopCamBars()" in ui
    assert "dockActions.insertBefore(el,downloadNode)" in ui
    assert "switcher.append(toggles,dimensions)" in ui
    assert "footer.append(toggles,dimensions)" in ui
    assert "cam-command-dock" in css
    assert ".cam-desktop-compact .preview-footer" in css
    assert ".cam-desktop-compact .v-preview-options" in css
    assert 'id="vHistogram"' in html
    assert 'id="vGrid"' in html and 'id="vKeepRatio"' in html and 'id="vCrop"' in html
    assert 'id="vGenerate"' in html and 'id="vDownload"' in html and 'id="vOpenNC"' in html


def test_cam_stepper_is_not_generated_but_mobile_settings_state_remains():
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    add_cam_steps = ui.split("function addCamSteps(", 1)[1].split("function addSheetBackdrop", 1)[0]

    assert "node('div', 'aether-cam-steps')" not in ui
    assert "aether-cam-step" not in add_cam_steps
    assert "setCamStep(prefix, isMobile() ? 'image' : 'settings')" in add_cam_steps
    assert "aether-step-settings" in ui


def test_nc_studio_merges_view_modes_editor_actions_and_sim_view_controls_on_desktop():
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")

    assert "const viewGroup = group('Vista', layoutButtons)" in ui
    assert "groups.appendChild(viewGroup)" in ui
    assert "moreGroup = group('Más', [more])" not in ui
    assert "groups.append(group('Archivo',[file,save]),editGroup)" in ui
    assert "if(more)more.remove()" in ui
    assert "editorTools.appendChild(el)" in ui
    assert "const editGroup = group('Edición', editButtons)" in ui
    assert "editButtons.forEach(b => { if (editorTools) editorTools.appendChild(b); })" in ui
    assert "editorHead.appendChild(editorTools)" not in ui
    assert "simTabs.appendChild(trajectoryControls)" not in ui
    assert '#mode-nc .nc-toolbar .aether-command-groups' in css
    assert '#mode-nc .nc-toolbar .aether-command-label' in css
    assert '#mode-nc .trajectory-view-controls' in css
    assert '#mode-nc .trajectory-view-controls>.aether-time-estimate-panel' in css
    assert "const ncToolbar = document.querySelector('#mode-nc .nc-toolbar')" in ui
    assert "resetSimulation.insertAdjacentElement('afterend',controls)" in ui
    assert "ncToolbar.appendChild(timePanel)" in ui


def test_desktop_toolbar_compaction_does_not_change_mobile_breakpoint_layout():
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")

    assert "window.matchMedia('(min-width: 981px)').matches" in ui
    assert "window.addEventListener('resize',sync)" in ui
    assert "window.addEventListener('resize', syncDesktopNcToolbar)" in ui
    assert "@media(min-width:981px)" in css
    assert "@media(max-width:820px)" in css
    assert "document.body.classList.add('aether-desktop-workspace')" in ui


def test_compact_toolbar_frontend_assets_are_cache_busted():
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert 'href="/assets/ui-aether.css?v=aula-control-states-7"' in html
    assert '<script src="/assets/ui-aether.js?v=nc-editor-icons-2"></script>' in html


def test_nc_studio_keeps_2d_and_3d_trajectory_choice_visible_separate_from_sim_tabs():
    html = Path("web/index.html").read_text(encoding="utf-8")
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")

    assert 'id="trajectory2dBtn"' in html
    assert 'id="trajectory3dBtn"' in html
    assert 'id="trajectoryViewControls"' in html
    assert 'id="trajectory3dTools"' in html
    assert 'class="sim-tabs"><button class="sim-tab' in html
    assert 'id="ncSimName"' in html and 'id="ncMoveCount"' in html
    assert 'class="panel-head sim-head"' not in html
    assert "02 / SIMULACIÓN SINCRONIZADA" not in html
    assert "simTabs.appendChild(trajectoryControls)" not in ui
    assert '#mode-nc .trajectory-view-controls{' in css
    assert '#mode-nc .trajectory-view-tabs[hidden]{display:none!important}' in css


def test_nc_stock_quick_dimensions_are_inside_collapsed_configuration_disclosure():
    html = Path("web/index.html").read_text(encoding="utf-8")
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    start = html.index('<details class="nc-config" id="ncConfig">')
    quick = html.index('class="nc-stock-size-quick"')
    grid = html.index('class="nc-config-grid"')
    close = html.index('</details>', start)

    assert start < quick < grid < close
    assert 'open' not in html[start:html.index('>',start)]
    assert "if (stockConfig) stockConfig.open = false" in ui
    assert html.count('id="ncStockX"') == 1
    assert html.count('id="stockBlockApply"') == 1


def test_nc_inspector_is_explicitly_collapsed_on_initial_load():
    html = Path("web/index.html").read_text(encoding="utf-8")
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")

    body = html[html.index('id="inspectorBody"')-20:html.index('id="inspectorBody"')+80]
    assert 'id="inspectorBody" hidden' in body
    assert "function collapseInspectorByDefault()" in ui
    assert "if (body) body.hidden = true" in ui
    assert "collapseInspectorByDefault()" in ui


def test_aula_nc_buttons_keep_legible_light_hover_styles():
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")

    assert 'body[data-theme="aula"] #mode-nc button:hover:not(.primary)' in css
    assert 'body[data-theme="aula"] #mode-nc button.primary:hover' in css
    assert 'color:#173b53!important' in css
    assert 'background:#087f82!important' in css


def test_webgl2_context_retries_without_forced_high_performance_attribute():
    stock = Path("web/stock3d.js").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "function createWebGL2Context()" in stock
    assert "{alpha:false,antialias:false,depth:true,stencil:false}" in stock
    assert "canvas.getContext('webgl2',attributes)" in stock
    assert "powerPreference:'high-performance'" not in stock
    assert "function diagnostics()" in stock
    assert "No se pudo iniciar la vista 3D interactiva:" in app


def test_stock3d_uses_fresh_cache_key_after_cone_geometry_scope_fix():
    html = Path("web/index.html").read_text(encoding="utf-8")
    assert '<script src="/assets/stock3d.js?v=stock-half-lut-1"></script>' in html


def test_large_zdepth_nc_is_loaded_without_allocating_interactive_moves():
    app = Path("web/app.js").read_text(encoding="utf-8")
    assert "const movesTruncated=!!result.moves_truncated" in app
    assert "NC completo · trayectoria no cargada" in app
    assert "programas de más de 250.000 movimientos" in app
    assert "result.total_move_count" in app
def test_zdepth_controls_expose_black_exclusion_and_forward_values_to_cam():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    engine = Path("engine/zdepth_v6.py").read_text(encoding="utf-8")
    backend = Path("app.py").read_text(encoding="utf-8")
    contract = Path("docs/ui-contract.md").read_text(encoding="utf-8")

    assert 'id="zExcludeBlack"' in html
    assert 'id="zBlackThreshold"' in html
    assert 'id="zBlackThresholdValue"' in html
    assert 'id="zBlackMaskLegend"' in html
    assert "exclude_black:$('zExcludeBlack').checked" in app
    assert "black_mask_threshold:num('zBlackThreshold')" in app
    assert "'zExcludeBlack','zBlackThreshold'" in app
    assert "black_mask_threshold=int(black_mask_threshold)" in backend
    assert "optimize_paths=False" in backend
    assert "exclude_black=False, black_mask_threshold=24" in engine
    assert "effective grayscale <= " in engine
    assert "linear bottom-up raster with alternating row direction" in engine
    assert "first_line_feed = 150.0" in engine
    assert "updateZBlackMaskControls();" in app.split("async function loadProject", 1)[1].split("function applyCutProfileToCam", 1)[0]
    assert "primera línea completa se mecaniza a F150" in html
    for control_id in ("zExcludeBlack","zBlackThreshold","zBlackThresholdValue","zBlackMaskLegend"):
        assert f"- `{control_id}`" in contract



def test_zdepth_status_explains_bottom_up_order_and_black_exclusion():
    app = Path("web/app.js").read_text(encoding="utf-8")
    assert "Recorrido lineal inferior → superior" in app
    assert "metrics.first_line_feed_mm_min" in app
    assert "metrics.excluded_pixels" in app
    assert "metrics.excluded_percent" in app


def test_ribbon_workspace_tabs_and_commands_cover_the_three_cam_workspaces():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    ribbon_css = Path("web/ribbon.css").read_text(encoding="utf-8")

    assert 'id="camRibbon"' in html
    assert 'data-ribbon-panel="vcarve"' in html
    assert 'data-ribbon-panel="zdepth"' in html
    assert 'data-ribbon-panel="nc"' in html
    assert 'data-mode="vcarve"' in html and 'data-mode="zdepth"' in html and 'data-mode="nc"' in html
    for target in ("vImage", "vPlanner", "vGenerate", "vDownload", "zImage",
                   "zExcludeBlack", "zOpenToolLibrary", "zGenerate", "zOpenNC",
                   "ncFile", "playBtn", "trajectory3dBtn", "stockCalcAgain"):
        assert f'data-ribbon-click="{target}"' in html or f'data-ribbon-toggle="{target}"' in html or f'data-ribbon-focus="{target}"' in html
    assert "data-ribbon-panel" in app and "data-ribbon-click" in app
    assert "focusRibbonTarget" in app and "syncRibbonActionStates" in app
    assert ".cam-ribbon-tabs" in ribbon_css and ".ribbon-group" in ribbon_css
    assert "@media(max-width:820px)" in ribbon_css


def test_ribbon_can_switch_back_to_the_legacy_sidebar_interface():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    ribbon_css = Path("web/ribbon.css").read_text(encoding="utf-8")

    assert 'id="interfaceToggle"' in html
    assert "lr-interface-mode" in app
    assert "classic-interface" in app
    assert "body.classic-interface .sidebar{display:flex!important" in ribbon_css
    assert "body.classic-interface .cam-ribbon{display:none!important}" in ribbon_css


def test_ribbon_button_state_observer_watches_only_original_command_targets():
    app = Path("web/app.js").read_text(encoding="utf-8")
    observer = app.split("const ribbonStateObserver=", 1)[1].split("$('navAula')", 1)[0]
    assert "ribbonObservedTargets" in observer
    assert "ribbonObservedTargets.forEach(target=>" in observer
    assert "ribbonStateObserver.observe(target" in observer
    assert "ribbonStateObserver.observe(document.body" not in observer
    sync = app.split("function syncRibbonActionStates()", 1)[1].split("function focusRibbonTarget", 1)[0]
    assert "if(button.disabled!==nextDisabled)button.disabled=nextDisabled" in sync
