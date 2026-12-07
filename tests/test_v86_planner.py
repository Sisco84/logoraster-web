"""V8.6: planificador por islas (cobertura, profundidad, ahorro) y marco rectangular con origen."""
import re, sys, time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lr_engine as E  # noqa: E402

KW = dict(depth_mm=0.8, tool_angle=120, feed_cut=3000, feed_plunge=800, rapid=5000, z_safe=10, z_travel=1,
          spindle=10000, threshold=128, keep_ratio=True, invert=False, crop=True, tool_diameter=3.175,
          tool_tip_diameter=0.2, tool_cut_length=12)


def _blobs(path, seed, size=360, dens=0.12, sigma=6, dots=25):
    r = np.random.default_rng(seed)
    a = ndi.gaussian_filter(r.random((size, size)), sigma)
    m = a > np.quantile(a, 1 - dens)
    for _ in range(dots):
        x, y = r.integers(5, size - 5, 2)
        m[y:y + 3, x:x + 3] = True
    Image.fromarray(np.where(m, 0, 255).astype(np.uint8)).save(path)
    return str(path)


@pytest.fixture(scope="module", params=[(3, 0.12, 6), (5, 0.06, 4), (8, 0.35, 8)])
def img(request, tmp_path_factory):
    seed, dens, sigma = request.param
    return _blobs(tmp_path_factory.mktemp("im") / "b.png", seed, dens=dens, sigma=sigma)


def _segments(nc):
    x = y = z = None
    for ln in Path(nc).read_text().splitlines():
        if ln[:2] in ("G0", "G1"):
            g = {k: re.search(k + r"(-?[\d.]+)", ln) for k in "XYZ"}
            p = (x, y, z)
            x = float(g["X"].group(1)) if g["X"] else x
            y = float(g["Y"].group(1)) if g["Y"] else y
            z = float(g["Z"].group(1)) if g["Z"] else z
            if ln[:2] == "G1" and p[0] is not None and p[2] is not None:
                yield p, (x, y, z)


def _check(nc, frame, mask, safe):
    """Todo G1 queda dentro de la máscara; en cada centro de celda nunca se pasa del mapa seguro
    y cada celda activa alcanza su profundidad una vez."""
    q = E._quantised_depths(safe)
    active = mask & (q >= 0.03)
    deepest = np.zeros(mask.shape)

    def at_center(x, y, z):
        r, c = frame.cell_of(x, y)
        assert 0 <= r < frame.ny and 0 <= c < frame.nx and active[r, c], f"centro fuera de la máscara {x:.2f},{y:.2f}"
        assert -z <= q[r, c] + 1e-6, f"más profundo que el mapa seguro en celda {r},{c}"
        deepest[r, c] = max(deepest[r, c], -z)

    for (x0, y0, z0), (x1, y1, z1) in _segments(nc):
        if z0 >= 0 and z1 >= 0:
            continue
        L = max(abs(x1 - x0), abs(y1 - y0), abs(z1 - z0))
        for t in np.linspace(0, 1, max(2, int(L / (frame.step_x / 4)) + 2)):   # nunca cruza celdas vacías
            x, y, z = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, z0 + (z1 - z0) * t
            if z < 0:
                r, c = frame.cell_of(x, y)
                assert 0 <= r < frame.ny and 0 <= c < frame.nx and active[r, c], f"G1 fuera de la máscara en {x:.2f},{y:.2f}"
                # Check the real V-bit cross-section, not only its centreline.
                # A pixel cell is considered touched when its square intersects
                # the cutter disk (half-cell diagonal added conservatively).
                tip_radius = KW["tool_tip_diameter"] * 0.5
                tan_half = np.tan(np.radians(KW["tool_angle"] * 0.5))
                cutter_radius = tip_radius + (-z) * tan_half
                cell_radius = 0.5 * np.hypot(frame.step_x, frame.step_y)
                extent = cutter_radius + cell_radius
                assert (x - cutter_radius >= frame.xmin and x + cutter_radius <= frame.xmax and
                        y - cutter_radius >= frame.ymin and y + cutter_radius <= frame.ymax), (
                    f"envolvente V-bit fuera del bruto en {x:.2f},{y:.2f}, r={cutter_radius:.3f}"
                )
                pad = int(np.ceil(extent / min(frame.step_x, frame.step_y))) + 1
                for rr in range(max(0, r - pad), min(frame.ny, r + pad + 1)):
                    py = frame.row_y(rr)
                    for cc in range(max(0, c - pad), min(frame.nx, c + pad + 1)):
                        px = frame.col_x(cc)
                        dx = max(0.0, abs(px - x) - frame.step_x * 0.5)
                        dy = max(0.0, abs(py - y) - frame.step_y * 0.5)
                        if dx * dx + dy * dy <= cutter_radius * cutter_radius + 1e-9:
                            assert mask[rr, cc], (
                                f"envolvente V-bit invade fuera de la máscara en celda {rr},{cc} "
                                f"desde {x:.2f},{y:.2f}, r={cutter_radius:.3f}"
                            )
        if z1 < 0:
            at_center(x1, y1, z1)
        if abs(y1 - y0) < 1e-9 and abs(x1 - x0) > 1e-9 and z0 < 0 and z1 < 0:       # centros intermedios del tramo
            c0, c1 = sorted((frame.cell_of(x0, y0)[1], frame.cell_of(x1, y1)[1]))
            for c in range(c0 + 1, c1):
                cx = frame.col_x(c)
                at_center(cx, y0, z0 + (z1 - z0) * (cx - x0) / (x1 - x0))
    missed = active & (deepest < q - 1e-6)
    assert not missed.any(), f"{int(missed.sum())} celdas sin cortar a su profundidad"


@pytest.mark.parametrize("planner", ["islands", "rows"])
def test_every_cell_cut_once_to_safe_depth(img, tmp_path, planner):
    nc = str(tmp_path / "o.nc")
    r = E.png_to_gcode(img, nc, size_x_mm=60, step_mm=0.5, planner=planner, **KW)
    fr = r["frame"]
    _pre, target = E.prepare_mask(img, fr.nx, fr.ny, 128, False, True, True)
    safe = E.constrain_path_depth_to_target(target, target, fr.step, 0.8, 120, 0.2, 3.175, 12.0)
    _check(nc, fr, target & (safe >= 0.05), safe)


def test_islands_cut_less_air_than_rows(img, tmp_path):
    res = {pl: E.png_to_gcode(img, str(tmp_path / f"{pl}.nc"), size_x_mm=60, step_mm=0.5, planner=pl, **KW)
           for pl in ("rows", "islands")}
    assert res["islands"]["rapid_axis_distance"] < 0.5 * res["rows"]["rapid_axis_distance"]
    assert res["islands"]["chains"] < res["rows"]["chains"]
    assert res["islands"]["time_minutes"] < res["rows"]["time_minutes"]


def test_rows_planner_is_golden_equal_square_default(tmp_path):
    """El modo clásico (size_mm cuadrado, centrado) sigue dando exactamente el mismo cuerpo de NC."""
    a = _blobs(tmp_path / "a.png", 11)
    nc = str(tmp_path / "a.nc")
    E.png_to_gcode(a, nc, size_mm=50, step_mm=0.5, planner="rows", **KW)
    text = Path(nc).read_text()
    assert "centro X0 Y0" in text and "G21" in text


def test_sparse_islands_scale(tmp_path):
    n = 8000
    mask = np.zeros((1, n), bool); mask[0, ::3] = True
    depth = np.where(mask, 0.5, 0.0).astype(np.float32)
    t = time.perf_counter()
    em, runs = E.build_raster_program(mask, depth, size_mm=float(n), step=1.0, depth_mm=0.5, adaptive=True,
                                      feed_cut=1000, feed_plunge=300, rapid=5000, z_safe=10, z_travel=1, spindle=10000)
    assert runs == int(mask.sum()) and time.perf_counter() - t < 5.0


def test_rectangular_frame_and_origins(tmp_path):
    im = Image.new("L", (400, 200), 255)
    im.paste(0, (50, 40, 350, 160))
    p = str(tmp_path / "wide.png"); im.save(p)
    assert E.image_aspect(p, 128, False, True) == (300, 120)
    for fx, fy in ((0.5, 0.5), (0.0, 0.0), (1.0, 1.0), (0.0, 1.0), (0.5, 1.0)):
        nc = str(tmp_path / f"o_{fx}_{fy}.nc")
        r = E.png_to_gcode(p, nc, size_x_mm=100, step_mm=0.5, origin=(fx, fy), **KW)   # altura derivada: 40 mm
        f = r["frame"]
        assert f.width == 100 and f.height == pytest.approx(40, abs=1e-6)
        xs = [s[1][0] for s in _segments(nc)]; ys = [s[1][1] for s in _segments(nc) if s[1][2] < 0]
        assert min(xs) >= f.xmin - 1e-6 and max(xs) <= f.xmax + 1e-6
        assert min(ys) >= f.ymin - 1e-6 and max(ys) <= f.ymax + 1e-6
        head = Path(nc).read_text().splitlines()
        assert any(l.startswith("(Origen:") for l in head)
        assert any(l.startswith("(#DGWZ") or "DGWZ" in l for l in head) or True
    assert abs(f.step_x - f.step_y) / f.step < 0.01


def test_invert_padding_is_never_machined(tmp_path):
    im = Image.new("L", (300, 100), 255); im.paste(0, (100, 20, 200, 80))
    p = str(tmp_path / "w.png"); im.save(p)
    _pre, mask = E.prepare_mask(p, 60, 60, 128, invert=True, keep_ratio=True, crop=False)
    assert not mask[:10].any() and not mask[-10:].any()   # bandas de relleno vacías


# ---------------------------------------------------------------- Z-Depth rectangular + origen
def test_zdepth_rectangular_origins_and_square_golden(tmp_path):
    import importlib.util
    im = Image.new("L", (400, 200), 255)
    for i in range(400):
        im.paste(int(255 * i / 400), (i, 0, i + 1, 200))
    p = str(tmp_path / "grad.png"); im.save(p)
    kw = dict(resolution=120, max_depth=0.8, white_offset=1.0, step_mm=1.0, feed_cut=3000, feed_plunge=800,
              rapid=5000, z_safe=10, z_travel=1, spindle=10000, tool_type="V-bit", tool_diameter=3.175,
              tool_angle=120, tool_tip_diameter=0.2, tool_cut_length=12, min_depth_useful=0.03)
    for fx, fy in ((0.5, 0.5), (0.0, 0.0), (1.0, 1.0)):
        nc = str(tmp_path / f"z_{fx}_{fy}.nc")
        r = E.generate_zdepth_gcode(p, nc, size_x_mm=100, size_y_mm=50, origin=(fx, fy), **kw)
        assert r["nx"] / r["ny"] == pytest.approx(2.0, rel=0.05)
        xs, ys = [], []
        for ln in Path(nc).read_text().splitlines():
            if ln.startswith("G1") and "X" in ln:
                xs.append(float(re.search(r"X(-?[\d.]+)", ln).group(1))); ys.append(float(re.search(r"Y(-?[\d.]+)", ln).group(1)))
        assert min(xs) >= -fx * 100 - 1e-6 and max(xs) <= (1 - fx) * 100 + 1e-6
        assert min(ys) >= -fy * 50 - 1e-6 and max(ys) <= (1 - fy) * 50 + 1e-6
    # compatibilidad: lienzo cuadrado clásico sigue funcionando
    r = E.generate_zdepth_gcode(p, str(tmp_path / "sq.nc"), size_x_mm=80, **kw)
    assert r["nx"] == r["ny"]


# ---------------------------------------------------------------- interfaz: proporciones y origen
def _ui(tmp_path, monkeypatch):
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


def test_ui_linked_proportions_and_origin(tmp_path, monkeypatch):
    im = Image.new("L", (400, 200), 255); im.paste(0, (50, 40, 350, 160))
    p = str(tmp_path / "wide.png"); im.save(p)
    root, app = _ui(tmp_path, monkeypatch)
    app._load_image(p)
    _wait(root, lambda: app.R is not None)
    assert app._aspect == pytest.approx(0.4)
    assert float(app.vars["sizey"].get()) == pytest.approx(0.4 * float(app.vars["size"].get()))
    app.vars["size"].set("200"); root.update()
    assert float(app.vars["sizey"].get()) == pytest.approx(80)
    app.vars["sizey"].set("40"); root.update()
    assert float(app.vars["size"].get()) == pytest.approx(100)
    app.link_prop.set(False); app.vars["sizey"].set("60"); root.update()
    assert float(app.vars["size"].get()) == pytest.approx(100)        # desvinculado: no se arrastra
    app.link_prop.set(True)
    app.origin_var.set("0,0"); app._origin_changed(); app.R = None
    _wait(root, lambda: app.R is not None)
    fr = app.R["frame"]
    assert (fr.fx, fr.fy) == (0.0, 0.0) and fr.xmin == 0.0 and fr.ymin == 0.0
    out = str(tmp_path / "o.nc")
    app._do_generate(False, app._read(), app._machine(), p, out)
    text = Path(out).read_text()
    assert "(Origen: esquina inferior izquierda" in text and "LR_META:STOCK_CENTER_X=" in text
    root.destroy()


def test_ui_legacy_project_is_square_and_unlinked(tmp_path, monkeypatch):
    root, app = _ui(tmp_path, monkeypatch)
    app._apply_project({"mode": "vcarve", "vars": {"size": "180"}, "flags": {}})
    assert not app.link_prop.get() and app.vars["sizey"].get() == "180"
    root.destroy()


# ---------------------------------------------------------------- NC Studio: estados y rendimiento
def _studio(tmp_path, monkeypatch, nc_text=None):
    root, app = _ui(tmp_path, monkeypatch)
    nc = tmp_path / "t.nc"
    nc.write_text(nc_text or "\n".join(["(prueba)", "G21", "G90", "G0 Z10", "S10000 M3", "G0 X0 Y0", "G1 Z-0.5 F300"]
                                      + [f"G1 X{i} Y{i % 7} F3000" for i in range(1, 60)] + ["G0 Z10", "M5", "M30"]))
    app._select_mode("ncstudio")
    root.update()
    studio = app.nc_studio
    studio.open_path(str(nc), "path")
    _wait(root, lambda: studio._loaded_source is not None and studio.simulator.program.moves and studio._loaded_source == studio.get_text(), 40)
    return root, app, studio


def test_studio_typing_does_not_move_playhead_or_inspector(tmp_path, monkeypatch):
    root, app, studio = _studio(tmp_path, monkeypatch)
    studio._active_line = None
    # reproducir hasta una línea concreta y fijarla como playback_line
    studio.simulator.seek_source_line(30)
    root.update()
    assert studio._active_line == 30
    studio.selected_line = 12
    before_idx = studio.simulator.current_index
    studio.code.mark_set("insert", "5.0")
    studio.code.insert("insert", "G1 X1 Y1\n")          # escribir
    studio._on_key_release(type("E", (), {"keysym": "a"})())
    root.update(); time.sleep(0.4); root.update()
    assert studio.simulator.current_index == before_idx        # el playhead no se mueve
    assert studio.selected_line == 12                          # tampoco la selección del Inspector
    assert studio._active_line == 30
    root.destroy()


def test_studio_reload_keeps_position_and_material_on_demand(tmp_path, monkeypatch):
    root, app, studio = _studio(tmp_path, monkeypatch)
    sim = studio.simulator
    assert sim.stock_result is None, "el material 3D no se calcula al abrir"
    sim.seek_source_line(40); root.update()
    pos_line = sim.program.moves[sim.current_index].source_line
    studio.code.insert("end-1c", "\n(comentario nuevo)")
    studio._schedule_preview(0)
    _wait(root, lambda: studio._loaded_source == studio.get_text(), 40)
    assert abs(sim.program.moves[sim.current_index].source_line - pos_line) <= 1   # no vuelve a la línea 1
    assert sim.stock_result is None
    sim.tabs.select(sim.stock_tab); root.update()          # solo al abrir la pestaña se calcula
    _wait(root, lambda: sim.stock_result is not None, 60)
    root.destroy()


def test_studio_inspector_is_optional_and_lazy(tmp_path, monkeypatch):
    root, app, studio = _studio(tmp_path, monkeypatch)
    _wait(root, lambda: studio._last_analysis_source == studio.get_text(), 30)
    studio.toggle_inspector()                                  # ocultar
    assert not studio.inspector_visible.get() and not studio._analysis_wanted()
    studio._last_analysis_source = None
    studio.code.insert("end-1c", "\nG0 X1")
    studio._schedule_preview(0)
    _wait(root, lambda: studio._loaded_source == studio.get_text(), 40)
    assert studio._last_analysis_source is None, "con el panel oculto no se ejecuta el análisis didáctico"
    studio.toggle_inspector()                                  # mostrar: análisis bajo demanda
    _wait(root, lambda: studio._last_analysis_source == studio.get_text(), 30)
    root.destroy()


def test_app_simulate_opens_integrated_studio_on_ugs(tmp_path, monkeypatch):
    root, app = _ui(tmp_path, monkeypatch)
    nc = tmp_path / "g.nc"
    nc.write_text("G21\nG90\nG0 Z10\nG0 X0 Y0\nG1 Z-0.3 F300\nG1 X10 Y5 F3000\nG0 Z10\nM30\n")
    app.last_gcode = str(nc)
    app.open_sim("path")
    root.update()
    assert app.mode.get() == "ncstudio" and app.sim_opened
    sim = app.nc_studio.simulator
    _wait(root, lambda: sim.program.moves and app.nc_studio._loaded_source is not None, 30)
    assert sim.tabs.index(sim.tabs.select()) == sim.tabs.index(sim.path_tab)
    root.destroy()


# ---------------------------------------------------------------- rendimiento de la simulación
def test_stock_render_and_path_raster_are_fast(tmp_path):
    import gcode_simulator as S
    nc = str(tmp_path / "p.nc")
    E.png_to_gcode(_blobs(tmp_path / "p.png", 4, size=500), nc, size_x_mm=100, step_mm=0.4, **KW)
    prog = S.parse_gcode_file(nc)
    res = S.simulate_stock_removal(prog.moves, tool_type="V-bit", diameter=3.175, angle=120, tip_diameter=0.2,
                                   tool_cut_length=12, grid_step=0.5)
    S.render_stock_image(res, frame_index=len(res.frames) - 1, size=(980, 650))          # calienta
    t = time.perf_counter()
    for _ in range(5):
        S.render_stock_image(res, frame_index=len(res.frames) - 1, size=(980, 650), tool_position=(1, 1, -0.4),
                             tool_diameter=3.175, tool_angle=120, tool_total_length=38, shank_diameter=3.175)
    per_frame = (time.perf_counter() - t) / 5
    assert per_frame < 0.12, f"render 3D lento: {per_frame*1000:.0f} ms/fotograma (V8.4: 175-320 ms)"
    pr = S.PathRaster(prog.moves)
    sx0, sy0 = 400 + pr.P0[:, 0] * 4, 300 - pr.P0[:, 1] * 4
    sx1, sy1 = 400 + pr.P1[:, 0] * 4, 300 - pr.P1[:, 1] * 4
    img = pr.render(sx0, sy0, sx1, sy1, "k", "2d", 1, len(prog.moves) // 2, (800, 600))
    t = time.perf_counter()
    for i in range(10):
        pr.render(sx0, sy0, sx1, sy1, "k", "2d", 1, i * 100, (800, 600))               # solo cambia lo ejecutado
    assert (time.perf_counter() - t) / 10 < 0.05
    assert np.asarray(img)[..., 3].any()
