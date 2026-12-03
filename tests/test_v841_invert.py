"""V8.4.1: «Invertir» desactivado por defecto, independiente por modo y sin arrastre entre sesiones."""
import json, os, sys, time
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lr_compute as K  # noqa: E402
import lr_engine as E  # noqa: E402


@pytest.fixture()
def dark_on_light(tmp_path):
    im = Image.new("RGB", (500, 500), (235, 232, 225))          # fondo claro, figura oscura (tipo surfista)
    ImageDraw.Draw(im).ellipse((150, 100, 350, 400), fill=(20, 30, 45))
    p = tmp_path / "dark.jpg"; im.save(p, quality=88)
    return str(p)


def _app(tmp_path, monkeypatch):
    tk = pytest.importorskip("tkinter")
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("sin pantalla")
    import LogoRaster_V8 as A
    return root, A.App(root)


def _wait(root, cond, t=30):
    end = time.time() + t
    while time.time() < end and not cond():
        root.update(); time.sleep(0.03)
    assert cond()


def test_default_off_and_not_persisted(tmp_path, monkeypatch):
    root, app = _app(tmp_path, monkeypatch)
    assert not app.invert.get() and not app.invert_z.get()
    app.invert.set(True); app.invert_z.set(True)
    app.settings_path.write_text(json.dumps(app._project_data()), encoding="utf-8")   # como al cerrar
    root.destroy()
    root2, app2 = _app(tmp_path, monkeypatch)
    assert not app2.invert.get() and not app2.invert_z.get(), "la inversión no debe arrastrarse entre sesiones"
    root2.destroy()


def test_import_resets_invert_and_modes_are_independent(tmp_path, monkeypatch, dark_on_light):
    root, app = _app(tmp_path, monkeypatch)
    app.invert.set(True); app.invert_z.set(True)
    app._load_image(dark_on_light)
    assert not app.invert.get() and not app.invert_z.get()
    app.invert_z.set(True)
    assert app._read()["invert"] is False                      # V-Carve no hereda el flag de Z-Depth
    app.mode.set("zdepth"); app._mode_changed()
    assert app._read()["invert"] is True
    root.destroy()


def test_project_keeps_explicit_invert(tmp_path, monkeypatch):
    root, app = _app(tmp_path, monkeypatch)
    app.invert.set(True)
    data = app._project_data()
    app.invert.set(False); app._apply_project(data)
    assert app.invert.get() and not app.invert_z.get()
    app._apply_project({"mode": "zdepth", "flags": {"invert": True}})  # proyecto antiguo con un solo flag
    assert app.invert_z.get() and not app.invert.get()
    root.destroy()


def test_end_to_end_black_only(tmp_path, monkeypatch, dark_on_light):
    root, app = _app(tmp_path, monkeypatch)
    app._load_image(dark_on_light)
    _wait(root, lambda: app.R is not None)
    tg = app.R["target"]
    border = float(__import__("numpy").concatenate((tg[0], tg[-1], tg[:, 0], tg[:, -1])).mean())
    assert border < 0.5, "con Invertir apagado se mecaniza la figura oscura, no el fondo"
    assert not any(c[1] == "Imagen invertida" for c in app.checks)
    out = str(tmp_path / "o.nc")
    r = app._do_generate(False, app._read(), app._machine(), dark_on_light, out)
    assert "invertido False" in Path(out).read_text()
    app.R = None; app.invert.set(True); app._schedule(0)
    _wait(root, lambda: app.R is not None)
    tg = app.R["target"]
    border = float(__import__("numpy").concatenate((tg[0], tg[-1], tg[:, 0], tg[:, -1])).mean())
    assert border >= 0.9, "invertida: el fondo claro pasa a ser lo mecanizado"
    titles = [c[1] for c in app.checks]
    assert "Imagen invertida" in titles and "Borde ocupado" in titles
    root.destroy()


def test_preflight_coverage_warning():
    import numpy as np
    import lr_engine as _E
    R = {"mode": "V-CARVE", "n": 10, "nx": 10, "ny": 10, "frame": _E.WorkFrame(10.0, 10.0, 10, 10), "step": 1.0, "target": np.ones((10, 10), bool), "w_mm": 10, "h_mm": 10,
         "geom": {"max_usable_depth": 1.0}, "lost": np.zeros((10, 10), bool), "margin": 5, "fab": {"min_detail": 1},
         "scallop": 0.1}
    P = dict(zsafe=10, ztravel=1, depth=1.0, plunge=800, feed=3000, invert=True)
    M = {"x": 400, "y": 300, "zmin": -70, "zmax": 30, "tf": 1.3}
    titles = [c[1] for c in K.preflight(R, P, M, True)]
    assert "Imagen invertida" in titles and "Borde ocupado" in titles
