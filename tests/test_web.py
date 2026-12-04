from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pathlib import Path
import io
import base64
from app import app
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
    assert r.status_code==200 and r.json()['engine']=='LogoRaster V8.6.0' and r.json()['version']=='2.0.0'


def test_vcarve_geometry_matches_effective_crop_and_inversion():
    im = Image.new("L", (200, 120), 255)
    ImageDraw.Draw(im).rectangle((40, 20, 159, 79), fill=0)
    buf = io.BytesIO(); im.save(buf, format="PNG")
    files = {"file": ("geometry.png", buf.getvalue(), "image/png")}

    cropped = client.post(
        "/api/vcarve/geometry", data={"threshold": "128", "invert": "false", "crop": "true"},
        files=files, headers=csrf_headers(),
    )
    assert cropped.status_code == 200, cropped.text[:1000]
    j = cropped.json()
    assert (j["source_width_px"], j["source_height_px"]) == (200, 120)
    assert (j["width_px"], j["height_px"]) == (120, 60)
    assert j["aspect"] == 2.0
    preview = Image.open(io.BytesIO(base64.b64decode(j["preview_png"])))
    assert preview.size == (120, 60)

    inverted = client.post(
        "/api/vcarve/geometry", data={"threshold": "128", "invert": "true", "crop": "true"},
        files=files, headers=csrf_headers(),
    )
    assert inverted.status_code == 200, inverted.text[:1000]
    assert (inverted.json()["width_px"], inverted.json()["height_px"]) == (200, 120)

    uncropped = client.post(
        "/api/vcarve/geometry", data={"threshold": "128", "invert": "false", "crop": "false"},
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
    j=r.json(); assert 'G21' in j['nc'] and j['moves'] and j['preview_png']
    assert '(LR_META:TOOL_ANGLE=120.0)' in j['nc']
    assert '(#DGWZ RECT' in j['nc']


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


def test_frontend_served():
    page=client.get('/')
    js=client.get('/assets/app.js')
    css=client.get('/assets/style.css')
    stock3d=client.get('/assets/stock3d.js')
    assert page.status_code==200 and 'LogoRaster Web' in page.text and 'data-inspector-tab=\"operations\"' in page.text
    assert js.status_code==200 and 'function drawTrajectory' in js.text and 'editorFastMode' in js.text
    assert stock3d.status_code==200 and 'pointerdown' in stock3d.text and 'cameraMatrix' in stock3d.text
    assert 'if(!program&&!init(canvas))return false' in stock3d.text
    assert 'releaseMeshes(previous)' in stock3d.text
    assert 'trajectoryCamera' in js.text and 'tr.project(m.start)' in js.text
    assert css.status_code==200 and '--cyan' in css.text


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
