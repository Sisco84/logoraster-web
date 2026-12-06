from pathlib import Path


def test_live_stock_snapshots_are_connected_to_webgl_playback():
    backend = Path("app.py").read_text(encoding="utf-8")
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "frame_count=36" in backend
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
