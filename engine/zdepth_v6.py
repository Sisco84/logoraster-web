"""LogoRaster V6.7 Z-Depth CAM engine.

Height-map preparation, cutter-envelope compensation, raster path planning,
stock-removal simulation and GRBL-oriented G-code validation.
All geometry is expressed in millimetres; image rows run from +Y to -Y.
"""
from __future__ import annotations

import datetime
import math
import os
import re
import time
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, ImageEnhance

try:
    from scipy import ndimage
    from scipy.spatial import cKDTree
except Exception:  # nearest-neighbour fallback remains available
    cKDTree = None
    ndimage = None


def load_heightmap(path, resolution, keep_ratio=True, invert=False, gamma=1.0,
                   contrast=1.0, brightness=0.0, max_depth=5.0, white_offset=1.0,
                   crop_black=False, black_threshold=0, shape=None,
                   exclude_black=False, black_mask_threshold=24, return_mask=False):
    """Return grayscale preview, depth amount, Z map and optional black-zone mask.

    Black maps to -max_depth and white to +white_offset. Optional black-margin
    cropping trims only the outer bounding box of pixels brighter than threshold.
    When exclude_black is enabled, effective grayscale pixels at or below
    black_mask_threshold are kept as untouched stock rather than machined.
    """
    vals = [resolution, gamma, contrast, max_depth, white_offset, brightness,
            black_threshold, black_mask_threshold]
    if any(not math.isfinite(float(v)) for v in vals):
        raise ValueError("Los parámetros Z-Depth deben ser valores finitos.")
    if resolution < 8 or resolution > 2500:
        raise ValueError("Resolución Z-Depth entre 8 y 2500 píxeles por lado.")
    if gamma <= 0 or contrast <= 0 or max_depth <= 0 or white_offset < 0:
        raise ValueError("Gamma, contraste y profundidad deben ser positivos; offset no puede ser negativo.")
    if not 0 <= int(black_threshold) <= 254:
        raise ValueError("El umbral de recorte negro debe estar entre 0 y 254.")
    if not 0 <= int(black_mask_threshold) <= 254:
        raise ValueError("El umbral de exclusión de negro debe estar entre 0 y 254.")

    im = Image.open(path)
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA") or "transparency" in im.info:
        rgba = im.convert("RGBA")
        blank = 0 if invert else 255
        bg = Image.new("RGBA", rgba.size, (blank, blank, blank, 255))
        im = Image.alpha_composite(bg, rgba).convert("RGB")
    im = im.convert("L")

    if crop_black:
        raw = np.asarray(im, dtype=np.uint8)
        # Crop dark margins in the effective image domain. With inversion,
        # original bright pixels become the dark margins that must be trimmed.
        crop_values = (255 - raw) if invert else raw
        active_rows = np.flatnonzero(np.any(crop_values > int(black_threshold), axis=1))
        active_cols = np.flatnonzero(np.any(crop_values > int(black_threshold), axis=0))
        if active_rows.size and active_cols.size:
            # Reduce by axis instead of materialising one pair of full-image
            # coordinate arrays for every active pixel (large reliefs can have millions of samples).
            im = im.crop((
                int(active_cols[0]), int(active_rows[0]),
                int(active_cols[-1]) + 1, int(active_rows[-1]) + 1,
            ))

    im = ImageEnhance.Contrast(im).enhance(float(contrast))
    im = ImageEnhance.Brightness(im).enhance(max(0.0, 1.0 + float(brightness) / 100.0))
    ny_t, nx_t = (int(shape[0]), int(shape[1])) if shape is not None else (int(resolution), int(resolution))
    if keep_ratio:
        w, h = im.size
        s = min(nx_t / w, ny_t / h)
        size = (min(nx_t, max(1, round(w * s))), min(ny_t, max(1, round(h * s))))
        im = im.resize(size, Image.Resampling.LANCZOS)
        # Padding is always the non-cut / white height after optional inversion.
        canvas = Image.new("L", (nx_t, ny_t), 0 if invert else 255)
        canvas.paste(im, ((nx_t - size[0]) // 2, (ny_t - size[1]) // 2))
        im = canvas
    else:
        im = im.resize((nx_t, ny_t), Image.Resampling.LANCZOS)

    gray = np.asarray(im, dtype=np.float32) / 255.0
    if invert:
        gray = 1.0 - gray
    gray = np.clip(gray, 0.0, 1.0)
    normalized = np.power(gray, float(gamma))
    depth = ((1.0 - normalized) * float(max_depth)).astype(np.float32)
    z = (float(white_offset) - ((float(white_offset) + float(max_depth)) / float(max_depth)) * depth).astype(np.float32)

    exclusion_mask = None
    mask_preview = None
    if exclude_black:
        # Classify the map after inversion, contrast, brightness, resizing and
        # gamma so the threshold always matches the effective relief preview.
        exclusion_mask = normalized <= (int(black_mask_threshold) / 255.0)
        # A masked sample is stock, not a deep cut. Keeping its requested
        # surface at Z0 also makes cutter compensation preserve the region.
        depth[exclusion_mask] = 0.0
        z[exclusion_mask] = float(white_offset)

    # Preview the effective map (after inversion and image adjustments), so the
    # image shown to the operator matches the generated Z surface.
    preview = Image.fromarray(np.uint8(np.clip(np.round(normalized * 255.0), 0, 255)), mode="L")
    if exclusion_mask is not None and np.any(exclusion_mask):
        preview_rgb = np.asarray(preview.convert("RGB"), dtype=np.float32).copy()
        excluded_color = np.asarray((238.0, 132.0, 55.0), dtype=np.float32)
        preview_rgb[exclusion_mask] = (
            preview_rgb[exclusion_mask] * 0.34 + excluded_color * 0.66
        )
        mask_preview = Image.fromarray(np.uint8(np.clip(np.round(preview_rgb), 0, 255)), mode="RGB")

    if return_mask:
        return preview, depth, z, exclusion_mask, mask_preview
    return preview, depth, z


@lru_cache(maxsize=16)
def _tool_kernel(step_x, step_y, tool_type, tool_diameter, tool_angle=90.0,
                 tool_tip_diameter=0.0, cut_length=20.0):
    """Create radial cutter profile samples as (dy, dx, surface_raise_mm)."""
    diameter = float(tool_diameter)
    sx, sy = float(step_x), float(step_y)
    tip_diameter = float(tool_tip_diameter)
    flute_length = float(cut_length)
    if not math.isfinite(diameter) or diameter <= 0:
        raise ValueError("El diámetro de herramienta debe ser positivo y finito.")
    if not all(math.isfinite(v) and v > 0 for v in (sx, sy)):
        raise ValueError("El paso físico del mapa debe ser positivo y finito.")
    if not math.isfinite(tip_diameter) or tip_diameter < 0:
        raise ValueError("El diámetro de punta debe ser finito y no negativo.")
    if not math.isfinite(flute_length) or flute_length <= 0:
        raise ValueError("La longitud de corte debe ser positiva y finita.")
    kind = str(tool_type).lower()
    rmax = diameter / 2.0
    tip_r = tip_diameter / 2.0
    if kind in ("v-bit", "vbit", "v", "fresa v"):
        from vbit_tool_model import vbit_profile
        profile = vbit_profile({"tool_type":"V-bit", "diameter":diameter,
            "angle":tool_angle, "tip_diameter":tool_tip_diameter, "cut_length":cut_length})
        angle = float(profile["angle"])
        tangent = float(profile["tan_half"])
        tip_r = float(profile["tip_radius"])
        rmax = float(profile["cone_top_radius"])
    elif kind in ("ball", "ballnose", "esférica", "esferica"):
        kind = "ball"
    elif kind in ("flat", "plana", "endmill"):
        kind = "flat"
    else:
        raise ValueError(f"Tipo de herramienta desconocido: {tool_type}")

    rx = max(1, int(math.ceil(rmax / step_x)))
    ry = max(1, int(math.ceil(rmax / step_y)))
    kernel = []
    for dy in range(-ry, ry + 1):
        for dx in range(-rx, rx + 1):
            r = math.hypot(dx * step_x, dy * step_y)
            if r > rmax + 1e-9:
                continue
            if kind == "flat":
                rise = 0.0
            elif kind == "ball":
                R = diameter / 2.0
                rise = R - math.sqrt(max(0.0, R * R - r * r))
            else:  # truncated V cutter
                rise = max(0.0, r - tip_r) / math.tan(math.radians(float(tool_angle) / 2.0))
            kernel.append((dy, dx, float(rise)))
    # Immutable samples allow safe reuse by compensation and stock sweep.
    return tuple(kernel), rmax


@lru_cache(maxsize=16)
def _tool_morphology(kernel):
    """Build immutable SciPy morphology arrays once for a cutter kernel."""
    pad_y = max(abs(sample[0]) for sample in kernel)
    pad_x = max(abs(sample[1]) for sample in kernel)
    shape = (2 * pad_y + 1, 2 * pad_x + 1)
    footprint = np.zeros(shape, dtype=bool)
    structure = np.zeros(shape, dtype=np.float32)
    for dy, dx, rise in kernel:
        y, x = dy + pad_y, dx + pad_x
        footprint[y, x] = True
        structure[y, x] = -rise
    # Cached arrays are shared across calls: prevent accidental mutation.
    footprint.setflags(write=False)
    structure.setflags(write=False)
    return footprint, structure, pad_y, pad_x


def _tool_contact_radius_at_depth(tool_type, tool_diameter, tool_angle,
                                  tool_tip_diameter, depth, maximum_radius=None):
    """Maximum horizontal cutter reach at the deepest surface-link engagement."""
    kind = str(tool_type).lower()
    diameter = float(tool_diameter)
    depth = max(0.0, float(depth))
    radius = diameter * 0.5
    if kind in ("flat", "plana", "endmill"):
        return radius
    if kind in ("ball", "ballnose", "esférica", "esferica"):
        engaged = min(depth, radius)
        return math.sqrt(max(0.0, 2.0 * radius * engaged - engaged * engaged))
    tip_radius = max(0.0, float(tool_tip_diameter) * 0.5)
    cone_radius = tip_radius + depth * math.tan(math.radians(float(tool_angle) * 0.5))
    return min(radius if maximum_radius is None else float(maximum_radius), cone_radius)


def _segment_sweep_clearance_lift(p0, p1, target_surface, step_x, step_y,
                                   x_left, y_top, tool_type, tool_diameter,
                                   tool_angle=90.0, tool_tip_diameter=0.0, tool_cut_length=20.0,
                                   tool_profile=None):
    """Return endpoint Z lifts needed to keep one linear G1 sweep above the target.

    For every heightmap sample touched by the cutter, minimize the cutter's
    swept surface along the complete segment. The cutter profile plus linear
    Z interpolation is convex along a segment, so a vectorized golden-section
    search finds its minimum without relying on fixed-distance sampling.
    """
    x0, y0, z0 = map(float, p0[:3])
    x1, y1, z1 = map(float, p1[:3])
    sx, sy = float(step_x), float(step_y)
    kind = str(tool_type).lower()
    diameter = float(tool_diameter)
    radius = diameter * 0.5
    tip_radius = max(0.0, float(tool_tip_diameter) * 0.5)
    tangent = math.tan(math.radians(float(tool_angle) * 0.5))
    if kind in ("flat", "plana", "endmill"):
        profile_kind = "flat"
    elif kind in ("ball", "ballnose", "esférica", "esferica"):
        profile_kind = "ball"
    else:
        profile_kind = "vbit"
        if tool_profile is None:
            from vbit_tool_model import vbit_profile
            tool_profile = vbit_profile({"tool_type": "V-bit", "diameter": diameter,
                "angle": tool_angle, "tip_diameter": tool_tip_diameter, "cut_length": tool_cut_length})
        radius = float(tool_profile["cone_top_radius"])
        tip_radius = float(tool_profile["tip_radius"])
        tangent = float(tool_profile["tan_half"])

    rows, cols = target_surface.shape
    vx, vy = x1 - x0, y1 - y0
    length_sq = vx * vx + vy * vy
    if length_sq <= 1e-18 or radius <= 0:
        return 0.0, 0.0
    # Raster runs connect adjacent grid centres. With constant Z, every
    # sampled target cell is closest to one of the segment endpoints, whose
    # discrete compensation already guarantees clearance.
    if abs(z1 - z0) <= 1e-9:
        return 0.0, 0.0

    col0 = int(math.ceil((min(x0, x1) - radius - x_left) / sx - 0.5))
    col1 = int(math.floor((max(x0, x1) + radius - x_left) / sx - 0.5))
    row0 = int(math.ceil((y_top - max(y0, y1) - radius) / sy - 0.5))
    row1 = int(math.floor((y_top - min(y0, y1) + radius) / sy - 0.5))
    if row0 > row1 or col0 > col1:
        return 0.0, 0.0
    minimum_z = min(z0, z1) + 1e-7
    # Most raster segments are already deep enough relative to their local
    # stock neighbourhood. When the complete cutter neighbourhood is inside
    # the map, a strided-view maximum can approve a segment without allocating
    # coordinate vectors, padding grids or float point arrays.
    if row0 >= 0 and col0 >= 0 and row1 < rows and col1 < cols:
        local_stock = target_surface[row0:row1 + 1, col0:col1 + 1]
        if local_stock.size == 0 or float(np.max(local_stock)) <= minimum_z:
            return 0.0, 0.0

    row_values = np.arange(row0, row1 + 1, dtype=np.intp)
    col_values = np.arange(col0, col1 + 1, dtype=np.intp)
    target_grid = np.zeros((row_values.size, col_values.size), dtype=np.float32)
    valid_rows = np.flatnonzero((row_values >= 0) & (row_values < rows))
    valid_cols = np.flatnonzero((col_values >= 0) & (col_values < cols))
    if valid_rows.size and valid_cols.size:
        target_grid[np.ix_(valid_rows, valid_cols)] = target_surface[
            np.ix_(row_values[valid_rows], col_values[valid_cols])
        ]
    target_flat = target_grid.ravel()
    if float(np.max(target_flat)) <= minimum_z:
        return 0.0, 0.0
    # Keep only relevant map samples before constructing their XY coordinates.
    # This avoids four full-size integer index grids and two full-size float
    # coordinate arrays for every segment in a long raster run.
    sample_indices = np.flatnonzero(target_flat > minimum_z)
    if not sample_indices.size:
        return 0.0, 0.0
    sample_rows, sample_cols = np.divmod(sample_indices, col_values.size)
    qx = x_left + (col_values[sample_cols].astype(np.float64) + 0.5) * sx
    qy = y_top - (row_values[sample_rows].astype(np.float64) + 0.5) * sy
    target = target_flat[sample_indices].astype(np.float64)

    px, py = qx - x0, qy - y0
    projection = (px * vx + py * vy) / length_sq
    perpendicular_sq = np.maximum(0.0, px * px + py * py - projection * projection * length_sq)
    inside = perpendicular_sq <= radius * radius + 1e-10
    if not np.any(inside):
        return 0.0, 0.0
    qx, qy, target = qx[inside], qy[inside], target[inside]
    projection, perpendicular_sq = projection[inside], perpendicular_sq[inside]
    nearest_distance = np.sqrt(perpendicular_sq)
    if profile_kind == "flat":
        nearest_rise = np.zeros_like(nearest_distance)
    elif profile_kind == "ball":
        nearest_rise = radius - np.sqrt(np.maximum(
            0.0, radius * radius - nearest_distance * nearest_distance
        ))
    else:
        nearest_rise = np.maximum(0.0, nearest_distance - tip_radius) / tangent
    # min(Z on segment) + min(profile over segment) is a cheap lower bound.
    # Samples above this bound are the only ones requiring exact minimization.
    potential = target > min(z0, z1) + nearest_rise + 1e-7
    if not np.any(potential):
        return 0.0, 0.0
    qx, qy, target = qx[potential], qy[potential], target[potential]
    projection, perpendicular_sq = projection[potential], perpendicular_sq[potential]
    half_span = np.sqrt(np.maximum(0.0, radius * radius - perpendicular_sq) / length_sq)
    lower = np.maximum(0.0, projection - half_span)
    upper = np.minimum(1.0, projection + half_span)
    intersects = lower <= upper
    if not np.any(intersects):
        return 0.0, 0.0
    qx, qy, target = qx[intersects], qy[intersects], target[intersects]
    lower, upper = lower[intersects], upper[intersects]

    def surface_at(t):
        px_t = x0 + t * vx
        py_t = y0 + t * vy
        distance = np.hypot(qx - px_t, qy - py_t)
        z = z0 + t * (z1 - z0)
        if profile_kind == "flat":
            rise = np.zeros_like(distance)
        elif profile_kind == "ball":
            rise = radius - np.sqrt(np.maximum(0.0, radius * radius - distance * distance))
        else:
            rise = np.maximum(0.0, distance - tip_radius) / tangent
        return z + rise

    if profile_kind == "flat":
        t_star = np.where(z1 < z0, upper, lower)
    else:
        left, right = lower.copy(), upper.copy()
        golden = (math.sqrt(5.0) - 1.0) * 0.5
        a = right - golden * (right - left)
        b = left + golden * (right - left)
        fa, fb = surface_at(a), surface_at(b)
        for _ in range(20):
            choose_left = fa <= fb
            old_left, old_right = left, right
            old_a, old_b = a, b
            new_left = np.where(choose_left, old_left, old_a)
            new_right = np.where(choose_left, old_b, old_right)
            new_a = np.where(
                choose_left,
                new_right - golden * (new_right - new_left),
                old_b,
            )
            new_b = np.where(
                choose_left,
                old_a,
                new_left + golden * (new_right - new_left),
            )
            left, right, a, b = new_left, new_right, new_a, new_b
            fa = surface_at(a)
            fb = surface_at(b)
        t_star = 0.5 * (left + right)

    minimum_surface = surface_at(t_star)
    deficit = np.maximum(0.0, target - minimum_surface)
    if not np.any(deficit > 1e-6):
        return 0.0, 0.0
    denom = np.maximum(1e-12, (1.0 - t_star) ** 2 + t_star ** 2)
    lift0 = np.max(deficit * (1.0 - t_star) / denom)
    lift1 = np.max(deficit * t_star / denom)
    return float(lift0), float(lift1)


def _enforce_continuous_run_clearance(runs, target_surface, toolpath_z,
                                      step_x, step_y, x_left, y_top,
                                      tool_type, tool_diameter, tool_angle,
                                      tool_tip_diameter, tool_cut_length=20.0,
                                      diagnostics=None):
    """Lift raster nodes only where the continuous cutter sweep needs clearance."""
    changed = 0
    checked = skipped_flat = 0
    kind = str(tool_type).lower()
    shared_tool_profile = None
    if kind in ("v-bit", "vbit", "v", "fresa v"):
        # The profile is invariant throughout the operation; normalising it
        # inside every segment was repeated work on detailed V-bit heightmaps.
        from vbit_tool_model import vbit_profile
        shared_tool_profile = vbit_profile({"tool_type": "V-bit", "diameter": tool_diameter,
            "angle": tool_angle, "tip_diameter": tool_tip_diameter, "cut_length": tool_cut_length})
    for run in runs:
        pts = run["pts"]
        for index in range(len(pts) - 1):
            p0, p1 = pts[index], pts[index + 1]
            # Constant-Z segments are already protected by the node-wise
            # cutter-envelope compensation. Skip the full sweep checker.
            if abs(float(p1[2]) - float(p0[2])) <= 1e-9:
                skipped_flat += 1
                continue
            checked += 1
            segment_changed = False
            for _ in range(8):
                p0, p1 = pts[index], pts[index + 1]
                lift0, lift1 = _segment_sweep_clearance_lift(
                    p0, p1, target_surface, step_x, step_y, x_left, y_top,
                    tool_type, tool_diameter, tool_angle, tool_tip_diameter,
                    tool_cut_length, tool_profile=shared_tool_profile,
                )
                if lift0 <= 1e-6 and lift1 <= 1e-6:
                    break
                z0 = min(0.0, float(p0[2]) + lift0)
                z1 = min(0.0, float(p1[2]) + lift1)
                pts[index] = (*p0[:2], z0, *p0[3:])
                pts[index + 1] = (*p1[:2], z1, *p1[3:])
                toolpath_z[int(p0[3]), int(p0[4])] = z0
                toolpath_z[int(p1[3]), int(p1[4])] = z1
                segment_changed = True
            else:
                # If numerical convergence is unusually slow, leave this tiny
                # segment at the stock plane rather than emit an uncertain cut.
                p0, p1 = pts[index], pts[index + 1]
                pts[index] = (*p0[:2], 0.0, *p0[3:])
                pts[index + 1] = (*p1[:2], 0.0, *p1[3:])
                toolpath_z[int(p0[3]), int(p0[4])] = 0.0
                toolpath_z[int(p1[3]), int(p1[4])] = 0.0
                segment_changed = True
            if segment_changed:
                changed += 1
    if diagnostics is not None:
        diagnostics.update({
            "segments_checked": int(checked),
            "constant_z_segments_skipped": int(skipped_flat),
            "segments_lifted": int(changed),
        })
    return changed


def compensate_toolpath_heightmap(z_map, step_x, step_y, tool_type="flat",
                                  tool_diameter=3.175, tool_angle=90.0,
                                  tool_tip_diameter=0.0, cut_length=20.0,
                                  minimum_cut=0.03):
    """Compute cutter-centre Z using a conservative inverse cutter envelope.

    Positive/white map samples are treated as uncut stock at Z0. The centre
    height is the maximum of (desired surface - cutter profile) over the cutter
    footprint. This prevents a cutter from gouging neighbouring higher stock.
    """
    desired = np.asarray(z_map, dtype=np.float32)
    if desired.ndim != 2 or not desired.size or not np.all(np.isfinite(desired)):
        raise ValueError("Mapa Z inválido: debe ser una matriz 2D no vacía y finita.")
    if not math.isfinite(float(minimum_cut)) or float(minimum_cut) < 0:
        raise ValueError("La profundidad mínima útil debe ser finita y no negativa.")
    target = np.minimum(desired, 0.0).astype(np.float32)
    kernel, radius = _tool_kernel(step_x, step_y, tool_type, tool_diameter,
                                  tool_angle, tool_tip_diameter, cut_length)
    h, w = target.shape
    estimated_ops = h * w * len(kernel)
    if estimated_ops > 450_000_000:
        raise ValueError("La compensación de esta herramienta a esta resolución requiere demasiadas operaciones. Aumenta el paso raster o reduce la resolución.")
    if ndimage is not None:
        footprint, structure, pad_y, pad_x = _tool_morphology(kernel)
        # grey_dilation computes max(target + structure) with zero stock beyond the map.
        centre = ndimage.grey_dilation(target, footprint=footprint, structure=structure,
                                       mode="constant", cval=0.0).astype(np.float32)
    else:
        padded = np.pad(target, ((pad_y, pad_y), (pad_x, pad_x)), mode="constant", constant_values=0.0)
        centre = np.full((h, w), -np.inf, dtype=np.float32)
        for dy, dx, rise in kernel:
            ys = slice(pad_y + dy, pad_y + dy + h)
            xs = slice(pad_x + dx, pad_x + dx + w)
            np.maximum(centre, padded[ys, xs] - rise, out=centre)
        centre[~np.isfinite(centre)] = 0.0
    active = centre < -float(minimum_cut)
    return centre.astype(np.float32), target, active, radius


def simulate_tool_sweep(toolpath_z, step_x, step_y, tool_type="flat",
                        tool_diameter=3.175, tool_angle=90.0,
                        tool_tip_diameter=0.0, cut_length=20.0):
    """Simulate the remaining stock surface from a centre-height map."""
    centre = np.asarray(toolpath_z, dtype=np.float32)
    if centre.ndim != 2 or not centre.size or not np.all(np.isfinite(centre)):
        raise ValueError("El mapa de trayectoria debe ser una matriz 2D no vacía y finita.")
    kernel, _ = _tool_kernel(step_x, step_y, tool_type, tool_diameter,
                             tool_angle, tool_tip_diameter, cut_length)
    h, w = centre.shape
    estimated_ops = h * w * len(kernel)
    if estimated_ops > 450_000_000:
        raise ValueError("La simulación de esta herramienta a esta resolución requiere demasiadas operaciones. Aumenta el paso raster o reduce la resolución.")
    if ndimage is not None:
        footprint, structure, pad_y, pad_x = _tool_morphology(kernel)
        # grey_erosion computes min(centre - structure) = min(centre + cutter profile).
        result = ndimage.grey_erosion(centre, footprint=footprint, structure=structure,
                                      mode="constant", cval=0.0).astype(np.float32)
    else:
        result = np.zeros((h, w), dtype=np.float32)
        for dy, dx, rise in kernel:
            cy0, cy1 = max(0, -dy), min(h, h - dy)
            cx0, cx1 = max(0, -dx), min(w, w - dx)
            if cy1 <= cy0 or cx1 <= cx0:
                continue
            qy0, qy1 = cy0 + dy, cy1 + dy
            qx0, qx1 = cx0 + dx, cx1 + dx
            cut_surface = centre[cy0:cy1, cx0:cx1] + rise
            dst = result[qy0:qy1, qx0:qx1]
            np.minimum(dst, cut_surface, out=dst)
    return np.minimum(result, 0.0).astype(np.float32)


def shaded_relief(depth_map, max_depth, azimuth_deg=315.0, elevation_deg=42.0, exaggeration=1.0):
    """2.5D shaded height image."""
    d = np.asarray(depth_map, dtype=np.float32)
    if d.ndim != 2:
        raise ValueError("Mapa de profundidad 2D esperado")
    if d.size == 0:
        return np.zeros((1, 1, 3), dtype=np.uint8)
    z = -d * float(exaggeration)
    gy, gx = np.gradient(z)
    nx, ny, nz = -gx, -gy, np.ones_like(z)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz)
    nx /= norm; ny /= norm; nz /= norm
    az = math.radians(azimuth_deg); el = math.radians(elevation_deg)
    lx = math.cos(el) * math.cos(az); ly = math.cos(el) * math.sin(az); lz = math.sin(el)
    diffuse = np.clip(nx * lx + ny * ly + nz * lz, 0, 1)
    intensity = 0.25 + 0.75 * diffuse
    base = 205 - 75 * np.clip(d / max(float(max_depth), 1e-6), 0, 1)
    rgb = np.clip(base * intensity, 0, 255).astype(np.uint8)
    return np.repeat(rgb[:, :, None], 3, axis=2)


def _extract_runs(active, zmap, size_x_mm, size_y_mm, x_left=None, y_top=None):
    """Extract contiguous raster rows into compact float32 point buffers.

    A Python tuple per active pixel can consume hundreds of megabytes for a
    dense 2.5M-cell relief. A contiguous five-column NumPy buffer stores the
    same X/Y/Z/row/column data in 20 bytes per point and supports reversed
    traversal through a zero-copy negative-stride view.
    """
    rows, cols = active.shape
    sx, sy = size_x_mm / cols, size_y_mm / rows
    x0 = -size_x_mm / 2.0 if x_left is None else x_left
    y0 = size_y_mm / 2.0 if y_top is None else y_top
    runs = []
    for row in range(rows):
        cols_active = np.flatnonzero(active[row])
        if not len(cols_active):
            continue
        a = b = int(cols_active[0])
        groups = []
        for v in cols_active[1:]:
            c = int(v)
            if c == b + 1:
                b = c
            else:
                groups.append((a, b))
                a = b = c
        groups.append((a, b))
        y = y0 - (row + 0.5) * sy
        for a, b in groups:
            columns = np.arange(a, b + 1, dtype=np.int32)
            pts = np.empty((columns.size, 5), dtype=np.float32)
            pts[:, 0] = x0 + (columns.astype(np.float64) + 0.5) * sx
            pts[:, 1] = y
            pts[:, 2] = zmap[row, a:b + 1]
            pts[:, 3] = row
            pts[:, 4] = columns
            runs.append({"row": row, "pts": pts})
    return runs



def _linear_bottom_up_order(runs, bidirectional=True):
    """Order raster runs from the lowest image row to the highest.

    Image row zero is +Y, so descending row indices machine from -Y towards
    +Y. Adjacent rows alternate X direction (serpentine raster); disconnected
    runs remain in their row's left-to-right or right-to-left sequence instead
    of being reordered by nearest-neighbour distance.
    """
    if not runs:
        return []
    by_row = {}
    for run in runs:
        by_row.setdefault(int(run["row"]), []).append(run)

    ordered = []
    rows = sorted(by_row, reverse=True)
    for row_index, row in enumerate(rows):
        row_runs = sorted(
            by_row[row],
            key=lambda run: float(run["pts"][0][0]),
        )
        reverse_row = bool(bidirectional and row_index % 2 == 1)
        if reverse_row:
            row_runs.reverse()
        for run in row_runs:
            points = run["pts"][::-1] if reverse_row else run["pts"]
            ordered.append({"row": row, "pts": points})
    return ordered


def _nearest_order(runs, start_xy, bidirectional=True, link_context=None):
    """Order runs by proximity, optionally estimating the cost of safe links.

    With link_context each candidate transition is costed as a surface-following
    cut link or a retract/rapid/plunge. A KD-tree supplies nearby candidates;
    the search expands until no unseen endpoint can beat the current best
    transition-time lower bound.
    """
    if len(runs) <= 1:
        return runs
    endpoint_points, endpoint_meta = [], []
    for i, run in enumerate(runs):
        pts = run["pts"]
        endpoint_points.append((pts[0][0], pts[0][1])); endpoint_meta.append((i, False))
        if bidirectional:
            endpoint_points.append((pts[-1][0], pts[-1][1])); endpoint_meta.append((i, True))
    points = np.asarray(endpoint_points, dtype=float)
    tree = cKDTree(points) if cKDTree is not None else None
    remaining = set(range(len(runs)))
    ordered = []
    current = np.asarray(start_xy, dtype=float)
    current_z = float(link_context.get("z_safe", 0.0)) if link_context else 0.0

    def transition_cost(run_idx, reverse):
        run_pts = runs[run_idx]["pts"]
        start = run_pts[-1] if reverse else run_pts[0]
        if link_context is None:
            return (start[0] - current[0]) ** 2 + (start[1] - current[1]) ** 2
        cfg = link_context
        dx, dy = start[0] - current[0], start[1] - current[1]
        xy_distance = math.hypot(dx, dy)
        if not ordered:
            # The first approach is deliberately made at F300, then plunges.
            return (xy_distance / 300.0
                    + abs(cfg["z_safe"] - cfg["z_travel"]) / 300.0
                    + abs(cfg["z_travel"] - start[2]) / cfg["feed_plunge"])
        link = _safe_link_points(
            (float(current[0]), float(current[1]), current_z), start[:3],
            cfg["active"], cfg["zmap"], cfg["size_x_mm"], cfg["size_y_mm"],
            cfg["x_left"], cfg["y_top"], cfg.get("link_tool_radius_mm", 0.0))
        if link is not None:
            previous = (float(current[0]), float(current[1]), current_z)
            distance = 0.0
            for point in [*link, start[:3]]:
                distance += math.dist(previous, point[:3])
                previous = point[:3]
            return distance / cfg["feed_cut"]
        return (abs(current_z - cfg["z_travel"]) / cfg["rapid"]
                + xy_distance / cfg["rapid"]
                + abs(cfg["z_travel"] - start[2]) / cfg["feed_plunge"])

    while remaining:
        if tree is not None:
            k = min(16, len(points))
            chosen = None
            best_cost = float("inf")
            while True:
                distances, idxs = tree.query(current, k=k)
                candidates = []
                for distance, idx in zip(np.atleast_1d(distances), np.atleast_1d(idxs)):
                    run_idx, reverse = endpoint_meta[int(idx)]
                    if run_idx in remaining:
                        candidates.append((run_idx, reverse, float(distance)))
                for run_idx, reverse, _ in candidates:
                    cost = transition_cost(run_idx, reverse)
                    if cost < best_cost:
                        best_cost, chosen = cost, (run_idx, reverse)
                if k >= len(points):
                    break
                if candidates and link_context is None:
                    break
                if candidates:
                    # Any unseen route costs at least its Euclidean distance divided
                    # by the fastest XY feed; stop once that lower bound is no better.
                    lower_bound = float(np.max(np.atleast_1d(distances))) / max(
                        float(link_context["feed_cut"]), float(link_context["rapid"]))
                    if chosen is not None and best_cost <= lower_bound:
                        break
                # The nearest endpoints may all belong to already-consumed runs.
                # Expand instead of returning an empty choice.
                k = min(len(points), k * 2)
        else:
            chosen = None
            best_cost = float("inf")
            for run_idx in remaining:
                pts = runs[run_idx]["pts"]
                ends = [(pts[0], False)] + ([(pts[-1], True)] if bidirectional else [])
                for _, reverse in ends:
                    cost = transition_cost(run_idx, reverse)
                    if cost < best_cost:
                        best_cost, chosen = cost, (run_idx, reverse)
        run_idx, reverse = chosen
        run = runs[run_idx]
        # NumPy runs reverse as a view (no per-point tuple/list copies).
        pts = run["pts"][::-1] if reverse else run["pts"]
        ordered.append({"row": run["row"], "pts": pts})
        current[:] = (pts[-1][0], pts[-1][1])
        current_z = float(pts[-1][2])
        remaining.remove(run_idx)
    return ordered


def _sample_z_bilinear(zmap, x, y, size_x_mm, size_y_mm, x_left=None, y_top=None):
    rows, cols = zmap.shape
    xl = -size_x_mm / 2.0 if x_left is None else x_left
    yt = size_y_mm / 2.0 if y_top is None else y_top
    fx = (x - xl) / size_x_mm * cols - 0.5
    fy = (yt - y) / size_y_mm * rows - 0.5
    fx = min(cols - 1.0, max(0.0, fx)); fy = min(rows - 1.0, max(0.0, fy))
    x0, y0 = int(math.floor(fx)), int(math.floor(fy))
    x1, y1 = min(cols - 1, x0 + 1), min(rows - 1, y0 + 1)
    tx, ty = fx - x0, fy - y0
    a = zmap[y0, x0] * (1 - tx) + zmap[y0, x1] * tx
    b = zmap[y1, x0] * (1 - tx) + zmap[y1, x1] * tx
    return float(a * (1 - ty) + b * ty)


def _supercover_grid_cells(x0, y0, x1, y1, x_left, y_top, step_x, step_y, rows, cols):
    """Return every grid cell touched by a segment, including corner contacts."""
    gx0, gy0 = (x0 - x_left) / step_x, (y_top - y0) / step_y
    gx1, gy1 = (x1 - x_left) / step_x, (y_top - y1) / step_y
    dx, dy = gx1 - gx0, gy1 - gy0
    col, row = int(math.floor(gx0)), int(math.floor(gy0))
    end_col, end_row = int(math.floor(gx1)), int(math.floor(gy1))
    step_col = 1 if dx > 0 else (-1 if dx < 0 else 0)
    step_row = 1 if dy > 0 else (-1 if dy < 0 else 0)
    t_delta_col = abs(1.0 / dx) if step_col else float("inf")
    t_delta_row = abs(1.0 / dy) if step_row else float("inf")
    next_col_boundary = col + 1 if step_col > 0 else col
    next_row_boundary = row + 1 if step_row > 0 else row
    t_max_col = ((next_col_boundary - gx0) / dx) if step_col else float("inf")
    t_max_row = ((next_row_boundary - gy0) / dy) if step_row else float("inf")
    cells, seen = [], set()
    along_vertical_boundary = (
        abs(dx) < 1e-12 and abs(gx0 - round(gx0)) < 1e-9
    )
    along_horizontal_boundary = (
        abs(dy) < 1e-12 and abs(gy0 - round(gy0)) < 1e-9
    )

    def add_cell(r, c):
        row_candidates = (r, r - 1) if along_horizontal_boundary else (r,)
        col_candidates = (c, c - 1) if along_vertical_boundary else (c,)
        for rr in row_candidates:
            for cc in col_candidates:
                if 0 <= rr < rows and 0 <= cc < cols and (rr, cc) not in seen:
                    seen.add((rr, cc))
                    cells.append((rr, cc))

    def add_boundary_neighbours(gx, gy):
        base_col, base_row = int(math.floor(gx)), int(math.floor(gy))
        col_candidates = [base_col]
        row_candidates = [base_row]
        if abs(gx - round(gx)) < 1e-9:
            col_candidates.append(int(round(gx)) - 1)
        if abs(gy - round(gy)) < 1e-9:
            row_candidates.append(int(round(gy)) - 1)
        for r in row_candidates:
            for c in col_candidates:
                add_cell(r, c)

    add_boundary_neighbours(gx0, gy0)
    limit = rows + cols + abs(end_row - row) + abs(end_col - col) + 4
    for _ in range(limit):
        if (row, col) == (end_row, end_col):
            break
        if t_max_col < t_max_row - 1e-12:
            col += step_col
            t_max_col += t_delta_col
            add_cell(row, col)
        elif t_max_row < t_max_col - 1e-12:
            row += step_row
            t_max_row += t_delta_row
            add_cell(row, col)
        else:
            # At a grid corner the centreline touches both side cells as well
            # as the diagonal destination cell.
            add_cell(row, col + step_col)
            add_cell(row + step_row, col)
            col += step_col
            row += step_row
            t_max_col += t_delta_col
            t_max_row += t_delta_row
            add_cell(row, col)
    add_boundary_neighbours(gx1, gy1)
    return cells


def _link_swept_height_is_safe(x0, y0, z0, x1, y1, z1, zmap,
                                 x_left, y_top, step_x, step_y, tool_radius_mm):
    """Check a short linear link segment against nearby compensated heights.

    Each candidate G1 segment is subdivided to at most 0.45 grid cells. The
    cutter reach plus half a cell diagonal covers the complete bilinear sample
    patch. Vectorized bounds checks keep high-resolution links inexpensive.
    """
    radius = float(tool_radius_mm)
    if radius <= 0:
        return True
    rows, cols = zmap.shape
    half_diagonal = 0.5 * math.hypot(step_x, step_y)
    reach = radius + half_diagonal
    segment_min_z = min(float(z0), float(z1))
    threshold = segment_min_z + 1e-6

    col_min = max(0, int(math.ceil((min(x0, x1) - reach - x_left) / step_x - 0.5)))
    col_max = min(cols - 1, int(math.floor((max(x0, x1) + reach - x_left) / step_x - 0.5)))
    row_min = max(0, int(math.ceil((y_top - max(y0, y1) - reach) / step_y - 0.5)))
    row_max = min(rows - 1, int(math.floor((y_top - min(y0, y1) + reach) / step_y - 0.5)))
    if row_min > row_max or col_min > col_max:
        return True

    patch = zmap[row_min:row_max + 1, col_min:col_max + 1]
    if not np.any(patch > threshold):
        return True

    vx, vy = x1 - x0, y1 - y0
    length_sq = vx * vx + vy * vy
    # Process bounded row blocks. A large cutter/long link can create a very
    # wide candidate patch; flattening the whole patch with np.nonzero would
    # allocate two coordinate arrays proportional to every active cell.
    max_candidate_cells = 65_536
    chunk_rows = max(1, min(64, max_candidate_cells // max(1, patch.shape[1])))
    collision_limit_sq = reach * reach + 1e-12
    patch_width = patch.shape[1]
    for row_offset in range(0, patch.shape[0], chunk_rows):
        block = patch[row_offset:row_offset + chunk_rows]
        flat_indices = np.flatnonzero(block > threshold)
        if flat_indices.size == 0:
            continue
        sample_rows = row_min + row_offset + flat_indices // patch_width
        sample_cols = col_min + flat_indices % patch_width
        cx = x_left + (sample_cols.astype(np.float64) + 0.5) * step_x
        cy = y_top - (sample_rows.astype(np.float64) + 0.5) * step_y
        if length_sq > 1e-18:
            fractions = np.clip(((cx - x0) * vx + (cy - y0) * vy) / length_sq, 0.0, 1.0)
            qx, qy = x0 + fractions * vx, y0 + fractions * vy
        else:
            qx, qy = x0, y0
        distance_sq = (cx - qx) ** 2 + (cy - qy) ** 2
        if np.any(distance_sq <= collision_limit_sq):
            return False
    return True

def _safe_link_points(current, start, active, zmap, size_x_mm, size_y_mm, x_left=None, y_top=None, tool_radius_mm=0.0):
    """Return intermediate surface-following points only if the whole link is active."""
    dx, dy = start[0] - current[0], start[1] - current[1]
    dist = math.hypot(dx, dy)
    if dist < 1e-5:
        return []
    rows, cols = active.shape
    xl = -size_x_mm / 2.0 if x_left is None else x_left
    yt = size_y_mm / 2.0 if y_top is None else y_top
    sx, sy = size_x_mm / cols, size_y_mm / rows
    touched_cells = _supercover_grid_cells(
        current[0], current[1], start[0], start[1],
        xl, yt, sx, sy, rows, cols,
    )
    if any(not active[row, col] for row, col in touched_cells):
        return None
    count = max(2, int(math.ceil(dist / max(min(sx, sy) * 0.45, 1e-6))))
    links = []
    for j in range(1, count):
        t = j / count
        x, y = current[0] + dx * t, current[1] + dy * t
        col = int((x - xl) / sx)
        row = int((yt - y) / sy)
        if not (0 <= row < rows and 0 <= col < cols and active[row, col]):
            return None
        links.append((x, y, _sample_z_bilinear(zmap, x, y, size_x_mm, size_y_mm, x_left, y_top)))
    # Validate each actual linear G-code segment, including the complete cutter
    # footprint. Bilinear centre-height interpolation alone can dip below a
    # nearby sample's compensated height between two generated link points.
    if float(tool_radius_mm) > 0:
        points = [current, *links, start]
        for a, b in zip(points, points[1:]):
            if not _link_swept_height_is_safe(
                a[0], a[1], a[2], b[0], b[1], b[2], zmap,
                xl, yt, sx, sy, tool_radius_mm,
            ):
                return None
    # The final endpoint is supplied by the next run.
    return links


def _format_time(minutes):
    secs = max(0, int(round(minutes * 60)))
    return f"{secs // 3600}h {(secs % 3600) // 60:02d}min {secs % 60:02d}s"


def zdepth_grid(size_x_mm, size_y_mm, step_mm, resolution):
    """Rejilla Z-Depth (res, nx, ny): el lado largo usa ``res`` celdas y las celdas son cuadradas."""
    long_side = max(float(size_x_mm), float(size_y_mm))
    res = max(8, min(2500, int(resolution), int(round(long_side / float(step_mm)))))
    cell = long_side / res
    return res, max(1, int(round(size_x_mm / cell))), max(1, int(round(size_y_mm / cell)))


def generate_zdepth_gcode(input_path, output_path, *, size_x_mm=250.0, size_y_mm=None,
        resolution=500, max_depth=5.0, white_offset=1.0, gamma=1.0, contrast=1.0,
        brightness=0.0, invert=False, keep_ratio=True, crop_black=False, black_threshold=0,
        exclude_black=False, black_mask_threshold=24,
        step_mm=0.5, feed_cut=3000.0, feed_plunge=700.0, rapid=5000.0,
        z_safe=10.0, z_travel=1.0, spindle=10000, raster_mode="bidirectional",
        tool_type="flat", tool_diameter=3.175, tool_angle=90.0,
        tool_tip_diameter=0.0, tool_cut_length=20.0, min_depth_useful=0.03,
        compensate_tool=True, optimize_paths=False, origin=(0.5, 0.5)):
    """Prepare compensated heightmap, order raster bottom-up and emit safe segmented G-code."""
    size_y_mm = float(size_y_mm if size_y_mm is not None else size_x_mm)
    numeric = {"size X": size_x_mm, "size Y": size_y_mm, "max depth": max_depth,
        "offset": white_offset, "step": step_mm, "feed": feed_cut, "plunge": feed_plunge,
        "rapid": rapid, "Z safe": z_safe, "Z travel": z_travel, "tool dia": tool_diameter,
        "tool angle": tool_angle, "tip dia": tool_tip_diameter, "cut length": tool_cut_length,
        "min useful depth": min_depth_useful}
    for name, val in numeric.items():
        if not math.isfinite(float(val)):
            raise ValueError(f"{name} no es finito")
        if name in ("offset", "min useful depth", "tip dia") and float(val) < 0:
            raise ValueError(f"{name} no puede ser negativo")
        elif name not in ("offset", "min useful depth", "tip dia") and float(val) <= 0:
            raise ValueError(f"{name} debe ser positivo")
    if not 0 < float(tool_angle) < 180:
        raise ValueError("Ángulo V debe estar entre 0 y 180 grados")
    if z_safe <= z_travel or z_travel <= 0:
        raise ValueError("Z seguridad debe ser superior a Z desplazamiento, y Z desplazamiento debe ser positivo")
    if float(tool_cut_length) + 1e-6 < float(max_depth):
        raise ValueError("La profundidad máxima supera la longitud de corte declarada de la herramienta.")
    if str(tool_type).lower() in ("v-bit", "vbit", "v", "fresa v"):
        from vbit_tool_model import vbit_profile
        v_profile = vbit_profile({"tool_type":"V-bit", "diameter":tool_diameter,
            "angle":tool_angle, "tip_diameter":tool_tip_diameter, "cut_length":tool_cut_length})
        usable_v_depth = float(v_profile["cone_height"])
        if float(max_depth) > usable_v_depth + 1e-6:
            raise ValueError(f"La profundidad solicitada ({float(max_depth):g} mm) supera la profundidad geométrica máxima de esta V-bit ({usable_v_depth:.3f} mm), limitada por ángulo, punta y diámetro máximo.")
    # Z de seguridad es una altura positiva de despeje, no el límite de
    # profundidad de corte. El límite Z de máquina se valida sobre el NC final.
    if not 1 <= int(spindle) <= 30000:
        raise ValueError("RPM fuera de rango (1–30000)")
    if raster_mode not in ("bidirectional", "unidirectional"):
        raise ValueError("Estrategia raster desconocida")

    fx, fy = float(origin[0]), float(origin[1])
    if fx not in (0.0, 0.5, 1.0) or fy not in (0.0, 0.5, 1.0):
        raise ValueError("El origen debe ser uno de los nueve puntos (0, 0.5 o 1 en cada eje).")
    res, nx, ny = zdepth_grid(size_x_mm, size_y_mm, step_mm, resolution)
    if nx * ny > 2_500_000:
        raise ValueError("Mapa demasiado grande; aumenta el paso de mecanizado")
    phase_timings_ms = {}
    phase_started = time.perf_counter()
    im, depth, raw_z, exclusion_mask, mask_preview = load_heightmap(
        input_path, res, keep_ratio, invert, gamma, contrast, brightness,
        max_depth, white_offset, crop_black, black_threshold, shape=(ny, nx),
        exclude_black=bool(exclude_black), black_mask_threshold=int(black_mask_threshold),
        return_mask=True,
    )
    phase_timings_ms["map_loading"] = round((time.perf_counter() - phase_started) * 1000.0, 2)
    phase_started = time.perf_counter()
    step_x, step_y = size_x_mm / nx, size_y_mm / ny
    x_left, y_top = -fx * size_x_mm, (1.0 - fy) * size_y_mm

    if compensate_tool:
        toolpath_z, target_surface, active, tool_radius = compensate_toolpath_heightmap(
            raw_z, step_x, step_y, tool_type, tool_diameter, tool_angle,
            tool_tip_diameter, tool_cut_length, min_depth_useful)
    else:
        toolpath_z = np.minimum(raw_z, 0.0).astype(np.float32)
        active = toolpath_z < -float(min_depth_useful)
        target_surface = np.minimum(raw_z, 0.0).astype(np.float32)
        tool_radius = float(tool_diameter) / 2.0
    phase_timings_ms["tool_compensation"] = round((time.perf_counter() - phase_started) * 1000.0, 2)
    phase_started = time.perf_counter()
    runs = _extract_runs(active, toolpath_z, size_x_mm, size_y_mm, x_left, y_top)
    clearance_diagnostics = {}
    if compensate_tool and runs:
        _enforce_continuous_run_clearance(
            runs, target_surface, toolpath_z, step_x, step_y, x_left, y_top,
            tool_type, tool_diameter, tool_angle, tool_tip_diameter, tool_cut_length,
            diagnostics=clearance_diagnostics,
        )
    phase_timings_ms["run_clearance"] = round((time.perf_counter() - phase_started) * 1000.0, 2)
    phase_started = time.perf_counter()
    # Only samples that become actual toolpath points may remove material.
    # Pixels discarded by the minimum-depth threshold remain untouched stock.
    sweep_path_z=np.where(active,toolpath_z,0.0).astype(np.float32)
    simulated = simulate_tool_sweep(sweep_path_z, step_x, step_y, tool_type,
        tool_diameter, tool_angle, tool_tip_diameter, tool_cut_length)
    residual = simulated > target_surface + 0.08
    overcut = simulated < target_surface - 0.08
    phase_timings_ms["tool_sweep_simulation"] = round((time.perf_counter() - phase_started) * 1000.0, 2)
    phase_started = time.perf_counter()

    max_engagement_depth = max(0.0, -float(np.min(toolpath_z[active]))) if active.any() else 0.0
    link_tool_radius = _tool_contact_radius_at_depth(
        tool_type, tool_diameter, tool_angle, tool_tip_diameter,
        max_engagement_depth, maximum_radius=tool_radius,
    )
    link_context = {
        "active": active, "zmap": toolpath_z, "link_tool_radius_mm": link_tool_radius,
        "size_x_mm": size_x_mm, "size_y_mm": size_y_mm,
        "x_left": x_left, "y_top": y_top,
        "z_safe": z_safe, "z_travel": z_travel,
        "rapid": rapid, "feed_cut": feed_cut, "feed_plunge": feed_plunge,
    }
    linear_bottom_up = not bool(optimize_paths)
    ordered = (
        _nearest_order(runs, (0.0, 0.0), raster_mode == "bidirectional", link_context=link_context)
        if optimize_paths else
        _linear_bottom_up_order(runs, bidirectional=(raster_mode == "bidirectional"))
    )
    ordered_rows = sorted({int(run["row"]) for run in ordered}, reverse=True)
    first_line_row = next(
        (row for row in ordered_rows if any(
            int(run["row"]) == row and len(run["pts"]) > 1 for run in ordered
        )),
        ordered_rows[0] if ordered_rows else None,
    )
    first_line_feed = 150.0
    phase_timings_ms["route_planning"] = round((time.perf_counter() - phase_started) * 1000.0, 2)
    phase_started = time.perf_counter()
    lines = [f"(LogoRaster V6.7 Z-Depth | {os.path.basename(input_path)})",
        f"(Generated {datetime.datetime.now():%Y-%m-%d %H:%M})",
        "(Heightmap: black=max depth; white=surface offset; compensated cutter-centre path)",
        f"(Area {size_x_mm:.3f} x {size_y_mm:.3f} mm, centre X{x_left + size_x_mm / 2:g} Y{y_top - size_y_mm / 2:g})",
        f"(Origin X {x_left:g} to {x_left + size_x_mm:g} | Y {y_top - size_y_mm:g} to {y_top:g})",
        f"(Depth {max_depth:.3f} mm; white offset +{white_offset:.3f}; gamma {gamma:.3f})",
        f"(Resolution {nx}x{ny}; spacing X {step_x:.4f}, Y {step_y:.4f} mm; min useful {min_depth_useful:.3f} mm)",
        f"(Tool {tool_type}; dia {tool_diameter:g}; tip {tool_tip_diameter:g}; angle {tool_angle:g}; effective radius {tool_radius:.3f} mm)",
        f"(Cutter compensation {'ON' if compensate_tool else 'OFF'}; nearest-run optimization {'ON' if optimize_paths else 'OFF'})",
        f"(Path order: {'nearest-run' if optimize_paths else 'linear bottom-up raster with alternating row direction'})",
        f"(First complete raster row uses F{first_line_feed:g}, remaining rows use F{feed_cut:g})",
        f"(Black-zone exclusion: {'ON' if exclude_black else 'OFF'}; effective grayscale <= {int(black_mask_threshold)} kept as stock)",
        "(Disconnected areas retract to Z travel; safe connected links follow sampled heightmap)",
        "G21", "G90", "G17", "G94", f"G0 Z{z_safe:.3f}", "G0 X0.000 Y0.000"]

    minutes = 0.0
    rapid_xy_length = cut_length = 0.0
    approach_xy_length = surface_link_length = 0.0
    surface_link_moves = retract_count = 0
    rapid_moves = cut_moves = 0
    current_x = current_y = 0.0
    current_z = float(z_safe)
    first = True
    previous_end = None
    cut_started = bool(ordered)
    if cut_started:
        lines.append(f"S{int(spindle)} M3")

    def emit_g0_z(z):
        nonlocal current_z, minutes, rapid_moves
        if abs(current_z - z) > 1e-6:
            lines.append(f"G0 Z{z:.3f}")
            minutes += abs(z - current_z) / rapid
            current_z = float(z); rapid_moves += 1

    def emit_rapid_xy(x, y):
        nonlocal current_x, current_y, minutes, rapid_xy_length, rapid_moves
        dist = math.hypot(x - current_x, y - current_y)
        if dist > 1e-6:
            lines.append(f"G0 X{x:.3f} Y{y:.3f}")
            minutes += dist / rapid
            rapid_xy_length += dist
            current_x, current_y = float(x), float(y)
            rapid_moves += 1

    def emit_cut_point(pt, feed):
        nonlocal current_x, current_y, current_z, minutes, cut_length, cut_moves
        x, y, z = pt[:3]
        dist = math.dist((current_x, current_y, current_z), (x, y, z))
        if dist > 1e-6:
            lines.append(f"G1 X{x:.3f} Y{y:.3f} Z{z:.3f} F{feed:g}")
            minutes += dist / feed
            cut_length += dist
            current_x, current_y, current_z = float(x), float(y), float(z)
            cut_moves += 1

    for run in ordered:
        pts = run["pts"]
        run_feed = (
            first_line_feed
            if linear_bottom_up and first_line_row is not None and int(run["row"]) == first_line_row
            else feed_cut
        )
        start = pts[0][:3]
        link = None if first or previous_end is None else _safe_link_points(
            previous_end, start, active, toolpath_z, size_x_mm, size_y_mm,
            x_left, y_top, link_tool_radius)
        if first:
            # Preserve the intentionally slow first XY approach and Z1 clearance.
            dxy = math.hypot(start[0] - current_x, start[1] - current_y)
            lines.append(f"G1 X{start[0]:.3f} Y{start[1]:.3f} F300")
            minutes += dxy / 300.0; approach_xy_length += dxy
            current_x, current_y = start[0], start[1]
            lines.append(f"G1 Z{z_travel:.3f} F300")
            minutes += abs(current_z - z_travel) / 300.0
            current_z = float(z_travel)
            lines.append(f"G1 Z{start[2]:.3f} F{feed_plunge:g}")
            minutes += abs(current_z - start[2]) / feed_plunge
            current_z = float(start[2]); cut_moves += 1; first = False
        elif link is not None:
            # Account separately for surface-following links: they are cutting
            # moves at feed_cut, not rapid positioning moves.
            for p in [*link, start]:
                segment_length = math.dist(
                    (current_x, current_y, current_z), (p[0], p[1], p[2]))
                if segment_length > 1e-6:
                    surface_link_length += segment_length
                    surface_link_moves += 1
                emit_cut_point(p, run_feed)
        else:
            # A disconnected run requires a retract and a rapid XY reposition.
            if previous_end is not None:
                retract_count += 1
            emit_g0_z(float(z_travel))
            emit_rapid_xy(start[0], start[1])
            lines.append(f"G1 Z{start[2]:.3f} F{feed_plunge:g}")
            minutes += abs(current_z - start[2]) / feed_plunge
            current_z = float(start[2]); cut_moves += 1
        for pt in pts[1:]:
            emit_cut_point(pt[:3], run_feed)
        previous_end = pts[-1][:3]

    if cut_started:
        emit_g0_z(float(z_safe))
        lines.extend(["M5", "M30"])
    else:
        lines.extend(["M5", "M30"])
    Path(output_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    phase_timings_ms["gcode_emission_and_write"] = round((time.perf_counter() - phase_started) * 1000.0, 2)

    # Compare ordered route against simple row order as a diagnostic.
    def travel_len(seq):
        px = py = 0.0; total = 0.0
        for r in seq:
            sx, sy = r["pts"][0][:2]
            total += math.hypot(sx - px, sy - py)
            px, py = r["pts"][-1][:2]
        return total
    unoptimized_travel = travel_len(runs)
    optimized_travel = travel_len(ordered)
    return {"output": str(output_path), "resolution": res, "nx": nx, "ny": ny, "origin": (fx, fy), "step_x": step_x, "step_y": step_y,
        "time_minutes": minutes, "time_text": _format_time(minutes), "lines": len(lines),
        "cut_moves": cut_moves, "rapid_moves": rapid_moves, "cut_length_mm": cut_length,
        "rapid_length_mm": rapid_xy_length, "approach_xy_length_mm": approach_xy_length,
        "surface_link_length_mm": surface_link_length, "surface_link_moves": surface_link_moves,
        "retract_count": retract_count, "segments": len(runs),
        "skipped_pixels": int((~active).sum()), "depth_map": depth, "z_map": raw_z,
        "toolpath_z_map": toolpath_z, "target_surface": target_surface,
        "simulated_surface": simulated, "residual_mask": residual, "overcut_mask": overcut,
        "active_mask": active, "gray_image": im, "mask_preview_image": mask_preview,
        "excluded_mask": exclusion_mask,
        "excluded_pixels": int(exclusion_mask.sum()) if exclusion_mask is not None else 0,
        "excluded_percent": (float(exclusion_mask.mean()) * 100.0) if exclusion_mask is not None else 0.0,
        "exclude_black": bool(exclude_black), "black_mask_threshold": int(black_mask_threshold),
        "linear_bottom_up": bool(linear_bottom_up),
        "first_line_row": first_line_row if linear_bottom_up else None,
        "first_line_feed_mm_min": first_line_feed if linear_bottom_up and ordered else None,
        "width_mm": size_x_mm, "height_mm": size_y_mm,
        "tool_radius_mm": tool_radius, "residual_pixels": int(residual.sum()),
        "overcut_pixels": int(overcut.sum()), "unoptimized_travel_mm": unoptimized_travel,
        "optimized_travel_mm": optimized_travel,
        "max_path_depth": (float(abs(np.min(toolpath_z[active]))) if np.any(active) else 0.0),
        "travel_saved_mm": max(0.0, unoptimized_travel - optimized_travel),
        "phase_timings_ms": phase_timings_ms,
        "clearance_segments_checked": clearance_diagnostics.get("segments_checked", 0),
        "clearance_constant_z_segments_skipped": clearance_diagnostics.get("constant_z_segments_skipped", 0),
        "clearance_segments_lifted": clearance_diagnostics.get("segments_lifted", 0)}


def validate_gcode_file(path, *, work_width=None, work_height=None, z_min=None, z_max=None,
                        expected_z_safe=None, expected_z_travel=None):
    """Validate emitted GRBL subset for syntax, coordinate bounds and safe XY rapids."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    issues, warnings = [], []
    x = y = z = 0.0
    absolute = True
    scale = 1.0
    saw_start_safe = False
    saw_spindle = False
    saw_end = False
    commands = 0
    min_x = min_y = float("inf"); max_x = max_y = float("-inf")
    min_z = float("inf"); max_z = float("-inf")
    for line_no, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        # GRBL parenthesis comments cannot be nested; generated reports may
        # contain nested human-readable parentheses, so skip full comment lines.
        if not stripped or stripped.startswith("(") or stripped.startswith(";"):
            continue
        line = re.sub(r"\([^)]*\)", "", stripped.split(";", 1)[0]).strip().upper()
        if not line:
            continue
        tokens = re.findall(r"([A-Z])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))", line)
        if not tokens:
            issues.append(f"Línea {line_no}: bloque sin palabras reconocibles: {raw.strip()}")
            continue
        vals = {}
        for letter, value in tokens:
            try:
                number = float(value)
                if not math.isfinite(number):
                    raise ValueError
                vals[letter] = number
            except ValueError:
                issues.append(f"Línea {line_no}: valor {letter} no finito.")
        # A block can legally contain several modal G words (e.g. G21 G90 G17).
        # Do not silently discard all but the final one as the previous validator did.
        g_codes = [int(round(float(value))) for letter, value in tokens if letter == "G"]
        motion_code = None
        for g in g_codes:
            if g == 20: scale = 25.4
            elif g == 21: scale = 1.0
            elif g == 90: absolute = True
            elif g == 91: absolute = False
            elif g in (0, 1): motion_code = g
            elif g in (17, 54, 94): pass
            else:
                issues.append(f"Línea {line_no}: código G{g} no contemplado por el validador.")
        gcode = motion_code if motion_code is not None else -1
        if "M" in vals:
            m = int(vals["M"])
            if m == 3: saw_spindle = True
            if m == 30: saw_end = True
            if m not in (3, 5, 30): issues.append(f"Línea {line_no}: M{m} no contemplado.")
        if gcode in (0, 1):
            old = (x, y, z)
            nx = vals.get("X", x / scale) * scale
            ny = vals.get("Y", y / scale) * scale
            nz = vals.get("Z", z / scale) * scale
            if not absolute:
                nx, ny, nz = x + (vals.get("X", 0) * scale), y + (vals.get("Y", 0) * scale), z + (vals.get("Z", 0) * scale)
            x, y, z = nx, ny, nz
            commands += 1
            min_x, max_x = min(min_x, x), max(max_x, x)
            min_y, max_y = min(min_y, y), max(max_y, y)
            min_z, max_z = min(min_z, z), max(max_z, z)
            if gcode == 0 and ("X" in vals or "Y" in vals) and z < (expected_z_travel or 0.5) - 1e-4:
                issues.append(f"Línea {line_no}: desplazamiento XY rápido a Z={z:.3f}, por debajo de Z desplazamiento.")
            if "Z" in vals and gcode == 0 and z > 0 and not saw_start_safe:
                saw_start_safe = True
            if "F" in vals and vals["F"] <= 0:
                issues.append(f"Línea {line_no}: avance no positivo.")
    if not saw_start_safe:
        issues.append("No se detecta una elevación inicial de seguridad en Z.")
    if saw_spindle and not saw_end:
        issues.append("El programa activa el husillo pero no contiene M30.")
    if expected_z_safe is not None and saw_start_safe and max_z < float(expected_z_safe) - 0.01:
        warnings.append("La Z máxima no alcanza la altura de seguridad configurada.")
    if z_min is not None and min_z < float(z_min) - 1e-4:
        issues.append(f"Z mínima {min_z:.3f} mm inferior al límite {float(z_min):.3f} mm.")
    if z_max is not None and max_z > float(z_max) + 1e-4:
        issues.append(f"Z máxima {max_z:.3f} mm superior al límite {float(z_max):.3f} mm.")
    if work_width is not None and max(abs(min_x), abs(max_x)) > float(work_width) / 2 + 1e-3:
        issues.append(f"La trayectoria X excede el ancho de trabajo ({work_width:g} mm).")
    if work_height is not None and max(abs(min_y), abs(max_y)) > float(work_height) / 2 + 1e-3:
        issues.append(f"La trayectoria Y excede la altura de trabajo ({work_height:g} mm).")
    if commands == 0:
        warnings.append("El archivo no contiene movimientos de mecanizado.")
    return {"ok": not issues, "issues": issues, "warnings": warnings, "commands": commands,
            "bounds": {"x_min": min_x if math.isfinite(min_x) else 0.0,
                       "x_max": max_x if math.isfinite(max_x) else 0.0,
                       "y_min": min_y if math.isfinite(min_y) else 0.0,
                       "y_max": max_y if math.isfinite(max_y) else 0.0,
                       "z_min": min_z if math.isfinite(min_z) else 0.0,
                       "z_max": max_z if math.isfinite(max_z) else 0.0}}
