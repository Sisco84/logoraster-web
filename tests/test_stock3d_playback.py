from pathlib import Path

import numpy as np

from types import SimpleNamespace
import zlib

import app as web_app
import gcode_simulator as G
from gcode_simulator import Move, _move_sample_count, _playback_checkpoint_targets


def test_live_stock_snapshots_are_connected_to_webgl_playback():
    backend = Path("app.py").read_text(encoding="utf-8")
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "frame_count=240" in backend
    assert "GS.frame_elapsed_seconds(" in backend
    assert "frame_elapsed_times=result.frame_elapsed_times" in backend
    assert "_encode_stock_playback_frames(result.frames)" in backend
    assert "np.stack(result.frames)" not in backend
    assert "new DecompressionStream('deflate')" in renderer
    assert "if(Math.abs(nextHeight-heights[k])<1e-9)continue;" in renderer
    assert "surfaceHeights:heights" in renderer
    assert "surfacePositions:pos" not in renderer
    assert "playbackPositionScratch:new Float32Array(Math.min(nx,8192)*3)" in renderer
    assert "normalMinI=Math.max(0,minI-1)" in renderer
    assert "playbackPositionScratch.subarray(0,count*3)" in renderer
    assert "playbackNormalScratch.subarray(0,count*3)" in renderer
    assert "playbackColorScratch.subarray(0,count*3)" in renderer
    assert "gl.bufferSubData(gl.ARRAY_BUFFER,0,pos)" not in renderer
    assert "surfaceNormals:norm" not in renderer
    assert "surfaceColors:col" not in renderer
    assert "playbackNormalScratch:new Float32Array(Math.min(nx,8192)*3)" in renderer
    assert "playbackColorScratch:new Float32Array(Math.min(nx,8192)*3)" in renderer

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
    assert "const invYEdge=invXEdge,invYInner=invXInner" in renderer
    assert "const dz=(up-down)*(j===0||j===ny-1?invYEdge:invYInner)" in renderer
    assert "idx[ix++]=a;idx[ix++]=c;idx[ix++]=b;" in renderer


def test_calculate_stock_action_is_not_moved_next_to_playback_controls():
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    assert 'id="ncStock"' not in html
    assert "const stockAction = $('ncStock')" not in ui
    assert "toolbar.insertBefore(stockAction,$('playBtn'))" not in ui



def test_stock_playback_captures_intermediate_material_removal_during_cut_moves():
    engine = Path("engine/gcode_simulator.py").read_text(encoding="utf-8")
    backend = Path("app.py").read_text(encoding="utf-8")
    assert "target_sample_positions = _playback_checkpoint_targets(moves, step, frame_count)" in engine
    assert "move_sample_end = path_sample_elapsed + samples" in engine
    assert "_apply_move_sample_range(surface,playback_result,move,playback_offsets,last_applied+1,boundary)" in engine
    assert "sample_fraction = boundary / float(samples)" in engine
    assert "frame_elapsed_times.append(move_start_time + sample_fraction*move_duration)" in engine
    assert "frame_move_indices.append(move_index)" in engine
    assert "frame_elapsed_times=result.frame_elapsed_times" in backend
    assert "frame_elapsed_times: Iterable[float] | None = None" in engine


def test_light_theme_scrollbars_active_controls_and_editor_action_icons_are_visible():
    css = Path("web/ui-aether.css").read_text(encoding="utf-8")
    ui = Path("web/ui-aether.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    assert 'body[data-theme="aula"] *::-webkit-scrollbar-thumb' in css
    assert 'body[data-theme="aula"] .aether-layout-choice.active' in css
    assert "icons.undo+'<span>Deshacer</span>'" in ui
    assert "icons.redo+'<span>Rehacer</span>'" in ui
    assert "icons.search+'<span>Buscar</span>'" in ui
    assert "ui-aether.css?v=aula-control-states-6" in html
    assert "ui-aether.js?v=nc-editor-icons-2" in html



def test_stock_checkpoints_are_evenly_spaced_by_cutter_path_progress():
    moves = [
        Move(0, 1, 1, (0.0, 0.0, -1.0), (1.0, 0.0, -1.0), 300.0, True),
        Move(1, 2, 1, (1.0, 0.0, -1.0), (11.0, 0.0, -1.0), 3000.0, True),
    ]
    counts = [_move_sample_count(move, 1.0) for move in moves]
    assert counts[1] > counts[0] * 5

    targets = _playback_checkpoint_targets(moves, 1.0, 6)
    total = sum(counts)
    expected = np.linspace(0.0, float(total), 6, dtype=np.float64)[1:-1]

    assert np.allclose(targets, expected)
    intervals = np.diff(np.concatenate(([0.0], targets, [float(total)])))
    assert np.allclose(intervals, intervals[0])



def test_restoring_mid_move_checkpoint_replays_only_the_remaining_cut_samples():
    from gcode_simulator import (
        advance_stock_playback,
        move_timeline_seconds,
        restore_stock_playback_state,
        simulate_stock_removal,
    )

    move = Move(0, 1, 1, (2.0, 0.0, -1.0), (22.0, 0.0, -1.0), 600.0, True)
    result = simulate_stock_removal(
        [move], tool_type="flat", diameter=2.0, tool_cut_length=5.0,
        grid_step=1.0, frame_count=8, stock_size=(26.0, 10.0),
        stock_center=(12.0, 0.0), stock_thickness=6.0,
    )
    checkpoint = next(
        i for i, index in enumerate(result.frame_move_indices)
        if index == 0 and 0.0 < result.frame_elapsed_times[i] < move_timeline_seconds([move])[-1]
    )

    state = restore_stock_playback_state(
        result, checkpoint, result.frame_elapsed_times[checkpoint]
    )
    advance_stock_playback(result, state, move_timeline_seconds([move])[-1])

    assert np.allclose(state.surface, result.surface)


def test_stock_playback_interpolates_only_inside_dirty_regions_without_a_full_size_scratch_buffer():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    assert "const value=a+(b-a)*blend,nextHeight=value/maxDim*verticalScale" in renderer
    assert "const depth=Math.max(0,-heights[k]*maxDim/verticalScale)" in renderer
    assert "playbackInterpolatedValues" not in renderer



def test_stock_tool_contact_ring_tracks_real_cutter_footprint_only_during_cutting():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    assert "function toolContactRadiusMm(tool, depth)" in renderer
    assert "depth * Math.tan(angle * .5)" in renderer
    assert "Math.sqrt(Math.max(0, 2 * radius * d - d * d))" in renderer
    assert "toolContactRadiusMm(meshes.toolSpec,depth)" in renderer
    assert "meshes.contactVisible=contactRadiusMm>.025" in renderer
    assert "window.Stock3D.updateTool(frame.position,frame.move.code===1&&!!frame.move.cutting)" in app
    assert "rgba(25,224,235,.96)" in renderer



def test_stock_renderer_updates_only_checkpoint_dirty_regions_during_forward_playback():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    playback = Path("web/playback-core.js").read_text(encoding="utf-8")
    stock_update = renderer.split("function updatePlayback(elapsed)", 1)[1].split(
        "function activateSoftwareCanvas()", 1
    )[0]
    assert "col[q]" not in stock_update
    assert "norm[q]" not in stock_update
    assert "playbackColorScratch[s]" in stock_update
    assert "playbackNormalScratch[s]" in stock_update
    assert "buildFrameDirtyBounds(" in renderer
    assert "playbackSurfaceFrames,frameSize,nx,count,()=>loadToken!==playbackLoadToken" in renderer
    assert "unionFrameDirtyBounds(playbackSurfaceDirtyBounds,firstChangedFrame,upper,nx,ny)" in renderer
    assert "frameKey<lastPlaybackFrame-1e-6" in renderer
    assert "scanBounds=[0,0,nx-1,ny-1]" in renderer
    assert "for(let j=scanMinJ;j<=scanMaxJ;j++)for(let i=scanMinI;i<=scanMaxI;i++)" in renderer
    assert "function buildFrameDirtyBounds(frames, frameSize, width, frameCount, shouldCancel = null)" in playback
    assert "function unionFrameDirtyBounds(bounds, firstFrame, lastFrame, width, height)" in playback


def test_stock_playback_async_load_cannot_overwrite_a_newer_nc_simulation():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    loader = renderer.split("async function loadPlaybackFrames(data){", 1)[1].split(
        "function updatePlayback(elapsed)", 1
    )[0]
    assert "function decodeBase64Bytes(value)" in renderer
    assert "Uint8Array.fromBase64==='function'" in renderer
    assert "const compressed=decodeBase64Bytes(data.playback_frames)" in loader
    assert "const playbackTimes=data.playback_times;" in loader
    assert "data.playback_times.map(Number)" not in loader
    stock_load = renderer.split("function load(data){", 1)[1].split(
        "function resize()", 1
    )[0]

    assert "let playbackLoadToken=0;" in renderer
    assert "const loadToken=++playbackLoadToken;" in loader
    assert "if(loadToken!==playbackLoadToken)return false;" in loader
    assert "const reader=stream.getReader(),bytes=new Uint8Array(expectedBytes)" in loader
    assert loader.index("const {done,value}=await reader.read();") < loader.index(
        "if(loadToken!==playbackLoadToken){await reader.cancel();return false;}"
    )
    assert loader.index("if(loadToken!==playbackLoadToken)return false;") < loader.index(
        "playbackSurfaceFrames=new Uint16Array"
    )
    assert "offset+value.byteLength>expectedBytes" in loader
    assert "if(loadToken===playbackLoadToken)" in loader
    assert "playbackLoadToken++;" in stock_load
    assert stock_load.index("playbackLoadToken++;") < stock_load.index(
        "playbackSurfaceFrames=null;"
    )



def test_stock_playback_rejects_malformed_checkpoint_metadata_before_publishing_frames():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    loader = renderer.split("async function loadPlaybackFrames(data){", 1)[1].split(
        "function updatePlayback(elapsed)", 1
    )[0]
    assert "data.playback_times.length!==count" in loader
    assert "Number.isSafeInteger(nx)" in loader
    assert "Number.isSafeInteger(ny)" in loader
    assert "Number.isSafeInteger(count)" in loader
    assert "Number.isFinite(playbackTimes[i])" in loader
    assert "playbackTimes[i]<playbackTimes[i-1]" in loader
    assert "playbackSurfaceTimes=playbackTimes" in loader



def test_stock_sweep_chunk_size_scales_with_tool_footprint():
    assert G._stock_sweep_chunk_size(16) == 256
    assert G._stock_sweep_chunk_size(1024) == 256
    assert G._stock_sweep_chunk_size(4096) == 64
    assert G._stock_sweep_chunk_size(262_144) == 1
    assert G._stock_sweep_chunk_size(0) == 256


def test_stock_sweep_chunking_does_not_change_the_removed_material(monkeypatch):
    result = SimpleNamespace(
        step=0.25,
        depth_sign=-1,
        x_min=0.0,
        y_min=0.0,
        height=64.0,
        width=64.0,
        tool_max_depth=8.0,
        stock_thickness_mm=8.0,
    )
    move = Move(0, 1, 1, (1.0, 1.0, -2.0), (62.0, 62.0, -2.0), 900.0, True)
    offsets = G._tool_offsets(0.25, "flat", 2.0, 120.0, 0.2)
    samples = _move_sample_count(move, result.step)

    normal_chunks = np.zeros((257, 257), dtype=np.float32)
    G._apply_move_sample_range(normal_chunks, result, move, offsets, 0, samples)

    monkeypatch.setattr(G, "_stock_sweep_chunk_size", lambda _footprint: 1)
    single_sample_chunks = np.zeros_like(normal_chunks)
    G._apply_move_sample_range(single_sample_chunks, result, move, offsets, 0, samples)

    assert np.array_equal(normal_chunks, single_sample_chunks)
    assert np.any(normal_chunks < 0.0)



def test_stock_playback_frames_are_compressed_incrementally_as_float16_le(monkeypatch):
    frames = [
        np.array([[0.0, -0.125], [-1.25, -2.5]], dtype=np.float32),
        np.array([[0.0, -0.25], [-1.5, -3.0]], dtype=np.float32),
        np.array([[0.0, -0.5], [-2.0, -4.0]], dtype=np.float32),
    ]
    expected = np.stack(frames).astype("<f2", copy=False)

    def reject_full_stack(*_args, **_kwargs):
        raise AssertionError("El codificador no debe apilar todos los checkpoints.")

    monkeypatch.setattr(web_app.np, "stack", reject_full_stack)
    payload = web_app._encode_stock_playback_frames(frames)
    decoded = np.frombuffer(zlib.decompress(payload), dtype="<f2")
    decoded = decoded.reshape(expected.shape)

    assert decoded.dtype == np.dtype("<f2")
    assert np.array_equal(decoded, expected)


def test_webgl_stock_side_geometry_uses_preallocated_typed_buffers():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")

    assert "const sideQuadCount=2*(nx-1)+2*(ny-1)+1" in renderer
    assert "const sideP=new Float32Array(sideVertexCount*3)" in renderer
    assert "const sideN=new Float32Array(sideVertexCount*3)" in renderer
    assert "const sideC=new Float32Array(sideVertexCount*3)" in renderer
    assert "if(sideOffset!==sideP.length)" in renderer
    assert "const sideP=[],sideN=[],sideC=[]" not in renderer
    assert "raw=null;" in renderer


def test_playback_dirty_bounds_scan_rows_without_per_cell_coordinate_division():
    playback = Path("web/playback-core.js").read_text(encoding="utf-8")
    scan = playback.split("async function buildFrameDirtyBounds", 1)[1].split(
        "function unionFrameDirtyBounds", 1
    )[0]
    assert "for (let j = 0; j < rows; j++)" in scan
    assert "const rowOffset = j * columns;" in scan
    assert "const k = rowOffset + i;" in scan
    assert "k % columns" not in scan
    assert "Math.floor(k / columns)" not in scan



def test_failed_stock_replacement_keeps_previous_webgl_scene_alive():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    loader = renderer.split("function load(data){", 1)[1].split(
        "function clear(){", 1
    )[0]
    assert "buildStock() already releases every partially allocated GPU mesh." in loader
    assert "console.error('Stock3D:',e);return false;" in loader
    assert "meshes=null;return false;" not in loader



def test_stock_wall_geometry_reads_heights_from_the_position_buffer():
    renderer = Path("web/stock3d.js").read_text(encoding="utf-8")
    builder = renderer.split("function buildStockUnsafe(data){", 1)[1].split(
        "function buildStock(data)", 1
    )[0]
    walls = builder.split("// Four stock walls", 1)[1]
    assert "surfaceHeights:heights" in builder
    assert "heights[" not in walls
    assert "pos[i*3+1]" in walls
    assert "pos[k0*3+1]" in walls
    assert "pos[r1*3+1]" in walls


def test_stock_playback_checkpoint_failure_is_reported_as_static_final_surface():
    html = Path("web/index.html").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    loader = app.split("const stockViewReady=", 1)[1].split(
        "if(!stockViewReady&&!result.image_png)", 1
    )[0]

    assert 'id="stockPlaybackNotice"' in html
    assert 'role="status" aria-live="polite" hidden' in html
    assert "let playbackReady=false" in loader
    assert "playbackReady=await window.Stock3D.loadPlaybackFrames(result)" in loader
    assert "playbackNotice.hidden=!stockViewReady||playbackReady" in loader
    assert "La vista muestra el material en su estado final." in loader
