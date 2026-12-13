from pathlib import Path


def test_model_first_focus_workspace_is_loaded_after_the_existing_ui():
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/focus-workspace.css").read_text(encoding="utf-8")
    script = Path("web/focus-workspace.js").read_text(encoding="utf-8")

    assert 'href="/assets/focus-workspace.css?v=focus-workspace-1"' in html
    assert '<script src="/assets/focus-workspace.js?v=focus-workspace-1"></script>' in html
    assert html.index("ui-aether.js") < html.index("focus-workspace.js")
    assert "buildWorkspaceNavigation" in script
    assert "buildAdvancedPanel" in script
    assert "focus-settings-hidden" in script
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
