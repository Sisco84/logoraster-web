"""Geometría Distance Field para LogoRaster V5.0.
Máscara True=logo/material a grabar; False=fondo.
"""
import math
import numpy as np
from scipy.ndimage import distance_transform_edt, label, gaussian_filter


def build_distance_field(mask, step_mm=1.0):
    """Distancia euclídea de cada píxel negro al borde/fondo, en mm.
    Se añade un borde exterior blanco para que las formas que tocan el marco
    también tengan una distancia definida.
    """
    mask = np.asarray(mask, dtype=bool)
    step = float(step_mm)
    if step <= 0: raise ValueError('step_mm debe ser > 0')
    padded = np.pad(mask, 1, constant_values=False)
    dist = distance_transform_edt(padded, sampling=(step, step))[1:-1, 1:-1]
    return dist.astype(np.float32)


def build_vbit_depth_map(mask, step_mm, tool_angle, depth_max,
                         tip_diameter=0.0, tool_diameter=None, tool_cut_length=None):
    """Maximum safe depth for a truncated V-bit inside the target mask.

    ``tip_diameter`` models a flat/truncated tip; ``tool_diameter`` caps the
    cone at its maximum cutting diameter. Missing optional dimensions retain
    the historical ideal sharp-cone behaviour for API compatibility.
    """
    angle = float(tool_angle)
    step = float(step_mm)
    depth_limit = float(depth_max)
    tip_dia = float(tip_diameter)
    if not math.isfinite(angle) or not 0 < angle < 180:
        raise ValueError('Ángulo V debe estar entre 0 y 180°')
    if not math.isfinite(step) or step <= 0:
        raise ValueError('step_mm debe ser > 0')
    if not math.isfinite(depth_limit) or depth_limit < 0:
        raise ValueError('depth_max no puede ser negativo')
    if not math.isfinite(tip_dia) or tip_dia < 0:
        raise ValueError('El diámetro de punta no puede ser negativo')
    from vbit_tool_model import vbit_profile
    tan_half = math.tan(math.radians(angle / 2.0))
    tip_radius = tip_dia / 2.0
    max_depth_by_diameter = float('inf')
    effective_cut_length = depth_limit if tool_cut_length is None else float(tool_cut_length)
    if not math.isfinite(effective_cut_length) or effective_cut_length <= 0:
        raise ValueError('La longitud de corte V debe ser positiva y finita')
    if tool_diameter is not None:
        diameter = float(tool_diameter)
        if not math.isfinite(diameter) or diameter <= tip_dia:
            raise ValueError('El diámetro de corte debe ser mayor que el diámetro de punta')
        profile = vbit_profile({"tool_type":"V-bit", "diameter":diameter,
            "angle":angle, "tip_diameter":tip_dia, "cut_length":effective_cut_length})
        max_depth_by_diameter = float(profile["cone_height"])
        tan_half = float(profile["tan_half"])
        tip_radius = float(profile["tip_radius"])
    effective_limit = min(depth_limit, effective_cut_length, max_depth_by_diameter)
    dist_mm = build_distance_field(mask, step)
    depth = np.maximum(0.0, (dist_mm - tip_radius) / tan_half)
    return np.where(np.asarray(mask, bool), np.minimum(depth, effective_limit), 0).astype(np.float32)


def build_vbit_width_map(depth_map, tool_angle, tip_diameter=0.0, tool_diameter=None):
    width = float(tip_diameter) + (2.0 * np.asarray(depth_map, dtype=np.float32)
        * math.tan(math.radians(float(tool_angle) / 2.0)))
    if tool_diameter is not None:
        width = np.minimum(width, float(tool_diameter))
    return np.asarray(width, dtype=np.float32)


def detect_closed_negative_spaces(mask, depth_map, step_mm, tool_angle,
                                  tip_diameter=0.0, tool_diameter=None):
    """Detecta huecos negativos cerrados que podrían perderse.
    El criterio compara el ancho local del hueco (2×EDT) con la abertura
    teórica del V-bit a la profundidad de los bordes vecinos.
    """
    target = np.asarray(mask, bool)
    white = ~target
    # Huecos conectados; fondo que toca el borde no es espacio cerrado.
    labels, n = label(white, structure=np.ones((3,3), dtype=np.uint8))
    if not n: return np.zeros_like(target)
    edge_ids = np.unique(np.r_[labels[0], labels[-1], labels[:,0], labels[:,-1]])
    closed = np.isin(labels, np.arange(1,n+1)) & ~np.isin(labels, edge_ids)
    if not closed.any(): return np.zeros_like(target)
    gap_dist = distance_transform_edt(white, sampling=(float(step_mm),float(step_mm)))
    gap_width = 2.0*gap_dist
    # Riesgo: hueco de menor ancho que la apertura posible en depth_max.
    max_width = float(tip_diameter) + 2*float(np.max(depth_map))*math.tan(math.radians(float(tool_angle)/2))
    if tool_diameter is not None:
        max_width = min(max_width, float(tool_diameter))
    return closed & (gap_width <= max_width + float(step_mm)*0.5)


def render_birch(depth_map, depth_max, oiled=False):
    """Render de abedul aceitado con veta y relieve; las zonas profundas aclaran."""
    depth = np.asarray(depth_map, dtype=np.float32)
    h, w = depth.shape
    yy, xx = np.mgrid[0:h, 0:w]
    base = np.array([184, 153, 105] if oiled else [226, 214, 184], dtype=np.float32)
    grain = (np.sin(xx * 0.028 + np.sin(yy * 0.006)) + np.sin(xx * 0.009)) * 3.2
    noise = gaussian_filter(np.random.default_rng(5).normal(0, 1.8, (h, w)), sigma=(2, 14))
    d = np.clip(depth / max(float(depth_max), 1e-6), 0.0, 1.0)
    gy, gx = np.gradient(depth)
    # Luz rasante desde arriba-izquierda para revelar paredes y transiciones.
    relief = np.clip(1.0 + (-0.65 * gx - 0.35 * gy) * 2.2, 0.78, 1.22)
    # Superficie intacta más oscura; fondo del grabado progresivamente más claro.
    brightness = 0.68 + 0.62 * d
    rgb = base[None, None, :] * (relief * brightness)[..., None]
    rgb += (grain + noise)[..., None]
    return np.clip(rgb, 0, 255).astype(np.uint8)


def fabricability_report(mask, depth_map, width_map, step_mm, lost_mask=None):
    mask=np.asarray(mask,bool); depth=np.asarray(depth_map); width=np.asarray(width_map)
    area_cm2=float(np.count_nonzero(depth>0))*float(step_mm)**2/100
    max_depth=float(depth.max()) if depth.size else 0
    max_width=float(width.max()) if width.size else 0
    # detalle mínimo: mínimo ancho del relieve con valor no cero, robusto a un píxel aislado
    vals=width[depth>0.02]
    min_detail=float(np.percentile(vals,5)) if vals.size else 0
    lost_pct=100*float(np.asarray(lost_mask,bool).sum())/max(mask.size,1) if lost_mask is not None else 0
    runs=int(np.count_nonzero(mask.any(axis=1)))
    complexity=area_cm2*.3+lost_pct*5+runs*.02
    if complexity<20: level='Fácil'
    elif complexity<40: level='Media'
    elif complexity<70: level='Difícil'
    else: level='Extrema'
    status='APTO' if lost_pct<0.1 and min_detail>=0.3 else ('REVISAR' if lost_pct<3 else 'NO RECOMENDADO')
    return dict(area_cm2=area_cm2,max_depth=max_depth,max_width=max_width,min_detail=min_detail,
                lost_pct=lost_pct,complexity=complexity,level=level,status=status)
