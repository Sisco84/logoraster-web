#!/usr/bin/env python3
"""
LogoRaster V8 · motor CAM (V-Carve raster adaptativo + utilidades de proyecto).

Sin dependencias de interfaz: lo usan la GUI (LogoRaster_V8.py) y la consola.

Cambios respecto a V7.1 RC2
  * Las transiciones somero -> profundo bajan en vertical en el centro de la celda
    en lugar de una rampa que recorría todo el tramo (el surco ya sigue el mapa).
  * Todos los comentarios del NC se saneanan (sin paréntesis anidados, solo ASCII):
    GRBL 1.1 no admite comentarios anidados.
  * La consola ya no pregunta nada: usa valores por defecto.

Uso por consola:
    python LogoRaster_V8.py logo.png salida.nc --depth 0.8 --angle 120
"""

import argparse
from dataclasses import dataclass
import json
import datetime
import math
import os
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path

try:
    import numpy as np
    from PIL import Image, ImageOps
except ImportError as _exc:
    sys.stderr.write(
        "\nFALTAN BIBLIOTECAS DE PYTHON: %s\n"
        "Instálalas con:  py -3 -m pip install -r requirements.txt\n" % _exc)
    raise SystemExit(1)

from geometry_v5 import (build_distance_field, build_vbit_depth_map, build_vbit_width_map,
                         detect_closed_negative_spaces, render_birch, fabricability_report)
from zdepth_v6 import (load_heightmap, zdepth_grid, shaded_relief, generate_zdepth_gcode,
                       compensate_toolpath_heightmap, simulate_tool_sweep, validate_gcode_file)

VERSION = "8.7.7"
FIRST_APPROACH_FEED = 300.0  # mm/min: aproximación inicial XY y descenso a Z Travel
MAX_CENTERLINE_SWEEP_ROUNDS = 3
MAX_CENTERLINE_SWEEP_PATHS = 8_000
MAX_CENTERLINE_SWEEP_POINTS = 75_000


def sanitize_comment(text):
    """Texto de comentario seguro para GRBL: ASCII, sin paréntesis ni punto y coma."""
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii")
    for bad, good in (("(", "["), (")", "]"), (";", ","), ("\r", " "), ("\t", " ")):
        text = text.replace(bad, good)
    return text


def finalize_gcode(nc_path):
    """Reescribe los comentarios (...) del NC en una sola pasada segura."""
    p = Path(nc_path)
    out = []
    for raw in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.rstrip()
        if line.startswith("(") and line.endswith(")"):
            line = "(" + sanitize_comment(line[1:-1]) + ")"
        else:
            line = unicodedata.normalize("NFKD", line).encode("ascii", "ignore").decode("ascii")
        out.append(line)
    p.write_text("\n".join(out) + "\n", encoding="ascii", newline="\n")


class Emitter:
    """Emite G-code y estima tiempo teórico de trayectoria, sin aceleraciones."""

    def __init__(self, rapid, start=(0.0, 0.0, 50.0)):
        self.lines = []
        self.pos = list(start)
        self.minutes = 0.0
        self.rapid = float(rapid)
        self.feed = None
        self.cut_distance = 0.0
        self.rapid_distance_axis = 0.0
        self.plunge_distance = 0.0
        self.rapid_moves = 0
        self.cut_moves = 0

    @staticmethod
    def _axes(x=None, y=None, z=None):
        out = ""
        if x is not None:
            out += f" X{x:.3f}"
        if y is not None:
            out += f" Y{y:.3f}"
        if z is not None:
            out += f" Z{z:.3f}"
        return out

    def raw(self, text):
        self.lines.append(text)

    def _target(self, x, y, z):
        return (
            self.pos[0] if x is None else float(x),
            self.pos[1] if y is None else float(y),
            self.pos[2] if z is None else float(z),
        )

    def g0(self, x=None, y=None, z=None):
        target = self._target(x, y, z)
        dx, dy, dz = (abs(target[i] - self.pos[i]) for i in range(3))
        # Modelo de rápidos con ejes coordinados: tiempo según el eje dominante.
        # Es aproximado; la máquina puede tener velocidades por eje distintas.
        axis_distance = max(dx, dy, dz)
        self.minutes += axis_distance / self.rapid
        self.rapid_distance_axis += axis_distance
        self.rapid_moves += 1
        self.lines.append("G0" + self._axes(x, y, z))
        self.pos = list(target)


    def arc(self, clockwise, x, y, z, i, j, f):
        """Emite G2/G3 XY con centro relativo I/J y actualiza la estimación."""
        target = (float(x), float(y), float(z))
        radius = math.hypot(float(i), float(j))
        start_angle = math.atan2(-float(j), -float(i))
        end_angle = math.atan2(target[1] - self.pos[1] - float(j),
                               target[0] - self.pos[0] - float(i))
        if clockwise:
            sweep = (start_angle - end_angle) % (2.0 * math.pi)
            code = "G2"
        else:
            sweep = (end_angle - start_angle) % (2.0 * math.pi)
            code = "G3"
        distance = math.hypot(radius * sweep, target[2] - self.pos[2])
        self.minutes += distance / float(f)
        self.cut_distance += distance
        self.cut_moves += 1
        line = code + self._axes(x, y, z)
        line += f" I{float(i):.3f} J{float(j):.3f}"
        if f != self.feed:
            line += f" F{f:g}"
            self.feed = f
        self.lines.append(line)
        self.pos = list(target)

    def g1(self, f, x=None, y=None, z=None):
        target = self._target(x, y, z)
        distance = math.dist(self.pos, target)
        self.minutes += distance / float(f)
        self.cut_distance += distance
        if z is not None and x is None and y is None:
            self.plunge_distance += abs(target[2] - self.pos[2])
        self.cut_moves += 1
        line = "G1" + self._axes(x, y, z)
        if f != self.feed:
            line += f" F{f:g}"
            self.feed = f
        self.lines.append(line)
        self.pos = list(target)


def fmt_time(minutes):
    total = max(0, int(round(minutes * 60)))
    return f"{total // 3600}h {(total % 3600) // 60:02d}min {total % 60:02d}s"


def depth_map_to_grayscale(depth_map, depth_max):
    """Blanco = 0 mm; negro = profundidad máxima, con escala lineal."""
    depth = np.asarray(depth_map, dtype=np.float32)
    maximum = max(float(depth_max), 1e-9)
    ratio = np.clip(depth / maximum, 0.0, 1.0)
    return np.round(255.0 * (1.0 - ratio)).astype(np.uint8)


@dataclass(frozen=True)
class WorkFrame:
    """Marco de trabajo único: rectángulo físico, rejilla de celdas y origen XY.

    Lo comparten la previsualización, el motor, el bruto y las cabeceras del NC para que
    nunca haya desfases entre ellos. ``fx``/``fy`` son la posición del origen medida
    desde la esquina inferior izquierda (0, 0.5 o 1): Xmin = -fx*W, Ymin = -fy*H.
    """
    width: float
    height: float
    nx: int
    ny: int
    fx: float = 0.5
    fy: float = 0.5

    @property
    def xmin(self): return 0.0 - self.fx * self.width
    @property
    def xmax(self): return self.xmin + self.width
    @property
    def ymin(self): return 0.0 - self.fy * self.height
    @property
    def ymax(self): return self.ymin + self.height
    @property
    def step_x(self): return self.width / self.nx
    @property
    def step_y(self): return self.height / self.ny
    @property
    def step(self): return 0.5 * (self.step_x + self.step_y)
    @property
    def spacing(self): return (self.step_y, self.step_x)
    @property
    def center(self): return (self.xmin + self.width / 2.0, self.ymin + self.height / 2.0)

    def col_x(self, col): return self.xmin + (col + 0.5) * self.step_x
    def row_y(self, row): return self.ymax - (row + 0.5) * self.step_y
    def cell_of(self, x, y):
        return int((self.ymax - y) / self.step_y), int((x - self.xmin) / self.step_x)


ORIGIN_NAMES = {
    (0.0, 1.0): "esquina superior izquierda", (0.5, 1.0): "centro superior", (1.0, 1.0): "esquina superior derecha",
    (0.0, 0.5): "centro izquierdo", (0.5, 0.5): "centro", (1.0, 0.5): "centro derecho",
    (0.0, 0.0): "esquina inferior izquierda", (0.5, 0.0): "centro inferior", (1.0, 0.0): "esquina inferior derecha",
}


def make_frame(width, height, step, origin=(0.5, 0.5)):
    width, height, step = float(width), float(height), float(step)
    if not all(math.isfinite(v) and v > 0 for v in (width, height, step)):
        raise ValueError("Anchura, altura y paso deben ser positivos y finitos.")
    fx, fy = float(origin[0]), float(origin[1])
    if fx not in (0.0, 0.5, 1.0) or fy not in (0.0, 0.5, 1.0):
        raise ValueError("El origen debe ser uno de los nueve puntos (0, 0.5 o 1 en cada eje).")
    return WorkFrame(width, height, max(1, int(round(width / step))), max(1, int(round(height / step))), fx, fy)



def analyze_vcarve_fabricability(mask, depth_map, frame, tool_angle,
                                  requested_depth, effective_depth,
                                  tip_diameter=0.0, tool_diameter=None):
    """Diagnóstico geométrico compartido por la previsualización y el CAM.

    No modifica la máscara ni el mapa de profundidades: sólo informa sobre
    anchuras, espacios negativos, profundidad utilizable y proximidad al borde.
    """
    target = np.asarray(mask, dtype=bool)
    depth = np.asarray(depth_map, dtype=np.float32)
    if target.shape != depth.shape:
        raise ValueError("La máscara y el mapa Z deben tener las mismas dimensiones.")

    width_map = build_vbit_width_map(depth, tool_angle, tip_diameter, tool_diameter)
    lost_mask = detect_closed_negative_spaces(
        target, depth, frame.spacing, tool_angle, tip_diameter, tool_diameter
    )
    report = fabricability_report(target, depth, width_map, frame.spacing, lost_mask)

    target_bounds = _mask_crop_bounds(target)
    edge_margin_mm = None
    if target_bounds is not None:
        x0, y0, x1, y1 = target_bounds
        edge_margin_mm = float(min(
            x0 * frame.step_x,
            (frame.nx - x1) * frame.step_x,
            y0 * frame.step_y,
            (frame.ny - y1) * frame.step_y,
        ))

    alerts = []
    if not target.any() or not np.any(depth >= 0.05):
        alerts.append("No hay zonas con profundidad suficiente para mecanizar; revisa el umbral, la imagen y la geometría.")
    if float(effective_depth) < float(requested_depth) - 1e-6:
        alerts.append(
            f"La geometría real de la fresa limita la profundidad a {float(effective_depth):.2f} mm "
            f"(solicitada: {float(requested_depth):.2f} mm), por longitud útil o diámetro máximo."
        )
    if lost_mask.any():
        alerts.append("Hay espacios interiores estrechos que podrían cerrarse con esta V-bit.")
    if edge_margin_mm is not None and edge_margin_mm <= frame.step * 1.01:
        alerts.append("Hay elementos demasiado próximos al borde del área de trabajo.")
    if report["min_detail"] > 0 and report["min_detail"] < max(0.3, frame.step):
        alerts.append("La anchura característica de corte es pequeña; conviene revisar los detalles.")

    status = report["status"]
    if status != "NO RECOMENDADO" and alerts:
        status = "REVISAR"
    if not target.any() or not np.any(depth >= 0.05):
        status = "REVISAR"

    return {
        **{key: float(value) for key, value in report.items()
           if isinstance(value, (int, float, np.integer, np.floating))},
        "level": report["level"],
        "status": status,
        "edge_margin_mm": edge_margin_mm,
        "lost_cells": int(np.count_nonzero(lost_mask)),
        "machined_cells": int(np.count_nonzero(depth >= 0.05)),
        "target_cells": int(np.count_nonzero(target)),
        "geometry_alerts": alerts,
    }

def load_gray(input_file):
    """Imagen en escala de grises: orientación EXIF, alfa sobre blanco."""
    im = Image.open(input_file)
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA") or "transparency" in im.info:
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, rgba).convert("RGB")
    else:
        im = im.convert("RGB")
    return ImageOps.grayscale(im)


def _check_threshold(threshold):
    threshold = int(threshold)
    if not 0 <= threshold <= 255:
        raise ValueError("El umbral debe estar entre 0 y 255.")
    return threshold


def _mask_crop_bounds(mask):
    """Bounding box of true mask cells without full-image coordinate arrays."""
    rows = np.flatnonzero(np.any(mask, axis=1))
    if rows.size == 0:
        return None
    cols = np.flatnonzero(np.any(mask, axis=0))
    if cols.size == 0:
        return None
    return (int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1)


def _cropped(im, threshold, invert, crop):
    if not crop:
        return im
    source_mask = np.asarray(im, dtype=np.uint8) < threshold
    if invert:
        source_mask = ~source_mask
    bounds = _mask_crop_bounds(source_mask)
    return im.crop(bounds) if bounds is not None else im


def effective_vcarve_image(input_file, threshold=128, invert=False, crop=True, gray=None):
    """Return the exact source image region used by V-Carve after threshold/invert cropping."""
    threshold = _check_threshold(threshold)
    im = gray if gray is not None else load_gray(input_file)
    return _cropped(im, threshold, bool(invert), bool(crop))


def image_aspect(input_file, threshold=128, invert=False, crop=True, gray=None):
    """(ancho, alto) en píxeles de la imagen efectiva tras EXIF y recorte.

    ``gray`` admite la imagen ya cargada con load_gray (para recalcular al mover el umbral).
    """
    return effective_vcarve_image(input_file, threshold, invert, crop, gray).size


def heightmap_aspect(gray, invert=False, crop_black=False, black_threshold=0):
    """(ancho, alto) efectivo para Z-Depth (recorta márgenes negros si se pide)."""
    if not crop_black:
        return gray.size
    raw = np.asarray(gray, dtype=np.uint8)
    values = (255 - raw) if invert else raw
    bounds = _mask_crop_bounds(values > int(black_threshold))
    if bounds is not None:
        return (bounds[2] - bounds[0], bounds[3] - bounds[1])
    return gray.size


def prepare_mask(input_file, nx, ny, threshold=128, invert=False, keep_ratio=True, crop=True):
    """Máscara binaria (ny, nx) y su vista previa. True = mecanizar (negro).

    El relleno de las bandas vacías nunca se mecaniza, tampoco con la imagen invertida.
    """
    threshold = _check_threshold(threshold)
    nx, ny = int(nx), int(ny)
    im = _cropped(load_gray(input_file), threshold, bool(invert), bool(crop))
    mask = np.zeros((ny, nx), dtype=bool)
    if keep_ratio:
        w, h = im.size
        scale = min(nx / w, ny / h)
        new_w, new_h = min(nx, max(1, round(w * scale))), min(ny, max(1, round(h * scale)))
        sub = np.asarray(im.resize((new_w, new_h), Image.Resampling.BOX), dtype=np.uint8) < threshold
        if invert:
            sub = ~sub
        ox, oy = (nx - new_w) // 2, (ny - new_h) // 2
        mask[oy:oy + new_h, ox:ox + new_w] = sub
    else:
        sub = np.asarray(im.resize((nx, ny), Image.Resampling.BOX), dtype=np.uint8) < threshold
        mask = ~sub if invert else sub
    preview = Image.fromarray(np.where(mask, 0, 255).astype(np.uint8), mode="L")
    return preview, mask


def prepare_image(input_file, n, threshold=128, invert=False, keep_ratio=True, crop=False):
    """Compatibilidad: lienzo cuadrado n×n (ver prepare_mask)."""
    return prepare_mask(input_file, n, n, threshold, invert, keep_ratio, crop)


def compensate_vbit_mask(mask, radius_mm, step_mm):
    """Conservative erosion using the chamfer clearance transform.

    The cutter radius is expanded by 0.72 pixel to account for the raster cell
    footprint and endpoint discretization. This avoids the former quadratic
    kernel-stamping cost on high-resolution images.
    """
    radius_px = float(radius_mm) / float(step_mm)
    if radius_px <= 0:
        radius_px = 0.0
    clearance = conservative_clearance_map(mask)
    safe = np.asarray(mask,dtype=bool) & (clearance >= radius_px + 0.72)
    return safe


def raster_tool_footprint(path_mask, step_mm, tool_angle, depths_by_run=None, fixed_depth=None):
    """Approximate swept footprint of the V-bit around raster tool paths.

    Returns a boolean mask of all cells touched by the cutter. Rasterized as
    circular XY footprints per path run, using the local programmed depth.
    """
    path_mask = np.asarray(path_mask, dtype=bool)
    footprint = np.zeros_like(path_mask)
    tan_half = math.tan(math.radians(float(tool_angle) / 2.0))
    def stamp(row, a, b, depth):
        radius_px = max(0.0, float(depth) * tan_half / float(step_mm))
        r = int(math.ceil(radius_px))
        for dy in range(-r, r+1):
            y = row + dy
            if y < 0 or y >= path_mask.shape[0]:
                continue
            remaining = radius_px*radius_px - dy*dy
            if remaining < 0:
                continue
            dx = int(math.floor(math.sqrt(remaining) + 1e-9))
            x0, x1 = max(0, a-dx), min(path_mask.shape[1], b+dx+1)
            if x0 < x1:
                footprint[y, x0:x1] = True

    vertical_widths = None
    if depths_by_run is None and fixed_depth is None:
        fixed_depth = 0.0
    if depths_by_run is None and fixed_depth is not None:
        for row in np.flatnonzero(path_mask.any(axis=1)):
            for a, b in runs_from_row(np.flatnonzero(path_mask[row])):
                stamp(int(row), a, b, fixed_depth)
    else:
        # Match the adaptive generator's width-based depth approximation.
        vertical_widths = np.zeros(path_mask.shape, dtype=np.float32)
        for col in range(path_mask.shape[1]):
            active = np.flatnonzero(path_mask[:, col])
            if active.size:
                cuts = np.where(np.diff(active) > 1)[0] + 1
                for run in np.split(active, cuts):
                    if run.size:
                        vertical_widths[run, col] = run.size * step_mm
        for row in np.flatnonzero(path_mask.any(axis=1)):
            for a, b in runs_from_row(np.flatnonzero(path_mask[row])):
                w_h = max(step_mm, (b-a+1)*step_mm)
                w_v = float(vertical_widths[row, a:b+1].min())
                depth = min(float(depths_by_run), max(0.03, min(w_h, w_v)/(2*tan_half)))
                stamp(int(row), a, b, depth)
    return footprint

def adaptive_run_depth_map(path_mask, step_mm, depth_max, tool_angle):
    """Return per-path-cell depth map using the current adaptive width heuristic."""
    path_mask = np.asarray(path_mask, dtype=bool)
    depth_map = np.zeros(path_mask.shape, dtype=np.float32)
    tan_half = math.tan(math.radians(float(tool_angle) / 2.0))
    vertical_thickness = np.zeros(path_mask.shape, dtype=np.float32)
    for col in range(path_mask.shape[1]):
        active = np.flatnonzero(path_mask[:, col])
        if active.size:
            cuts = np.where(np.diff(active) > 1)[0] + 1
            for run in np.split(active, cuts):
                if run.size:
                    vertical_thickness[run, col] = run.size * step_mm
    for row in np.flatnonzero(path_mask.any(axis=1)):
        for a, b in runs_from_row(np.flatnonzero(path_mask[row])):
            wh = max(step_mm, (b-a+1)*step_mm)
            wv = float(vertical_thickness[row, a:b+1].min())
            d = min(float(depth_max), max(0.03, min(wh, wv)/(2*tan_half)))
            depth_map[row, a:b+1] = d
    return depth_map


def conservative_clearance_map(target_mask):
    """Lower-bound distance from target pixel centres to outside, in pixels.

    Dependency-free, vectorized two-pass chamfer transform. Diagonal weight
    1.30 is intentionally below sqrt(2); border pixels are treated as outside.
    """
    target = np.asarray(target_mask, dtype=bool)
    h, w = target.shape
    dist = np.where(target, np.float32(1e6), np.float32(0.0))
    if h == 0 or w == 0:
        return dist
    dist[0, :] = 0.0; dist[-1, :] = 0.0
    dist[:, 0] = 0.0; dist[:, -1] = 0.0
    diag = np.float32(1.30)
    idx = np.arange(w, dtype=np.float32)
    # Forward rows: top/diagonals, then left-to-right and right-to-left spread.
    for y in range(1, h):
        row = dist[y]
        prev = dist[y-1]
        row[:] = np.minimum(row, prev + 1.0)
        row[1:] = np.minimum(row[1:], prev[:-1] + diag)
        row[:-1] = np.minimum(row[:-1], prev[1:] + diag)
        row[:] = np.minimum(row, np.minimum.accumulate(row - idx) + idx)
        row[:] = np.minimum(row, np.minimum.accumulate((row[::-1] + idx[::-1]))[::-1] - idx)
    # Backward rows: bottom/diagonals, then right-to-left and left-to-right.
    for y in range(h-2, -1, -1):
        row = dist[y]
        nxt = dist[y+1]
        row[:] = np.minimum(row, nxt + 1.0)
        row[:-1] = np.minimum(row[:-1], nxt[1:] + diag)
        row[1:] = np.minimum(row[1:], nxt[:-1] + diag)
        row[:] = np.minimum(row, np.minimum.accumulate((row[::-1] + idx[::-1]))[::-1] - idx)
        row[:] = np.minimum(row, np.minimum.accumulate(row - idx) + idx)
    return np.where(target, dist, 0.0).astype(np.float32)


def constrain_path_depth_to_target(path_mask, target_mask, step_mm, depth_max, tool_angle,
                                   tip_diameter=0.0, tool_diameter=None, tool_cut_length=None):
    """Distance Field depth, conservatively clamped to target-mask clearance.
    V5 removes row-run/vertical-thickness heuristics from adaptive geometry.
    """
    path = np.asarray(path_mask, dtype=bool)
    target = np.asarray(target_mask, dtype=bool)
    tan_half = math.tan(math.radians(float(tool_angle) / 2.0))
    # V5 replaces the row-run heuristic with the Euclidean Distance Field.
    base = build_vbit_depth_map(path, step_mm, tool_angle, depth_max,
                                tip_diameter=tip_diameter, tool_diameter=tool_diameter,
                                tool_cut_length=tool_cut_length)
    if tan_half <= 0:
        return np.zeros_like(base)
    clearance = conservative_clearance_map(target)
    # Use the smaller physical cell pitch for this pixel-space lower bound.
    # This deliberately underestimates clearance on anisotropic rasters.
    spacing_y, spacing_x = (float(step_mm), float(step_mm)) if np.isscalar(step_mm) else map(float, step_mm)
    safe_mm = np.maximum(0.0, clearance - 0.72) * min(spacing_x, spacing_y)
    safe_depth = np.maximum(0.0, (safe_mm - float(tip_diameter)/2.0) / tan_half)
    if tool_diameter is not None:
        max_tool_depth = max(0.0, (float(tool_diameter)/2.0-float(tip_diameter)/2.0)/tan_half)
        safe_depth = np.minimum(safe_depth, max_tool_depth)
    if tool_cut_length is not None:
        cut_length = float(tool_cut_length)
        if not math.isfinite(cut_length) or cut_length <= 0:
            raise ValueError("La longitud de corte V debe ser positiva y finita.")
        safe_depth = np.minimum(safe_depth, cut_length)
    # Keep a local Z map instead of forcing an entire raster row to the
    # shallowest endpoint. The G-code follows these depths cell-by-cell.
    base[path] = np.minimum(base[path], safe_depth[path])
    base[path & (base < 0.05)] = 0.0  # survives 0.05 mm downward G-code quantization
    return base


def swept_depth_map(path_mask, step_mm, tool_angle, path_depth_map=None, fixed_depth=None):
    """Approximate swept depth from the actual local-Z raster path.

    Adaptive paths are stamped cell-by-cell and between adjacent cells at the
    shallower interpolated depth; unlike the old run-wide maximum, this avoids
    falsely showing a deep cutter envelope along an entire line.
    """
    path_mask = np.asarray(path_mask, dtype=bool)
    out = np.zeros(path_mask.shape, dtype=np.float32)
    tan_half = math.tan(math.radians(float(tool_angle) / 2.0))
    if tan_half <= 0:
        return out
    if path_depth_map is None:
        path_depth_map = np.where(path_mask, float(fixed_depth or 0.0), 0.0)
    h, w = path_mask.shape

    def stamp(row, a, b, depth):
        if depth <= 0:
            return
        a, b = min(a,b), max(a,b)
        radius_px = max(0.0, float(depth) * tan_half / float(step_mm))
        r = int(math.ceil(radius_px))
        for dy in range(-r, r+1):
            yy = row + dy
            if yy < 0 or yy >= h:
                continue
            remain = radius_px*radius_px - dy*dy
            if remain < 0:
                continue
            dx = int(math.floor(math.sqrt(remain) + 1e-9))
            x0, x1 = max(0, a-dx), min(w, b+dx+1)
            if x0 < x1:
                out[yy, x0:x1] = np.maximum(out[yy, x0:x1], float(depth))

    # Quantize downward to 0.05 mm and group equal-depth cells. This keeps the
    # preview responsive while never rounding a safe depth upward.
    quantum = 0.05
    for row in np.flatnonzero(path_mask.any(axis=1)):
        for a,b in runs_from_row(np.flatnonzero(path_mask[row])):
            cols = np.arange(a,b+1)
            depths = np.floor(np.asarray(path_depth_map[row,cols],dtype=np.float32)/quantum)*quantum
            depths = np.maximum(0.0,depths)
            cuts = np.where(np.abs(np.diff(depths)) > 1e-6)[0] + 1
            starts = np.r_[0,cuts]; ends = np.r_[cuts,len(cols)]
            previous_end = None; previous_depth = None
            for st,en in zip(starts,ends):
                group_depth = float(depths[st])
                if group_depth <= 0:
                    previous_end = None; previous_depth = None
                    continue
                first,last = int(cols[st]),int(cols[en-1])
                if previous_end is not None:
                    transition_depth=min(previous_depth,group_depth)
                    stamp(int(row),int(previous_end),first,transition_depth)
                stamp(int(row),first,last,group_depth)
                previous_end,previous_depth=last,group_depth
    return out


def disappearing_negative_spaces(target_mask, tool_depth_map, step_mm, tool_angle):
    """Highlight enclosed/inter-stroke white gaps expected to close from cutter reach."""
    target=np.asarray(target_mask,dtype=bool)
    depth=np.asarray(tool_depth_map,dtype=np.float32)
    red=np.zeros(target.shape,dtype=bool)
    tan_half=math.tan(math.radians(float(tool_angle)/2.0))
    if tan_half<=0:return red
    # Horizontal negative spaces bounded by black image features.
    for row in range(target.shape[0]):
        black=np.flatnonzero(target[row])
        if black.size<2:continue
        for left,right in zip(black[:-1],black[1:]):
            if right-left<=1:continue
            gap=np.arange(left+1,right)
            if np.any(target[row,gap]):continue
            d1=float(depth[row,left]); d2=float(depth[row,right])
            reach=(d1+d2)*tan_half/step_mm
            if (right-left-1) <= reach+0.5:
                red[row,gap]=True
    # Vertical gaps, catches narrow spaces missed by horizontal runs.
    for col in range(target.shape[1]):
        black=np.flatnonzero(target[:,col])
        if black.size<2:continue
        for top,bottom in zip(black[:-1],black[1:]):
            if bottom-top<=1:continue
            gap=np.arange(top+1,bottom)
            if np.any(target[gap,col]):continue
            d1=float(depth[top,col]); d2=float(depth[bottom,col])
            reach=(d1+d2)*tan_half/step_mm
            if (bottom-top-1) <= reach+0.5:
                red[gap,col]=True
    return red

def runs_from_row(active):
    """Devuelve intervalos contiguos de píxeles negros (índices inclusivos)."""
    if active.size == 0:
        return []
    cuts = np.where(np.diff(active) > 1)[0] + 1
    return [(int(run[0]), int(run[-1])) for run in np.split(active, cuts)]


def order_runs_nearest(runs, x_current_mm, half, step, reverse_bias=False, cell_centers=False):
    """Order disjoint row-runs by nearest endpoint using a spatial index.

    This avoids the previous all-pairs O(n²) scan on stippled logos with many
    small islands. Every island is still a separate run, so no cutting segment
    can bridge an empty gap.
    """
    if not runs:
        return []
    from scipy.spatial import cKDTree
    endpoints = []
    for index, (a, b) in enumerate(runs):
        left = -half + (a + (0.5 if cell_centers else 0.0))*step
        right = -half + (b + (0.5 if cell_centers else 1.0))*step
        endpoints.append((left, index, False))
        endpoints.append((right, index, True))
    coords = np.asarray([[item[0], 0.0] for item in endpoints], dtype=np.float64)
    tree = cKDTree(coords)
    visited = [False] * len(runs)
    ordered = []
    current = float(x_current_mm)
    remaining = len(runs)
    k = min(8, len(endpoints))
    while remaining:
        found = None
        query_k = k
        while found is None:
            distances, indices = tree.query([current, 0.0], k=query_k)
            pairs = sorted(zip(np.atleast_1d(distances).tolist(), np.atleast_1d(indices).tolist()))
            available = [item for item in pairs if not visited[endpoints[int(item[1])][1]]]
            if available:
                best_distance = available[0][0]
                tied = [item for item in available if abs(item[0]-best_distance) <= 1e-10]
                # Preserve the raster row's natural direction only as a tie-break.
                found = min(tied, key=lambda item: (
                    endpoints[int(item[1])][2] != bool(reverse_bias),
                    endpoints[int(item[1])][0], endpoints[int(item[1])][1]))
            elif query_k >= len(endpoints):
                break
            else:
                query_k = min(len(endpoints), query_k*2)
        if found is None:
            break
        _distance, endpoint_index = found
        x_start, run_index, reverse = endpoints[int(endpoint_index)]
        a, b = runs[run_index]
        ordered.append((a, b, bool(reverse)))
        visited[run_index] = True
        remaining -= 1
        current = (-half + (a + (0.5 if cell_centers else 0.0))*step if reverse
                   else -half + (b + (0.5 if cell_centers else 1.0))*step)
        k = min(8, len(endpoints))
    return ordered




def vbit_geometry(angle_deg, depth_mm, tool_dia_mm=0.0, tip_dia_mm=0.0,
                  tool_cut_length=None):
    """Return the common truncated-V profile dimensions used by CAM and simulation."""
    from vbit_tool_model import vbit_profile
    angle = float(angle_deg); depth = float(depth_mm)
    dia = float(tool_dia_mm or 0.0); tip_dia = float(tip_dia_mm or 0.0)
    if not (math.isfinite(angle) and 0 < angle < 180):
        raise ValueError("El ángulo debe estar entre 0 y 180 grados.")
    if not (math.isfinite(depth) and depth > 0):
        raise ValueError("La profundidad debe ser positiva.")
    if not math.isfinite(dia) or dia < 0:
        raise ValueError("El diámetro máximo de corte debe ser finito y no negativo.")
    if not math.isfinite(tip_dia) or tip_dia < 0 or (dia > 0 and tip_dia >= dia):
        raise ValueError("El diámetro de punta debe ser menor que el diámetro de corte.")
    tan_half = math.tan(math.radians(angle / 2.0))
    effective_cut_length = depth if tool_cut_length is None else float(tool_cut_length)
    if not math.isfinite(effective_cut_length) or effective_cut_length <= 0:
        raise ValueError("La longitud de corte V debe ser positiva y finita.")
    if dia > 0:
        profile = vbit_profile({"tool_type":"V-bit", "diameter":dia, "angle":angle,
            "tip_diameter":tip_dia, "cut_length":effective_cut_length})
        effective_depth = min(depth, float(profile["cone_height"]))
    else:
        effective_depth = min(depth, effective_cut_length)
    theoretical_width = tip_dia + 2.0 * depth * tan_half
    effective_width = tip_dia + 2.0 * effective_depth * tan_half
    max_depth = ((dia / 2.0 - tip_dia / 2.0) / tan_half) if dia > 0 else None
    max_usable_depth = min(effective_cut_length, max_depth) if max_depth is not None else effective_cut_length
    return {
        "tan_half": tan_half,
        "radius": effective_width / 2.0,
        "width": theoretical_width,
        "effective_width": effective_width,
        "tool_dia": dia if dia > 0 else None,
        "tip_dia": tip_dia,
        "max_depth": max_depth,
        "max_usable_depth": max_usable_depth,
        "cut_length_limit": effective_cut_length,
        "effective_depth": effective_depth,
        "fits": (theoretical_width <= dia + 1e-9) if dia > 0 else None,
    }



def _quantised_depths(safe_depth, quantum=0.05):
    return np.floor(np.maximum(safe_depth, 0.0) / quantum + 1e-9) * quantum


class _RasterEmitter:
    """Emite una pasada V-Carve (celdas con profundidad local) y gestiona subidas/bajadas."""

    def __init__(self, g, frame, q, feed_cut, feed_plunge, z_travel):
        self.g, self.f, self.q = g, frame, q
        self.feed_cut, self.feed_plunge, self.z_travel = feed_cut, feed_plunge, z_travel
        self.down = False
        self.first_done = False
        self.chains = 0

    def run(self, row, cols, linked=False, link_depth=0.0):
        g, f, q = self.g, self.f, self.q
        depths = [float(q[row, c]) for c in cols]
        y = f.row_y(row)
        x_from = f.col_x(cols[0])
        if not linked:
            self.chains += 1
            if self.down:
                g.g0(z=self.z_travel)
                self.down = False
            if not self.first_done:
                # Primera aproximación controlada: XY lento a Z Safe y descenso lento a Z Travel.
                g.g1(FIRST_APPROACH_FEED, x=x_from, y=y)
                g.feed = None
                g.g1(FIRST_APPROACH_FEED, z=self.z_travel)
                self.first_done = True
            else:
                g.g0(x=x_from, y=y)
            g.g1(self.feed_plunge, z=-depths[0])
            self.down = True
        elif depths[0] > link_depth + 1e-9:
            g.g1(self.feed_plunge, z=-depths[0])
        start = 0
        while start < len(cols):
            end = start
            while end + 1 < len(cols) and abs(depths[end + 1] - depths[start]) < 1e-9:
                end += 1
            depth = depths[start]
            if start > 0:
                transition = min(depths[start - 1], depth)
                g.g1(self.feed_cut, x=f.col_x(cols[start]), z=-transition)
                if depth > transition + 1e-9:
                    g.g1(self.feed_plunge, z=-depth)   # descenso vertical en el centro de la celda
            if end > start:
                g.g1(self.feed_cut, x=f.col_x(cols[end]), z=-depth)
            start = end + 1
        return depths[-1]

    def link_row(self, e_col, row_from, row_to, depth_from):
        """Paso en Y sin levantar la herramienta, a la menor de las dos profundidades seguras."""
        depth = min(depth_from, float(self.q[row_to, e_col]))
        self.g.g1(self.feed_cut, y=self.f.row_y(row_to), z=-depth)
        return depth


def _runs_of(idx):
    cuts = np.where(np.diff(idx) > 1)[0] + 1
    return [(int(r[0]), int(r[-1])) for r in np.split(idx, cuts)]


def _emit_islands(em, active, frame, start_xy):
    """Planificador por islas: cada isla se mecaniza completa (en zigzag, enlazando filas
    contiguas sin levantar) y solo entre islas se sube a Z de desplazamiento y se salta con G0."""
    from scipy import ndimage as ndi
    from scipy.spatial import cKDTree
    labels, count = ndi.label(active, structure=np.ones((3, 3), dtype=int))
    comps = []
    for k, sl in enumerate(ndi.find_objects(labels), 1):
        sub = labels[sl] == k
        rows = {}
        for i in range(sub.shape[0]):
            idx = np.flatnonzero(sub[i])
            if idx.size:
                rows[sl[0].start + i] = [[a + sl[1].start, b + sl[1].start] for a, b in _runs_of(idx)]
        comps.append(rows)
    if not comps:
        return
    cand = []
    for ci, rows in enumerate(comps):
        top = min(rows)
        a, b = rows[top][0]
        cand.append((frame.col_x(a), frame.row_y(top), ci, a, b, top))
        cand.append((frame.col_x(b), frame.row_y(top), ci, b, a, top))
    pts = np.array([[c[0], c[1]] for c in cand])
    tree = cKDTree(pts)
    done = [False] * len(comps)
    pos = (float(start_xy[0]), float(start_xy[1]))
    left = len(comps)
    while left:
        k = min(8, len(cand))
        pick = None
        while pick is None:
            dist, ind = tree.query(pos, k=k)
            for j in np.atleast_1d(ind):
                if not done[cand[int(j)][2]]:
                    pick = cand[int(j)]
                    break
            if pick is None:
                if k >= len(cand):
                    break
                k = min(len(cand), k * 2)
        if pick is None:
            break
        _x, _y, ci, entry_col, far_col, top = pick
        done[ci] = True
        left -= 1
        pos = _cut_component(em, comps[ci], frame, entry_col, far_col, top)


def _cut_component(em, rows, frame, entry_col, far_col, top):
    first = rows[top].pop(0)
    d = 1 if entry_col == first[0] else -1
    if first[0] == first[1]:
        d = 1
    row, run = top, first
    chain_new, link_depth = True, 0.0
    while True:
        a, b = run
        cols = list(range(a, b + 1)) if d == 1 else list(range(b, a - 1, -1))
        last_depth = em.run(row, cols, linked=not chain_new, link_depth=link_depth)
        e = cols[-1]
        nxt = None
        for rr in (row + 1, row - 1):
            for ru in rows.get(rr, ()):
                if ru[0] <= e <= ru[1]:
                    nxt = (rr, ru)
                    break
            if nxt:
                break
        if nxt:
            rr, ru = nxt
            if d == 1:
                new_run, rest = [ru[0], e], ([e + 1, ru[1]] if e < ru[1] else None)
            else:
                new_run, rest = [e, ru[1]], ([ru[0], e - 1] if e > ru[0] else None)
            lst = rows[rr]
            at = lst.index(ru)
            if rest is None:
                lst.pop(at)
            else:
                lst[at] = rest
            link_depth = em.link_row(e, row, rr, last_depth)
            d = -d
            row, run, chain_new = rr, new_run, False
            continue
        # sin enlace directo: siguiente tramo pendiente de la misma isla más cercano
        cx, cy = frame.col_x(e), frame.row_y(row)
        best = None
        for rr, lst in rows.items():
            y = frame.row_y(rr)
            for ru in lst:
                for end_col, other in ((ru[0], ru[1]), (ru[1], ru[0])):
                    dist = (frame.col_x(end_col) - cx) ** 2 + (y - cy) ** 2
                    if best is None or dist < best[0]:
                        best = (dist, rr, ru, end_col)
        if best is None:
            return (cx, cy)
        _dist, rr, ru, end_col = best
        rows[rr].remove(ru)
        d = 1 if end_col == ru[0] else -1
        if ru[0] == ru[1]:
            d = 1
        row, run, chain_new = rr, ru, True


def _emit_rows(em, active, frame, current_x=None):
    """Planificador V8.4 (barrido por filas con islas por fila). Se conserva para comparar."""
    runs_by_row = {}
    for r in range(active.shape[0]):
        idx = np.flatnonzero(active[r])
        if idx.size:
            runs_by_row[r] = runs_from_row(idx)
    half = -frame.xmin
    for row, runs in runs_by_row.items():
        ordered = order_runs_nearest(runs, 0.0 if current_x is None else current_x, half, frame.step_x,
                                     reverse_bias=(row % 2 != 0), cell_centers=True)
        for c_start, c_end, reverse in ordered:
            cols = list(range(c_end, c_start - 1, -1)) if reverse else list(range(c_start, c_end + 1))
            em.run(row, cols)
            current_x = frame.col_x(cols[-1])


def _zhang_suen_skeleton(mask):
    """Adelgaza una máscara binaria hasta su eje medio de un píxel (Zhang-Suen)."""
    image = np.asarray(mask, dtype=bool).copy()
    if image.ndim != 2:
        raise ValueError("El contorneado central necesita una máscara 2D.")
    if not image.any():
        return image
    changed = True
    while changed:
        changed = False
        for second_pass in (False, True):
            p = np.pad(image, 1, mode="constant", constant_values=False)
            p2 = p[:-2, 1:-1]
            p3 = p[:-2, 2:]
            p4 = p[1:-1, 2:]
            p5 = p[2:, 2:]
            p6 = p[2:, 1:-1]
            p7 = p[2:, :-2]
            p8 = p[1:-1, :-2]
            p9 = p[:-2, :-2]
            neighbours = (p2, p3, p4, p5, p6, p7, p8, p9)
            count = sum(n.astype(np.uint8) for n in neighbours)
            ring = (p2, p3, p4, p5, p6, p7, p8, p9, p2)
            transitions = np.zeros(image.shape, dtype=np.uint8)
            for before, after in zip(ring[:-1], ring[1:]):
                transitions += (~before & after).astype(np.uint8)
            common = image & (count >= 2) & (count <= 6) & (transitions == 1)
            if second_pass:
                removable = common & ~(p2 & p4 & p8) & ~(p2 & p6 & p8)
            else:
                removable = common & ~(p2 & p4 & p6) & ~(p4 & p6 & p8)
            if removable.any():
                image[removable] = False
                changed = True
    return image


def _trace_centerline_paths(skeleton):
    """Convierte el esqueleto 8-conexo en trazados ordenados, incluidos los bucles."""
    skeleton_mask = np.asarray(skeleton, dtype=bool)
    point_count = int(np.count_nonzero(skeleton_mask))
    if point_count == 0:
        return []
    # Comprueba el límite antes de materializar argwhere y la lista de tuplas:
    # un esqueleto denso puede ser mucho mayor que el grafo Python permitido.
    if point_count > 100_000:
        raise ValueError(
            "El esqueleto contiene más de 100.000 puntos. Aumenta el paso raster o reduce la resolución."
        )
    points = [tuple(map(int, point)) for point in np.argwhere(skeleton_mask)]
    nodes = set(points)
    adjacency = {}
    for row, col in points:
        neighbours = []
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr == 0 and dc == 0:
                    continue
                candidate = (row + dr, col + dc)
                if candidate not in nodes:
                    continue
                # Evita diagonales redundantes cuando ya existe un enlace
                # ortogonal: sin esto, las esquinas generan falsos cruces y ramas.
                if dr and dc and ((row + dr, col) in nodes or (row, col + dc) in nodes):
                    continue
                neighbours.append(candidate)
        adjacency[(row, col)] = neighbours


    visited_edges = set()
    paths = []

    def edge_key(a, b):
        return (a, b) if a < b else (b, a)

    def trace(start, neighbour):
        path = [start]
        previous, current = start, neighbour
        visited_edges.add(edge_key(previous, current))
        path.append(current)
        while len(adjacency[current]) == 2:
            candidates = [p for p in adjacency[current] if p != previous]
            if not candidates:
                break
            nxt = candidates[0]
            key = edge_key(current, nxt)
            if key in visited_edges:
                break
            visited_edges.add(key)
            previous, current = current, nxt
            path.append(current)
            if current == start:
                break
        return path

    # Primero, ramificaciones y extremos: así se dividen explícitamente las uniones.
    for point in points:
        if len(adjacency[point]) == 2:
            continue
        for neighbour in adjacency[point]:
            key = edge_key(point, neighbour)
            if key not in visited_edges:
                path = trace(point, neighbour)
                if len(path) >= 2:
                    paths.append(path)

    # Segundo, componentes cerradas sin extremos.
    for point in points:
        for neighbour in adjacency[point]:
            key = edge_key(point, neighbour)
            if key not in visited_edges:
                path = trace(point, neighbour)
                if len(path) >= 2:
                    paths.append(path)
    return paths








def _join_centerline_paths(paths, straightness=-0.35):
    """Continúa los trazos a través de cruces emparejando tangentes opuestas.

    En una intersección no une todas las ramas: empareja los dos segmentos
    cuya dirección produce la continuación más recta, dejando las ramas
    laterales como recorridos independientes.
    """
    endpoints = {}
    for index, path in enumerate(paths):
        if len(path) < 2:
            continue
        for side, node, neighbour in (
            (0, tuple(path[0]), tuple(path[1])),
            (1, tuple(path[-1]), tuple(path[-2])),
        ):
            dr, dc = neighbour[0] - node[0], neighbour[1] - node[1]
            length = math.hypot(dr, dc) or 1.0
            endpoints.setdefault(node, []).append(
                ((index, side), (dr / length, dc / length))
            )

    links = {}
    for node, entries in endpoints.items():
        if len(entries) < 2:
            continue
        remaining = list(entries)
        while len(remaining) >= 2:
            best = None
            for i in range(len(remaining)):
                for j in range(i + 1, len(remaining)):
                    a, va = remaining[i]
                    b, vb = remaining[j]
                    score = va[0] * vb[0] + va[1] * vb[1]
                    if best is None or score < best[0]:
                        best = (score, i, j, a, b)
            score, i, j, a, b = best
            if score > straightness:
                break
            links[a] = b
            links[b] = a
            remaining.pop(j)
            remaining.pop(i)

    used = set()
    merged = []

    def walk(start):
        current = start
        result = []
        while current is not None:
            index, entry_side = current
            if index in used:
                break
            used.add(index)
            segment = list(paths[index])
            if entry_side == 1:
                segment.reverse()
            if result and result[-1] == segment[0]:
                result.extend(segment[1:])
            else:
                result.extend(segment)
            exit_side = 1 - entry_side
            current = links.get((index, exit_side))
        if len(result) >= 2:
            merged.append(result)

    # Primero recorridos que empiezan en extremos sin pareja.
    for index, path in enumerate(paths):
        if index in used:
            continue
        for side in (0, 1):
            if (index, side) not in links:
                walk((index, side))
                break
    # Después componentes cerradas formadas solo por segmentos emparejados.
    for index in range(len(paths)):
        if index not in used:
            walk((index, 0))
    return merged

def _smooth_centerline_segment(path, mask, clearance, smoothing_px=0.65):
    """Suaviza un tramo sin alterar sus extremos."""
    from scipy import ndimage
    from scipy.interpolate import splprep, splev

    source = np.asarray(path, dtype=float)
    if len(source) < 4:
        radii = ndimage.map_coordinates(
            clearance, [source[:, 0], source[:, 1]], order=1, mode="nearest"
        )
        return [(float(p[0]), float(p[1]), float(r)) for p, r in zip(source, radii)]

    delta = np.diff(source, axis=0)
    segment_lengths = np.hypot(delta[:, 0], delta[:, 1])
    keep = np.concatenate(([True], segment_lengths > 1e-5))
    source = source[keep]
    if len(source) < 4:
        return [(float(r), float(c), float(clearance[int(round(r)), int(round(c))]))
                for r, c in source]

    distances = np.concatenate(([0.0], np.cumsum(np.hypot(
        np.diff(source[:, 0]), np.diff(source[:, 1])
    ))))
    total = float(distances[-1])
    if total < 3.0:
        coords = source
    else:
        count = max(len(source), int(math.ceil(total / 0.8)) + 1)
        u = np.linspace(0.0, 1.0, count)
        coords = source
        for sigma in (float(smoothing_px), 0.40, 0.20, 0.0):
            if sigma <= 0:
                candidate = np.column_stack((
                    np.interp(u, distances / total, source[:, 0]),
                    np.interp(u, distances / total, source[:, 1]),
                ))
            else:
                try:
                    spline, _ = splprep(
                        [source[:, 0], source[:, 1]],
                        u=distances / total, s=len(source) * sigma * sigma,
                        k=3, per=False,
                    )
                    row, col = splev(u, spline)
                    candidate = np.column_stack((row, col))
                except (TypeError, ValueError):
                    continue
            rr = np.clip(np.rint(candidate[:, 0]).astype(int), 0, mask.shape[0]-1)
            cc = np.clip(np.rint(candidate[:, 1]).astype(int), 0, mask.shape[1]-1)
            if np.all(mask[rr, cc]):
                coords = candidate
                break

    # Los extremos se conservan exactamente: así los segmentos pueden
    # recomponerse sin desplazar el vértice que se quiere proteger.
    coords[0] = source[0]
    coords[-1] = source[-1]
    radii = ndimage.map_coordinates(
        clearance, [coords[:, 0], coords[:, 1]], order=1, mode="nearest"
    )
    return [(float(p[0]), float(p[1]), float(r)) for p, r in zip(coords, radii)]


def _centerline_corner_indices(path, lookahead=3, min_turn_degrees=42.0):
    """Detecta vértices persistentes y centra la detección en el giro máximo."""
    points = np.asarray(path, dtype=float)
    if len(points) < 2 * int(lookahead) + 1:
        return []
    window = max(2, int(lookahead))
    threshold = math.cos(math.radians(float(min_turn_degrees)))
    candidates = []
    for index in range(window, len(points) - window):
        incoming = points[index] - points[index - window]
        outgoing = points[index + window] - points[index]
        norm_in = float(np.linalg.norm(incoming))
        norm_out = float(np.linalg.norm(outgoing))
        if norm_in < window * 0.65 or norm_out < window * 0.65:
            continue
        cosine = float(np.dot(incoming, outgoing) / (norm_in * norm_out))
        if cosine < threshold:
            candidates.append((index, cosine))

    # Un mismo vértice puede activar el umbral en varios píxeles vecinos.
    # Agrupamos esos candidatos y conservamos el punto con el giro más fuerte,
    # evitando fijar el inicio de la curva de aproximación en vez de la esquina.
    clusters = []
    cluster_gap = max(1, window // 2)
    for candidate in candidates:
        if clusters and candidate[0] - clusters[-1][-1][0] <= cluster_gap:
            clusters[-1].append(candidate)
        else:
            clusters.append([candidate])

    corners = []
    for cluster in clusters:
        index, _ = min(cluster, key=lambda item: item[1])
        if not corners or index - corners[-1] >= window * 2:
            corners.append(index)
    return corners

def _smooth_centerline_path(path, mask, clearance, smoothing_px=0.65,
                            preserve_corners=True, corner_lookahead=3,
                            corner_angle_degrees=42.0):
    """Suaviza curvas, pero separa los tramos en vértices para no redondearlos.

    Las esquinas detectadas se mantienen como puntos exactos y actúan como
    extremos comunes de dos splines. Cada curva se valida contra la máscara
    original; si sale del trazo se reduce el suavizado o se conserva el tramo.
    Devuelve coordenadas (fila, columna, semiancho físico en mm).
    """
    source = np.asarray(path, dtype=float)
    if len(source) < 2:
        return _smooth_centerline_segment(source, mask, clearance, smoothing_px)
    corners = (_centerline_corner_indices(
        source, lookahead=corner_lookahead,
        min_turn_degrees=corner_angle_degrees
    ) if preserve_corners else [])
    boundaries = [0] + corners + [len(source) - 1]
    if len(boundaries) == 2:
        return _smooth_centerline_segment(source, mask, clearance, smoothing_px)

    output = []
    for start, end in zip(boundaries[:-1], boundaries[1:]):
        if end <= start:
            continue
        segment = _smooth_centerline_segment(
            source[start:end + 1], mask, clearance, smoothing_px
        )
        if output and segment and np.allclose(output[-1][:2], segment[0][:2], atol=1e-8):
            segment = segment[1:]
        output.extend(segment)
    return output

def _centerline_paths_from_image(input_file, frame, threshold, invert, crop,
                                 tool_angle, tool_tip_diameter, max_depth):
    """Extrae el eje central a resolución nativa y lo convierte a coordenadas CAM.

    No reduce la imagen a la rejilla del raster: así sobreviven trazos finos,
    curvas y separaciones que desaparecerían con pasos de mecanizado grandes.
    """
    from scipy import ndimage

    source = _cropped(load_gray(input_file), _check_threshold(threshold), bool(invert), bool(crop))
    raw = np.asarray(source, dtype=np.uint8)
    mask = raw >= int(threshold) if invert else raw < int(threshold)
    if not mask.any():
        raise ValueError("La imagen no contiene trazos para el contorneado central.")
    skeleton = _zhang_suen_skeleton(mask)
    paths = _join_centerline_paths(_trace_centerline_paths(skeleton))
    if not paths:
        raise ValueError("No se han podido extraer líneas centrales. Prueba otro umbral.")
    h, w = mask.shape
    if sum(len(path) for path in paths) > 200_000:
        raise ValueError("El dibujo contiene demasiados puntos centrales. Simplifica la imagen.")
    # Distancia física desde el eje hasta el borde del trazo. La profundidad
    # de la V-bit se limita para que su cono no salga de la línea original.
    sx, sy = frame.width / w, frame.height / h
    clearance = ndimage.distance_transform_edt(mask, sampling=(sy, sx))
    tan_half = math.tan(math.radians(float(tool_angle) / 2.0))
    tip_radius = max(0.0, float(tool_tip_diameter)) * 0.5
    # The EDT measures centre-to-centre distance. For a smoothed point,
    # use the nearest source-pixel centre as a conservative reference, subtract
    # the point offset and the half diagonal of an outside pixel cell. This
    # avoids bilinear EDT interpolation overestimating the cutter clearance.
    half_pixel_diagonal = 0.5 * math.hypot(sx, sy)
    output = []
    for path in paths:
        world = []

        def flush_segment():
            nonlocal world
            if len(world) >= 2:
                output.append(_simplify_centerline_world(world, tool_angle=tool_angle))
            world = []

        # La spline elimina el aspecto dentado del esqueleto por píxeles.
        # Cada punto suavizado se valida contra la máscara; nunca se mecaniza
        # una curva que salga del trazo fuente.
        smooth_path = _smooth_centerline_path(path, mask, clearance)
        for row, col, radius in smooth_path:
            nearest_row = int(np.clip(np.rint(row), 0, h - 1))
            nearest_col = int(np.clip(np.rint(col), 0, w - 1))
            point_offset = math.hypot(
                (float(row) - nearest_row) * sy,
                (float(col) - nearest_col) * sx,
            )
            clearance_lower_bound = max(
                0.0,
                float(clearance[nearest_row, nearest_col])
                - point_offset - half_pixel_diagonal,
            )
            safe_radius = min(max(0.0, float(radius)), clearance_lower_bound)
            depth = min(float(max_depth), max(0.0, (safe_radius - tip_radius) / max(tan_half, 1e-9)))
            if depth < 0.03:
                # Never bridge a region that cannot accommodate the cutter.
                flush_segment()
                continue
            x = frame.xmin + (float(col) + 0.5) * sx
            y = frame.ymax - (float(row) + 0.5) * sy
            world.append((x, y, depth))
        flush_segment()
    if not output:
        raise ValueError(
            "Los trazos son demasiado finos para la punta y el tamaño de fresa seleccionados. "
            "Aumenta el tamaño del dibujo o utiliza una punta más pequeña."
        )
    return _order_centerline_paths(output), (w, h), int(skeleton.sum())




def _centerline_uncovered_mask(paths, target_mask, frame, tool_angle, tool_tip_diameter):
    """Return target cells not fully covered by the real, continuous V-bit sweep.

    Path samples retain their physical XY positions instead of being snapped to
    CAM-cell centres. A cell is considered cleared only when the cutter envelope
    covers its complete footprint, with a conservative allowance for sampling.
    """
    from scipy.spatial import cKDTree

    target = np.asarray(target_mask, dtype=bool)
    residual = np.zeros_like(target)
    if not target.any() or not paths:
        return target.copy()

    sy, sx = float(frame.step_y), float(frame.step_x)
    tan_half = math.tan(math.radians(float(tool_angle) * 0.5))
    tip_radius = max(0.0, float(tool_tip_diameter)) * 0.5
    total_length = 0.0
    for path in paths:
        points = np.asarray(path, dtype=np.float64)
        if len(points) >= 2:
            total_length += float(np.hypot(
                np.diff(points[:, 0]), np.diff(points[:, 1])
            ).sum())

    # Sub-cell spacing keeps the continuous sweep accurate while bounding the
    # spatial index on unusually dense native-resolution artwork.
    sample_spacing = max(0.025, min(sx, sy) * 0.25, total_length / 300_000.0)
    sample_xy = []
    sample_radii = []
    for path in paths:
        points = np.asarray(path, dtype=np.float64)
        if len(points) < 2:
            continue
        for start, end in zip(points[:-1], points[1:]):
            length = math.hypot(float(end[0] - start[0]), float(end[1] - start[1]))
            count = max(1, int(math.ceil(length / sample_spacing)))
            for index in range(count + 1):
                fraction = index / count
                x = float(start[0] + (end[0] - start[0]) * fraction)
                y = float(start[1] + (end[1] - start[1]) * fraction)
                depth = max(0.0, float(start[2] + (end[2] - start[2]) * fraction))
                row, col = frame.cell_of(x, y)
                if (0 <= row < target.shape[0] and 0 <= col < target.shape[1]
                        and target[row, col]):
                    sample_xy.append((x, y))
                    sample_radii.append(tip_radius + depth * tan_half)

    if not sample_xy:
        return target.copy()

    tree = cKDTree(np.asarray(sample_xy, dtype=np.float64))
    radii = np.asarray(sample_radii, dtype=np.float32)
    target_indices = np.flatnonzero(target)
    flat_residual = residual.ravel()
    sample_xy_array = np.asarray(sample_xy, dtype=np.float64)
    sample_uncertainty = sample_spacing * 0.5
    target_width = target.shape[1]

    # Query in bounded batches: full-resolution CAM masks can contain millions
    # of cells, and the coverage check must not allocate a second full XY mesh.
    batch_size = 65_536
    for offset in range(0, target_indices.size, batch_size):
        indices = target_indices[offset:offset + batch_size]
        rows = indices // target_width
        cols = indices - rows * target_width
        query_xy = np.column_stack((
            frame.xmin + (cols.astype(np.float64) + 0.5) * sx,
            frame.ymax - (rows.astype(np.float64) + 0.5) * sy,
        ))
        _distances, nearest = tree.query(query_xy, k=1)
        nearest = np.asarray(nearest, dtype=np.intp)
        nearest_xy = sample_xy_array[nearest]
        nearest_radii = radii[nearest]
        # Maximum distance from the nearest cutter sample to any corner of
        # this rectangular CAM cell (not merely to its centre).
        corner_dx = np.abs(query_xy[:, 0] - nearest_xy[:, 0]) + 0.5 * sx
        corner_dy = np.abs(query_xy[:, 1] - nearest_xy[:, 1]) + 0.5 * sy
        farthest_corner = np.hypot(corner_dx, corner_dy)
        fully_covered = farthest_corner + sample_uncertainty <= nearest_radii + 1e-6
        flat_residual[indices] = ~fully_covered

    return residual


def _classify_centerline_residual_mask(residual_mask, target_mask, frame,
                                         tool_angle, tool_tip_diameter,
                                         min_depth=0.03, max_depth=None):
    """Split residual components by whether a safe continuous cleanup axis exists.

    A connected residual component is a cleanup candidate when it contains at
    least two connected CAM cells whose conservative residual and target
    clearances can accommodate the minimum generated cut depth. Components
    without such an axis are kept visible but flagged for review with the
    current tool/settings instead of being presented as automatically clearable.
    """
    from scipy import ndimage

    residual = np.asarray(residual_mask, dtype=bool)
    target = np.asarray(target_mask, dtype=bool)
    if residual.shape != target.shape:
        raise ValueError("La máscara residual y la máscara objetivo deben tener la misma forma.")
    empty = np.zeros_like(residual, dtype=bool)
    if not residual.any():
        return empty, empty.copy(), 0, 0

    sy, sx = float(frame.step_y), float(frame.step_x)
    half_cell_diagonal = 0.5 * math.hypot(sx, sy)
    safety_margin = 0.05
    tan_half = math.tan(math.radians(float(tool_angle) * 0.5))
    tip_radius = max(0.0, float(tool_tip_diameter)) * 0.5
    minimum_radius = tip_radius + max(0.0, float(min_depth)) * tan_half
    required_clearance = minimum_radius + half_cell_diagonal + safety_margin

    component_labels, component_count = ndimage.label(
        residual, structure=np.ones((3, 3), dtype=np.uint8)
    )
    # The cleanup path generator skips segments shallower than 0.03 mm. If the
    # effective CAM depth cannot reach that threshold, no component can receive
    # an automatic cleanup pass with the current settings.
    if max_depth is not None and float(max_depth) < float(min_depth):
        return empty, residual.copy(), 0, int(component_count)

    # Reuse one float64 distance buffer for both EDT calculations. Keeping
    # two full-resolution distance fields alive at once is expensive on large
    # CAM masks; the boolean candidate mask is enough to retain the first test.
    distance_buffer = np.empty(residual.shape, dtype=np.float64)
    ndimage.distance_transform_edt(
        residual, sampling=(sy, sx), distances=distance_buffer
    )
    safe_centres = residual & (distance_buffer >= required_clearance)
    ndimage.distance_transform_edt(
        target, sampling=(sy, sx), distances=distance_buffer
    )
    safe_centres &= target & (distance_buffer >= required_clearance)
    del distance_buffer

    centre_labels, centre_count = ndimage.label(
        safe_centres, structure=np.ones((3, 3), dtype=np.uint8)
    )
    centre_sizes = np.bincount(centre_labels.ravel(), minlength=centre_count + 1)
    viable_centres = centre_sizes >= 2
    viable_centres[0] = False
    viable_parent_labels = np.unique(
        component_labels[viable_centres[centre_labels]]
    )
    viable_parent_labels = viable_parent_labels[viable_parent_labels > 0]

    if viable_parent_labels.size:
        viable_lookup = np.zeros(component_count + 1, dtype=bool)
        viable_lookup[viable_parent_labels] = True
        machinable = residual & viable_lookup[component_labels]
    else:
        machinable = empty
    too_narrow = residual & ~machinable
    machinable_components = int(viable_parent_labels.size)
    too_narrow_components = int(max(0, component_count - machinable_components))
    return machinable, too_narrow, machinable_components, too_narrow_components


def _centerline_residual_paths(paths, target_mask, frame, tool_angle, tool_tip_diameter, max_depth):
    """Find uncut target cells and generate safe centreline cleanup passes.

    Coverage is checked against continuous XY samples and complete CAM-cell
    footprints. Cleanup skeletons remain bounded by the original target mask
    and the real V-bit clearance.
    """
    from scipy import ndimage

    target = np.asarray(target_mask, dtype=bool)
    if not target.any():
        return [], 0, 0, np.zeros_like(target, dtype=bool)
    if not paths:
        uncovered = target.copy()
        return [], int(uncovered.sum()), 0, uncovered
    sy, sx = float(frame.step_y), float(frame.step_x)
    tan_half = math.tan(math.radians(float(tool_angle) * 0.5))
    tip_radius = max(0.0, float(tool_tip_diameter)) * 0.5
    residual = _centerline_uncovered_mask(
        paths, target, frame, tool_angle, tool_tip_diameter
    )
    residual_pixels = int(residual.sum())
    # Preserve the unfiltered mask for diagnostics; tiny components may be
    # ignored by the skeleton generator but should remain visible as possible
    # machining leftovers in the preview.
    uncovered_mask = residual.copy()
    if residual_pixels < 2:
        return [], residual_pixels, 0, uncovered_mask

    labels, component_count = ndimage.label(residual, structure=np.ones((3, 3), dtype=np.uint8))
    if component_count:
        sizes = np.bincount(labels.ravel())
        # Keep two-cell islands: the previous four-cell noise filter could
        # silently discard small but physically real pockets of uncut stock.
        keep = sizes >= 2
        keep[0] = False
        residual &= keep[labels]
    if not residual.any():
        return [], residual_pixels, 0, uncovered_mask

    skeleton = _zhang_suen_skeleton(residual)
    pixel_paths = _join_centerline_paths(_trace_centerline_paths(skeleton))
    if not pixel_paths:
        return [], residual_pixels, int(skeleton.sum()), uncovered_mask

    clearance = ndimage.distance_transform_edt(target, sampling=(sy, sx))
    half_pixel_diagonal = 0.5 * math.hypot(sx, sy)
    # Reserve a small additional physical margin for the NC's 0.001 mm
    # coordinate/Z formatting and for interpolation between smoothed samples.
    clearance_safety_margin = 0.05
    output = []
    for path in pixel_paths:
        world = []

        def flush_segment():
            nonlocal world
            if len(world) >= 2:
                output.append(_simplify_centerline_world(world, tool_angle=tool_angle))
            world = []

        smooth_path = _smooth_centerline_path(path, residual, clearance)
        for row, col, radius in smooth_path:
            nearest_row = int(np.clip(np.rint(row), 0, target.shape[0] - 1))
            nearest_col = int(np.clip(np.rint(col), 0, target.shape[1] - 1))
            point_offset = math.hypot(
                (float(row) - nearest_row) * sy,
                (float(col) - nearest_col) * sx,
            )
            safe_radius = min(
                max(0.0, float(radius)),
                max(0.0, float(clearance[nearest_row, nearest_col])
                    - point_offset - half_pixel_diagonal - clearance_safety_margin),
            )
            depth = min(
                float(max_depth),
                max(0.0, (safe_radius - tip_radius) / max(tan_half, 1e-9)),
            )
            if depth < 0.03:
                flush_segment()
                continue
            x = frame.xmin + (float(col) + 0.5) * sx
            y = frame.ymax - (float(row) + 0.5) * sy
            world.append((x, y, depth))
        flush_segment()

    return _order_centerline_paths(output), residual_pixels, int(skeleton.sum()), uncovered_mask




def _centerline_residual_sweep_paths(
    residual_mask, target_mask, frame, tool_angle, tool_tip_diameter,
    max_depth, max_paths=MAX_CENTERLINE_SWEEP_PATHS,
    max_points=MAX_CENTERLINE_SWEEP_POINTS, lane_phase=0,
    target_clearance_map=None,
):
    """Generate bounded local lane passes for broad residual centreline pockets.

    This complements medial-axis cleanup: each lane follows contiguous
    residual CAM cells, and its V-bit depth is clamped by the original target
    mask. The caller must validate the continuous tool sweep before accepting
    any generated path into the NC program.
    """
    from scipy import ndimage

    target = np.asarray(target_mask, dtype=bool)
    residual_input = np.asarray(residual_mask, dtype=bool)
    if residual_input.shape != target.shape:
        raise ValueError("La máscara residual y la máscara objetivo deben tener la misma forma.")
    residual = residual_input & target
    if not residual.any():
        return [], False

    depth_limit = float(max_depth)
    angle = float(tool_angle)
    tip_diameter = float(tool_tip_diameter)
    path_limit = int(max_paths)
    point_limit = int(max_points)
    if (not math.isfinite(depth_limit) or depth_limit < 0.03
            or not math.isfinite(angle) or not 0.0 < angle < 180.0
            or not math.isfinite(tip_diameter) or tip_diameter < 0.0
            or path_limit <= 0 or point_limit < 2):
        return [], False

    tan_half = math.tan(math.radians(angle * 0.5))
    if tan_half <= 1e-9:
        return [], False

    sy, sx = float(frame.step_y), float(frame.step_x)
    if not math.isfinite(sy) or not math.isfinite(sx) or sy <= 0.0 or sx <= 0.0:
        return [], False
    tip_radius = tip_diameter * 0.5
    half_cell_diagonal = 0.5 * math.hypot(sx, sy)
    if target_clearance_map is None:
        target_clearance = ndimage.distance_transform_edt(target, sampling=(sy, sx))
    else:
        target_clearance = np.asarray(target_clearance_map, dtype=np.float64)
        if target_clearance.shape != target.shape:
            raise ValueError("El mapa de holgura y la máscara objetivo deben tener la misma forma.")

    labels, component_count = ndimage.label(
        residual, structure=np.ones((3, 3), dtype=np.uint8)
    )
    if component_count == 0:
        return [], False
    if component_count > 25_000:
        return [], True
    component_slices = ndimage.find_objects(labels)
    # Calculate each component's minimum physically reachable depth once.
    # Using the requested maximum depth here would space lanes according to a
    # cutter diameter that shallow edge segments may never actually attain.
    component_min_clearances = ndimage.minimum(
        target_clearance, labels,
        index=np.arange(1, component_count + 1, dtype=np.int32),
    )
    output = []
    total_points = 0
    truncated = False

    def append_path(path):
        nonlocal total_points, truncated
        if len(path) < 2:
            return
        if len(output) >= path_limit or total_points + 2 > point_limit:
            truncated = True
            return

        # A local lane is straight by construction: all XY samples share
        # their cross-axis coordinate. Keep its shallowest safe depth and emit
        # only its endpoints. This preserves the exact swept segment while
        # greatly reducing NC points and allowing sub-pixel lane placement.
        lane_depth = min(float(point[2]) for point in path)
        first, last = path[0], path[-1]
        output.append([
            (float(first[0]), float(first[1]), lane_depth),
            (float(last[0]), float(last[1]), lane_depth),
        ])
        total_points += 2
        if len(output) >= path_limit or total_points >= point_limit:
            truncated = True

    for component_id, bounds in enumerate(component_slices, start=1):
        if bounds is None or truncated:
            break
        row_slice, col_slice = bounds
        row_start, row_stop = int(row_slice.start), int(row_slice.stop)
        col_start, col_stop = int(col_slice.start), int(col_slice.stop)
        height_mm = (row_stop - row_start) * sy
        width_mm = (col_stop - col_start) * sx
        horizontal_lanes = width_mm >= height_mm

        cross_step = sy if horizontal_lanes else sx
        component_clearance = float(component_min_clearances[component_id - 1])
        component_safe_radius = max(
            0.0, component_clearance - half_cell_diagonal - 0.05
        )
        component_safe_depth = min(
            depth_limit,
            max(0.0, (component_safe_radius - tip_radius) / tan_half),
        )
        # Every emitted lane is flattened to at least 0.03 mm. Derive the
        # component spacing from that shallowest reachable depth, not from
        # the requested maximum depth, so broad-angle tools do not leave
        # avoidable strips between lanes near narrow residual boundaries.
        component_safe_depth = max(0.03, component_safe_depth)
        component_radius = tip_radius + component_safe_depth * tan_half
        component_lane_pitch = max(0.05, 0.8 * 2.0 * component_radius)
        stride = max(1, int(math.floor(component_lane_pitch / cross_step)))
        cross_count = ((row_stop - row_start) if horizontal_lanes
                       else (col_stop - col_start))
        phase = int(lane_phase) % stride
        lane_offsets = range(phase, cross_count, stride)

        def process_lane(lane_offset, lane_position_mm=None, cross_error_mm=0.0):
            nonlocal truncated
            if lane_position_mm is None:
                lane_position_mm = lane_offset * cross_step
            if horizontal_lanes:
                row = row_start + lane_offset
                indices = np.flatnonzero(
                    labels[row, col_start:col_stop] == component_id
                ) + col_start
            else:
                col = col_start + lane_offset
                indices = np.flatnonzero(
                    labels[row_start:row_stop, col] == component_id
                ) + row_start
            if indices.size < 2:
                return

            split_points = np.where(np.diff(indices) > 1)[0] + 1
            for run in np.split(indices, split_points):
                if run.size < 2 or truncated:
                    continue
                path = []
                for index in run:
                    if horizontal_lanes:
                        row, col = row_start + lane_offset, int(index)
                    else:
                        row, col = int(index), col_start + lane_offset

                    # A sub-pixel lane is offset from the sampled raster row
                    # or column. Subtract that offset as well as the cell
                    # diagonal so the V-bit envelope remains inside the
                    # original target mask at the actual XY coordinate.
                    safe_radius = max(
                        0.0,
                        float(target_clearance[row, col])
                        - half_cell_diagonal - cross_error_mm - 0.05,
                    )
                    depth = min(
                        depth_limit,
                        max(0.0, (safe_radius - tip_radius) / tan_half),
                    )
                    if depth < 0.03:
                        append_path(path)
                        path = []
                        if truncated:
                            break
                        continue

                    if horizontal_lanes:
                        x = frame.xmin + (float(col) + 0.5) * sx
                        y = frame.ymax - (
                            row_start + lane_position_mm / sy + 0.5
                        ) * sy
                    else:
                        x = frame.xmin + (
                            col_start + lane_position_mm / sx + 0.5
                        ) * sx
                        y = frame.ymax - (float(row) + 0.5) * sy
                    path.append((x, y, depth))
                append_path(path)
                if truncated:
                    break

        cross_count = ((row_stop - row_start) if horizontal_lanes
                       else (col_stop - col_start))
        cross_extent = max(0.0, (cross_count - 1) * cross_step)
        if component_lane_pitch < cross_step - 1e-9:
            # The physical cutter is narrower than one CAM cell. Place lanes
            # between raster rows/columns instead of leaving an uncut band
            # that the grid cannot represent. The cell-to-lane offset is
            # explicitly deducted from safe clearance above.
            lane_spacing = component_lane_pitch
            phase_shift = (int(lane_phase) % 3) * lane_spacing / 3.0
            process_lane(0, 0.0, 0.0)
            position = phase_shift
            last_position = 0.0
            while position < cross_extent - 1e-9 and not truncated:
                if position > 1e-9:
                    lane_offset = int(math.floor(position / cross_step + 0.5))
                    lane_offset = min(cross_count - 1, max(0, lane_offset))
                    cross_error = abs(position - lane_offset * cross_step)
                    process_lane(lane_offset, position, cross_error)
                    last_position = position
                position += lane_spacing
            if not truncated and cross_extent > last_position + 1e-9:
                lane_offset = cross_count - 1
                cross_error = abs(cross_extent - lane_offset * cross_step)
                process_lane(lane_offset, cross_extent, cross_error)
        else:
            stride = max(1, int(math.floor(component_lane_pitch / cross_step)))
            phase = int(lane_phase) % stride
            for lane_offset in range(phase, cross_count, stride):
                process_lane(lane_offset, lane_offset * cross_step, 0.0)
                if truncated:
                    break

            # Always inspect both component edges. On later sweep rounds the
            # interior lane phase shifts, filling gaps left by coarse CAM pixels.
            if not truncated:
                for edge_offset in (0, cross_count - 1):
                    if phase <= edge_offset and (edge_offset - phase) % stride == 0:
                        continue
                    process_lane(edge_offset, edge_offset * cross_step, 0.0)
                    if truncated:
                        break

    return (_order_centerline_paths(output) if output else []), bool(truncated)


def _simplify_centerline_world(path, tolerance_mm=0.025, max_segment_mm=1.5, tool_angle=90.0):
    """Reduce G1 point count while bounding 3D deviation and segment length."""
    points = np.array(path, dtype=float, copy=True)
    if len(points) <= 2:
        return [tuple(map(float, p)) for p in points]

    keep = {0, len(points) - 1}
    stack = [(0, len(points) - 1)]
    tolerance = max(0.0, float(tolerance_mm))
    max_length = max(0.1, float(max_segment_mm))

    while stack:
        start, end = stack.pop()
        segment = points[end] - points[start]
        length = float(np.linalg.norm(segment))
        interior = points[start + 1:end]
        split_index = None
        split_score = -1.0

        if len(interior):
            # A simplified G1 interpolates depth linearly. Never discard a
            # point whose locally permitted depth is shallower than that
            # interpolation, even when the difference is below RDP tolerance.
            xy_segment = points[end, :2] - points[start, :2]
            xy_length_sq = float(xy_segment @ xy_segment)
            if xy_length_sq > 1e-18:
                xy_rel = interior[:, :2] - points[start, :2]
                depth_projection = np.clip(
                    (xy_rel @ xy_segment) / xy_length_sq, 0.0, 1.0
                )
                closest_xy = points[start, :2] + depth_projection[:, None] * xy_segment
                xy_errors = np.linalg.norm(interior[:, :2] - closest_xy, axis=1)
            elif length > 1e-12:
                rel = interior - points[start]
                depth_projection = np.clip(
                    (rel @ segment) / (length * length), 0.0, 1.0
                )
                xy_errors = np.linalg.norm(
                    interior[:, :2] - points[start, :2], axis=1
                )
            else:
                depth_projection = np.zeros(len(interior), dtype=float)
                xy_errors = np.linalg.norm(
                    interior[:, :2] - points[start, :2], axis=1
                )
            interpolated_depth = (
                points[start, 2]
                + depth_projection * (points[end, 2] - points[start, 2])
            )
            # A simplified chord can move laterally away from the validated
            # centreline. Convert its maximum deviation into a shallower depth
            # so the V-bit footprint remains inside the source clearance tube.
            tan_half = math.tan(math.radians(float(tool_angle) * 0.5))
            lateral_depth_margin = float(np.max(xy_errors)) / max(tan_half, 1e-9)
            depth_overshoot = (
                interpolated_depth + lateral_depth_margin - interior[:, 2]
            )
            worst_depth_overshoot = float(np.max(depth_overshoot))
            depth_split_threshold = max(0.002, tolerance * 0.5)
            if worst_depth_overshoot > depth_split_threshold:
                split_index = start + 1 + int(np.argmax(depth_overshoot))
                split_score = float("inf")
            elif worst_depth_overshoot > 1e-9:
                # Small violations can be corrected without retaining every
                # shallow sample: lift both endpoints by the maximum overshoot.
                # If either endpoint is already at the surface, keep the point.
                # Keep enough clearance for the emitter's 0.001 mm Z
                # formatting: nearest-value rounding can otherwise deepen
                # a mathematically safe move by almost 0.0005 mm.
                safe_lift = worst_depth_overshoot + 0.00051
                if (start > 0 and end < len(points) - 1
                        and points[start, 2] >= safe_lift
                        and points[end, 2] >= safe_lift):
                    points[start, 2] -= safe_lift
                    points[end, 2] -= safe_lift
                    segment = points[end] - points[start]
                    length = float(np.linalg.norm(segment))
                else:
                    split_index = start + 1 + int(np.argmax(depth_overshoot))
                    split_score = float("inf")

            if split_index is None:
                if length > 1e-12:
                    rel = interior - points[start]
                    projection = np.clip((rel @ segment) / (length * length), 0.0, 1.0)
                    closest = points[start] + projection[:, None] * segment
                    errors = np.linalg.norm(interior - closest, axis=1)
                else:
                    errors = np.linalg.norm(interior - points[start], axis=1)
                local_index = int(np.argmax(errors))
                max_error = float(errors[local_index])
                if max_error > tolerance:
                    split_index = start + 1 + local_index
                    split_score = max_error / max(tolerance, 1e-9)

        if length > max_length and (split_index is None or length / max_length > split_score):
            split_index = (start + end) // 2

        if split_index is not None and start < split_index < end:
            keep.add(split_index)
            stack.append((start, split_index))
            stack.append((split_index, end))

    return [tuple(map(float, points[i])) for i in sorted(keep)]


def _order_centerline_paths(paths):
    """Ordena trazos abiertos por proximidad al extremo anterior y los invierte si conviene.

    No conecta geometrías distintas ni elimina levantamientos: solo reduce
    los desplazamientos rápidos entre trazos desconectados.
    """
    remaining = [
        [tuple(map(float, point)) for point in path]
        for path in paths if len(path) >= 2
    ]
    if len(remaining) < 2:
        return remaining

    ordered = [remaining.pop(0)]
    while remaining:
        current = np.asarray(ordered[-1][-1][:2], dtype=float)
        best = None
        for index, path in enumerate(remaining):
            start = np.asarray(path[0][:2], dtype=float)
            end = np.asarray(path[-1][:2], dtype=float)
            start_distance = float(np.linalg.norm(start - current))
            end_distance = float(np.linalg.norm(end - current))
            candidate = (min(start_distance, end_distance), index, end_distance < start_distance)
            if best is None or candidate[0] < best[0]:
                best = candidate
        _, index, reverse = best
        selected = remaining.pop(index)
        if reverse:
            selected.reverse()
        ordered.append(selected)
    return ordered



def _fit_centerline_arc(path, start_index, max_points=12, tolerance_mm=0.04, z_tolerance_mm=0.01):
    """Busca el arco circular más largo válido desde start_index.

    Devuelve (end_index, clockwise, center_x, center_y), o None. Solo admite
    XY con Z prácticamente constante, barrido <= 180 grados y error radial
    acotado; los demás tramos permanecen como G1.
    """
    points = np.asarray(path, dtype=float)
    remaining = len(points) - start_index
    if remaining < 5:
        return None

    for count in range(min(int(max_points), remaining), 4, -1):
        segment = points[start_index:start_index + count]
        if float(np.ptp(segment[:, 2])) > z_tolerance_mm:
            continue
        a, b, c = segment[0, :2], segment[count // 2, :2], segment[-1, :2]
        matrix = 2.0 * np.vstack((b - a, c - a))
        rhs = np.array([b @ b - a @ a, c @ c - a @ a], dtype=float)
        try:
            center = np.linalg.solve(matrix, rhs)
        except np.linalg.LinAlgError:
            continue
        radius = float(np.linalg.norm(a - center))
        if not math.isfinite(radius) or radius < 0.15:
            continue
        radii = np.linalg.norm(segment[:, :2] - center, axis=1)
        if float(np.max(np.abs(radii - radius))) > tolerance_mm:
            continue
        angles = np.unwrap(np.arctan2(segment[:, 1] - center[1],
                                      segment[:, 0] - center[0]))
        deltas = np.diff(angles)
        if np.any(np.abs(deltas) < 1e-5):
            continue
        clockwise = float(np.sum(deltas)) < 0.0
        if clockwise and np.any(deltas >= 0.0):
            continue
        if not clockwise and np.any(deltas <= 0.0):
            continue
        sweep = abs(float(np.sum(deltas)))
        if sweep < math.radians(8.0) or sweep > math.pi + 1e-5:
            continue
        return start_index + count - 1, clockwise, float(center[0]), float(center[1])
    return None

def _emit_centerline_world(g, paths, feed_cut, feed_plunge, z_travel, tool_angle=90.0):
    """Mecaniza polilíneas del eje central con profundidad limitada por el ancho real."""
    first_approach = True
    chains = 0
    for path in paths:
        if len(path) < 2:
            continue
        x, y, depth = path[0]
        if not first_approach:
            g.g0(z=z_travel)
            g.g0(x=x, y=y)
        else:
            g.g1(FIRST_APPROACH_FEED, x=x, y=y)
            g.feed = None
            g.g1(FIRST_APPROACH_FEED, z=z_travel)
            first_approach = False
        g.g1(feed_plunge, z=-depth)
        previous_depth = depth
        chains += 1
        index = 1
        while index < len(path):
            arc = _fit_centerline_arc(path, index - 1)
            if arc is not None:
                end_index, clockwise, center_x, center_y = arc
                end_x, end_y, end_depth = path[end_index]
                arc_points = np.asarray(path[index - 1:end_index + 1], dtype=float)
                angles = np.unwrap(np.arctan2(
                    arc_points[:, 1] - center_y, arc_points[:, 0] - center_x
                ))
                radius = math.hypot(
                    arc_points[0, 0] - center_x, arc_points[0, 1] - center_y
                )
                # The fitted arc replaces the G1 chords between source points.
                # Their exact sagitta bounds the lateral shortcut; reduce depth
                # by sagitta/tan(angle/2) to keep the V-bit inside the validated
                # clearance tube, then account for 0.001 mm G-code rounding.
                sagitta = float(np.max(
                    radius * (1.0 - np.cos(np.abs(np.diff(angles)) * 0.5))
                ))
                tan_half = max(math.tan(math.radians(float(tool_angle) * 0.5)), 1e-9)
                arc_depth = (
                    min(float(point[2]) for point in path[index - 1:end_index + 1])
                    - sagitta / tan_half - 0.00051
                )
                if arc_depth >= 0.03:
                    # Lift at the arc start before moving laterally; a helical
                    # G2/G3 from the deeper source node would begin outside the
                    # newly reduced arc-clearance envelope.
                    if arc_depth < previous_depth - 1e-9:
                        g.g1(feed_plunge, z=-arc_depth)
                    g.arc(clockwise, end_x, end_y, -arc_depth,
                          center_x - g.pos[0], center_y - g.pos[1], feed_cut)
                    previous_depth = arc_depth
                    index = end_index + 1
                    continue
            x, y, depth = path[index]
            transition = min(previous_depth, depth)
            g.g1(feed_cut, x=x, y=y, z=-transition)
            if depth > transition + 1e-9:
                g.g1(feed_plunge, z=-depth)
            previous_depth = depth
            index += 1
    return chains

def _emit_centerline(g, paths, frame, depths, feed_cut, feed_plunge, z_travel):
    """Emite trazados de eje medio con profundidad V-bit local y enlaces levantados."""
    first_approach = True
    chains = 0
    for path in paths:
        if len(path) < 2:
            continue
        points = [(int(r), int(c)) for r, c in path]
        row, col = points[0]
        x, y = frame.col_x(col), frame.row_y(row)
        depth = float(depths[row, col])
        if depth < 0.03:
            continue

        if not first_approach:
            g.g0(z=z_travel)
            g.g0(x=x, y=y)
        else:
            # La primera aproximación conserva el avance lento del generador V-Carve.
            g.g1(FIRST_APPROACH_FEED, x=x, y=y)
            g.feed = None
            g.g1(FIRST_APPROACH_FEED, z=z_travel)
            first_approach = False
        g.g1(feed_plunge, z=-depth)
        previous_depth = depth
        chains += 1

        for row, col in points[1:]:
            x, y = frame.col_x(col), frame.row_y(row)
            depth = float(depths[row, col])
            if depth < 0.03:
                continue
            transition_depth = min(previous_depth, depth)
            g.g1(feed_cut, x=x, y=y, z=-transition_depth)
            if depth > transition_depth + 1e-9:
                g.g1(feed_plunge, z=-depth)
            previous_depth = depth
    return chains


def build_raster_program(mask, safe_depth, *, size_mm=None, step=None, depth_mm=None, adaptive=True,
                         feed_cut, feed_plunge, rapid, z_safe, z_travel, spindle,
                         frame=None, planner="islands", centerline_paths=None, residual_paths=None, tool_angle=90.0):
    """Genera NC V-Carve raster, islas, filas o contorneado central (V8.7)."""
    ny, nx = mask.shape
    if frame is None:
        if size_mm is None or step is None:
            raise ValueError("Falta el marco de trabajo (frame) o size_mm + step.")
        frame = WorkFrame(float(size_mm), float(step) * ny, nx, ny)
    q = _quantised_depths(safe_depth)
    active = np.asarray(mask, dtype=bool) & (q >= 0.03)

    g = Emitter(rapid, (0.0, 0.0, z_safe))
    for word in ("G21", "G90", "G17", "G94"):
        g.raw(word)
    g.g0(z=z_safe)
    g.g0(x=0.0, y=0.0)
    g.raw(f"S{int(spindle)} M3")
    em = _RasterEmitter(g, frame, q, feed_cut, feed_plunge, z_travel)
    if planner == "rows":
        _emit_rows(em, active, frame)
        chains = em.chains
    elif planner == "islands":
        _emit_islands(em, active, frame, (0.0, 0.0))
        chains = em.chains
    elif planner == "centerline":
        if centerline_paths is not None:
            chains = _emit_centerline_world(g, centerline_paths, feed_cut, feed_plunge, z_travel, tool_angle)
            if residual_paths:
                # The first centreline pass may leave enclosed pockets. Retract
                # before moving to the independent residual-cleanup trajectories.
                g.g0(z=z_travel)
                chains += _emit_centerline_world(
                    g, residual_paths, feed_cut, feed_plunge, z_travel, tool_angle
                )
        else:
            # Compatibilidad con llamadas antiguas del motor: el generador
            # principal usa la extracción nativa de la imagen original.
            skeleton = _zhang_suen_skeleton(active)
            paths = _trace_centerline_paths(skeleton)
            if not paths:
                raise ValueError("No se ha podido obtener una línea central continua. Ajusta la imagen o el paso raster.")
            centerline_count = sum(len(path) for path in paths)
            if centerline_count > 100_000:
                raise ValueError("El contorneado central supera 100.000 puntos. Aumenta el paso raster.")
            chains = _emit_centerline(g, paths, frame, q, feed_cut, feed_plunge, z_travel)
        if chains == 0:
            raise ValueError("No hay trazados centrales con profundidad suficiente para mecanizar.")
    else:
        raise ValueError("Planificador desconocido: " + str(planner))
    g.g0(z=z_safe)
    g.raw("M5")
    g.raw("M30")
    g.chains = chains
    return g, chains


def png_to_gcode(
    input_file, output_file, size_mm=250.0, depth_mm=1.0,
    step_mm=0.6, auto_step=False, scallop_mm=0.1, tool_angle=120.0,
    feed_cut=3000.0, feed_plunge=800.0, rapid=5000.0,
    z_safe=10.0, z_travel=1.0, spindle=10000,
    threshold=128, keep_ratio=True, invert=False, crop=True,
    compensate_vbit=True, adaptive_vcarve=True, max_pixels=2500000,
    tool_diameter=None, tool_tip_diameter=0.0, tool_cut_length=12.0,
    *, size_x_mm=None, size_y_mm=None, origin=(0.5, 0.5), planner="islands",
):
    # V-carve adaptativo is mandatory in V5; retain the argument only for API compatibility.
    adaptive_vcarve = True
    # Validaciones explícitas
    values_positive = {
        "Tamaño": size_mm, "Profundidad": depth_mm, "Paso": step_mm,
        "Avance de corte": feed_cut, "Avance de bajada": feed_plunge,
        "Rápido": rapid, "Z seguridad": z_safe, "Z desplazamiento": z_travel,
        "Cresta": scallop_mm,
    }
    for name, value in values_positive.items():
        if not math.isfinite(float(value)) or float(value) <= 0:
            raise ValueError(f"{name} debe ser un valor positivo.")
    if not 0 < tool_angle < 180:
        raise ValueError("El ángulo de la herramienta debe estar entre 0 y 180 grados.")
    if not 0 <= int(threshold) <= 255:
        raise ValueError("El umbral debe estar entre 0 y 255.")
    if int(spindle) <= 0 or int(spindle) > 30000:
        raise ValueError("RPM debe estar entre 1 y 30000.")
    if not math.isfinite(float(tool_tip_diameter)) or float(tool_tip_diameter) < 0:
        raise ValueError("El diámetro de punta debe ser un valor finito no negativo.")
    if not math.isfinite(float(tool_cut_length)) or float(tool_cut_length) <= 0:
        raise ValueError("La longitud de corte de la fresa V debe ser positiva y finita.")
    if tool_diameter is not None:
        tool_diameter = float(tool_diameter)
        if not math.isfinite(tool_diameter) or tool_diameter <= float(tool_tip_diameter):
            raise ValueError("El diámetro máximo de corte debe ser mayor que el diámetro de punta.")
    if z_travel < 0:
        raise ValueError("Z de desplazamiento debe ser 0 o positivo (por encima de la superficie).")
    if z_safe <= z_travel:
        raise ValueError("Z de seguridad debe ser mayor que Z de desplazamiento.")
    # La profundidad de corte (Z negativa) no se compara con la altura Z segura.
    # Los límites reales de recorrido se comprueban sobre el G-code final.

    tan_half = math.tan(math.radians(tool_angle / 2.0))
    # The actual V-bit envelope is bounded by the requested depth, usable
    # cutting length and maximum cutter diameter. Reuse this exact limit for
    # compensation, path depth, preview and NC comments.
    max_depth_by_diameter = ((float(tool_diameter)/2.0-float(tool_tip_diameter)/2.0)/tan_half) if tool_diameter else depth_mm
    effective_max_depth = min(float(depth_mm), float(tool_cut_length), max_depth_by_diameter)
    if auto_step:
        step_mm = 2.0 * scallop_mm * tan_half
    # Dimensiones: sin size_x/size_y se mantiene el comportamiento clásico (lienzo cuadrado size_mm).
    width = float(size_x_mm if size_x_mm is not None else size_mm)
    if size_y_mm is not None:
        height = float(size_y_mm)
    elif size_x_mm is not None and keep_ratio:
        iw, ih = image_aspect(input_file, threshold, invert, crop)
        height = width * ih / iw
    else:
        height = width
    frame = make_frame(width, height, step_mm, origin)
    nx, ny = frame.nx, frame.ny
    step = frame.step
    if nx * ny > max_pixels:
        raise ValueError(
            f"Resolución {nx}x{ny} ({nx*ny:,} celdas) excesiva. "
            f"Aumenta el paso o el límite de resolución."
        )
    im, mask = prepare_mask(input_file, nx, ny, threshold, invert, keep_ratio, crop)
    original_black_pixels = int(mask.sum())
    target_mask = mask.copy()
    vbit_width = float(tool_tip_diameter) + 2.0 * effective_max_depth * tan_half
    compensation_radius = vbit_width / 2.0
    if not adaptive_vcarve:
        # Safety compensation is mandatory: the cone footprint must remain
        # inside the intended target even if a legacy CLI/config flag is false.
        mask = compensate_vbit_mask(mask, compensation_radius, step)
    black_pixels = int(mask.sum())
    if black_pixels == 0 and planner != "centerline":
        raise ValueError(
            "La compensación de la fresa V ha eliminado todo el dibujo. "
            "Reduce profundidad/ángulo, aumenta el tamaño del logo o desactiva la compensación."
        )
    black_percent = 100.0 * black_pixels / mask.size

    safe_adaptive_depth = None
    if adaptive_vcarve:
        safe_adaptive_depth = constrain_path_depth_to_target(target_mask, target_mask, frame.spacing, depth_mm,
            tool_angle, tool_tip_diameter, tool_diameter, tool_cut_length)
        # Cells that cannot safely accommodate even the minimum cut are omitted.
        mask = target_mask & (safe_adaptive_depth >= 0.05)
        if not mask.any() and planner != "centerline":
            raise ValueError("No hay zonas que admitan una profundidad de corte segura. Ajusta el tamaño, el ángulo o la profundidad.")

    native_centerline_paths = None
    residual_cleanup_paths = None
    residual_cleanup_pixels = 0
    residual_cleanup_skeleton_pixels = 0
    centerline_source_size = None
    centerline_pixels = None
    residual_cleanup_remaining_pixels = 0
    residual_cleanup_passes = 0
    residual_cleanup_max_rounds = 0
    residual_cleanup_stalled = False
    residual_cleanup_sweep_paths = 0
    residual_cleanup_sweep_passes = 0
    residual_cleanup_sweep_points = 0
    residual_cleanup_sweep_truncated = False
    residual_cleanup_mask = None
    residual_cleanup_machinable_mask = None
    residual_cleanup_too_narrow_mask = None
    residual_cleanup_machinable_components = 0
    residual_cleanup_too_narrow_components = 0
    if planner == "centerline":
        from scipy import ndimage

        residual_cleanup_paths = []
        native_centerline_paths, centerline_source_size, centerline_pixels = _centerline_paths_from_image(
            input_file, frame, threshold, invert, crop, tool_angle, tool_tip_diameter, effective_max_depth
        )
        working_centerline_paths = list(native_centerline_paths)
        # Adapt cleanup depth to the widest target region and the maximum
        # physical V-bit radius. A small-angle tool needs more centreline
        # passes than a wide-angle cutter; the hard cap bounds CAM time.
        target_clearance = ndimage.distance_transform_edt(
            target_mask, sampling=frame.spacing
        )
        max_target_clearance = float(target_clearance.max()) if target_clearance.size else 0.0
        maximum_cut_radius = (
            max(0.0, float(tool_tip_diameter) * 0.5)
            + float(effective_max_depth) * tan_half
        )
        estimated_rounds = (
            int(math.ceil(max(0.0, max_target_clearance - maximum_cut_radius)
                          / max(0.1, 2.0 * maximum_cut_radius))) + 1
            if maximum_cut_radius > 1e-9 else 8
        )
        residual_cleanup_max_rounds = min(8, max(3, estimated_rounds))
        # Re-evaluate after every pass: each new skeleton can reveal another
        # enclosed pocket. Stop early when the residual no longer decreases.
        for cleanup_round in range(residual_cleanup_max_rounds):
            new_cleanup_paths, residual_before, skeleton_pixels, residual_mask_before = _centerline_residual_paths(
                working_centerline_paths, target_mask, frame, tool_angle,
                tool_tip_diameter, effective_max_depth,
            )
            if cleanup_round == 0:
                residual_cleanup_pixels = residual_before
            residual_cleanup_mask = residual_mask_before
            residual_cleanup_remaining_pixels = residual_before
            if not new_cleanup_paths:
                break

            trial_paths = working_centerline_paths + new_cleanup_paths
            _next_paths, residual_after, _next_skeleton, residual_mask_after = _centerline_residual_paths(
                trial_paths, target_mask, frame, tool_angle,
                tool_tip_diameter, effective_max_depth,
            )
            # Only keep a cleanup round when the same physical sweep model
            # confirms that it strictly reduces uncovered target cells. A
            # non-improving candidate would add NC moves without measurable
            # stock-removal benefit, so discard it and preserve the prior mask.
            if residual_after >= residual_before:
                residual_cleanup_stalled = True
                break
            residual_cleanup_paths.extend(new_cleanup_paths)
            residual_cleanup_skeleton_pixels += skeleton_pixels
            residual_cleanup_passes += 1
            working_centerline_paths = trial_paths
            residual_cleanup_mask = residual_mask_after
            residual_cleanup_remaining_pixels = residual_after
            if residual_after == 0:
                break
        # The mask is reused from the final coverage pass, avoiding a second
        # full cKDTree query over the target raster just to paint the overlay.
        residual_cleanup_remaining_pixels = int(residual_cleanup_mask.sum())
        (
            residual_cleanup_machinable_mask,
            residual_cleanup_too_narrow_mask,
            residual_cleanup_machinable_components,
            residual_cleanup_too_narrow_components,
        ) = _classify_centerline_residual_mask(
            residual_cleanup_mask, target_mask, frame,
            tool_angle, tool_tip_diameter, max_depth=effective_max_depth,
        )

        # Skeleton lanes handle thin branches efficiently; overlapping local
        # lanes can clear broad pockets left inside wide letters or strokes.
        for sweep_round in range(MAX_CENTERLINE_SWEEP_ROUNDS):
            if not residual_cleanup_machinable_mask.any():
                break
            # The limits apply to all accepted local sweep rounds combined,
            # not independently to each round. Keep the final NC size bounded.
            remaining_paths = MAX_CENTERLINE_SWEEP_PATHS - residual_cleanup_sweep_paths
            remaining_points = MAX_CENTERLINE_SWEEP_POINTS - residual_cleanup_sweep_points
            if remaining_paths < 1 or remaining_points < 2:
                residual_cleanup_sweep_truncated = True
                break
            sweep_paths, sweep_truncated = _centerline_residual_sweep_paths(
                residual_cleanup_machinable_mask, target_mask, frame,
                tool_angle, tool_tip_diameter, effective_max_depth,
                max_paths=remaining_paths,
                max_points=remaining_points,
                lane_phase=sweep_round,
                target_clearance_map=target_clearance,
            )
            residual_cleanup_sweep_truncated = (
                residual_cleanup_sweep_truncated or bool(sweep_truncated)
            )
            if not sweep_paths:
                break

            trial_paths = working_centerline_paths + sweep_paths
            residual_after_mask = _centerline_uncovered_mask(
                trial_paths, target_mask, frame, tool_angle, tool_tip_diameter
            )
            residual_after = int(residual_after_mask.sum())
            if residual_after >= residual_cleanup_remaining_pixels:
                residual_cleanup_stalled = True
                break

            residual_cleanup_paths.extend(sweep_paths)
            working_centerline_paths = trial_paths
            residual_cleanup_sweep_paths += len(sweep_paths)
            residual_cleanup_sweep_passes += 1
            residual_cleanup_sweep_points += sum(len(path) for path in sweep_paths)
            residual_cleanup_mask = residual_after_mask
            residual_cleanup_remaining_pixels = residual_after
            (
                residual_cleanup_machinable_mask,
                residual_cleanup_too_narrow_mask,
                residual_cleanup_machinable_components,
                residual_cleanup_too_narrow_components,
            ) = _classify_centerline_residual_mask(
                residual_cleanup_mask, target_mask, frame,
                tool_angle, tool_tip_diameter, max_depth=effective_max_depth,
            )
            if residual_after == 0:
                break
    g, n_runs = build_raster_program(
        mask, safe_adaptive_depth, depth_mm=depth_mm, frame=frame, planner=planner,
        adaptive=adaptive_vcarve, feed_cut=feed_cut, feed_plunge=feed_plunge,
        rapid=rapid, z_safe=z_safe, z_travel=z_travel, spindle=spindle,
        centerline_paths=native_centerline_paths, residual_paths=residual_cleanup_paths,
        tool_angle=tool_angle,
    )


    width_est = float(tool_tip_diameter) + 2.0 * effective_max_depth * tan_half
    diameter_text = f"{tool_diameter:g}" if tool_diameter is not None else "sin especificar"
    header = [
        f"(LogoRaster V{VERSION} - raster para punta en V)",
        f"(Archivo: {os.path.basename(input_file)} | Generado: {datetime.datetime.now():%Y-%m-%d %H:%M})",
        f"(Area: {frame.width:g}x{frame.height:g} mm, centro X{frame.center[0]:g} Y{frame.center[1]:g}, Z0 superficie)",
        f"(Origen: {ORIGIN_NAMES[(frame.fx, frame.fy)]} | X {frame.xmin:g} a {frame.xmax:g} | Y {frame.ymin:g} a {frame.ymax:g})",
        f"(Herramienta V {tool_angle:g} grados | punta {float(tool_tip_diameter):g} mm | diametro max {diameter_text} mm | longitud de corte {float(tool_cut_length):g} mm | profundidad solicitada {depth_mm:g} mm | profundidad maxima geometrica {effective_max_depth:.3f} mm)",
        (f"(Operacion: CONTORNEADO POR LINEA CENTRAL)" if planner == "centerline" else "(Operacion: ACABADO raster)"),
        ("(V-carve adaptativo: profundidad limitada por la distancia al borde del dibujo)" if adaptive_vcarve
         else f"(Profundidad fija con compensacion de radio nominal {compensation_radius:.3f} mm)"),
        "(Z adaptativa local, cuantizada hacia abajo a 0.05 mm para seguridad)",
        f"(Paso: {step:.4f} mm {'AUTO' if auto_step else 'manual'} | umbral {threshold} | invertido {invert} | recorte automatico)",
        f"(Avance corte F{feed_cut:g} | bajada F{feed_plunge:g} | G0 rapido {rapid:g} mm/min)",
        f"(Primera aproximacion XY y descenso Z Safe->Z Travel a F{FIRST_APPROACH_FEED:g} mm/min)",
        f"(Husillo S{int(spindle)} | Z seguridad {z_safe:g} | Z desplazamiento {z_travel:g})",
        f"(Pixels negros: {black_pixels:,}/{mask.size:,} ({black_percent:.1f}%) | planificador {planner} | pasadas: {n_runs})",
        *([f"(Eje central nativo: {centerline_source_size[0]}x{centerline_source_size[1]} px | puntos: {centerline_pixels:,})"] if centerline_source_size else []),
        *([f"(Limpieza residual: {residual_cleanup_passes}/{residual_cleanup_max_rounds} rondas | {len(residual_cleanup_paths)} trazados | barrido local: {residual_cleanup_sweep_passes} pasadas/{residual_cleanup_sweep_paths} trazados/{residual_cleanup_sweep_points} puntos{' | límite de barrido alcanzado' if residual_cleanup_sweep_truncated else ''} | {residual_cleanup_pixels:,} celdas iniciales | {residual_cleanup_remaining_pixels:,} residuales estimadas | {'estancada: sin mejora adicional' if residual_cleanup_stalled else 'continua'})"] if planner == "centerline" else []),
        f"(Distancia corte aprox: {g.cut_distance:.1f} mm | rapido eje dominante: {g.rapid_distance_axis:.1f} mm)",
        f"(Tiempo teorico: {fmt_time(g.minutes)}; sin aceleraciones ni retardos)",
        f"(Estimacion practica orientativa: {fmt_time(g.minutes * 1.20)} a {fmt_time(g.minutes * 1.40)})",
        "(Verificar alturas, fijaciones, origen y sentido antes de mecanizar.)",
    ]
    with open(output_file, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(header + g.lines) + "\n")
    finalize_gcode(output_file)

    tool_depth_for_alerts = build_vbit_depth_map(target_mask, frame.spacing, tool_angle, depth_mm,
        tool_tip_diameter, tool_diameter, tool_cut_length)
    width_for_alerts = build_vbit_width_map(tool_depth_for_alerts, tool_angle,
        tool_tip_diameter, tool_diameter)
    lost_for_alerts = detect_closed_negative_spaces(target_mask, tool_depth_for_alerts, frame.spacing,
        tool_angle, tool_tip_diameter, tool_diameter)
    fabrication = fabricability_report(target_mask, tool_depth_for_alerts, width_for_alerts, frame.spacing, lost_for_alerts)
    target_bounds = _mask_crop_bounds(target_mask)
    if target_bounds is not None:
        x0, y0, x1, y1 = target_bounds
        edge_margin_mm = min(x0 * frame.step_x, (nx - x1) * frame.step_x,
                             y0 * frame.step_y, (ny - y1) * frame.step_y)
    else:
        edge_margin_mm = 0.0
    geometry_alerts = []
    if effective_max_depth < depth_mm - 1e-6:
        geometry_alerts.append(f"La geometría real de la fresa limita la profundidad a {effective_max_depth:.2f} mm (solicitada: {depth_mm:.2f} mm), por longitud útil o diámetro máximo.")
    if lost_for_alerts.any():
        geometry_alerts.append("Espacios interiores que podrían cerrarse")
    if edge_margin_mm <= step * 1.01:
        geometry_alerts.append("Elementos próximos al borde del área de trabajo")
    if fabrication["min_detail"] > 0 and fabrication["min_detail"] < max(0.3, step):
        geometry_alerts.append("Detalles pequeños que conviene revisar")

    result = {
        "output": str(output_file),
        "step": step,
        "resolution": max(nx, ny),
        "frame": frame,
        "planner": planner,
        "residual_cleanup_paths": len(residual_cleanup_paths or []),
        "residual_cleanup_pixels": int(residual_cleanup_pixels),
        "residual_cleanup_skeleton_pixels": int(residual_cleanup_skeleton_pixels),
        "residual_cleanup_passes": int(residual_cleanup_passes),
        "residual_cleanup_max_rounds": int(residual_cleanup_max_rounds),
        "residual_cleanup_stalled": bool(residual_cleanup_stalled),
        "residual_cleanup_sweep_paths": int(residual_cleanup_sweep_paths),
        "residual_cleanup_sweep_passes": int(residual_cleanup_sweep_passes),
        "residual_cleanup_sweep_points": int(residual_cleanup_sweep_points),
        "residual_cleanup_sweep_truncated": bool(residual_cleanup_sweep_truncated),
        "residual_cleanup_remaining_pixels": int(residual_cleanup_remaining_pixels),
        "residual_cleanup_mask": residual_cleanup_mask,
        "residual_cleanup_machinable_mask": residual_cleanup_machinable_mask,
        "residual_cleanup_too_narrow_mask": residual_cleanup_too_narrow_mask,
        "residual_cleanup_machinable_pixels": int(residual_cleanup_machinable_mask.sum()) if residual_cleanup_machinable_mask is not None else 0,
        "residual_cleanup_too_narrow_pixels": int(residual_cleanup_too_narrow_mask.sum()) if residual_cleanup_too_narrow_mask is not None else 0,
        "residual_cleanup_machinable_components": int(residual_cleanup_machinable_components),
        "residual_cleanup_too_narrow_components": int(residual_cleanup_too_narrow_components),
        "rapid_moves": g.rapid_moves,
        "chains": n_runs,
        "pixels": mask.size,
        "black_pixels": black_pixels,
        "original_black_pixels": original_black_pixels,
        "compensate_vbit": not adaptive_vcarve,
        "adaptive_vcarve": adaptive_vcarve,
        "compensation_radius_mm": compensation_radius,
        "black_percent": black_percent,
        "runs": n_runs,
        "lines": len(g.lines),
        "cut_distance": g.cut_distance,
        "rapid_axis_distance": g.rapid_distance_axis,
        "time_minutes": g.minutes,
        "time_text": fmt_time(g.minutes),
        "time_practical_low": fmt_time(g.minutes * 1.20),
        "time_practical_high": fmt_time(g.minutes * 1.40),
        "width_est": width_est,
        "effective_max_depth": effective_max_depth,
        "max_path_depth": (float(np.floor(float(np.max(safe_adaptive_depth[mask])) / 0.05 + 1e-9) * 0.05)
                           if adaptive_vcarve and safe_adaptive_depth is not None and mask.any()
                           else float(depth_mm)),
        "tool_diameter": tool_diameter,
        "tool_tip_diameter": float(tool_tip_diameter),
        "preview": im,
        "depth_preview": Image.fromarray(depth_map_to_grayscale(tool_depth_for_alerts, effective_max_depth), mode="L"),
        "mask": mask,
        "model_width_mm": (target_bounds[2] - target_bounds[0]) * frame.step_x if target_bounds is not None else 0.0,
        "model_height_mm": (target_bounds[3] - target_bounds[1]) * frame.step_y if target_bounds is not None else 0.0,
        "geometry_alerts": geometry_alerts,
    }
    return result


def cli_main(argv):
    p = argparse.ArgumentParser(description=f"LogoRaster V{VERSION}: imagen -> G-code CNC")
    p.add_argument("input_image")
    p.add_argument("output_nc")
    p.add_argument("--size", type=float, default=250)
    p.add_argument("--angle", type=float, default=None)
    p.add_argument("--depth", type=float, default=None)
    p.add_argument("--step", type=float, default=None)
    p.add_argument("--auto-step", action="store_true")
    p.add_argument("--scallop", type=float, default=0.1)
    p.add_argument("--feed-cut", type=float, default=None)
    p.add_argument("--feed-plunge", type=float, default=800)
    p.add_argument("--tool-diameter", type=float, default=None,
                   help="Diámetro máximo de corte de la fresa V (mm)")
    p.add_argument("--tool-tip-diameter", type=float, default=0.0,
                   help="Diámetro de punta truncada de la fresa V (mm)")
    p.add_argument("--tool-cut-length", type=float, default=12.0,
                   help="Longitud útil de corte de la fresa V (mm)")
    p.add_argument("--tool-total-length", type=float, default=None,
                   help="Longitud total desde la punta hasta el extremo superior (mm)")
    p.add_argument("--tool-shank-diameter", type=float, default=None,
                   help="Diámetro del mango (mm); necesario para dibujar el mango completo")
    p.add_argument("--threshold", type=int, default=128)
    p.add_argument("--keep-ratio", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--invert", action="store_true")
    p.add_argument("--crop", action="store_true", help=argparse.SUPPRESS)  # compatibilidad
    p.add_argument("--compensate-vbit", action=argparse.BooleanOptionalAction, default=True,
                   help="Opción heredada; la compensación de seguridad siempre se aplica")
    p.add_argument("--rapid", type=float, default=5000)
    p.add_argument("--zsafe", type=float, default=10)
    p.add_argument("--ztravel", type=float, default=1)
    p.add_argument("--spindle", type=int, default=10000)
    a = p.parse_args(argv)

    angle = a.angle if a.angle is not None else 120.0
    depth = a.depth if a.depth is not None else 1.0
    step = a.step
    auto = a.auto_step
    if step is None and not auto:
        step = 0.6
    feed = a.feed_cut if a.feed_cut is not None else 3000.0
    result = png_to_gcode(
        a.input_image, a.output_nc, a.size, depth, step or 0.6, auto, a.scallop,
        angle, feed, a.feed_plunge, a.rapid, a.zsafe, a.ztravel, a.spindle,
        a.threshold, a.keep_ratio, a.invert, a.crop, a.compensate_vbit, True,
        tool_diameter=a.tool_diameter, tool_tip_diameter=a.tool_tip_diameter,
        tool_cut_length=a.tool_cut_length,
    )
    embed_logoraster_metadata(a.output_nc, {
        "tool_type": "V-bit", "diameter": a.tool_diameter,
        "angle": angle, "tip_diameter": a.tool_tip_diameter,
        "cut_length": a.tool_cut_length, "total_length": a.tool_total_length,
        "shank_diameter": a.tool_shank_diameter, "strategy": "V-CARVE-CLI",
    })
    print(f"G-code generado: {result['output']}")
    print(f"Resolución: {result['resolution']}x{result['resolution']} | paso: {result['step']:.4f} mm")
    print(f"Pasadas/runs: {result['runs']} | bloques: {result['lines']}")
    print(f"Tiempo estimado: {result['time_text']}")


def write_lgr_project(path, image_path, project_data, gcode_path=None):
    """Write a self-contained LGR v2 ZIP project with embedded source image."""
    path = Path(path)
    image_path = Path(image_path)
    if not image_path.is_file():
        raise FileNotFoundError(f"No se encuentra la imagen original: {image_path}")
    asset_name = f"assets/source{image_path.suffix.lower() or '.png'}"
    manifest = dict(project_data)
    manifest.update({"format": "LogoRasterProject", "schema_version": 2,
                     "version": VERSION, "image_asset": asset_name,
                     "original_filename": image_path.name})
    manifest.pop("image", None)
    include_gcode=bool(gcode_path and Path(gcode_path).is_file())
    if include_gcode:
        manifest["gcode_asset"]="toolpaths/last_export.nc"
    else:
        manifest.pop("gcode_asset",None)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=7) as zf:
        zf.write(image_path, asset_name)
        if include_gcode:
            zf.write(gcode_path, "toolpaths/last_export.nc")
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    return path


def read_lgr_project(path, extraction_root=None):
    """Read modern LGR bundles or legacy JSON-disguised-as-LGR projects."""
    path = Path(path)
    if zipfile.is_zipfile(path):
        root = Path(extraction_root or tempfile.mkdtemp(prefix="LogoRaster_LGR_"))
        root.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
            if "manifest.json" not in names:
                raise ValueError("El contenedor LGR no contiene manifest.json.")
            data = json.loads(zf.read("manifest.json").decode("utf-8"))
            asset = data.get("image_asset")
            if not asset or asset not in names or not asset.startswith("assets/"):
                raise ValueError("El proyecto no contiene la imagen original integrada.")
            destination = root / Path(asset).name
            destination.write_bytes(zf.read(asset))
            gcode_asset=data.get("gcode_asset")
            if gcode_asset:
                if gcode_asset not in names or not gcode_asset.startswith("toolpaths/"):
                    raise ValueError("El G-code incluido en el proyecto no tiene una ruta válida.")
                gcode_destination=root / "last_export.nc"
                gcode_destination.write_bytes(zf.read(gcode_asset))
                data["extracted_gcode_path"]=str(gcode_destination)
        return data, str(destination), str(root)
    # Compatibility with V6.0/V6.1: .lgr or .json containing plain JSON.
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != "LogoRasterProject":
        raise ValueError("El archivo no es un proyecto LogoRaster válido.")
    image_ref=data.get("image")
    if image_ref and not Path(image_ref).is_absolute():
        image_ref=str((path.parent / image_ref).resolve())
    return data, image_ref, None



def embed_logoraster_metadata(nc_path, metadata):
    """Insert safe semicolon comments that GRBL ignores and LogoRaster can read."""
    keys = {
        "TOOL_TYPE": metadata.get("tool_type", "VBIT"),
        "TOOL_DIAMETER": metadata.get("diameter", ""),
        "TOOL_ANGLE": metadata.get("angle", ""),
        "TOOL_TIP_DIAMETER": metadata.get("tip_diameter", ""),
        "TOOL_CUT_LENGTH": metadata.get("cut_length", ""),
        "TOOL_TOTAL_LENGTH": metadata.get("total_length", metadata.get("tool_length", "")),
        "TOOL_SHANK_DIAMETER": metadata.get("shank_diameter", ""),
        "STOCK_X": metadata.get("stock_x", ""),
        "STOCK_Y": metadata.get("stock_y", ""),
        "STOCK_CENTER_X": metadata.get("stock_center_x", 0.0),
        "STOCK_CENTER_Y": metadata.get("stock_center_y", 0.0),
        "STOCK_THICKNESS": metadata.get("stock_thickness", ""),
        "STOCK_SOURCE": "DGWZ" if metadata.get("stock_x") and metadata.get("stock_y") and metadata.get("stock_thickness") else "",
        "STRATEGY": metadata.get("strategy", "UNKNOWN"),
        "LR_VERSION": VERSION,
    }
    tool_code = {
        "V-BIT":"VBIT", "VBIT":"VBIT", "V":"VBIT", "FRESA EN V":"VBIT", "FRESA TIPO V":"VBIT",
        "FLAT":"FLAT", "ENDMILL":"FLAT", "FLAT-END-MILL":"FLAT", "PLANA":"FLAT", "CILINDRICA":"FLAT",
        "BALL":"BALLNOSE", "BALLNOSE":"BALLNOSE", "BALL-NOSE":"BALLNOSE", "ESFERICA":"BALLNOSE",
        "ESFÉRICA":"BALLNOSE", "BOLA":"BALLNOSE",
    }
    for key, value in tuple(keys.items()):
        if value is None:
            keys[key] = ""
    raw_tool_type = str(keys["TOOL_TYPE"]).strip().upper()
    if raw_tool_type not in tool_code:
        raise ValueError(f"Tipo de herramienta no compatible con metadatos LogoRaster: {raw_tool_type}.")
    keys["TOOL_TYPE"] = tool_code[raw_tool_type]
    comments = [f"(LR_META:{key}={value})" for key, value in keys.items()]
    p = Path(nc_path)
    content = p.read_text(encoding="utf-8", errors="replace")
    lines = content.splitlines()
    insert_at = 0
    # Keep leading project comments, then insert the metadata block before machine commands.
    while insert_at < len(lines) and lines[insert_at].lstrip().startswith("("):
        insert_at += 1
    insertion = ["(LOGORASTER METADATA BEGIN)", *comments, "(LOGORASTER METADATA END)"]
    try:
        sx = float(metadata.get("stock_x"))
        sy = float(metadata.get("stock_y"))
        cx = float(metadata.get("stock_center_x", 0.0))
        cy = float(metadata.get("stock_center_y", 0.0))
        depth = float(metadata.get("stock_depth"))
        if all(math.isfinite(v) for v in (sx, sy, cx, cy, depth)) and sx > 0 and sy > 0 and depth >= 0:
            xmin, xmax = cx - sx / 2.0, cx + sx / 2.0
            ymin, ymax = cy - sy / 2.0, cy + sy / 2.0
            zmin, zmax = -(depth + 10.0), 0.0
            # G21 is deliberately repeated immediately before the commented
            # DGWZ line. If its parentheses are removed for Fagor 8060/8065,
            # the six limits are therefore interpreted in millimetres.
            insertion.extend([
                "G21",
                f"(#DGWZ RECT [{xmin:.3f},{xmax:.3f},{ymin:.3f},{ymax:.3f},{zmin:.3f},{zmax:.3f}])",
            ])
    except (TypeError, ValueError):
        pass
    lines[insert_at:insert_at] = insertion
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    finalize_gcode(p)
