"""Pruebas de LogoRaster V8: fidelidad de Z, comentarios GRBL, consola y arranque de la interfaz."""
import os, re, sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lr_engine as E  # noqa: E402
import lr_compute as K  # noqa: E402


@pytest.fixture(scope="module")
def logo(tmp_path_factory):
    d = tmp_path_factory.mktemp("lg")
    im = Image.new("L", (600, 600), 255)
    dr = ImageDraw.Draw(im)
    dr.ellipse((60, 60, 540, 300), outline=0, width=50)
    dr.rectangle((200, 360, 400, 540), fill=0)
    dr.line((40, 330, 560, 330), fill=0, width=6)
    p = d / "logo (1) ñ.png"  # paréntesis y acento a propósito
    im.save(p)
    return str(p)


def _gen(logo, out):
    E.png_to_gcode(logo, out, size_mm=120, depth_mm=0.8, step_mm=0.6, tool_angle=120, feed_cut=3000,
                   feed_plunge=800, rapid=5000, z_safe=10, z_travel=1, spindle=10000, threshold=128,
                   keep_ratio=True, invert=False, crop=True, compensate_vbit=True, adaptive_vcarve=True,
                   tool_diameter=3.175, tool_tip_diameter=0.2, tool_cut_length=12)
    E.embed_logoraster_metadata(out, {"tool_type": "V-bit", "diameter": 3.175, "angle": 120})


def test_comments_are_grbl_safe(logo, tmp_path):
    out = str(tmp_path / "a.nc")
    _gen(logo, out)
    text = Path(out).read_text(encoding="ascii")  # solo ASCII
    for line in text.splitlines():
        if line.startswith("("):
            assert line.endswith(")") and "(" not in line[1:-1] and ")" not in line[1:-1], line


def test_depth_follows_map(logo, tmp_path):
    out = str(tmp_path / "b.nc")
    _gen(logo, out)
    size, n = 120.0, int(round(120 / 0.6))
    step = size / n
    _im, mask = E.prepare_image(logo, n, 128, False, True, True)
    safe = E.constrain_path_depth_to_target(mask, mask, step, 0.8, 120, 0.2, 3.175, 12.0)
    q = np.floor(safe / 0.05) * 0.05
    half = size / 2
    x = y = z = None
    deficits, deeper = [], 0
    for ln in Path(out).read_text().splitlines():
        if ln[:2] in ("G0", "G1"):
            g = {k: re.search(k + r"(-?[\d.]+)", ln) for k in "XYZ"}
            px, py, pz = x, y, z
            x = float(g["X"].group(1)) if g["X"] else x
            y = float(g["Y"].group(1)) if g["Y"] else y
            z = float(g["Z"].group(1)) if g["Z"] else z
            if ln[:2] == "G1" and px is not None and pz is not None and pz < 0 and z < 0 and abs(x - px) > 1e-6:
                row = int(round((half - y) / step - 0.5))
                for c in range(max(0, int((min(px, x) + half) // step) - 1), min(n, int((max(px, x) + half) // step) + 2)):
                    cx = -half + (c + 0.5) * step
                    if min(px, x) - 1e-6 <= cx <= max(px, x) + 1e-6 and 0 <= row < n and q[row, c] > 0:
                        t = (cx - px) / (x - px)
                        d = q[row, c] + (pz + (z - pz) * t)
                        deficits.append(d)
    d = np.array(deficits)
    assert (d < -0.001).sum() == 0, "nunca más profundo que el mapa seguro"
    assert (d > 0.05).mean() < 0.08, "el surco debe seguir el mapa (V7.1 fallaba en ~48 %)"


def test_cli_never_prompts(logo, tmp_path, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *a: (_ for _ in ()).throw(AssertionError("input() llamado")))
    E.cli_main([logo, str(tmp_path / "c.nc")])
    assert (tmp_path / "c.nc").stat().st_size > 1000


def test_compute_and_preflight(logo):
    P = dict(size=120, sizey=120, depth=0.8, step=0.6, angle=120, threshold=128, dia=3.175, tip=0.2, cut=12, total=38,
             shank=3.175, feed=3000, plunge=800, rapid=5000, spindle=10000, zsafe=10, ztravel=1,
             invert=False, keep_ratio=True)
    R = K.compute_vcarve(P, logo)
    assert R["mask"].any() and R["minutes"] > 0
    M = {"x": 400, "y": 300, "zmin": -70, "zmax": 30, "tf": 1.3}
    assert not [c for c in K.preflight(R, P, M, True) if c[0] == "err"]
    bad = dict(P, zsafe=0.5, ztravel=1)
    assert [c for c in K.preflight(R, bad, M, True) if c[0] == "err"]
    assert K.render_layer(R, "depth").shape == R["depth"].shape + (3,)


def test_ui_smoke(logo):
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("sin pantalla")
    os.environ.setdefault("APPDATA", str(Path(logo).parent))
    import LogoRaster_V8 as A
    app = A.App(root)
    root.update()
    app.mode.set("zdepth"); app._mode_changed(); app.mode.set("vcarve"); app._mode_changed()
    root.update(); root.destroy()
