"""Turn a flat-colour image into clean closed contours (lines + cubic Béziers).

1. The outline is read from the grey levels, not from black/white pixels, so the
   anti-aliased edge gives sub-pixel positions.
2. Corners are detected first and rebuilt by intersecting their two sides: the
   blur of the image rounds them, a V engraving needs them sharp.
3. Each side between corners becomes a straight line or tangent-continuous curves.

Coordinates are millimetres, origin at the lower-left corner, Y upwards.
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass, field

import numpy as np
from contourpy import contour_generator
from scipy import ndimage as ndi

CORNER_DEGREES = 32.0
MAX_CONTOURS = 5000
SAMPLE_PX = 0.35
RIPPLE_SAMPLES = 5.0  # Smoothing along the outline, in samples (1.75 px).


@dataclass
class Contour:
    segments: list            # arrays (2, 2) for lines and (4, 2) for Béziers
    corners: int = 0
    hole: bool = False
    area: float = 0.0         # mm², always positive


@dataclass
class VectorArt:
    contours: list
    width_mm: float
    height_mm: float
    stats: dict = field(default_factory=dict)


def _unit(v):
    n = math.hypot(v[0], v[1])
    return v / n if n > 1e-12 else np.zeros(2)


def _area(p):
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _resample_closed(points, step):
    closed = np.vstack([points, points[:1]])
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(closed, axis=0).T))])
    n = max(12, int(round(s[-1] / step)))
    at = np.arange(n) * s[-1] / n
    return np.column_stack([np.interp(at, s, closed[:, k]) for k in (0, 1)]), s[-1] / n


def _line_fit(points):
    """Centre and direction of the best line, oriented along the point order."""
    centre = points.mean(axis=0)
    direction = np.linalg.svd(points - centre, full_matrices=False)[2][0]
    return centre, direction if direction @ (points[-1] - points[0]) >= 0 else -direction


def _find_corners(points, step):
    """Sharp corners of a closed outline as (index, rebuilt position)."""
    n = len(points)
    gap = lambda i, j: min((i - j) % n, (j - i) % n) * step
    corners = _corners_at_scale(points, step, 1.2, 4.2, CORNER_DEGREES, 2.0)
    # Narrow tips have two corners closer together than the main window, which
    # then sees one blunt corner between them: the close-up pair replaces it.
    fine = _corners_at_scale(points, step, 0.7, 2.2, 45.0, 1.5)
    for k, (i, position) in enumerate(fine):
        j, other = fine[(k + 1) % len(fine)]
        if i != j and gap(i, j) <= 4.5:
            blunt = [c for c in corners if gap(c[0], i) <= 2.4 or gap(c[0], j) <= 2.4]
            if len(blunt) < 2:
                corners = [c for c in corners if all(c is not b for b in blunt)] + [(i, position), (j, other)]
    for i, position in _corners_at_scale(points, step, 0.9, 2.6, 50.0, 2.0):
        if all(gap(i, c[0]) >= 2.4 for c in corners):
            corners.append((i, position))
    corners = list({c[0]: c for c in corners}.values())
    return sorted(corners, key=lambda c: c[0])


def _corners_at_scale(points, step, near_px, far_px, min_degrees, spacing):
    n = len(points)
    near, far = max(1, round(near_px / step)), max(3, round(far_px / step))
    if n < 4 * far:
        far = max(near + 2, n // 6)
    if n < 3 * far:
        return []
    index = np.arange(n)
    forward = points[(index + far) % n] - points[(index + near) % n]
    backward = points[(index - near) % n] - points[(index - far) % n]
    cross = backward[:, 0] * forward[:, 1] - backward[:, 1] * forward[:, 0]
    turn = np.abs(np.degrees(np.arctan2(cross, np.sum(backward * forward, axis=1))))
    peak = turn >= ndi.maximum_filter1d(turn, 2 * max(2, round(spacing / step)) + 1, mode="wrap") - 1e-9
    corners = []
    for i in np.flatnonzero(peak & (turn > min_degrees)):
        if corners and (i - corners[-1][0]) * step < spacing:
            continue
        # A tight curve keeps turning outside the blur radius; a corner does not.
        wide_a = _unit(points[(i - near) % n] - points[(i - near - (far - near) // 2) % n])
        wide_b = _unit(points[(i + near + (far - near) // 2) % n] - points[(i + near) % n])
        inner = math.degrees(math.acos(float(np.clip(wide_a @ wide_b, -1, 1))))
        if inner < 0.72 * turn[i]:
            continue
        a, da = _line_fit(points[(i - np.arange(far, near - 1, -1)) % n])
        b, db = _line_fit(points[(i + np.arange(near, far + 1)) % n])
        det = da[0] * db[1] - da[1] * db[0]
        position = points[i]
        if abs(det) > 0.2:
            t = ((b - a)[0] * db[1] - (b - a)[1] * db[0]) / det
            candidate = a + t * da
            if math.hypot(*(candidate - points[i])) < 2.2:
                position = candidate
        corners.append((int(i), position))
    if len(corners) > 1 and (corners[0][0] + n - corners[-1][0]) * step < spacing:
        corners.pop()
    return corners


def _bezier(c, t):
    t = np.asarray(t, float)[:, None]
    u = 1 - t
    return u**3 * c[0] + 3 * u * u * t * c[1] + 3 * u * t * t * c[2] + t**3 * c[3]


def _fit_once(p, u, t0, t1):
    b0, b1, b2, b3 = (1 - u)**3, 3 * u * (1 - u)**2, 3 * u * u * (1 - u), u**3
    a0, a1 = b1[:, None] * t0, b2[:, None] * t1
    rest = p - ((b0 + b1)[:, None] * p[0] + (b2 + b3)[:, None] * p[-1])
    c00, c01, c11 = np.sum(a0 * a0), np.sum(a0 * a1), np.sum(a1 * a1)
    x0, x1 = np.sum(a0 * rest), np.sum(a1 * rest)
    det = c00 * c11 - c01 * c01
    chord = math.hypot(*(p[-1] - p[0]))
    l0, l1 = ((x0 * c11 - x1 * c01) / det, (c00 * x1 - c01 * x0) / det) if abs(det) > 1e-12 else (0, 0)
    if not (1e-3 * chord < l0 < 3 * chord and 1e-3 * chord < l1 < 3 * chord):
        l0 = l1 = chord / 3
    return np.array([p[0], p[0] + t0 * l0, p[-1] + t1 * l1, p[-1]])


def _fit_curve(p, t0, t1, tolerance, depth=0):
    """Schneider's recursive least-squares fit with shared tangents at splits."""
    if len(p) < 3:
        d = math.hypot(*(p[-1] - p[0])) / 3
        return [np.array([p[0], p[0] + t0 * d, p[-1] + t1 * d, p[-1]])]
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    u = s / s[-1]
    for _ in range(12):
        c = _fit_once(p, u, t0, t1)
        delta = _bezier(c, u) - p
        error = np.hypot(*delta.T)
        if error.max() <= tolerance:
            return [c]
        if error.max() > 6 * tolerance:
            break
        d1 = 3 * np.diff(c, axis=0)
        d2 = 2 * np.diff(d1, axis=0)
        w = u[:, None]
        q1 = (1 - w)**2 * d1[0] + 2 * w * (1 - w) * d1[1] + w * w * d1[2]
        q2 = (1 - w) * d2[0] + w * d2[1]
        den = np.sum(q1 * q1 + delta * q2, axis=1)
        u = np.clip(u - np.where(np.abs(den) > 1e-12, np.sum(delta * q1, axis=1) / den, 0), 0, 1)
        u[0], u[-1] = 0, 1
        if np.any(np.diff(u) <= 0):
            u = s / s[-1]
            break
    if depth > 24:
        return [c]
    # Splitting near the middle gives fewer, more even nodes than the worst point.
    k = int(np.clip(np.argmax(error), len(p) // 4, len(p) - 1 - len(p) // 4))
    k = max(1, min(len(p) - 2, k))
    r = min(12, k, len(p) - 1 - k)
    tangent = _unit(p[k + r] - p[k - r])
    return (_fit_curve(p[:k + 1], t0, -tangent, tolerance, depth + 1)
            + _fit_curve(p[k:], tangent, t1, tolerance, depth + 1))


def _smooth_side(p, sigma):
    """Remove pixel ripple along an open side; its two ends stay in place."""
    if len(p) < 8:
        return p
    pad = min(len(p) - 1, int(4 * sigma) + 1)
    # Odd reflection keeps position and slope at the ends.
    padded = np.vstack([2 * p[0] - p[pad:0:-1], p, 2 * p[-1] - p[-2:-pad - 2:-1]])
    out = ndi.gaussian_filter1d(padded, sigma, axis=0)[pad:-pad]
    out[0], out[-1] = p[0], p[-1]
    return out


def _end_tangent(p):
    """Tangent at p[0] from a local parabola, robust to pixel noise."""
    m = min(len(p), 18)
    if m < 5:
        return _unit(p[-1] - p[0])
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p[:m], axis=0).T))])
    a = np.column_stack([s, s * s])
    return _unit(np.linalg.lstsq(a, p[:m] - p[0], rcond=None)[0][0])


def _fit_side(p, tolerance):
    chord = p[-1] - p[0]
    length = math.hypot(*chord)
    if length > 1e-9:
        off = np.abs(chord[0] * (p[:, 1] - p[0, 1]) - chord[1] * (p[:, 0] - p[0, 0])) / length
        if off.max() <= max(0.22, 0.6 * tolerance):
            return [np.array([p[0], p[-1]])]
    p = _smooth_side(p, RIPPLE_SAMPLES)
    return _fit_curve(p, _end_tangent(p), _end_tangent(p[::-1]), tolerance)


def _fit_outline(points, tolerance):
    points, step = _resample_closed(points, SAMPLE_PX)
    n = len(points)
    corners = _find_corners(points, step)
    if not corners:
        # Smooth loop: filter pixel noise, then fit from a point with a shared tangent.
        points = ndi.gaussian_filter1d(points, min(RIPPLE_SAMPLES, n / 40), axis=0, mode="wrap")
        r = min(12, n // 8)
        loop = np.vstack([points, points[:1]])
        tangent = _unit(points[r % n] - points[-r])
        half = n // 2
        middle = _unit(points[(half + r) % n] - points[half - r])
        return (_fit_curve(loop[:half + 1], tangent, -middle, tolerance)
                + _fit_curve(loop[half:], middle, -tangent, tolerance)), 0
    trim = max(1, round(1.2 / step))
    segments = []
    for k, (i, start) in enumerate(corners):
        j, end = corners[(k + 1) % len(corners)]
        span = (j - i) % n or n
        inside = points[(i + np.arange(trim, max(trim, span - trim + 1))) % n]
        segments += _fit_side(np.vstack([start, inside, end]), tolerance)
    return segments, len(corners)


def flatten(segments, tolerance=0.02):
    """Closed outline as points, within ``tolerance`` of the exact curves."""
    out = []
    for s in segments:
        if len(s) == 2:
            out.append(s[:1])
            continue
        bend = max(math.hypot(*(s[0] - 2 * s[1] + s[2])), math.hypot(*(s[1] - 2 * s[2] + s[3])))
        n = max(2, math.ceil(math.sqrt(0.75 * bend / tolerance)))
        out.append(_bezier(s, np.arange(n) / n))
    return np.vstack(out)


def vectorize(gray, width_mm, threshold=128, invert=False, smoothing=0.35, min_area_px=6.0):
    """``gray``: 2-D uint8. ``smoothing``: allowed deviation in source pixels."""
    gray = np.asarray(gray, dtype=np.float32)
    if gray.ndim != 2 or min(gray.shape) < 2:
        raise ValueError("La imagen no es válida.")
    if not (math.isfinite(width_mm) and 0 < width_mm <= 5000):
        raise ValueError("El ancho debe estar entre 0 y 5000 mm.")
    if not 1 <= threshold <= 255:
        raise ValueError("El umbral debe estar entre 1 y 255.")
    smoothing = float(np.clip(smoothing, 0.1, 3.0))
    ink = (gray - threshold + 0.5) if invert else (threshold - 0.5 - gray)
    if not np.any(ink > 0):
        raise ValueError("No hay ninguna forma con este umbral.")
    ink = np.pad(ink, 2, constant_values=-float(np.abs(ink).max()))
    lines = contour_generator(z=ink, line_type="Separate").lines(0.0)
    if len(lines) > MAX_CONTOURS:
        raise ValueError("La imagen tiene demasiadas formas sueltas. Usa un logo de colores planos.")
    height_px, width_px = gray.shape
    raw = []
    for line in lines:
        line = np.asarray(line, dtype=float)[:-1] - 1.5  # pixel centres -> pixel edges
        if len(line) >= 4 and abs(_area(line)) >= min_area_px:
            raw.append(line)
    if not raw:
        raise ValueError("Solo hay motas sueltas con este umbral.")
    low = np.min([l.min(axis=0) for l in raw], axis=0)
    high = np.max([l.max(axis=0) for l in raw], axis=0)
    scale = width_mm / (high[0] - low[0])
    contours = []
    # Ink is always on the same side of the line, so the sign tells holes apart.
    outer_sign = math.copysign(1, _area(max(raw, key=lambda l: abs(_area(l)))))
    for line in raw:
        segments, corners = _fit_outline(line, smoothing)
        segments = [np.column_stack([(s[:, 0] - low[0]) * scale, (high[1] - s[:, 1]) * scale])
                    for s in segments]
        # Shared nodes must be identical for CAD programs to close the profile.
        for k, s in enumerate(segments):
            segments[k - 1][-1] = s[0]
        contours.append(Contour(segments, corners, math.copysign(1, _area(line)) != outer_sign,
                                abs(_area(line)) * scale * scale))
    all_segments = [s for c in contours for s in c.segments]
    return VectorArt(contours, float(width_mm), float((high[1] - low[1]) * scale), {
        "contours": len(contours), "holes": sum(c.hole for c in contours),
        "corners": sum(c.corners for c in contours),
        "lines": sum(len(s) == 2 for s in all_segments),
        "curves": sum(len(s) == 4 for s in all_segments),
        "mm_per_px": scale, "source_px": [width_px, height_px],
        "offset_px": [float(low[0]), float(low[1])],
    })


def to_svg(art):
    f = lambda p: f"{p[0]:.4f},{art.height_mm - p[1]:.4f}"
    paths = []
    for c in art.contours:
        d = ["M" + f(c.segments[0][0])]
        d += ["L" + f(s[1]) if len(s) == 2 else "C" + " ".join(f(p) for p in s[1:]) for s in c.segments]
        paths.append("".join(d) + "Z")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{art.width_mm:.4f}mm" height="{art.height_mm:.4f}mm" '
            f'viewBox="0 0 {art.width_mm:.4f} {art.height_mm:.4f}"><path fill="#000" fill-rule="evenodd" '
            f'd="{"".join(paths)}"/></svg>\n')


def to_dxf(art):
    import ezdxf
    doc = ezdxf.new("R2010", units=ezdxf.units.MM)
    doc.layers.add("CONTORNO")
    space = doc.modelspace()
    for c in art.contours:
        for s in c.segments:
            if len(s) == 2:
                space.add_line(s[0], s[1], dxfattribs={"layer": "CONTORNO"})
            else:
                space.add_open_spline([(*p, 0) for p in s], degree=3, dxfattribs={"layer": "CONTORNO"})
    out = io.StringIO()
    doc.write(out)
    return out.getvalue()
