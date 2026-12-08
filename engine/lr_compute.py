"""Cálculo de previsualización, capas de color y comprobaciones previas (sin tkinter).

Todas las funciones son puras y se ejecutan en un hilo de trabajo.
"""
from __future__ import annotations

import math

import numpy as np

import lr_engine as E

MAX_CELLS = 2_500_000
SURFACE = np.array([12, 18, 32], dtype=np.float32)
_STOPS_T = np.array([0.0, 0.03, 0.35, 0.72, 1.0])
_STOPS_RGB = np.array([[12, 18, 32], [58, 28, 140], [96, 70, 255], [25, 205, 255], [225, 255, 248]], dtype=np.float32)


def neon_colormap(t: np.ndarray) -> np.ndarray:
    t = np.clip(t, 0.0, 1.0)
    out = np.empty(t.shape + (3,), dtype=np.float32)
    for c in range(3):
        out[..., c] = np.interp(t, _STOPS_T, _STOPS_RGB[:, c])
    return out


# ----------------------------------------------------------------------------- V-Carve
def compute_vcarve(P: dict, image_path: str) -> dict:
    frame = E.make_frame(P["size"], P["sizey"], P["step"], P.get("origin", (0.5, 0.5)))
    nx, ny = frame.nx, frame.ny
    if nx * ny > MAX_CELLS:
        raise ValueError(f"Resolución {nx}×{ny} excesiva (máx. {MAX_CELLS:,} celdas). Aumenta el paso raster.")
    _im, target = E.prepare_mask(image_path, nx, ny, int(P["threshold"]), P["invert"], P["keep_ratio"],
                                 P.get("crop", True))
    step = frame.step
    angle, depth, dia, tip, cut = P["angle"], P["depth"], P["dia"], P["tip"], P["cut"]
    depth_map = E.build_vbit_depth_map(target, step, angle, depth, tip, dia, cut)
    width = E.build_vbit_width_map(depth_map, angle, tip, dia)
    path_depth = E.constrain_path_depth_to_target(target, target, step, depth, angle, tip, dia, cut)
    path_mask = target & (path_depth >= 0.05)
    if not target.any():
        raise ValueError("La imagen no contiene zonas a mecanizar con este umbral.")
    if not path_mask.any():
        raise ValueError("Ninguna zona admite una profundidad segura. Ajusta tamaño, ángulo o profundidad.")
    lost = E.detect_closed_negative_spaces(target, depth_map, step, angle, tip, dia)
    fab = E.fabricability_report(target, depth_map, width, step, lost)
    prog, runs = E.build_raster_program(
        path_mask, path_depth, depth_mm=depth, frame=frame, planner=P.get("planner", "islands"), adaptive=True,
        feed_cut=P["feed"], feed_plunge=P["plunge"], rapid=P["rapid"], z_safe=P["zsafe"],
        z_travel=P["ztravel"], spindle=P["spindle"])
    target_bounds = E._mask_crop_bounds(target)
    if target_bounds is None:
        raise ValueError("La máscara V-Carve no contiene celdas mecanizables.")
    x0, y0, x1, y1 = target_bounds
    w_mm = (x1 - x0) * frame.step_x
    h_mm = (y1 - y0) * frame.step_y
    margin = min(x0 * frame.step_x, (nx - x1) * frame.step_x,
                 y0 * frame.step_y, (ny - y1) * frame.step_y)
    geom = E.vbit_geometry(angle, depth, dia, tip, cut)
    return {
        "mode": "V-CARVE", "frame": frame, "size": frame.width, "nx": nx, "ny": ny, "n": max(nx, ny), "step": step,
        "target": target, "mask": path_mask, "depth": depth_map, "path_depth": path_depth, "width": width,
        "lost": lost, "max_depth": max(1e-6, float(geom["effective_depth"])), "fab": fab, "geom": geom,
        "minutes": prog.minutes, "cut_len": prog.cut_distance, "rapid_len": prog.rapid_distance_axis,
        "rapid_moves": prog.rapid_moves, "runs": runs, "lines": len(prog.lines), "w_mm": w_mm, "h_mm": h_mm,
        "margin": margin, "scallop": (step / 2.0) / math.tan(math.radians(angle / 2.0)),
        "planner": P.get("planner", "islands"), "residual": None, "overcut": None, "gray": None,
    }


# ----------------------------------------------------------------------------- Z-Depth
def compute_zdepth(P: dict, image_path: str) -> dict:
    W, H = P["size"], P["sizey"]
    fx, fy = P.get("origin", (0.5, 0.5))
    res, nx, ny = E.zdepth_grid(W, H, P["step"], P["resolution"])
    if nx * ny > MAX_CELLS:
        raise ValueError("Resolución demasiado grande para previsualizar. Reduce la resolución.")
    frame = E.WorkFrame(float(W), float(H), nx, ny, fx, fy)
    gray, depth, zraw = E.load_heightmap(image_path, res, P["keep_ratio"], P["invert"], P["gamma"], P["contrast"],
                                         P["brightness"], P["zmax"], P["offset"], P["crop_black"],
                                         int(P["black_threshold"]), shape=(ny, nx))
    sx, sy = frame.step_x, frame.step_y
    if P["compensate"]:
        tool_z, target_surface, active, radius = E.compensate_toolpath_heightmap(
            zraw, sx, sy, "V-bit", P["dia"], P["angle"], P["tip"], P["cut"], P["min_depth"])
    else:
        tool_z = np.minimum(zraw, 0.0).astype(np.float32)
        target_surface = tool_z.copy()
        active = tool_z < -P["min_depth"]
        radius = P["dia"] / 2
    sweep = np.where(active, tool_z, 0.0).astype(np.float32)
    simulated = E.simulate_tool_sweep(sweep, sx, sy, "V-bit", P["dia"], P["angle"], P["tip"], P["cut"])
    residual = simulated > target_surface + 0.08
    overcut = simulated < target_surface - 0.08
    segments = sum(int(np.count_nonzero(r & ~np.r_[False, r[:-1]])) for r in active)
    cut_len = int(active.sum()) * sx
    travel = max(0, segments - 1) * min(W, W * 0.25)
    minutes = cut_len / max(P["feed"], 1) + travel / max(P["rapid"], 1)
    return {
        "mode": "Z-DEPTH", "frame": frame, "size": W, "nx": nx, "ny": ny, "n": max(nx, ny), "step": frame.step,
        "target": target_surface < -P["min_depth"], "mask": active, "depth": depth, "path_depth": None,
        "width": None, "lost": residual | overcut, "max_depth": max(1e-6, P["zmax"]), "fab": None, "geom": None,
        "minutes": minutes, "cut_len": cut_len, "rapid_len": travel, "rapid_moves": segments, "runs": segments,
        "lines": 0, "w_mm": W, "h_mm": H, "margin": 99.0, "scallop": 0.0, "residual": residual,
        "overcut": overcut, "gray": gray, "radius": radius,
        "residual_pct": 100.0 * int(residual.sum()) / max(1, residual.size),
        "overcut_pct": 100.0 * int(overcut.sum()) / max(1, overcut.size),
    }


# ----------------------------------------------------------------------------- capas
def render_layer(R: dict, layer: str, alerts: bool = True) -> np.ndarray:
    depth = R["depth"]
    mx = R["max_depth"]
    if layer == "design":
        base = np.broadcast_to(SURFACE, depth.shape + (3,)).copy()
        base[R["target"]] = (232, 241, 255)
    elif layer == "relief":
        base = E.shaded_relief(depth, mx).astype(np.float32)
    elif layer == "birch":
        raw = E.render_birch(depth, mx, oiled=True).astype(np.float32)
        base = raw * (0.45 + 1.10 * np.clip(depth / mx, 0, 1))[..., None]
    elif layer == "gray" and R.get("gray") is not None:
        g = np.asarray(R["gray"], dtype=np.float32)
        base = np.repeat(g[..., None], 3, axis=2) * 0.92
    else:
        base = neon_colormap(depth / mx)
    if alerts:
        if R["mode"] == "Z-DEPTH":
            if R["residual"] is not None and R["residual"].any():
                base[R["residual"]] = base[R["residual"]] * 0.55 + np.array([255, 200, 87]) * 0.45
            if R["overcut"] is not None and R["overcut"].any():
                base[R["overcut"]] = np.array([255, 77, 109], dtype=np.float32)
        elif R["lost"].any():
            base[R["lost"]] = base[R["lost"]] * 0.45 + np.array([255, 61, 203]) * 0.55
    return np.clip(base, 0, 255).astype(np.uint8)


# ----------------------------------------------------------------------------- pre-vuelo
def preflight(R: dict | None, P: dict | None, M: dict, has_image: bool) -> list[tuple[str, str, str]]:
    """Lista de (estado, título, detalle). Estado: ok | info | warn | err."""
    out: list[tuple[str, str, str]] = []
    if not has_image:
        return [("info", "Imagen", "Importa un logotipo para empezar.")]
    if R is None or P is None:
        return [("info", "Cálculo", "Calculando…")]
    out.append(("ok", "Imagen", f"{R['nx']}×{R['ny']} celdas · paso {R['step']:.3f} mm"))
    if R["mode"] == "V-CARVE":
        t = R["target"]
        coverage = 100.0 * float(t.mean())
        border = float(np.concatenate((t[0], t[-1], t[:, 0], t[:, -1])).mean())
        if P.get("invert"):
            out.append(("warn", "Imagen invertida", "Se mecanizan las zonas CLARAS. Desmarca «Invertir» para grabar solo el negro."))
        if border >= 0.9:
            out.append(("info", "Borde ocupado", f"La zona a mecanizar ({coverage:.0f} % del área) llega a todo el borde: "
                                                 "¿se está grabando el fondo? Revisa «Invertir» y el umbral."))
        else:
            out.append(("info", "Cobertura", f"{coverage:.0f} % del área se mecaniza (zonas negras)"))
    fr = R["frame"]
    out.append(("info", "Origen", f"{E.ORIGIN_NAMES[(fr.fx, fr.fy)]} · X {fr.xmin:g} a {fr.xmax:g} · Y {fr.ymin:g} a {fr.ymax:g}"))
    if P["zsafe"] <= P["ztravel"] or P["ztravel"] < 0:
        out.append(("err", "Alturas Z", "Z seguridad debe ser mayor que Z desplazamiento (≥ 0)."))
    else:
        out.append(("ok", "Alturas Z", f"seguridad {P['zsafe']:g} · desplazamiento {P['ztravel']:g} mm"))
    if R["w_mm"] > M["x"] + 1e-6 or R["h_mm"] > M["y"] + 1e-6:
        out.append(("err", "Área de trabajo", f"{R['w_mm']:.0f}×{R['h_mm']:.0f} mm supera el recorrido {M['x']:g}×{M['y']:g}."))
    else:
        out.append(("ok", "Área de trabajo", f"{R['w_mm']:.1f}×{R['h_mm']:.1f} mm dentro del recorrido"))
    if R["mode"] == "V-CARVE":
        g = R["geom"]
        if g["max_usable_depth"] < P["depth"] - 1e-6:
            out.append(("warn", "Profundidad", f"La fresa limita el corte a {g['max_usable_depth']:.2f} mm (pides {P['depth']:g})."))
        else:
            out.append(("ok", "Profundidad", f"{P['depth']:g} mm alcanzable con esta fresa"))
        if R["lost"].any():
            pct = 100.0 * int(R["lost"].sum()) / R["lost"].size
            out.append(("warn", "Espacios cerrados", f"{pct:.2f} % de la imagen puede cerrarse (magenta)."))
        else:
            out.append(("ok", "Espacios cerrados", "Sin huecos que la fresa pueda cerrar"))
        if R["margin"] <= R["step"] * 1.01:
            out.append(("warn", "Márgenes", "Hay formas pegadas al borde del área."))
        md = R["fab"]["min_detail"]
        if 0 < md < max(0.3, R["step"]):
            out.append(("warn", "Detalle mínimo", f"Detalles de ~{md:.2f} mm: revisa la nitidez."))
        sc = R["scallop"]
        out.append(("warn" if sc > 0.15 else "info", "Crestas entre pasadas", f"≈ {sc:.2f} mm a máxima profundidad (paso {R['step']:.2f})"))
    else:
        if R["residual_pct"] > 2:
            out.append(("warn", "Material residual", f"{R['residual_pct']:.1f} % de muestras (ámbar)."))
        if R["overcut_pct"] > 0.05:
            out.append(("warn", "Sobrecorte", f"{R['overcut_pct']:.2f} % de muestras (rojo)."))
        if R["residual_pct"] <= 2 and R["overcut_pct"] <= 0.05:
            out.append(("ok", "Fidelidad del relieve", "Residual y sobrecorte dentro de tolerancia"))
    if P["plunge"] > P["feed"]:
        out.append(("warn", "Avances", "La penetración es mayor que el avance de corte."))
    return out
