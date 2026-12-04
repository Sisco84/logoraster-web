from pathlib import Path


def test_saved_tool_material_profile_can_be_applied_explicitly_to_cam():
    app = Path("web/app.js").read_text(encoding="utf-8")
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert "function applyCutProfileToCam(payload)" in app
    assert "applyCutProfile:applyCutProfileToCam" in app
    assert 'id="ncToolApplyCam"' in html
    assert "window.LogoRasterApp?.applyCutProfile?.(" in library
    assert "captureMaterialParams()" in library
    assert "activeCutProfiles[selectedMaterial]" in library


def test_cam_profile_application_maps_only_available_fields_for_vcarve_and_zdepth():
    app = Path("web/app.js").read_text(encoding="utf-8")
    function = app[app.index("function applyCutProfileToCam"):app.index("window.LogoRasterApp={")]

    for field in ("vAngle", "vDiameter", "vTip", "vCutLength", "vFeed", "vPlunge", "vStep", "vSpindle"):
        assert field in function
    for field in ("zToolType", "zDiameter", "zAngle", "zTip", "zCutLength", "zFeed", "zPlunge", "zStep"):
        assert field in function
    assert "V-Carve requiere una fresa en V" in function
    assert "rpm de husillo (sin campo en Z-Depth)" in function
    assert "profundidad de pasada (sin campo equivalente" in function


def test_custom_cutting_angles_are_added_to_cam_selects_without_silent_loss():
    app = Path("web/app.js").read_text(encoding="utf-8")
    assert "element.tagName==='SELECT'" in app
    assert "element.appendChild(option)" in app
    assert "element.value=String(value)" in app


def test_applying_a_profile_does_not_generate_or_rewrite_nc_automatically():
    app = Path("web/app.js").read_text(encoding="utf-8")
    function = app[app.index("function applyCutProfileToCam"):app.index("window.LogoRasterApp={")]
    assert "generate(" not in function
    assert "api('/api/" not in function
    assert "Pulsa Generar para crear el NC" in function


def test_profile_application_maps_ui_mode_ids_to_cam_mode_prefixes():
    app = Path("web/app.js").read_text(encoding="utf-8")
    function = app[app.index("function applyCutProfileToCam"):app.index("window.LogoRasterApp={")]

    assert "state.mode==='vcarve'?'v':state.mode==='zdepth'?'z':null" in function
    assert "setMode(mode==='v'?'vcarve':'zdepth')" in function
