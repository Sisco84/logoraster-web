"""Shared, metadata-driven 3D geometry for LogoRaster's single V-bit tool.

Coordinates returned by ``build_vbit_mesh`` are local machine coordinates:
X/Y are radial millimetres and Z is distance from the tip toward the spindle.
The caller places the tip at the parsed G-code position and applies its display
coordinate transform. No machine coordinates or G-code are changed here.
"""
from __future__ import annotations

import math
from typing import Mapping

import numpy as np


def _number(settings: Mapping, key: str, aliases=(), required=True):
    value = settings.get(key)
    if value in (None, ""):
        for alias in aliases:
            value = settings.get(alias)
            if value not in (None, ""):
                break
    if value in (None, ""):
        if required:
            raise ValueError(f"Falta el parámetro de herramienta {key}.")
        return None
    try:
        result = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        raise ValueError(f"El parámetro {key} no es numérico.") from None
    if not math.isfinite(result):
        raise ValueError(f"El parámetro {key} debe ser finito.")
    return result


def normalise_vbit_settings(settings: Mapping, *, require_total_length=False) -> dict:
    """Validate and normalise the exact V-bit fields used by CAM and display."""
    tool_type = str(settings.get("tool_type", "V-bit")).strip().lower()
    if tool_type not in ("v-bit", "vbit", "v", "fresa tipo v"):
        raise ValueError("LogoRaster V8.4 solo admite herramientas tipo V-bit.")
    diameter = _number(settings, "diameter", ("tool_diameter",))
    angle = _number(settings, "angle", ("tool_angle",))
    tip = _number(settings, "tip_diameter", ("tool_tip_diameter",))
    cut_length = _number(settings, "cut_length", ("tool_cut_length",))
    shank = _number(settings, "shank_diameter", ("tool_shank_diameter",), required=False)
    total = _number(settings, "total_length", ("tool_length", "overall_length"), required=require_total_length)
    if diameter <= 0:
        raise ValueError("El diámetro máximo de la V-bit debe ser mayor que cero.")
    if not 0.0 < angle < 180.0:
        raise ValueError("El ángulo incluido de la V-bit debe estar entre 0° y 180°.")
    if tip < 0 or tip >= diameter:
        raise ValueError("El diámetro de punta debe ser ≥ 0 y menor que el diámetro máximo.")
    if cut_length <= 0:
        raise ValueError("La longitud de corte debe ser mayor que cero.")
    if shank is not None and shank <= 0:
        raise ValueError("El diámetro del mango debe ser mayor que cero.")
    if total is not None and total + 1e-9 < cut_length:
        raise ValueError("La longitud total no puede ser menor que la longitud de corte.")
    return {
        "tool_type": "V-bit", "diameter": diameter, "angle": angle,
        "tip_diameter": tip, "cut_length": cut_length,
        "shank_diameter": shank, "total_length": total,
        "metadata_complete": total is not None and shank is not None,
    }


def vbit_profile(settings: Mapping) -> dict:
    """Return exact radial profile dimensions in millimetres."""
    s = normalise_vbit_settings(settings)
    tip_r = s["tip_diameter"] * 0.5
    max_r = s["diameter"] * 0.5
    tan_half = math.tan(math.radians(s["angle"] * 0.5))
    theoretical_height = (max_r - tip_r) / tan_half
    cone_height = min(s["cut_length"], theoretical_height)
    cone_top_r = min(max_r, tip_r + cone_height * tan_half)
    total = s["total_length"]
    shank_dia = s["shank_diameter"]
    return {
        **s,
        "tip_radius": tip_r,
        "max_radius": max_r,
        "tan_half": tan_half,
        "theoretical_cone_height": theoretical_height,
        "cone_height": cone_height,
        "cone_top_radius": cone_top_r,
        "cone_top_diameter": cone_top_r * 2.0,
        "effective_max_depth": cone_height,
        "shank_radius": (shank_dia * 0.5) if shank_dia is not None else None,
        "shaft_length": max(0.0, total - s["cut_length"]) if total is not None else None,
    }


def build_vbit_mesh(settings: Mapping, radial_segments: int = 32):
    """Build a watertight low-poly V-bit surface mesh around the tip origin.

    Returns ``(vertices_xyz, triangle_indices, bands, profile)``. Vertices use
    local machine XYZ; +Z is toward the spindle. If total length or shank
    diameter is missing, the model intentionally stops at the known flute end
    and reports incomplete metadata rather than inventing a shaft dimension.
    """
    p = vbit_profile(settings)
    n = max(12, min(96, int(radial_segments)))
    tip_r = p["tip_radius"]
    # Each ring: local z, radius, semantic material band.
    rings = [(0.0, tip_r, "tip")]
    rings.append((p["cone_height"], p["cone_top_radius"], "cone"))
    # If diameter limit is reached before flute length, show the actual short
    # cylindrical land above the cone. Otherwise the cutter remains conical.
    if p["cut_length"] > p["cone_height"] + 1e-8:
        rings.append((p["cut_length"], p["cone_top_radius"], "flute"))
    if p["total_length"] is not None and p["shank_radius"] is not None:
        # Same-Z ring creates the shoulder without fabricating a taper.
        if p["cut_length"] > rings[-1][0] + 1e-8:
            rings.append((p["cut_length"], rings[-1][1], "flute"))
        rings.append((p["cut_length"], p["shank_radius"], "shoulder"))
        if p["total_length"] > p["cut_length"] + 1e-8:
            rings.append((p["total_length"], p["shank_radius"], "shank"))

    vertices = []
    for z, radius, _band in rings:
        for i in range(n):
            a = 2.0 * math.pi * i / n
            vertices.append((radius * math.cos(a), radius * math.sin(a), z))
    indices = []
    bands = []
    for ridx in range(len(rings) - 1):
        a0, a1 = ridx * n, (ridx + 1) * n
        band = rings[ridx + 1][2]
        for i in range(n):
            j = (i + 1) % n
            indices.extend((a0+i, a0+j, a1+j, a0+i, a1+j, a1+i))
            bands.extend((band, band))
    # Flat truncated tip face.
    vertices.append((0.0, 0.0, 0.0))
    center = len(vertices) - 1
    for i in range(n):
        j = (i + 1) % n
        indices.extend((center, j, i))
        bands.append("tip_face")
    # Close the upper shank end only when both total length and shank
    # diameter are known. With legacy/incomplete NC metadata we deliberately
    # leave the unverified shaft out of the model.
    if p["total_length"] is not None and p["shank_radius"] is not None:
        top_center = len(vertices)
        vertices.append((0.0, 0.0, float(p["total_length"])))
        top_ring = (len(rings) - 1) * n
        for i in range(n):
            j = (i + 1) % n
            indices.extend((top_center, top_ring + i, top_ring + j))
            bands.append("top_cap")
    return (np.asarray(vertices, dtype=np.float32),
            np.asarray(indices, dtype=np.uint32), tuple(bands), p)


def vbit_metadata_warnings(metadata: Mapping) -> list[str]:
    required = ("TOOL_DIAMETER", "TOOL_ANGLE", "TOOL_TIP_DIAMETER",
                "TOOL_CUT_LENGTH", "TOOL_SHANK_DIAMETER", "TOOL_TOTAL_LENGTH")
    missing = [key for key in required if not str(metadata.get(key, "")).strip()]
    return ["Metadatos V-bit incompletos; faltan: " + ", ".join(missing) +
            ". Se muestra solo la geometría conocida; completa la herramienta manualmente."] if missing else []
