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
    assert "pulsa Generar para crear el NC" in function


def test_profile_application_maps_ui_mode_ids_to_cam_mode_prefixes():
    app = Path("web/app.js").read_text(encoding="utf-8")
    function = app[app.index("function applyCutProfileToCam"):app.index("window.LogoRasterApp={")]

    assert "state.mode==='vcarve'?'v':state.mode==='zdepth'?'z':null" in function
    assert "setMode(mode==='v'?'vcarve':'zdepth')" in function


def test_zdepth_tool_type_select_accepts_categorical_tool_names():
    app = Path("web/app.js").read_text(encoding="utf-8")
    function = app[app.index("function applyCutProfileToCam"):app.index("window.addEventListener('logoraster:trajectory-view'")]

    assert "element.tagName==='SELECT'&&kind==='select'&&!Number.isFinite(Number(value))" in function
    assert "option.value===String(value)" in function
    assert "setField('zToolType',tool.type,'select')" in function


def test_saved_tool_geometry_can_be_applied_without_a_material_cut_profile():
    app = Path("web/app.js").read_text(encoding="utf-8")
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    function = app[app.index("function applyCutProfileToCam"):app.index("window.addEventListener('logoraster:trajectory-view'")]
    handler = library[library.index("$('ncToolApplyCam').addEventListener"):library.index("$('ncToolApply').addEventListener")]

    assert "const hasProfile=profileKeys.some" in function
    assert "toolApplied:true,profileApplied:profileFieldsApplied" in function
    assert "const profile=activeCutProfiles[selectedMaterial]||{};" in handler
    assert "if(!profile||!Object.keys(profile)" not in handler
    assert "Aplicar herramienta a CAM" in html
    assert "solo se ha actualizado la geometría" in function


def test_tool_profile_application_only_changes_profile_values_that_are_configured():
    app = Path("web/app.js").read_text(encoding="utf-8")
    function = app[app.index("function applyCutProfileToCam"):app.index("window.addEventListener('logoraster:trajectory-view'")]
    assert "const applyProfileField=(id,key,label)=>{" in function
    assert "if(value===undefined||value===null||value==='')return;" in function
    assert "applyProfileField('zFeed','feedXY','avance XY')" in function
    assert "applyProfileField('vFeed','feedXY','avance XY')" in function


def test_tool_library_is_openable_directly_from_both_cam_workspaces():
    html = Path("web/index.html").read_text(encoding="utf-8")
    library = Path("web/nc-library.js").read_text(encoding="utf-8")

    assert 'id="vOpenToolLibrary"' in html
    assert 'id="zOpenToolLibrary"' in html
    assert "['vOpenToolLibrary','zOpenToolLibrary'].forEach" in library
    assert "button.addEventListener('click',()=>open('tools'))" in library


def test_profile_applied_status_only_counts_fields_mapped_to_the_active_cam_mode():
    app = Path("web/app.js").read_text(encoding="utf-8")
    function = app[app.index("function applyCutProfileToCam"):app.index("window.addEventListener('logoraster:trajectory-view'")]

    assert "const profileFieldsApplied=(mode==='v'?['vFeed','vPlunge','vStep','vSpindle']:['zFeed','zPlunge','zStep'])" in function
    assert "profileApplied:profileFieldsApplied" in function


def test_flat_and_ball_tools_default_to_zdepth_when_applied_from_nc_studio():
    app = Path("web/app.js").read_text(encoding="utf-8")
    function = app[app.index("function applyCutProfileToCam"):app.index("window.addEventListener('logoraster:trajectory-view'")]

    assert "const mode=currentCamMode||(tool.type==='V-bit'" in function
    assert ": 'z');" in function
    assert "if(mode==='v'&&tool.type!=='V-bit')" in function
