"""Expansion of common ISO milling drilling cycles for the LogoRaster path simulator.

Supported here: G73 chip-break drilling and G81/G82/G83 drilling cycles in
G17 (XY), with G90/G91, G20/G21, G98/G99, sticky cycle words and L repeats.
This is a geometry adapter for simulation, not a controller/postprocessor.
G82 P dwell is emitted as a timed G4 event using a LinuxCNC-style seconds profile.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re


_WORD_RE = re.compile(r"([A-Z])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))", re.I)
MAX_CYCLE_REPEATS = 1000
MAX_CYCLE_PECKS = 5000
MAX_EXPANDED_CYCLE_MOVES = 50000
PECK_REENTRY_CLEARANCE_MM = 0.254  # Visual approximation, not a controller parameter.


@dataclass
class CycleExpansion:
    lines: list[str]
    source_line_map: list[int]
    original_line_count: int
    warnings: list[str]


def _clean(raw: str) -> str:
    return re.sub(r"\([^)]*\)", " ", raw.split(";", 1)[0]).strip().upper()


def expand_drilling_cycles(source_lines: list[str]) -> CycleExpansion:
    """Expand supported modal drilling cycles into explicit G0/G1 moves.

    Every emitted move maps back to the original source block so the NC editor
    can still highlight the cycle line while playing the expanded trajectory.
    Coordinates inside emitted blocks are absolute, then the original G90/G91
    mode is restored. The expansion keeps the original units and G92 offset.
    """
    output: list[str] = []
    source_map: list[int] = []
    warnings: list[str] = []
    pos = [0.0, 0.0, 0.0]  # canonical mm
    offset = [0.0, 0.0, 0.0]
    unit_scale = 1.0
    absolute = True
    plane = 17
    retract_mode = 98
    motion: int | None = None
    feed_word: float | None = None
    cycle: dict[str, float | int] | None = None
    suppressed_cycle: str | None = None
    expanded_counts = {73: 0, 81: 0, 82: 0, 83: 0}
    expanded_move_count = 0
    dwell_count = 0
    dwell_total_seconds = 0.0

    def emit(line: str, source_line: int) -> None:
        output.append(line)
        source_map.append(source_line)

    def number(value: float) -> str:
        if not math.isfinite(value):
            raise ValueError("Coordenada no finita al expandir un ciclo ISO.")
        if abs(value) < 5e-10:
            value = 0.0
        return f"{value:.6f}".rstrip("0").rstrip(".") or "0"

    def emit_abs_move(code: int, target: list[float], src: int, feed: float | None = None) -> None:
        nonlocal expanded_move_count
        coords = " ".join(
            f"{axis}{number((target[idx] - offset[idx]) / unit_scale)}"
            for idx, axis in enumerate(("X", "Y", "Z"))
            if abs(target[idx] - pos[idx]) > 1e-9
        )
        if not coords:
            return
        fword = f" F{number(feed)}" if code == 1 and feed is not None else ""
        emit(f"G90 G{code} {coords}{fword}", src)
        expanded_move_count += 1
        pos[:] = target

    for source_line, raw in enumerate(source_lines, 1):
        cleaned = _clean(raw)
        words = [(m.group(1).upper(), float(m.group(2))) for m in _WORD_RE.finditer(cleaned)]
        if not words or cleaned.startswith("/") or cleaned == "%":
            emit(raw, source_line)
            continue

        g_values = [value for key, value in words if key == "G"]
        g_ints = {int(round(value)) for value in g_values
                  if abs(value - round(value)) < 1e-7}
        has_g92_cancel = any(abs(value - 92.1) < 1e-7 for value in g_values)
        has_g92 = 92 in g_ints
        if any(key == "F" for key, _ in words):
            feed_word = [value for key, value in words if key == "F"][-1]

        if 20 in g_ints:
            unit_scale = 25.4
        if 21 in g_ints:
            unit_scale = 1.0
        if 90 in g_ints:
            absolute = True
        if 91 in g_ints:
            absolute = False
        if 17 in g_ints:
            plane = 17
        elif 18 in g_ints:
            plane = 18
        elif 19 in g_ints:
            plane = 19
        if 98 in g_ints:
            retract_mode = 98
        if 99 in g_ints:
            retract_mode = 99
        if has_g92_cancel:
            offset[:] = [0.0, 0.0, 0.0]
            emit(raw, source_line)
            continue

        axes_words = {key: value for key, value in words if key in ("X", "Y", "Z")}
        if has_g92:
            for axis, idx in (("X", 0), ("Y", 1), ("Z", 2)):
                if axis in axes_words:
                    offset[idx] = pos[idx] - axes_words[axis] * unit_scale
            emit(raw, source_line)
            continue

        explicit_motion = next((int(round(value)) for value in g_values
                                if abs(value - round(value)) < 1e-7 and int(round(value)) in (0, 1, 2, 3)),
                               None)
        new_cycle = next((int(round(value)) for value in g_values
                          if abs(value - round(value)) < 1e-7 and int(round(value)) in (73, 81, 82, 83)),
                         None)
        unsupported_cycle = next((int(round(value)) for value in g_values
                                  if abs(value - round(value)) < 1e-7 and 84 <= int(round(value)) <= 89),
                                 None)
        cancel_cycle = 80 in g_ints
        if explicit_motion is not None:
            cycle = None
            suppressed_cycle = None
            motion = explicit_motion
        if cancel_cycle:
            cycle = None
            suppressed_cycle = None
        if new_cycle is not None:
            suppressed_cycle = None
        if unsupported_cycle is not None and not cancel_cycle:
            cycle = None
            suppressed_cycle = f"G{unsupported_cycle}"
            warnings.append(
                f"Línea {source_line}: {suppressed_cycle} no se expande ni se simula; "
                "su secuencia depende del control. Los bloques modales asociados se omiten hasta G80 o un nuevo movimiento explícito."
            )
            emit(f"; NC Studio: {suppressed_cycle} no simulado", source_line)
            continue
        if new_cycle is not None:
            if plane != 17:
                cycle = None
                suppressed_cycle = f"G{new_cycle}"
                warnings.append(
                    f"Línea {source_line}: G{new_cycle} no se expande fuera del plano G17; "
                    "el bloque y sus repeticiones modales se omiten hasta G80 o un nuevo movimiento."
                )
                emit(f"; NC Studio: G{new_cycle} no simulado fuera de G17", source_line)
                continue
            # R/Z/Q/P are sticky cycle words on common milling controls.
            # A newly selected cycle inherits the previous values unless the
            # current block overrides them.
            cycle = {**(cycle or {}), "code": new_cycle}
            motion = 0  # Expanded cycles always finish with a G0 retract.
            expanded_counts[new_cycle] += 1

        if suppressed_cycle is not None:
            emit(f"; NC Studio: bloque perteneciente a {suppressed_cycle} omitido", source_line)
            continue

        # No cycle on this block: pass it through and update the logical
        # position used as the reference for a later canned cycle.
        if cycle is None:
            emit(raw, source_line)
            # Motion words are modal: an axis-only block keeps moving the tool,
            # so a later cycle must start from that updated position. Blocks the
            # trajectory parser omits (machine offsets, compensation) or treats
            # as non-motion (G4) leave its position unchanged as well.
            if g_ints & {4, 10, 28, 30, 41, 42, 43, 44, 53}:
                continue
            if axes_words and motion in (0, 1, 2, 3):
                target = pos.copy()
                for axis, idx in (("X", 0), ("Y", 1), ("Z", 2)):
                    if axis in axes_words:
                        value = axes_words[axis] * unit_scale
                        target[idx] = value + offset[idx] if absolute else target[idx] + value
                pos[:] = target
            continue

        # Update modal cycle words before a later axis-only block repeats the cycle.
        for key in ("R", "Z", "Q", "P"):
            vals = [value for word, value in words if word == key]
            if vals:
                cycle[key.lower()] = vals[-1]
        params = dict(cycle)

        # A block with a cycle active and no XY/Z motion only updates modal
        # cycle parameters; an axis-only XY block repeats the active cycle.
        if new_cycle is None and (not axes_words or cancel_cycle):
            emit(raw, source_line)
            continue
        if feed_word is not None:
            params["feed"] = feed_word
        if "r" not in params or "z" not in params:
            warnings.append(f"Línea {source_line}: G{int(params['code'])} sin R o Z; no se ha expandido.")
            suppressed_cycle = f"G{int(params['code'])}"
            cycle = None
            emit(f"; NC Studio: {suppressed_cycle} omitido por parámetros incompletos", source_line)
            continue
        code = int(params["code"])
        if code in (73, 83) and ("q" not in params or float(params["q"]) <= 0):
            warnings.append(f"Línea {source_line}: G{code} necesita Q positivo; no se ha expandido.")
            suppressed_cycle = f"G{code}"
            cycle = None
            emit(f"; NC Studio: {suppressed_cycle} omitido por Q no válido", source_line)
            continue
        if code == 82 and (not math.isfinite(float(params.get("p", 0.0))) or
                            float(params.get("p", 0.0)) < 0 or float(params.get("p", 0.0)) > 3600):
            warnings.append(f"Línea {source_line}: G82 requiere P entre 0 y 3600 segundos; no se ha expandido.")
            suppressed_cycle = "G82"
            cycle = None
            emit("; NC Studio: G82 omitido por P no válido", source_line)
            continue

        r_word = float(params["r"])
        z_word = float(params["z"])
        initial = pos.copy()
        if absolute:
            r_plane = r_word * unit_scale + offset[2]
            bottom = z_word * unit_scale + offset[2]
        else:
            r_plane = initial[2] + r_word * unit_scale
            bottom = r_plane + z_word * unit_scale
        if not math.isfinite(r_plane) or not math.isfinite(bottom):
            warnings.append(f"Línea {source_line}: la profundidad o el plano R desborda el rango numérico; el ciclo se omite.")
            suppressed_cycle = f"G{code}"
            cycle = None
            emit(f"; NC Studio: {suppressed_cycle} omitido por rango numérico", source_line)
            continue
        if r_plane < bottom - 1e-8:
            warnings.append(
                f"Línea {source_line}: G{code} usa R por debajo de Z en el sentido de taladrado "
                "(se espera R >= Z); no se ha expandido."
            )
            suppressed_cycle = f"G{code}"
            cycle = None
            emit(f"; NC Studio: {suppressed_cycle} omitido por orden Z/R no válido", source_line)
            continue

        l_values = [value for key, value in words if key == "L"]
        if l_values and not math.isfinite(l_values[-1]):
            warnings.append(f"Línea {source_line}: L debe ser un entero positivo y finito; no se ha expandido.")
            suppressed_cycle = f"G{code}"
            cycle = None
            emit(f"; NC Studio: {suppressed_cycle} omitido por L no finito", source_line)
            continue
        repeats = int(round(l_values[-1])) if l_values else 1
        if repeats < 1 or (l_values and abs(l_values[-1] - repeats) > 1e-7):
            warnings.append(f"Línea {source_line}: L debe ser un entero positivo; no se ha expandido.")
            suppressed_cycle = f"G{code}"
            cycle = None
            emit(f"; NC Studio: {suppressed_cycle} omitido por L no válido", source_line)
            continue
        if repeats > MAX_CYCLE_REPEATS:
            warnings.append(
                f"Línea {source_line}: L{repeats} supera el límite de {MAX_CYCLE_REPEATS} repeticiones "
                "por seguridad de rendimiento; el ciclo se omite."
            )
            suppressed_cycle = f"G{code}"
            cycle = None
            emit(f"; NC Studio: {suppressed_cycle} omitido por límite de repeticiones", source_line)
            continue
        if feed_word is not None and (not math.isfinite(feed_word) or feed_word <= 0):
            warnings.append(f"Línea {source_line}: el avance F debe ser positivo y finito; el ciclo se omite.")
            suppressed_cycle = f"G{code}"
            cycle = None
            emit(f"; NC Studio: {suppressed_cycle} omitido por avance no válido", source_line)
            continue
        if not math.isfinite(r_word) or not math.isfinite(z_word):
            warnings.append(f"Línea {source_line}: R/Z deben ser valores finitos; el ciclo se omite.")
            suppressed_cycle = f"G{code}"
            cycle = None
            emit(f"; NC Studio: {suppressed_cycle} omitido por R/Z no finitos", source_line)
            continue
        q_value = float(params.get("q", 0.0)) * unit_scale if code in (73, 83) else 0.0
        depth_span = r_plane - bottom
        if not math.isfinite(depth_span) or depth_span <= 0:
            warnings.append(f"Línea {source_line}: el intervalo de profundidad del ciclo no es válido.")
            suppressed_cycle = f"G{code}"
            cycle = None
            emit(f"; NC Studio: {suppressed_cycle} omitido por intervalo de profundidad", source_line)
            continue
        if code in (73, 83):
            peck_ratio = depth_span / q_value if math.isfinite(q_value) and q_value > 0 else math.inf
            if not math.isfinite(q_value) or q_value <= 0 or not math.isfinite(peck_ratio) or peck_ratio > MAX_CYCLE_PECKS:
                warnings.append(
                    f"Línea {source_line}: Q genera más de {MAX_CYCLE_PECKS} picoteos o no es finito; "
                    "el ciclo se omite para proteger el rendimiento."
                )
                suppressed_cycle = f"G{code}"
                cycle = None
                emit(f"; NC Studio: {suppressed_cycle} omitido por límite de picoteos", source_line)
                continue
            pecks = max(1, math.ceil(peck_ratio))
        else:
            pecks = 1
        moves_per_hole = 5 if code == 82 and float(params.get("p", 0.0)) > 0 else (
            4 if code in (81, 82) else (2 * pecks + 4 if code == 73 else 3 * pecks + 2)
        )
        estimated_expansion = repeats * moves_per_hole + 1
        if expanded_move_count + estimated_expansion > MAX_EXPANDED_CYCLE_MOVES:
            warnings.append(
                f"Línea {source_line}: la expansión superaría el límite de "
                f"{MAX_EXPANDED_CYCLE_MOVES} movimientos de ciclo; se omite para proteger el rendimiento."
            )
            suppressed_cycle = f"G{code}"
            cycle = None
            emit(f"; NC Studio: {suppressed_cycle} omitido por límite de movimientos", source_line)
            continue
        xy_delta = {axis: axes_words.get(axis, 0.0) * unit_scale for axis in ("X", "Y")}
        clear_z = initial[2] if retract_mode == 98 else r_plane
        if retract_mode == 98 and initial[2] < r_plane - 1e-8:
            warnings.append(
                f"Línea {source_line}: el plano inicial está por debajo de R; G98 vuelve al nivel inicial, "
                "que puede quedar por debajo del plano R. Revisa la seguridad de la aproximación."
            )
        # Preliminary move: lift once if the starting point is below the R plane.
        if pos[2] < r_plane - 1e-8:
            target = pos.copy(); target[2] = r_plane
            emit_abs_move(0, target, source_line)

        current_xy = [initial[0], initial[1]]
        for repeat in range(repeats):
            if absolute:
                for idx, axis in enumerate(("X", "Y")):
                    if axis in axes_words:
                        current_xy[idx] = axes_words[axis] * unit_scale + offset[idx]
            else:
                for idx, axis in enumerate(("X", "Y")):
                    current_xy[idx] += xy_delta[axis]

            # Rapid in XY at the current clearance height, then to the R plane.
            target = pos.copy(); target[0], target[1] = current_xy
            emit_abs_move(0, target, source_line)
            target = pos.copy(); target[2] = r_plane
            emit_abs_move(0, target, source_line)

            if code in (73, 83):
                q = q_value
                current_depth = r_plane
                clearance = PECK_REENTRY_CLEARANCE_MM
                while current_depth > bottom + 1e-8:
                    next_depth = max(bottom, current_depth - q)
                    target = pos.copy(); target[2] = next_depth
                    emit_abs_move(1, target, source_line, float(params["feed"]) if "feed" in params else None)
                    current_depth = next_depth
                    if current_depth > bottom + 1e-8:
                        target = pos.copy()
                        if code == 83:
                            target[2] = r_plane
                            emit_abs_move(0, target, source_line)
                            target = pos.copy()
                            target[2] = max(bottom, current_depth + clearance)
                            emit_abs_move(0, target, source_line)
                        else:  # G73 chip-breaking retracts only a short distance.
                            target[2] = min(r_plane, current_depth + clearance)
                            emit_abs_move(0, target, source_line)
                if code == 83:
                    # Final retract is governed by G98/G99; intermediate pecks
                    # always return fully to R.
                    target = pos.copy(); target[2] = clear_z
                    emit_abs_move(0, target, source_line)
                else:
                    target = pos.copy(); target[2] = r_plane
                    emit_abs_move(0, target, source_line)
                    target = pos.copy(); target[2] = clear_z
                    emit_abs_move(0, target, source_line)
            else:
                target = pos.copy(); target[2] = bottom
                emit_abs_move(1, target, source_line, float(params["feed"]) if "feed" in params else None)
                if code == 82 and float(params.get("p", 0.0)) > 0:
                    dwell_seconds = float(params["p"])
                    emit(f"G4 P{number(dwell_seconds)}", source_line)
                    dwell_count += 1
                    dwell_total_seconds += dwell_seconds
                target = pos.copy(); target[2] = clear_z
                emit_abs_move(0, target, source_line)

        if not absolute:
            emit("G91", source_line)
        # G81/G82/G83/G73 remain modal to the next axis-only block in the
        # source language; the expander owns that modal state internally.
        # The underlying geometric parser only receives explicit G0/G1 blocks.

    if any(expanded_counts.values()):
        summary = ", ".join(f"G{code}: {count}" for code, count in expanded_counts.items() if count)
        warnings.append(
            "Ciclos de taladrado ISO expandidos para trayectoria: " + summary +
            ". Se muestran movimientos G0/G1 equivalentes; no se modifica el archivo NC original."
        )
    if expanded_counts[73] or expanded_counts[83]:
        warnings.append(
            f"El retroceso corto/reentrada de G73/G83 usa una aproximación visual de "
            f"{PECK_REENTRY_CLEARANCE_MM:.3f} mm; el control real puede aplicar otra distancia."
        )
    if dwell_count:
        warnings.append(
            f"G82 contiene {dwell_count} pausa(s) P ({dwell_total_seconds:.3f} s); "
            "se han insertado como eventos G4 en la reproducción con P interpretado en segundos (perfil tipo LinuxCNC)."
        )
    return CycleExpansion(output, source_map, len(source_lines), warnings)
