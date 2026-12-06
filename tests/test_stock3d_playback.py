from pathlib import Path


def test_live_stock_snapshots_are_connected_to_webgl_playback():
    backend = Path("app.py").read_text(encoding="utf-8")
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "frame_count=240" in backend
    assert "GS.frame_elapsed_seconds(parsed.moves, result.frame_move_indices)" in backend
    assert "zlib.compress(playback_array.tobytes(order=\"C\"), level=3)" in backend
    assert "new DecompressionStream('deflate')" in renderer
    assert "gl.bufferSubData(gl.ARRAY_BUFFER,0,pos)" in renderer
    assert "function updatePlayback(elapsed)" in renderer
    assert "window.Stock3D.updatePlayback(getStockPlaybackElapsed())" in app
    assert "loadPlaybackFrames(result)" in app


def test_stock_preview_uses_true_millimetre_z_scale():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    assert "verticalScale=1.0" in renderer
    assert "const verticalScale=1.0" in renderer
    assert "verticalScale=4.5" not in renderer


def test_stock_thickness_uses_max_depth_plus_four_mm():
    backend = Path("app.py").read_text(encoding="utf-8")
    engine = Path("engine/gcode_simulator.py").read_text(encoding="utf-8")
    assert '"stock_thickness": float(depth_mm) + 4.0' in backend
    assert '"stock_thickness": float(max_depth) + 4.0' in backend
    assert "thickness = depth + 4.0" in backend
    assert "blank_thickness = max_cut_depth + 4.0" in engine
    assert "max(18.0, max_cut_depth + 4.0)" not in engine


def test_final_stock_is_shown_after_calculation_and_playback_rewinds_to_raw_stock():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    assert "lastPlaybackFrame=-1;return true;" in renderer
    assert "updatePlayback(0);return true;" not in renderer
    assert "renderPlaybackFrame(); // Rewind the completed stock" in app
    assert "frame_count=240" in Path("app.py").read_text(encoding="utf-8")


def test_stock_calculation_waiting_message_is_painted_before_request():
    app = Path("web/app.js").read_text(encoding="utf-8")
    assert "Calculando el bloque y simulando la retirada de material" in app
    assert "requestAnimationFrame(()=>requestAnimationFrame(resolve))" in app


def test_stock_surface_y_axis_matches_cnc_toolpath_without_180_degree_mirror():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    # Row zero of the heightfield is machine Y maximum; display Z is -Y.
    assert "zvals[j]=-(frame.y_min+frame.height-j*frame.step-cy)/maxDim" in renderer
    assert "z:-(frame.y_min+frame.height-sourceY*frame.step-cy)/maxDim" in renderer
    assert "toolOffset=[(Number(position[0])-meshes.cx)/d,-depth/d*meshes.verticalScale,-(Number(position[1])-meshes.cy)/d]" in renderer
    # Surface normals and triangle winding must face outwards after the Y sign correction.
    assert "dz=(up-down)/(Math.max(1,Math.min(ny-1,j+1)-Math.max(0,j-1))*frame.step/maxDim)" in renderer
    assert "idx[ix++]=a;idx[ix++]=c;idx[ix++]=b;" in renderer


def test_calculate_stock_action_is_not_moved_next_to_playback_controls():
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    assert 'id="ncStock"' not in html
    assert "const stockAction = $('ncStock')" not in ui
    assert "toolbar.insertBefore(stockAction,$('playBtn'))" not in ui
