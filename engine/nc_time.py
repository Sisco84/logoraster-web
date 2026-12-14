"""Estimated NC execution-time breakdown from parsed G-code movements.

The estimate follows programmed block timing: G0 uses the dominant axis at the
configured rapid rate; G1/G2/G3 use G94 feed-per-minute or G93 inverse-time;
G4 uses its explicit dwell. Controller acceleration, look-ahead, jerk, spindle
ramp-up and feed overrides are not inferred when the NC file does not declare them.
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


def estimate_move_duration_seconds(
    move,
    *,
    rapid_feed: float = 5000.0,
    default_cut_feed: float = 3000.0,
    default_entry_feed: float = 800.0,
) -> float:
    """Estimate one move from its G-code mode, programmed F and geometry."""
    def value(key, fallback=None):
        if isinstance(move, dict):
            return move.get(key, fallback)
        return getattr(move, key, fallback)

    explicit = value("duration_seconds", None)
    if explicit is not None:
        try:
            explicit = float(explicit)
            if math.isfinite(explicit) and explicit >= 0:
                return explicit
        except (TypeError, ValueError):
            pass

    try:
        code = int(value("code", -1))
    except (TypeError, ValueError):
        code = -1
    if code == 4:
        try:
            dwell = float(value("dwell_seconds", 0.0) or 0.0)
            return max(0.0, dwell) if math.isfinite(dwell) else 0.0
        except (TypeError, ValueError):
            return 0.0

    start, end = value("start", (0.0, 0.0, 0.0)), value("end", None)
    if end is None:
        end = start
    try:
        a = tuple(float(start[i]) for i in range(3))
        b = tuple(float(end[i]) for i in range(3))
    except (IndexError, TypeError, ValueError):
        return 0.0
    if not all(math.isfinite(v) for v in (*a, *b)):
        return 0.0
    dx, dy, dz = (b[i] - a[i] for i in range(3))

    if code == 0:
        # G0 is coordinated axis motion: the longest axis displacement sets
        # the block time, not the longer Euclidean diagonal distance.
        distance = max(abs(dx), abs(dy), abs(dz))
        try:
            rapid = float(rapid_feed)
        except (TypeError, ValueError):
            rapid = 5000.0
        if not math.isfinite(rapid) or rapid <= 0:
            rapid = 5000.0
        return distance / max(rapid, 1.0) * 60.0

    feed_mode = str(value("feed_mode", "G94") or "G94").strip().upper()
    feed_value = value("feed", None)
    try:
        feed = float(feed_value) if feed_value is not None else 0.0
    except (TypeError, ValueError):
        feed = 0.0
    if feed_mode == "G93" and math.isfinite(feed) and feed > 0:
        # Inverse-time F is 1/min and defines the duration of the entire block.
        return 60.0 / feed

    distance = math.sqrt(dx * dx + dy * dy + dz * dz)
    if distance <= 1e-12:
        return 0.0
    vertical_entry = abs(dz) > 0.015 and math.hypot(dx, dy) <= 0.03
    fallback = default_entry_feed if vertical_entry else default_cut_feed
    if not math.isfinite(feed) or feed <= 0:
        try:
            feed = float(fallback)
        except (TypeError, ValueError):
            feed = 3000.0
    if not math.isfinite(feed) or feed <= 0:
        feed = 3000.0
    return distance / max(feed, 1.0) * 60.0


def estimate_time_breakdown(
    moves,
    *,
    rapid_feed: float = 5000.0,
    default_cut_feed: float = 3000.0,
    default_entry_feed: float = 800.0,
) -> dict:
    """Break down G-code time into cutting, Z entry, rapid, dwell and other."""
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
        try:
            code = int(value(move, "code", -1))
        except (TypeError, ValueError):
            continue
        start = value(move, "start", (0.0, 0.0, 0.0))
        end = value(move, "end", start)
        try:
            a = tuple(float(start[i]) for i in range(3))
            b = tuple(float(end[i]) for i in range(3))
        except (IndexError, TypeError, ValueError):
            continue
        if not all(math.isfinite(v) for v in (*a, *b)):
            continue
        dx, dy, dz = (b[i] - a[i] for i in range(3))
        seconds = estimate_move_duration_seconds(
            move, rapid_feed=rapid_feed,
            default_cut_feed=default_cut_feed,
            default_entry_feed=default_entry_feed,
        )

        if code == 4:
            bucket, counter = "dwell_seconds", "dwell_moves"
        elif code == 0:
            bucket, counter = "rapid_seconds", "rapid_moves"
        elif abs(dz) > 0.015 and math.hypot(dx, dy) <= 0.03:
            bucket, counter = "entry_seconds", "entry_moves"
        elif bool(value(move, "cutting", False)):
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
        "basis": (
            f"G0 por eje dominante a {rapid_feed:g} mm/min; G1/G2/G3 según F en "
            "G94 (mm/min) o G93 (1/min); G4 P en segundos. Estimación del avance "
            "programado, sin aceleraciones, look-ahead, jerk ni overrides del control."
        ),
    }
    return result
