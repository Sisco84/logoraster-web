from fastapi.testclient import TestClient
import pytest
from PIL import Image, ImageDraw
import base64
from pathlib import Path
import io
import zlib
import numpy as np
import app as app_module
from app import app, _parse_summary, _encode_stock_playback_frames
from accounts import init_db
init_db()

client = TestClient(app)
client.get('/api/health')  # Health endpoint remains public.
_login = client.post('/api/auth/login', json={'email':'admin-test@logoraster.invalid','password':'TestOnly-Admin-Password-932!'})
assert _login.status_code == 200, _login.text

def csrf_headers(c=client):
    return {'X-CSRF-Token': c.cookies.get('lr_csrf', '')}


def png_bytes():
    im = Image.new('RGB', (160, 90), 'white')
    d = ImageDraw.Draw(im)
    d.rectangle((15, 15, 75, 75), fill='black')
    d.ellipse((95, 10, 145, 80), fill='black')
    b = io.BytesIO(); im.save(b, format='PNG'); return b.getvalue()


def test_health():
    r=client.get('/api/health')
    assert r.status_code==200 and r.json()['engine']=='LogoRaster V8.7.6' and r.json()['version']=='3.1.0'


def test_vcarve_geometry_matches_effective_crop_and_inversion():
    im = Image.new("L", (200, 120), 255)
    ImageDraw.Draw(im).rectangle((40, 20, 159, 79), fill=0)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    files = {"file": ("geometry.png", buf.getvalue(), "image/png")}

    cropped = client.post(
        "/api/vcarve/geometry",
        data={"threshold": "128", "invert": "false", "crop": "true"},
        files=files, headers=csrf_headers(),
    )
    assert cropped.status_code == 200, cropped.text[:1000]
    result = cropped.json()
    assert (result["source_width_px"], result["source_height_px"]) == (200, 120)
    assert (result["width_px"], result["height_px"]) == (120, 60)
    assert result["aspect"] == 2.0
    preview = Image.open(io.BytesIO(base64.b64decode(result["preview_png"])))
    assert preview.size == (120, 60)

    inverted = client.post(
        "/api/vcarve/geometry",
        data={"threshold": "128", "invert": "true", "crop": "true"},
        files=files, headers=csrf_headers(),
    )
    assert inverted.status_code == 200, inverted.text[:1000]
    assert (inverted.json()["width_px"], inverted.json()["height_px"]) == (200, 120)

    uncropped = client.post(
        "/api/vcarve/geometry",
        data={"threshold": "128", "invert": "false", "crop": "false"},
        files=files, headers=csrf_headers(),
    )
    assert uncropped.status_code == 200, uncropped.text[:1000]
    assert (uncropped.json()["width_px"], uncropped.json()["height_px"]) == (200, 120)


def test_vcarve():
    fields={
        'size_x_mm':'80','size_y_mm':'50','keep_ratio':'true','threshold':'128','invert':'false','crop':'true',
        'depth_mm':'0.5','step_mm':'1.0','tool_angle':'120','tool_diameter':'3.175','tool_tip_diameter':'0.2',
        'tool_cut_length':'12','feed_cut':'1000','feed_plunge':'300','rapid':'3000','z_safe':'10','z_travel':'1',
        'spindle':'10000','fx':'0.5','fy':'0.5','planner':'islands'
    }
    r=client.post('/api/vcarve', data=fields, files={'file':('test.png',png_bytes(),'image/png')}, headers=csrf_headers())
    assert r.status_code==200, r.text[:2000]
    j=r.json(); assert 'G21' in j['nc'] and j['moves'] and j['preview_png'] and j['depth_preview_png']
    assert j.get('residual_preview_png') is None  # non-centreline planners do not send an unused overlay
    assert '(LR_META:TOOL_ANGLE=120.0)' in j['nc']
    assert '(#DGWZ RECT' in j['nc']



def test_centerline_endpoint_exposes_residual_cleanup_diagnostics():
    fields = {
        'size_x_mm':'80','size_y_mm':'50','keep_ratio':'true','threshold':'128',
        'invert':'false','crop':'true','depth_mm':'0.5','step_mm':'1.0',
        'tool_angle':'120','tool_diameter':'3.175','tool_tip_diameter':'0.2',
        'tool_cut_length':'12','feed_cut':'1000','feed_plunge':'300',
        'rapid':'3000','z_safe':'10','z_travel':'1','spindle':'10000',
        'fx':'0.5','fy':'0.5','planner':'centerline',
    }
    response = client.post(
        '/api/vcarve', data=fields,
        files={'file':('centerline.png',png_bytes(),'image/png')},
        headers=csrf_headers(),
    )
    assert response.status_code == 200, response.text[:2000]
    payload = response.json()
    metrics = payload['metrics']
    assert metrics['planner'] == 'centerline'
    assert isinstance(metrics['residual_cleanup_passes'], int)
    assert isinstance(metrics['residual_cleanup_stalled'], bool)
    assert isinstance(metrics['residual_cleanup_sweep_paths'], int)
    assert isinstance(metrics['residual_cleanup_sweep_passes'], int)
    assert isinstance(metrics['residual_cleanup_sweep_truncated'], bool)
    assert isinstance(metrics['residual_cleanup_max_rounds'], int)
    assert 3 <= metrics['residual_cleanup_max_rounds'] <= 8
    assert 0 <= metrics['residual_cleanup_passes'] <= metrics['residual_cleanup_max_rounds']
    assert isinstance(metrics['residual_cleanup_paths'], int)
    assert isinstance(metrics['residual_cleanup_pixels'], int)
    assert isinstance(metrics['residual_cleanup_remaining_pixels'], int)
    assert isinstance(metrics['residual_cleanup_machinable_pixels'], int)
    assert isinstance(metrics['residual_cleanup_too_narrow_pixels'], int)
    assert isinstance(metrics['residual_cleanup_machinable_components'], int)
    assert isinstance(metrics['residual_cleanup_too_narrow_components'], int)
    assert metrics['residual_cleanup_machinable_pixels'] + metrics['residual_cleanup_too_narrow_pixels'] == metrics['residual_cleanup_remaining_pixels']
    assert '(Limpieza residual:' in payload['nc']
    residual_png = payload.get('residual_preview_png')
    assert residual_png, 'el modo centerline debe devolver el overlay clasificado de restos estimados'
    residual_image = Image.open(io.BytesIO(base64.b64decode(residual_png))).convert('RGBA')
    aligned_image = Image.open(io.BytesIO(base64.b64decode(payload['aligned_preview_png'])))
    assert residual_image.size == aligned_image.size
    rgba = np.asarray(residual_image, dtype=np.uint8)
    red = (rgba[:, :, 0] == 245) & (rgba[:, :, 1] == 72) & (rgba[:, :, 2] == 58) & (rgba[:, :, 3] > 0)
    amber = (rgba[:, :, 0] == 242) & (rgba[:, :, 1] == 170) & (rgba[:, :, 2] == 54) & (rgba[:, :, 3] > 0)
    assert int(np.count_nonzero(red)) == metrics['residual_cleanup_machinable_pixels']
    assert int(np.count_nonzero(amber)) == metrics['residual_cleanup_too_narrow_pixels']
    assert int(np.count_nonzero(red | amber)) == metrics['residual_cleanup_remaining_pixels']


def test_vcarve_preview_is_the_real_vbit_distance_field():
    fields={
        'size_x_mm':'80','size_y_mm':'50','keep_ratio':'true','threshold':'128','invert':'false','crop':'false',
        'depth_mm':'0.5','step_mm':'0.5','tool_angle':'120','tool_diameter':'3.175','tool_tip_diameter':'0.2',
        'tool_cut_length':'12','fx':'0.5','fy':'0.5'
    }
    response=client.post('/api/vcarve/preview', data=fields,
                         files={'file':('test.png',png_bytes(),'image/png')}, headers=csrf_headers())
    assert response.status_code==200, response.text[:2000]
    payload=response.json()
    image=Image.open(io.BytesIO(base64.b64decode(payload['depth_preview_png']))).convert('L')
    pixels=list(image.getdata())
    assert image.size==(160,100)
    assert min(pixels)==0, 'las zonas anchas deben llegar al negro cuando alcanzan la profundidad máxima'
    assert max(pixels)==255, 'el fondo/no mecanizado debe permanecer blanco (Z0)'
    assert len(set(pixels))>3, 'los píxeles próximos al contorno deben tener grises intermedios'
    assert payload['tool']['angle']==120
    assert payload['effective_max_depth']==0.5
    assert payload['machined_cells']>0



def test_zdepth():
    fields={
        'size_x_mm':'60','size_y_mm':'40','resolution':'80','max_depth':'0.6','white_offset':'0',
        'gamma':'1','contrast':'1','brightness':'0','invert':'false','keep_ratio':'true','crop_black':'false',
        'black_threshold':'0','step_mm':'1','feed_cut':'1000','feed_plunge':'300','rapid':'3000',
        'z_safe':'10','z_travel':'1','spindle':'10000','tool_diameter':'3.175','tool_angle':'120',
        'tool_tip_diameter':'0.2','tool_cut_length':'12','fx':'0.5','fy':'0.5'
    }
    r=client.post('/api/zdepth', data=fields, files={'file':('height.png',png_bytes(),'image/png')}, headers=csrf_headers())
    assert r.status_code==200, r.text[:2000]
    j=r.json(); assert j['moves'] and j['preview_png'] and 'G21' in j['nc']


def test_zdepth_flat_and_ball_tool_metadata_and_stock_simulation():
    base_fields = {
        'size_x_mm':'60','size_y_mm':'40','resolution':'80','max_depth':'0.6','white_offset':'0',
        'gamma':'1','contrast':'1','brightness':'0','invert':'false','keep_ratio':'true','crop_black':'false',
        'black_threshold':'0','step_mm':'1','feed_cut':'1000','feed_plunge':'300','rapid':'3000',
        'z_safe':'10','z_travel':'1','spindle':'10000','tool_diameter':'3.175',
        'tool_angle':'120','tool_tip_diameter':'0.2','tool_cut_length':'12','fx':'0.5','fy':'0.5'
    }
    for tool_type, expected_meta in (('flat','FLAT'),('ball','BALLNOSE')):
        fields = {**base_fields, 'tool_type':tool_type}
        generated = client.post(
            '/api/zdepth', data=fields,
            files={'file':('height.png',png_bytes(),'image/png')},
            headers=csrf_headers()
        )
        assert generated.status_code == 200, generated.text[:2000]
        nc_text = generated.json()['nc']
        assert f'(LR_META:TOOL_TYPE={expected_meta})' in nc_text

        simulated = client.post(
            '/api/nc/stock',
            json={'text':nc_text, 'grid_step':1.0, 'include_preview':True},
            headers=csrf_headers()
        )
        assert simulated.status_code == 200, simulated.text[:2000]
        result = simulated.json()
        assert result['tool']['type'] == tool_type
        assert result['stats']['tool']['type'] == tool_type
        assert result['heightfield_encoding'] == 'float32-le'
        assert result['image_png'] is not None
        assert result['stats']['removed_volume_mm3'] > 0


def test_nc_parse_and_stock():
    text='''(LR_META:TOOL_TYPE=VBIT)\n(LR_META:TOOL_DIAMETER=3.175)\n(LR_META:TOOL_ANGLE=120)\n(LR_META:TOOL_TIP_DIAMETER=0.2)\n(LR_META:TOOL_CUT_LENGTH=12)\n(LR_META:STOCK_X=30)\n(LR_META:STOCK_Y=20)\n(LR_META:STOCK_CENTER_X=0)\n(LR_META:STOCK_CENTER_Y=0)\n(LR_META:STOCK_THICKNESS=11)\nG21 G90 G17\nG0 Z10\nG0 X-5 Y-5\nS10000 M3\nG1 Z-1 F300\nG1 X5 Y-5 F1000\nG1 X5 Y5\nG1 X-5 Y5\nG1 X-5 Y-5\nG0 Z10\nM5\nM30'''
    r=client.post('/api/nc/parse',json={'text':text},headers=csrf_headers())
    assert r.status_code==200, r.text[:2000]
    j=r.json(); assert j['stats']['cut_moves']>=4 and j['metadata']['STOCK_X']=='30'
    s=client.post('/api/nc/stock',json={'text':text,'grid_step':1.0},headers=csrf_headers())
    assert s.status_code==200, s.text[:2000]
    sj=s.json(); assert sj['image_png'] and sj['heightfield'] and sj['heightfield_encoding']=='float32-le'
    assert sj['heightfield_shape'][0]*sj['heightfield_shape'][1] > 0
    assert sj['stats']['removed_volume_mm3']>0



def test_nc_stock_heightfield_without_static_preview():
    text = """(LR_META:TOOL_DIAMETER=3.175)
(LR_META:TOOL_ANGLE=120)
(LR_META:TOOL_TIP_DIAMETER=0.2)
(LR_META:TOOL_CUT_LENGTH=12)
(LR_META:STOCK_X=12)
(LR_META:STOCK_Y=10)
(LR_META:STOCK_THICKNESS=3)
G21 G90 G17
G0 Z2
G0 X-3 Y0
G1 Z-0.5 F200
G1 X3 Y0 F500
G0 Z2
M30"""
    r = client.post('/api/nc/stock', json={'text': text, 'grid_step': 0.8, 'include_preview': False}, headers=csrf_headers())
    assert r.status_code == 200, r.text[:2000]
    j = r.json()
    assert j['image_png'] is None
    assert j['heightfield_encoding'] == 'float32-le'
    assert len(j['heightfield_shape']) == 2
    assert j['tool_position'] is not None
    assert j['stats']['removed_volume_mm3'] > 0


def test_nc_analysis():
    text='G21 G90 G17\nG0 Z10\nG1 X10 Y0 Z-1 F500\nM5\nM30'
    r=client.post('/api/nc/analyze',json={'text':text},headers=csrf_headers())
    assert r.status_code==200, r.text[:2000]
    j=r.json()
    assert len(j['lines'])==5
    assert j['stats']


def test_nc_parse_returns_arc_segments_and_original_motion_code():
    text='G21 G90 G17\nG0 X10 Y0 Z5\nG1 Z-0.8 F300\nG3 X0 Y10 I-10 J0 F600'
    r=client.post('/api/nc/parse',json={'text':text},headers=csrf_headers())
    assert r.status_code==200, r.text[:2000]
    payload=r.json()
    arcs=[move for move in payload['moves'] if move.get('source_motion')==3]
    assert len(arcs)>10
    assert arcs[0]['start']==[10.0,0.0,-0.8]
    assert arcs[-1]['end']==[0.0,10.0,-0.8]
    assert all(move['code']==1 and move['cutting'] for move in arcs)
    assert any('aproximado' in warning for warning in payload['warnings'])


def test_frontend_served():
    page=client.get('/')
    js=client.get('/assets/app.js')
    css=client.get('/assets/style.css')
    stock3d=client.get('/assets/stock3d.js')
    playback=client.get('/assets/playback-core.js')
    nc_library=client.get('/assets/nc-library.js')
    assert page.status_code==200 and 'LogoRaster Web' in page.text and 'data-inspector-tab=\"operations\"' in page.text
    assert js.status_code==200 and 'function drawTrajectory' in js.text and 'editorFastMode' in js.text
    assert 'vPreviewDepthBtn' in page.text and 'trajectory2dZoomIn' in page.text
    assert '/api/vcarve/preview' in js.text and 'zoomTrajectory2D' in js.text
    assert stock3d.status_code==200 and 'pointerdown' in stock3d.text and 'cameraMatrix' in stock3d.text
    assert 'source_motion' in js.text and 'ARCO G2' in js.text and 'ARCO G3' in js.text
    assert playback.status_code==200 and 'positionAt' in playback.text
    assert nc_library.status_code==200
    assert all(code in nc_library.text for code in ('G0','G1','G2','G3','G17','G21','G90','G91','G94','M3','M5','M6','M30','M98','M99'))
    assert 'localStorage' in nc_library.text and 'ncToolApply' in nc_library.text
    assert 'data-insert-example' in nc_library.text and 'insertSnippet' in js.text
    assert 'Ejemplo insertado' in js.text
    assert 'ncLibraryOpen' in page.text and 'ncToolToggle' in page.text and 'data-nc-library-tab' in page.text
    assert '<script src="/assets/playback-core.js?v=gcode-command-timing-2"></script>' in page.text
    assert 'renderPlaybackFrame' in js.text and 'followLineIfNeeded' in js.text
    assert css.status_code==200 and '--cyan' in css.text
    assert 'function drawPlayedTrajectory' in js.text and '#26d9f3' in js.text
    assert 'Math.min(12' in js.text
    assert 'pauseBtn' not in page.text and 'pauseBtn' not in js.text
    assert 'legend-played' in page.text and 'Realizado' in page.text
    assert 'legend-played' in css.text


def test_vcarve_corner_origin_and_rectangular_frame():
    fields={
        'size_x_mm':'80','size_y_mm':'40','keep_ratio':'false','threshold':'128','invert':'false','crop':'true',
        'depth_mm':'0.4','step_mm':'1.2','tool_angle':'90','tool_diameter':'3.175','tool_tip_diameter':'0.2',
        'tool_cut_length':'12','feed_cut':'1000','feed_plunge':'300','rapid':'3000','z_safe':'10','z_travel':'1',
        'spindle':'10000','fx':'0','fy':'0','planner':'islands'
    }
    r=client.post('/api/vcarve',data=fields,files={'file':('rect.png',png_bytes(),'image/png')},headers=csrf_headers())
    assert r.status_code==200, r.text[:2000]
    text=r.json()['nc']
    assert '(Origen: esquina inferior izquierda | X 0 a 80 | Y 0 a 40)' in text
    assert '(#DGWZ RECT [0.000,80.000,0.000,40.000,-10.400,0.000])' in text


def test_nc_parse_summary_uses_exact_single_pass_statistics():
    source = """G21 G90 G17
G0 X-4 Y2 Z5
G1 Z-1 F200
G1 X6 Y2 F500
G0 Z5
G1 X6 Y8 Z-2 F500
M30"""
    summary = _parse_summary(source)
    stats = summary["stats"]
    assert stats["moves"] == len(summary["parsed"].moves)
    assert stats["cut_moves"] == 3
    assert stats["rapid_moves"] == 2
    assert stats["max_depth_mm"] == 2.0
    assert summary["bounds"] == {
        "xmin": -4.0, "xmax": 6.0,
        "ymin": 2.0, "ymax": 8.0,
        "zmin": -2.0, "zmax": 5.0,
    }
    assert stats["cut_length_mm"] > 0
    assert stats["rapid_length_mm"] > 0




def test_stock_playback_encoder_streams_little_endian_float16_frames():
    frames = [
        np.array([[0.0, -0.25], [-1.5, -3.0]], dtype=np.float32),
        np.array([[0.0, -0.5], [-2.0, -4.0]], dtype=np.float32),
        np.array([[0.0, -0.75], [-2.5, -5.0]], dtype=np.float32),
    ]
    encoded = _encode_stock_playback_frames(frames)
    decoded = zlib.decompress(encoded)
    actual = np.frombuffer(decoded, dtype="<f2").reshape((3, 2, 2))
    expected = np.stack(frames).astype("<f2")
    np.testing.assert_array_equal(actual, expected)


def test_zdepth_large_nc_is_returned_even_when_interactive_move_limit_is_exceeded(monkeypatch):
    fields = {
        'size_x_mm':'60','size_y_mm':'40','resolution':'80','max_depth':'0.6','white_offset':'0',
        'gamma':'1','contrast':'1','brightness':'0','invert':'false','keep_ratio':'true','crop_black':'false',
        'black_threshold':'0','step_mm':'1','feed_cut':'1000','feed_plunge':'300','rapid':'3000',
        'z_safe':'10','z_travel':'1','spindle':'10000','tool_diameter':'3.175','tool_angle':'120',
        'tool_tip_diameter':'0.2','tool_cut_length':'12','fx':'0.5','fy':'0.5','tool_type':'flat'
    }
    motion_blocks = 250_001
    def fake_generate(input_path, output_path, **kwargs):
        Path(output_path).write_text(
            'G21\nG90\nG17\nG0 Z10\n' +
            ('G1 X1\n' * motion_blocks) +
            'M5\nM30\n',
            encoding='utf-8',
        )
        return {
            'gray_image': Image.new('L', (8, 8), 128),
            'mask_preview_image': None,
            'resolution': 500, 'nx': 500, 'ny': 333,
            'step_x': 0.12, 'step_y': 0.12,
            'time_minutes': 12.5, 'time_text': '12min 30s',
            'lines': motion_blocks + 6, 'cut_moves': motion_blocks,
            'rapid_moves': 1, 'cut_length_mm': 1000.0, 'rapid_length_mm': 10.0,
            'approach_xy_length_mm': 1.0, 'surface_link_length_mm': 0.0,
            'surface_link_moves': 0, 'retract_count': 0, 'segments': 1,
            'skipped_pixels': 0, 'width_mm': 60.0, 'height_mm': 40.0,
            'tool_radius_mm': 1.5875, 'residual_pixels': 0, 'overcut_pixels': 0,
            'optimized_travel_mm': 10.0, 'unoptimized_travel_mm': 10.0,
            'max_path_depth': 0.6,
            'excluded_pixels': 0, 'excluded_percent': 0.0,
            'exclude_black': False, 'black_mask_threshold': 24,
            'linear_bottom_up': True, 'first_line_row': 332,
            'first_line_feed_mm_min': 150.0,
        }
    def forbidden_interactive_parse(_text):
        raise AssertionError('Large Z-Depth NC must not be sent through the interactive move parser.')
    monkeypatch.setattr(app_module.Z, 'generate_zdepth_gcode', fake_generate)
    monkeypatch.setattr(app_module, '_parse_payload', forbidden_interactive_parse)

    response = client.post(
        '/api/zdepth',
        data=fields,
        files={'file':('large-height.png',png_bytes(),'image/png')},
        headers=csrf_headers(),
    )

    assert response.status_code == 200, response.text[:2000]
    payload = response.json()
    assert payload['nc'].count('G1 X1\n') == motion_blocks
    assert payload['stats']['moves'] > 250_000
    assert payload['moves_truncated'] is True
    assert payload['total_move_count'] > 250_000
    assert payload['visualized_move_count'] == 0
    assert payload['moves'] == []
    assert payload['metadata']['TOOL_TYPE'] == 'flat'
    assert payload['tool']['type'] == 'flat'
    assert 'NC completo generado' in payload['warnings'][0]


def test_zdepth_small_nc_keeps_full_interactive_move_payload():
    fields = {
        'size_x_mm':'60','size_y_mm':'40','resolution':'80','max_depth':'0.6','white_offset':'0',
        'gamma':'1','contrast':'1','brightness':'0','invert':'false','keep_ratio':'true','crop_black':'false',
        'black_threshold':'0','step_mm':'1','feed_cut':'1000','feed_plunge':'300','rapid':'3000',
        'z_safe':'10','z_travel':'1','spindle':'10000','tool_diameter':'3.175','tool_angle':'120',
        'tool_tip_diameter':'0.2','tool_cut_length':'12','fx':'0.5','fy':'0.5'
    }
    response = client.post(
        '/api/zdepth',
        data=fields,
        files={'file':('height.png',png_bytes(),'image/png')},
        headers=csrf_headers(),
    )
    assert response.status_code == 200, response.text[:2000]
    payload = response.json()
    assert payload['moves']
    assert payload.get('moves_truncated') is not True


def test_zdepth_http_exceptions_keep_their_original_status_code(monkeypatch):
    def fail_with_413(*args, **kwargs):
        raise app_module.HTTPException(413, 'límite explícito de carga')
    monkeypatch.setattr(app_module.Z, 'generate_zdepth_gcode', fail_with_413)
    response = client.post(
        '/api/zdepth',
        data={'size_x_mm':'60','size_y_mm':'40'},
        files={'file':('height.png',png_bytes(),'image/png')},
        headers=csrf_headers(),
    )
    assert response.status_code == 413
    assert response.json()['detail'] == 'límite explícito de carga'
def test_zdepth_api_excludes_black_zones_and_reports_linear_bottom_up_feed():
    image = Image.new("L", (24, 24), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((2, 2, 21, 21), fill=128)
    draw.rectangle((8, 8, 15, 15), fill=0)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    fields = {
        "size_x_mm": "12", "size_y_mm": "12", "resolution": "24",
        "max_depth": "0.8", "white_offset": "0", "gamma": "1",
        "contrast": "1", "brightness": "0", "invert": "false",
        "keep_ratio": "false", "crop_black": "false", "black_threshold": "0",
        "exclude_black": "true", "black_mask_threshold": "8",
        "step_mm": "0.5", "feed_cut": "800", "feed_plunge": "250",
        "rapid": "1200", "z_safe": "5", "z_travel": "1", "spindle": "10000",
        "tool_type": "flat", "tool_diameter": "0.5", "tool_angle": "90",
        "tool_tip_diameter": "0", "tool_cut_length": "1",
        "fx": "0.5", "fy": "0.5",
    }

    response = client.post(
        "/api/zdepth", data=fields,
        files={"file": ("relief-cutout.png", buffer.getvalue(), "image/png")},
        headers=csrf_headers(),
    )

    assert response.status_code == 200, response.text[:2000]
    result = response.json()
    metrics = result["metrics"]
    assert metrics["exclude_black"] is True
    assert metrics["black_mask_threshold"] == 8
    assert metrics["excluded_pixels"] == 64
    assert metrics["linear_bottom_up"] is True
    assert metrics["first_line_feed_mm_min"] == 150.0
    assert "(Path order: linear bottom-up raster with alternating row direction)" in result["nc"]
    assert "(First complete raster row uses F150, remaining rows use F800)" in result["nc"]
    preview = Image.open(io.BytesIO(base64.b64decode(result["preview_png"]))).convert("RGB")
    pixels = np.asarray(preview)
    assert np.any((pixels[:, :, 0] > pixels[:, :, 1] + 30) & (pixels[:, :, 0] > pixels[:, :, 2] + 20))



def test_nc_parse_exposes_one_consistent_time_breakdown_for_replay_and_operations():
    source = """G21 G90 G94
G0 X30 Y40 Z0
G93 G1 X40 Y40 F2
G94 G1 X50 Y40 F600
G4 P2
M30"""
    response = client.post('/api/nc/parse', json={'text': source}, headers=csrf_headers())
    assert response.status_code == 200, response.text[:2000]
    payload = response.json()
    breakdown = payload['time_breakdown']
    durations = [move['duration_seconds'] for move in payload['moves']]
    assert sum(durations) == pytest.approx(breakdown['total_seconds'])
    assert breakdown['rapid_seconds'] == pytest.approx(0.48)
    assert breakdown['cut_seconds'] == pytest.approx(31.0)
    assert breakdown['other_seconds'] == pytest.approx(0.0)
    assert breakdown['dwell_seconds'] == pytest.approx(2.0)
    assert breakdown['total_seconds'] == pytest.approx(33.48)


def test_frontend_displays_authoritative_nc_time_instead_of_recomputing_from_distance():
    page = client.get('/').text
    script = client.get('/assets/app.js').text
    assert 'id="ncTimeSummary"' in page
    assert 'id="ncTotalTime"' in page
    assert 'style.css?v=revision-2026-12-26' in page
    assert 'PlaybackCore.moveDuration(m)' in script
    assert 'renderNCTimeBreakdown(result.time_breakdown||{})' in script
    assert 'TIEMPO NC ESTIMADO' in page
    assert 'Tiempo NC estimado:' in script



def test_nc_parse_applies_grbl_axis_limits_to_backend_durations_and_breakdown():
    source = "G21 G90 G94\nG0 X30 Y40 Z0\nG1 X60 Y40 F1200"
    profile = {"controller": "GRBL", "axis_max_rates": {"X": 300, "Y": 600}}
    response = client.post(
        "/api/nc/parse",
        json={"text": source, "machine_profile": profile},
        headers=csrf_headers(),
    )
    assert response.status_code == 200, response.text[:2000]
    payload = response.json()
    assert payload["machine_profile"]["axis_max_rates"] == {"X": 300.0, "Y": 600.0}
    assert payload["time_breakdown"]["rapid_seconds"] == pytest.approx(6.0)
    assert payload["time_breakdown"]["cut_seconds"] == pytest.approx(6.0)
    assert payload["time_breakdown"]["total_seconds"] == pytest.approx(12.0)
    assert sum(move["duration_seconds"] for move in payload["moves"]) == pytest.approx(12.0)
    assert "$110=300" in payload["time_breakdown"]["basis"]


def test_nc_parse_rejects_invalid_grbl_axis_rate_profile():
    response = client.post(
        "/api/nc/parse",
        json={"text": "G21 G90 G0 X10", "machine_profile": {"axis_max_rates": {"X": 0}}},
        headers=csrf_headers(),
    )
    assert response.status_code == 422
    assert "eje X" in response.json()["detail"]


def test_nc_stock_playback_times_use_the_same_grbl_axis_limits():
    source = (
        "G21 G90 G94\n"
        "G0 X5 Y5 Z1\n"
        "G1 Z-0.5 F100\n"
        "G1 X10 Y5 F600\n"
        "G0 Z2"
    )
    profile = {"controller": "GRBL", "axis_max_rates": {"X": 300, "Y": 600, "Z": 60}}
    response = client.post(
        "/api/nc/stock",
        json={
            "text": source, "machine_profile": profile,
            "stock_x": 20, "stock_y": 20, "stock_center_x": 0, "stock_center_y": 0,
            "grid_step": 1.0, "include_preview": False,
        },
        headers=csrf_headers(),
    )
    assert response.status_code == 200, response.text[:2000]
    assert response.json()["machine_profile"]["axis_max_rates"] == {
        "X": 300.0, "Y": 600.0, "Z": 60.0
    }
    parse_response = client.post(
        "/api/nc/parse", json={"text": source, "machine_profile": profile}, headers=csrf_headers()
    )
    assert parse_response.status_code == 200, parse_response.text[:2000]
    assert response.json()["playback_times"][-1] == pytest.approx(
        parse_response.json()["time_breakdown"]["total_seconds"], abs=0.01
    )
