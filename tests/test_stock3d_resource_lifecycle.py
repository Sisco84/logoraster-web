from pathlib import Path


def test_stock3d_disposes_previous_webgl_meshes_when_loading_new_stock():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")

    assert "function disposeMesh(mesh)" in renderer
    assert "let pendingMeshes = null;" in renderer
    assert "if(pendingMeshes)pendingMeshes.push(mesh);" in renderer
    assert "function buildStockUnsafe(data)" in renderer
    assert "function buildStock(data){" in renderer
    assert "for(const mesh of pendingMeshes)disposeMesh(mesh);" in renderer
    assert "finally{\n        pendingMeshes=null;" in renderer
    assert "if(!gl||!mesh)return;" in renderer
    assert "if(mesh&&mesh.vao)disposeMesh(mesh);" in renderer
    assert "gl.deleteVertexArray(mesh.vao)" in renderer
    assert "gl.deleteBuffer(mesh.ib)" in renderer
    assert "for(const buffer of mesh.buffers)" in renderer
    assert "function makeMesh(positions,normals,colors,indices,mode=0)" in renderer
    make_mesh = renderer.split("function makeMesh(", 1)[1].split(
        "// Release GPU allocations", 1
    )[0]
    assert "catch(error){" in make_mesh
    assert "gl.deleteVertexArray(vao)" in make_mesh
    assert "gl.deleteBuffer(ib)" in make_mesh
    assert "for(const buffer of buffers)" in make_mesh
    assert make_mesh.index("buffers.push(b)") < make_mesh.index("gl.bufferData(gl.ARRAY_BUFFER")
    assert "if(!collection||renderer!=='webgl')return;" in renderer

    load = renderer.split("function load(data){", 1)[1].split(
        "function resize()", 1
    )[0]
    build = load.index("const nextMeshes=renderer==='webgl'?buildStock(data):buildSoftwareStock(data);")
    dispose = load.index("disposeMeshes(meshes);")
    replace = load.index("meshes=nextMeshes;")

    assert build < dispose < replace

def test_stock3d_clear_releases_scene_and_invalidates_async_playback():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "return {init,load,clear,resize," in renderer
    clear = renderer.split("function clear(){", 1)[1].split("function resize()", 1)[0]
    assert "playbackLoadToken++" in clear
    assert "playbackSurfaceFrames=null" in clear
    assert "playbackSurfaceTimes=null" in clear
    assert "playbackSurfaceDirtyBounds=null" in clear
    assert "disposeMeshes(meshes)" in clear
    assert "meshes=null" in clear
    assert "gl.clearColor(0,0,0,0)" in clear
    assert "gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT)" in clear
    assert "ctx.clearRect(0,0,canvas.width,canvas.height)" in clear
    assert "window.Stock3D?.clear?.();" in app

