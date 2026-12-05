"""Estimated NC execution-time breakdown from parsed G-code movements.

The estimate is geometric and does not model acceleration, jerk, controller look-ahead,
tool changes, spindle ramp-up, overrides or dwell inserted by the machine.
"""
from __future__ import annotations

import math


def _format_seconds(value: float) -> str:
    total = max(0, int(round(float(value))))
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours} h {minutes:02d} min {seconds:02d} s"
    if minutes:
        return f"{minutes} min {seconds:02d} s"
    return f"{seconds} s"


def estimate_time_breakdown(
    moves,
    *,
    rapid_feed: float = 5000.0,
    default_cut_feed: float = 3000.0,
    default_entry_feed: float = 800.0,
) -> dict:
    """Return theoretical seconds for cutting, Z entries, rapids, dwell and total.

    Rapid motion uses the dominant-axis approximation used by the CAM Emitter.
    Feed moves use 3D Euclidean distance. A purely vertical feed move is classified
    as an entry/plunge; other cutting feed moves are classified as cutting.
    """
    buckets = {
        "cut_seconds": 0.0,
        "entry_seconds": 0.0,
        "rapid_seconds": 0.0,
        "dwell_seconds": 0.0,
        "other_seconds": 0.0,
    }
    counts = {"cut_moves": 0, "entry_moves": 0, "rapid_moves": 0, "dwell_moves": 0, "other_moves": 0}

    def value(move, key, fallback=None):
        if isinstance(move, dict):
            return move.get(key, fallback)
        return getattr(move, key, fallback)

    for move in moves:
        code = int(value(move, "code", -1) or 0)
        start = value(move, "start", (0.0, 0.0, 0.0))
        end = value(move, "end", start)
        if not isinstance(start, (list, tuple)) or not isinstance(end, (list, tuple)):
            continue
        try:
            a = tuple(float(start[i]) for i in range(3))
            b = tuple(float(end[i]) for i in range(3))
        except (IndexError, TypeError, ValueError):
            continue
        if not all(math.isfinite(v) for v in (*a, *b)):
            continue
        dx, dy, dz = (b[i] - a[i] for i in range(3))

        if code == 4:
            seconds = max(0.0, float(value(move, "dwell_seconds", 0.0) or 0.0))
            bucket, counter = "dwell_seconds", "dwell_moves"
        elif code == 0:
            feed = max(float(rapid_feed), 1.0)
            seconds = max(abs(dx), abs(dy), abs(dz)) / feed * 60.0
            bucket, counter = "rapid_seconds", "rapid_moves"
        else:
            distance = math.sqrt(dx * dx + dy * dy + dz * dz)
            cutting = bool(value(move, "cutting", False))
            feed_value = value(move, "feed", None)
            try:
                feed = float(feed_value) if feed_value is not None else 0.0
            except (TypeError, ValueError):
                feed = 0.0
            if not math.isfinite(feed) or feed <= 0:
                feed = default_entry_feed if abs(dz) > 1e-9 and math.hypot(dx, dy) <= 0.03 else default_cut_feed
            seconds = distance / max(feed, 1.0) * 60.0
            if abs(dz) > 0.015 and math.hypot(dx, dy) <= 0.03:
                bucket, counter = "entry_seconds", "entry_moves"
            elif cutting:
                bucket, counter = "cut_seconds", "cut_moves"
            else:
                bucket, counter = "other_seconds", "other_moves"

        buckets[bucket] += seconds
        counts[counter] += 1

    total = sum(buckets.values())
    suggestions = []
    if total <= 0:
        suggestions.append("No hay movimientos temporizados para analizar.")
    else:
        if buckets["rapid_seconds"] / total >= 0.30:
            suggestions.append(
                "Los desplazamientos rápidos ocupan una parte importante del tiempo. Revisa los enlaces y recorridos en vacío del planificador, sin atravesar mordazas ni zonas de riesgo."
            )
        if buckets["entry_seconds"] / total >= 0.15:
            suggestions.append(
                "Las entradas verticales tienen un peso apreciable. Revisa el orden de trayectorias y las entradas Z; no aumentes el avance de penetración sin validar herramienta y material."
            )
        if buckets["dwell_seconds"] / total >= 0.05:
            suggestions.append(
                "Las pausas G4 aportan tiempo al ciclo. Comprueba que cada espera sea necesaria para el proceso."
            )
        if not suggestions:
            suggestions.append(
                "No destaca un desequilibrio temporal claro. Usa este desglose para comparar estrategias y conserva avances seguros para herramienta y material."
            )
    result = {
        "suggestions": suggestions,
        **{key: round(seconds, 3) for key, seconds in buckets.items()},
        **counts,
        "total_seconds": round(total, 3),
        "cut_text": _format_seconds(buckets["cut_seconds"]),
        "entry_text": _format_seconds(buckets["entry_seconds"]),
        "rapid_text": _format_seconds(buckets["rapid_seconds"]),
        "dwell_text": _format_seconds(buckets["dwell_seconds"]),
        "other_text": _format_seconds(buckets["other_seconds"]),
        "total_text": _format_seconds(total),
        "basis": "Estimación teórica geométrica; sin aceleraciones, retardos del control ni overrides.",
    }
    return result
