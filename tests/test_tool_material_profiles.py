from pathlib import Path


def test_tool_library_exposes_material_specific_cutting_parameters():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert "const materials=[" in library
    assert "birch-plywood" in library and "MDF / DM" in html
    assert "activeCutProfiles[selectedMaterial]" in library
    assert "cutProfiles:{...activeCutProfiles}" in library
    assert 'id="ncToolMaterial"' in html
    assert 'id="ncParamSpindleRpm"' in html
    assert 'id="ncParamFeedXY"' in html
    assert 'id="ncParamPlunge"' in html
    assert 'id="ncParamStepDown"' in html
    assert 'id="ncParamStepOver"' in html
    assert 'id="ncParamSource"' in html
    assert ".nc-tool-material-profile" in css


def test_tool_cutting_profiles_start_empty_and_are_not_used_as_silent_cam_defaults():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert "cutProfiles:{}}" in library
    assert 'placeholder="Sin definir"' in html
    assert "no aplica perfiles automáticamente" in html
    assert "no aplica perfiles automáticamente" in html
    assert "Aplicar herramienta a CAM" in html
    assert "los avances y el husillo solo cambian cuando hay parámetros guardados para el material seleccionado" in html


def test_tool_material_change_saves_current_profile_before_loading_next():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")

    assert "captureMaterialParams();selectedMaterial=$('ncToolMaterial').value;loadMaterialParams();" in library
    assert "Object.keys(t.cutProfiles||{}).length" in library



def test_tool_library_sync_controls_are_present_and_local_library_remains_available():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    assert "logoraster.nc.tools.v1" in library
    assert "async function pushToolLibrary()" in library
    assert "async function pullToolLibrary()" in library
    assert 'id="ncToolCloudPush"' in html
    assert 'id="ncToolCloudPull"' in html
    assert "Restaurar desde mi cuenta" in html
    assert "Subir a mi cuenta" in html
