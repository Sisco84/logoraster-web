from pathlib import Path


def test_stock_3d_quality_presets_and_effective_resolution_feedback():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    backend = Path("app.py").read_text(encoding="utf-8")
    engine = Path("engine/gcode_simulator.py").read_text(encoding="utf-8")

    assert 'id="ncGridPreset"' in html
    assert 'value="1.2">Rápida' in html
    assert 'value="0.8" selected>Equilibrada' in html
    assert 'value="0.4">Detalle fino' in html
    assert 'value="custom">Personalizada' in html
    assert "gridPresets={'1.2':1.2,'0.8':.8,'0.4':.4}" in app
    assert "effectiveStep=Number(s.grid_step||result.heightfield_frame?.step||requestedStep)" in app
    assert 'id="ncGridResolutionNote"' in html
    assert "límite de 150.000 celdas aumentó el paso solicitado" in app
    assert '"grid_step": result.step' in backend
    assert "grid_step=float(payload.grid_step), max_cells=150_000, frame_count=240" in backend
    assert '"playback_frames": playback_b64' in backend
    assert '"playback_encoding": "zlib-float16-le"' in backend
    assert "math.sqrt(width_nominal*height_nominal/int(max_cells))" in engine
    assert "'ncGridPreset','ncGridStep','ncToolType'" in app

from pathlib import Path


def test_stock3d_uses_16_bit_indices_when_the_heightfield_fits():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")

    assert "const IndexArray=nx*ny<=65535?Uint16Array:Uint32Array;" in renderer
    assert "indices instanceof Uint16Array?gl.UNSIGNED_SHORT:gl.UNSIGNED_INT" in renderer
    assert "mesh.indexType||gl.UNSIGNED_INT" in renderer
    assert "indices instanceof Uint16Array||indices instanceof Uint32Array" in renderer


def test_stock3d_validates_checkpoint_limits_before_base64_decode_or_inflate():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    loader = renderer.split("async function loadPlaybackFrames(data){", 1)[1].split(
        "function updatePlayback(elapsed)", 1
    )[0]

    assert "MAX_PLAYBACK_CELLS=150_000" in renderer
    assert "MAX_PLAYBACK_FRAMES=240" in renderer
    assert "frameSize>MAX_PLAYBACK_CELLS" in loader
    assert "count>MAX_PLAYBACK_FRAMES" in loader
    assert "const expectedBytes=frameSize*count*2" in loader
    assert "expectedBytes>MAX_PLAYBACK_BYTES" in loader
    assert "data.playback_frames.length>MAX_PLAYBACK_BASE64_CHARS" in loader
    assert loader.index("expectedBytes>MAX_PLAYBACK_BYTES") < loader.index(
        "decodeBase64Bytes(data.playback_frames)"
    )
    assert loader.index("data.playback_frames.length>MAX_PLAYBACK_BASE64_CHARS") < loader.index(
        "decodeBase64Bytes(data.playback_frames)"
    )
    assert "const reader=stream.getReader(),bytes=new Uint8Array(expectedBytes)" in loader
    assert "offset+value.byteLength>expectedBytes" in loader
    assert "bytes.set(value,offset);offset+=value.byteLength" in loader
    assert "new Response(stream).arrayBuffer()" not in loader


def test_stock3d_base64_fallback_decodes_large_payloads_in_bounded_chunks():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    decoder = renderer.split("function decodeBase64Bytes(value){", 1)[1].split(
        "function halfToFloat(h)", 1
    )[0]

    assert "const chunkChars=65536" in decoder
    assert "value.slice(start,Math.min(value.length,start+chunkChars))" in decoder
    assert "const binary=atob(value)" not in decoder
    assert "const bytes=new Uint8Array(Math.floor(value.length*3/4)-padding)" in decoder
