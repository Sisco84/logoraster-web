from pathlib import Path


def test_vcarve_can_overlay_generated_toolpath_on_image_and_depth_views():
    app = Path("web/app.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert "function drawVToolpath(ctx,width,height,crop)" in app
    assert "state.vToolpathMoves" in app
    assert "move.code===0||!move.cutting" in app
    assert "rgba(255,190,92,.94)" in app
    assert "rgba(34,221,209,.96)" in app
    assert 'id="vToolpathToggle"' in html
    assert 'id="vShowToolpath"' in html
    assert "Rojo: componente con eje para una pasada adicional segura." in html
    assert "Ámbar: no se detecta un eje seguro con esta herramienta y profundidad mínima." in html
    assert ".path-narrow" in css
    assert ".v-toolpath-legend" in css



def test_vcarve_residual_overlay_is_separate_from_nc_toolpath_overlay():
    app = Path("web/app.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert 'id="vResidualToggle"' in html
    assert 'id="vShowResidual"' in html
    assert "function drawVResidualPreview(ctx,width,height)" in app
    assert "function setVResidualPreview(encoded,planner)" in app
    assert "drawVResidualPreview(ctx,width,height);" in app
    assert "state.vResidualImage" in app
    assert ".v-residual-toggle" in css
    assert ".path-residual" in css


def test_vcarve_overlay_reuses_the_same_nc_parser_as_nc_studio():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "api('/api/nc/parse'" in app
    assert "Array.isArray(parsedOutput.moves)" in app
    assert "openNcText(result.nc,result.filename,parsedOutput||result,false,true)" in app


def test_vcarve_overlay_is_invalidated_when_cutting_parameters_change():
    app = Path("web/app.js").read_text(encoding="utf-8")

    for field in ("vWidth", "vHeight", "vKeepRatio", "vThreshold", "vDepth",
                  "vStep", "vAngle", "vDiameter", "vTip", "vCutLength",
                  "vFeed", "vPlunge", "vRapid", "vSpindle", "vPlanner"):
        assert "'" + field + "'" in app
    assert "function invalidateVToolpath()" in app
    assert "state.vToolpathMoves=[]" in app
    assert "function getVToolpathSignature()" in app
    assert "inputsStillMatch=state.vImage===generationImage&&getVToolpathSignature()===generationSignature" in app


def test_vcarve_path_projection_accounts_for_origin_and_depth_crop():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "const px=x=>((x+fx*fullW)/fullW)*crop.sourceWidth-crop.x" in app
    assert "const py=y=>((1-(y+fy*fullH)/fullH)*crop.sourceHeight)-crop.y" in app
    assert "ctx.rect(0,0,width,height);ctx.clip()" in app
