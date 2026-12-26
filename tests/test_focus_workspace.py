from pathlib import Path


def test_model_first_focus_workspace_is_loaded_after_the_existing_ui():
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/focus-workspace.css").read_text(encoding="utf-8")
    script = Path("web/focus-workspace.js").read_text(encoding="utf-8")

    assert 'href="/assets/focus-workspace.css?v=revision-2026-12-26"' in html
    assert '<script src="/assets/focus-workspace.js?v=revision-2026-12-26"></script>' in html
    assert html.index("ui-aether.js") < html.index("focus-workspace.js")
    assert "buildWorkspaceNavigation" in script
    assert "buildAdvancedPanel" in script
    assert "focus-settings-hidden" in script
    assert "zExcludeBlack.addEventListener('change'" in script
    assert "cam-ribbon" in css
    assert ".focus-settings-hidden .settings-column" in css
    assert ".focus-advanced-details" in css


def test_legacy_interface_and_mobile_navigation_remain_available():
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/focus-workspace.css").read_text(encoding="utf-8")
    script = Path("web/focus-workspace.js").read_text(encoding="utf-8")

    assert 'id="interfaceToggle"' in html
    assert "body.classic-interface .focus-mode-nav" in css
    assert "aether-bottom-nav" in css
    assert "focus-mode-tab" in script
    assert "dashboardOpen" in script
    app = Path("web/app.js").read_text(encoding="utf-8")
    assert "Interfaz clásica" in app and "Espacio CAM" in app
    assert "Volver al espacio CAM" in app


def test_focus_workspace_keeps_existing_cam_controls_reachable():
    script = Path("web/focus-workspace.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    for control in (
        "vWidth", "vHeight", "vOriginGrid", "vStep", "vPlanner",
        "zWidth", "zHeight", "zDepth", "zToolType",
        "vOpenToolLibrary", "zOpenToolLibrary",
    ):
        assert f'id="{control}"' in html
    assert "Parámetros avanzados" in script
    assert "Ocultar ajustes" in script


def test_tool_manager_has_one_shared_contextual_entry_point():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    ui = Path("web/focus-workspace.js").read_text(encoding="utf-8")
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    css = Path("web/focus-workspace.css").read_text(encoding="utf-8")

    assert 'id="vOpenToolLibrary"' in html
    assert 'id="zOpenToolLibrary"' in html
    assert 'id="ncToolToggle"' in html
    assert "getActiveMode:()=>state.mode" in app
    assert "focus-tool-launcher" in ui
    assert "LogoRasterNCLibrary.open('tools')" in ui
    assert "compactToolManager" in ui
    assert "getSelectedTool" in library
    assert "selectedKey=key+'.selected'" in library
    assert "ncToolDuplicate" in library
    assert "syncToolApplyCompatibility" in library
    assert "BIBLIOTECA CAM · COMPARTIDA" in library
    assert "focus-tool-launcher" in css
    assert "focus-tool-profiles" in ui
    assert "focus-tool-sync" in ui
    assert "body.classic-interface .focus-tool-launcher" in css


def test_cam_tool_manager_access_is_shared_but_keeps_mobile_and_classic_fallbacks():
    css = Path("web/focus-workspace.css").read_text(encoding="utf-8")
    ui = Path("web/focus-workspace.js").read_text(encoding="utf-8")

    assert "body.focus-workspace-on:not(.classic-interface) #vOpenToolLibrary" in css
    assert "body.focus-workspace-on:not(.classic-interface) #zOpenToolLibrary" in css
    assert "body.focus-workspace-on:not(.classic-interface) #ncToolToggle" in css
    assert "@media(max-width:820px)" in css
    assert "body.classic-interface .focus-tool-launcher" in css
    assert "fallback.click()" in ui


def test_tool_geometry_kind_can_be_changed_without_reloading_saved_values():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    handler = library.split("$('ncToolKind').addEventListener('change',()=>{", 1)[1].split("});", 1)[0]

    assert "$('ncToolAngleLib').disabled=$('ncToolKind').value!=='V-bit'" in handler
    assert "$('ncToolTipLib').disabled=$('ncToolKind').value==='flat'" in handler
    assert "syncToolApplyCompatibility" in handler
    assert "loadToolForm()" not in handler
