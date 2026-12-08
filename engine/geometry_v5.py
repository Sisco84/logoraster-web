"""Geometría Distance Field para LogoRaster V5.0.
Máscara True=logo/material a grabar; False=fondo.
"""
import math
import numpy as np
from scipy.ndimage import distance_transform_edt, label, gaussian_filter, binary_dilation


def _spacing_yx(step_mm):
    """Normalize scalar or (step_y, step_x) physical pixel spacing."""
    if np.isscalar(step_mm):
        sy = sx = float(step_mm)
    else:
        values = tuple(step_mm)
        if len(values) != 2:
            raise ValueError('step_mm debe ser escalar o (step_y, step_x)')
        sy, sx = map(float, values)
    if not all(math.isfinite(v) and v > 0 for v in (sy, sx)):
        raise ValueError('step_mm debe ser positivo y finito')
    return sy, sx


def build_distance_field(mask, step_mm=1.0):
    """Distancia euclídea al borde en mm; admite píxeles rectangulares."""
    mask = np.asarray(mask, dtype=bool)
    if mask.ndim != 2 or not mask.size:
        raise ValueError('La máscara debe ser una matriz 2D no vacía')
    sy, sx = _spacing_yx(step_mm)
    padded = np.pad(mask, 1, constant_values=False)
    dist = distance_transform_edt(padded, sampling=(sy, sx))[1:-1, 1:-1]
    return dist.astype(np.float32)


def build_vbit_depth_map(mask, step_mm, tool_angle, depth_max,
                         tip_diameter=0.0, tool_diameter=None, tool_cut_length=None):
    """Maximum safe depth for a truncated V-bit inside the target mask.

    ``tip_diameter`` models a flat/truncated tip; ``tool_diameter`` caps the
    cone at its maximum cutting diameter. Missing optional dimensions retain
    the historical ideal sharp-cone behaviour for API compatibility.
    """
    angle = float(tool_angle)
    step_y, step_x = _spacing_yx(step_mm)
    depth_limit = float(depth_max)
    tip_dia = float(tip_diameter)
    if not math.isfinite(angle) or not 0 < angle < 180:
        raise ValueError('Ángulo V debe estar entre 0 y 180°')
    if not math.isfinite(depth_limit) or depth_limit < 0:
        raise ValueError('depth_max no puede ser negativo')
    if not math.isfinite(tip_dia) or tip_dia < 0:
        raise ValueError('El diámetro de punta no puede ser negativo')
    target = np.asarray(mask, dtype=bool)
    if target.ndim != 2 or not target.size:
        raise ValueError('La máscara debe ser una matriz 2D no vacía')
    if tool_diameter is not None:
        diameter = float(tool_diameter)
        if not math.isfinite(diameter) or diameter <= tip_dia:
            raise ValueError('El diámetro de corte debe ser finito y mayor que el diámetro de punta')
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
    dist_mm = build_distance_field(mask, (step_y, step_x))
    # EDT distances are measured between pixel centres. The target boundary can
    # lie up to half a physical pixel diagonal closer than the nearest outside
    # centre, including when the raster cells are not square.
    cell_boundary_margin = 0.5 * math.hypot(step_y, step_x)
    usable_clearance = np.maximum(0.0, dist_mm - cell_boundary_margin)
    depth = np.maximum(0.0, (usable_clearance - tip_radius) / tan_half)
    return np.where(target, np.minimum(depth, effective_limit), 0).astype(np.float32)


def build_vbit_width_map(depth_map, tool_angle, tip_diameter=0.0, tool_diameter=None):
    depth = np.asarray(depth_map, dtype=np.float32)
    angle = float(tool_angle)
    tip = float(tip_diameter)
    if depth.ndim != 2 or not depth.size or not np.all(np.isfinite(depth)):
        raise ValueError('El mapa de profundidad debe ser una matriz 2D no vacía y finita')
    if np.any(depth < 0):
        raise ValueError('El mapa de profundidad no puede contener valores negativos')
    if not math.isfinite(angle) or not 0 < angle < 180:
        raise ValueError('Ángulo V debe estar entre 0 y 180°')
    if not math.isfinite(tip) or tip < 0:
        raise ValueError('El diámetro de punta debe ser finito y no negativo')
    width = tip + (2.0 * depth * math.tan(math.radians(angle / 2.0)))
    if tool_diameter is not None:
        diameter = float(tool_diameter)
        if not math.isfinite(diameter) or diameter <= tip:
            raise ValueError('El diámetro de corte debe ser finito y mayor que el diámetro de punta')
        width = np.minimum(width, diameter)
    return np.asarray(width, dtype=np.float32)


def detect_closed_negative_spaces(mask, depth_map, step_mm, tool_angle,
                                  tip_diameter=0.0, tool_diameter=None):
    """Detecta cavidades cerradas que la apertura local de la V-bit puede borrar.

    La anchura del hueco se compara con la profundidad máxima realmente
    alcanzable en su propio perímetro, no con la profundidad máxima de toda
    la imagen. Así se evitan falsos positivos por zonas profundas alejadas.
    """
    target = np.asarray(mask, dtype=bool)
    depth = np.asarray(depth_map, dtype=np.float32)
    step_y, step_x = _spacing_yx(step_mm)
    angle = float(tool_angle)
    tip = float(tip_diameter)

    if target.ndim != 2 or not target.size or depth.shape != target.shape:
        raise ValueError("La máscara y el mapa de profundidad deben ser matrices 2D no vacías del mismo tamaño.")
    if not math.isfinite(angle) or not 0 < angle < 180:
        raise ValueError("El ángulo V debe estar entre 0 y 180°.")
    if not math.isfinite(tip) or tip < 0:
        raise ValueError("El diámetro de punta debe ser finito y no negativo.")
    if not np.all(np.isfinite(depth)) or np.any(depth < 0):
        raise ValueError("El mapa de profundidad debe contener valores finitos no negativos.")
    diameter = None
    if tool_diameter is not None:
        diameter = float(tool_diameter)
        if not math.isfinite(diameter) or diameter <= tip:
            raise ValueError("El diámetro de corte debe ser finito y mayor que el diámetro de punta.")

    white = ~target
    labels, n = label(white, structure=np.ones((3, 3), dtype=np.uint8))
    if not n:
        return np.zeros_like(target)
    edge_ids = np.unique(np.r_[labels[0], labels[-1], labels[:, 0], labels[:, -1]])
    edge_set = set(int(value) for value in edge_ids)
    gap_dist = distance_transform_edt(white, sampling=(step_y, step_x))
    gap_width = 2.0 * gap_dist
    # Keep the historical half-pitch warning tolerance without inflating it
    # on rectangular cells; the swept-cone boundary uses the stricter diagonal.
    half_cell_pitch = 0.5 * min(step_y, step_x)
    tan_half = math.tan(math.radians(angle / 2.0))
    lost = np.zeros_like(target)

    for component_id in range(1, n + 1):
        if component_id in edge_set:
            continue
        cavity = labels == component_id
        perimeter = binary_dilation(cavity, structure=np.ones((3, 3), dtype=bool)) & target
        if not perimeter.any():
            continue
        # La profundidad del borde de esta cavidad es la que determina
        # cuánto puede abrir la fresa ese espacio concreto.
        local_depth = float(np.max(depth[perimeter]))
        opening = tip + 2.0 * local_depth * tan_half
        if diameter is not None:
            opening = min(opening, diameter)
        lost |= cavity & (gap_width <= opening + half_cell_pitch)

    return lost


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
    step_y, step_x = _spacing_yx(step_mm)
    area_cm2=float(np.count_nonzero(depth>0))*step_x*step_y/100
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
