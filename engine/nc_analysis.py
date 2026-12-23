"""Didactic NC analysis: modal state, per-line explanations and diagnostics.

This is not a universal CNC interpreter. It explains the documented LogoRaster
3-axis milling subset, including sampled G17/G18/G19 circular and helical arcs and the simulated G73/G81/
G82/G83 drilling cycles, and flags unsupported planes and controller-specific
blocks explicitly.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import re

_WORD_RE = re.compile(r"([A-Z])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))", re.I)
_COMMENT_PARENS_RE = re.compile(r"\([^)]*\)")

G_DESCRIPTIONS = {
    0: "Movimiento rápido (G0): posicionamiento sin avance programado; no debe cortar material.",
    1: "Interpolación lineal (G1): movimiento controlado por el avance F activo.",
    2: "Interpolación circular horaria (G2). LogoRaster aproxima arcos G17/G18/G19 con I/J, I/K, J/K o R; admite P para vueltas múltiples con convención tipo LinuxCNC.",
    3: "Interpolación circular antihoraria (G3). LogoRaster aproxima arcos G17/G18/G19 con I/J, I/K, J/K o R; admite P para vueltas múltiples con convención tipo LinuxCNC.",
    4: "Pausa temporizada (G4). En este perfil P se interpreta en segundos, con convención tipo LinuxCNC.",
    17: "Selecciona el plano XY.", 18: "Selecciona el plano XZ.", 19: "Selecciona el plano YZ.",
    20: "Programa las dimensiones en pulgadas.", 21: "Programa las dimensiones en milímetros.",
    40: "Cancela la compensación de radio de herramienta.",
    49: "Cancela la compensación de longitud de herramienta.",
    53: "Movimiento en coordenadas máquina; necesita offsets del control para simularse con fidelidad.",
    54: "Selecciona el sistema de coordenadas de trabajo G54.",
    55: "Selecciona el sistema de coordenadas de trabajo G55.",
    56: "Selecciona el sistema de coordenadas de trabajo G56.",
    57: "Selecciona el sistema de coordenadas de trabajo G57.",
    58: "Selecciona el sistema de coordenadas de trabajo G58.",
    59: "Selecciona el sistema de coordenadas de trabajo G59.",
    80: "Cancela el ciclo fijo activo.",
    98: "Retorno al plano inicial antes del ciclo (G98), en perfiles que admiten este modo.",
    99: "Retorno al plano R del ciclo (G99), en perfiles que admiten este modo.",
    90: "Coordenadas absolutas: X, Y y Z se interpretan desde el origen de trabajo.",
    91: "Coordenadas incrementales: X, Y y Z son desplazamientos desde la posición actual.",
    92: "Establece un desplazamiento de coordenadas (G92); requiere atención al interpretar el origen.",
    94: "Avance expresado por minuto (G94).",
}

M_DESCRIPTIONS = {
    0: "Parada obligatoria del programa.", 1: "Parada opcional del programa.",
    2: "Fin de programa.", 3: "Activa el husillo en sentido horario.",
    4: "Activa el husillo en sentido antihorario.", 5: "Detiene el husillo.",
    6: "Cambio de herramienta (M6). Comprueba que la herramienta física coincide.",
    7: "Activa refrigerante tipo niebla (M7).", 8: "Activa refrigerante (M8).",
    9: "Desactiva refrigerante (M9).", 30: "Fin y reinicio del programa.",
}

_KNOWN_G = set(G_DESCRIPTIONS) | {28, 30, 41, 42, 43, 44} | set(range(81, 90))
_KNOWN_M = set(M_DESCRIPTIONS) | {48, 49, 98, 99}

@dataclass
class LineInsight:
    line_number: int
    source: str
    explanation: str
    state: dict[str, object]
    diagnostics: list[tuple[str, str]] = field(default_factory=list)
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    move_kind: str = "—"
    distance_mm: float = 0.0

@dataclass
class NCAnalysis:
    lines: list[LineInsight]
    diagnostics: list[tuple[int, str, str]]
    stats: dict[str, float | int | str]


def _clean_line(raw: str) -> str:
    return _COMMENT_PARENS_RE.sub(" ", raw.split(";", 1)[0]).strip().upper()


def analyze_nc_source(source: str) -> NCAnalysis:
    """Analyse line-by-line common ISO modal states and useful learning hints."""
    units = "mm"  # provisional default for the educational display only
    units_declared = False
    unit_scale = 1.0
    absolute = True  # calculation fallback only; the display marks it provisional
    distance_mode_declared = False
    plane = "XY (G17)"
    plane_declared = False
    arc_center_absolute = False  # G91.1 is the parser default.
    arc_center_mode_declared = False
    motion = 0  # common simulator fallback; not presented as an NC-declared mode
    motion_declared = False
    cycle_active = False
    cycle_dwell_seconds = 0.0
    cycle_selected_this_line = False
    feed_mode = "G94 · mm/min"
    feed_mode_declared = False
    feed_mm_min: float | None = None
    spindle_rpm: float | None = None
    spindle = "Parado (supuesto)"
    spindle_declared = False
    coolant = "Desactivado (supuesto)"
    coolant_declared = False
    wcs = "Sin declarar"
    wcs_declared = False
    tool_number: int | None = None
    modal_missing_reported: set[str] = set()
    pos = [0.0, 0.0, 0.0]
    coord_offset = [0.0, 0.0, 0.0]  # G92: programmed value -> work mm, as in the simulator
    line_results: list[LineInsight] = []
    all_diagnostics: list[tuple[int, str, str]] = []
    totals = {"g0_count": 0, "g1_count": 0, "g2_g3_count": 0,
              "rapid_distance_mm": 0.0, "cut_distance_mm": 0.0,
              "estimated_seconds": 0.0, "max_depth_mm": 0.0,
              "min_x": math.inf, "max_x": -math.inf,
              "min_y": math.inf, "max_y": -math.inf}

    for number, raw in enumerate(str(source).splitlines(), 1):
        cleaned = _clean_line(raw)
        words = [(m.group(1).upper(), float(m.group(2))) for m in _WORD_RE.finditer(cleaned)]
        g_values = [value for key, value in words if key == "G"]
        m_values = [int(round(value)) for key, value in words if key == "M" and abs(value-round(value)) < 1e-8]
        diagnostics: list[tuple[str, str]] = []
        descriptions: list[str] = []
        cycle_selected_this_line = False
        old_pos = tuple(pos)
        line_motion = motion
        line_has_axes = any(key in "XYZ" for key, _ in words)
        for value in g_values:
            rounded = int(round(value))
            if abs(value - 92.1) < 1e-7:
                descriptions.append("G92.1 cancela el desplazamiento de origen establecido mediante G92.")
                continue
            if abs(value - 90.1) < 1e-7:
                arc_center_absolute = True
                arc_center_mode_declared = True
                descriptions.append("G90.1: I/J indican las coordenadas absolutas del centro del arco (en controles que admiten este modo).")
                continue
            if abs(value - 91.1) < 1e-7:
                arc_center_absolute = False
                arc_center_mode_declared = True
                descriptions.append("G91.1: I/J indican desplazamientos incrementales desde el inicio del arco; es el modo predeterminado del simulador.")
                continue
            if abs(value-rounded) > 1e-7:
                diagnostics.append(("aviso", f"G{value:g} no está incluido en el subconjunto educativo interpretado."))
                continue
            code = rounded
            if code == 0 or code == 1:
                motion = code
                motion_declared = True
                cycle_active = False
                cycle_dwell_seconds = 0.0
                descriptions.append(G_DESCRIPTIONS[code])
            elif code == 2 or code == 3:
                motion = code
                motion_declared = True
                cycle_active = False
                cycle_dwell_seconds = 0.0
                descriptions.append(G_DESCRIPTIONS[code])
            elif code == 4:
                descriptions.append(G_DESCRIPTIONS[4])
            elif code in (20, 21):
                unit_scale = 25.4 if code == 20 else 1.0
                units = "pulgadas" if code == 20 else "milímetros"
                units_declared = True
                descriptions.append(G_DESCRIPTIONS[code])
            elif code == 90:
                absolute = True; distance_mode_declared = True
                descriptions.append(G_DESCRIPTIONS[code])
            elif code == 91:
                absolute = False; distance_mode_declared = True
                descriptions.append(G_DESCRIPTIONS[code])
            elif code in (17, 18, 19):
                plane = {17: "XY (G17)", 18: "XZ (G18)", 19: "YZ (G19)"}[code]
                plane_declared = True
                descriptions.append(G_DESCRIPTIONS[code])
            elif code == 94:
                feed_mode = "G94 · por minuto"; feed_mode_declared = True
                descriptions.append(G_DESCRIPTIONS[code])
            elif code == 93:
                feed_mode = "G93 · inverso (1/min; duración por bloque)"
                feed_mode_declared = True
                descriptions.append("G93 activa el avance en tiempo inverso: F expresa la duración del bloque como 1/F minutos.")
            elif 54 <= code <= 59:
                wcs = f"G{code}"; wcs_declared = True
                descriptions.append(G_DESCRIPTIONS.get(code, f"Selecciona el sistema de coordenadas G{code}."))
            elif code == 92:
                descriptions.append(G_DESCRIPTIONS[92])
                diagnostics.append(("aviso", "G92 modifica el origen lógico. La posición física exacta depende del estado previo del control."))
            elif code in (28, 30, 53, 10, 41, 42, 43, 44):
                descriptions.append(G_DESCRIPTIONS.get(code, f"Instrucción G{code} dependiente del control."))
                diagnostics.append(("aviso", f"G{code} necesita datos del control/offsets y no se reconstruye completamente en la simulación."))
            elif code in (73, 81, 82, 83):
                cycle_active = True
                cycle_selected_this_line = True
                cycle_dwell_seconds = 0.0
                if code == 82:
                    p_values = [value for key, value in words if key == "P"]
                    p_value = p_values[-1] if p_values else 0.0
                    l_values = [value for key, value in words if key == "L"]
                    repeats = l_values[-1] if l_values else 1.0
                    if (math.isfinite(p_value) and 0 <= p_value <= 3600 and
                            math.isfinite(repeats) and repeats >= 1 and abs(repeats-round(repeats)) < 1e-8):
                        cycle_dwell_seconds = p_value
                        totals["estimated_seconds"] += p_value * int(round(repeats))
                    elif p_value != 0:
                        diagnostics.append(("aviso", "G82 P debe estar entre 0 y 3600 segundos en este perfil; revisa el control."))
                cycle_names = {
                    73: "Taladrado a picoteo con retirada corta",
                    81: "Taladrado simple",
                    82: "Taladrado con pausa en el fondo",
                    83: "Taladrado profundo con retirada entre picoteos",
                }
                descriptions.append(f"G{code}: {cycle_names[code]}.")
                diagnostics.append((
                    "info",
                    f"NC Studio expande G{code} (ciclo fijo) a movimientos G0/G1 para simular la trayectoria en G17 (XY). "
                    "La pausa P de G82 se incorpora al tiempo y a la reproducción como G4 (segundos, perfil tipo LinuxCNC); verifica la unidad del control físico."
                ))
            elif 84 <= code <= 89:
                cycle_active = True
                descriptions.append(f"Ciclo fijo G{code}.")
                diagnostics.append((
                    "aviso",
                    f"G{code} no se expande: roscado/mandrinado y sus secuencias dependen del control y no se simulan como un taladro genérico."
                ))
            elif code in (98, 99):
                descriptions.append(G_DESCRIPTIONS[code])
            elif code == 80:
                cycle_active = False
                cycle_dwell_seconds = 0.0
                descriptions.append(G_DESCRIPTIONS[80])
            elif code not in _KNOWN_G:
                diagnostics.append(("aviso", f"Código G{code} no reconocido por el perfil educativo actual."))

        # G0/G1/G2/G3 are modal. Use the resulting mode from this block,
        # including a newly selected motion code, not the previous mode.
        line_motion = motion
        for code in m_values:
            if code in M_DESCRIPTIONS:
                descriptions.append(M_DESCRIPTIONS[code])
            elif code in (98, 99):
                descriptions.append(f"Subprograma M{code}.")
                diagnostics.append(("aviso", f"M{code} llama/retorna de subprogramas; no se expanden en esta versión."))
            elif code in (48, 49):
                descriptions.append(f"Función auxiliar M{code} dependiente del control.")
            elif code not in _KNOWN_M:
                diagnostics.append(("aviso", f"Código M{code} no reconocido por el perfil educativo actual."))
            if code == 3:
                spindle = "Horario (M3)"; spindle_declared = True
            elif code == 4:
                spindle = "Antihorario (M4)"; spindle_declared = True
            elif code == 5:
                spindle = "Parado (M5)"; spindle_declared = True
            elif code in (7, 8):
                coolant = "Activo"; coolant_declared = True
            elif code == 9:
                coolant = "Desactivado"; coolant_declared = True

        fs = [value for key, value in words if key == "F"]
        if feed_mode.startswith("G93"):
            # Inverse-time F is required on each motion block and must not
            # overwrite the independent modal G94 feed register.
            feed_value_for_block = fs[-1] if fs else None
        else:
            if fs:
                feed_mm_min = fs[-1] * unit_scale
            feed_value_for_block = feed_mm_min
        ss = [value for key, value in words if key == "S"]
        if ss:
            spindle_rpm = ss[-1]
        ts = [value for key, value in words if key == "T"]
        if ts:
            tool_number = int(ts[-1])

        axes = {key: value * unit_scale for key, value in words if key in "XYZ"}
        g_ints = {int(round(value)) for value in g_values if abs(value - round(value)) < 1e-7}
        g92_cancel = any(abs(value - 92.1) < 1e-7 for value in g_values)
        # G92 renames the current point and machine/offset blocks need data that
        # is not in the file. Neither is a programmed displacement.
        no_motion_block = g92_cancel or bool(g_ints & {4, 10, 28, 30, 41, 42, 43, 44, 53, 92})
        if g92_cancel:
            coord_offset = [0.0, 0.0, 0.0]
        elif 92 in g_ints:
            for axis, idx in (("X", 0), ("Y", 1), ("Z", 2)):
                if axis in axes:
                    coord_offset[idx] = pos[idx] - axes[axis]
        if axes and not cycle_active:
            # Teach explicitly when the file relies on controller power-on
            # defaults; the inspector keeps a provisional assumption for math.
            missing_modal = (
                ("units", not units_declared, "No se ha declarado G20/G21; el análisis asume milímetros."),
                ("distance", not distance_mode_declared, "No se ha declarado G90/G91; el cálculo provisional asume coordenadas absolutas."),
                ("motion", not motion_declared, "No se ha declarado G0/G1/G2/G3; el bloque depende del modo de movimiento previo del control."),
                ("wcs", not wcs_declared, "No se ha declarado G54-G59; el origen de trabajo depende del estado del control."),
            )
            for key, missing, message in missing_modal:
                if missing and key not in modal_missing_reported:
                    diagnostics.append(("aviso", message))
                    modal_missing_reported.add(key)
        if axes and not cycle_active and not no_motion_block:
            for axis, idx in (("X", 0), ("Y", 1), ("Z", 2)):
                if axis in axes:
                    pos[idx] = axes[axis] + coord_offset[idx] if absolute else pos[idx] + axes[axis]
        move_distance = math.dist(old_pos, tuple(pos)) if axes and not cycle_active else 0.0
        move_kind = "—"
        g4_active = any(abs(value - 4.0) < 1e-8 for value in g_values)
        if g4_active:
            p_values = [value for key, value in words if key == "P"]
            p_value = p_values[-1] if p_values else float("nan")
            if len(p_values) == 1 and math.isfinite(p_value) and 0 < p_value <= 3600 and not axes:
                totals["estimated_seconds"] += p_value
                move_kind = "G4 pausa"
                descriptions.append(f"Pausa G4 de {p_value:g} s; el eje permanece inmóvil.")
            else:
                diagnostics.append(("aviso", "G4 requiere un único P positivo de hasta 3600 segundos y no admite ejes en este perfil."))
                move_kind = "G4 no simulado"
        elif move_distance > 1e-9 and line_motion == 0 and not motion_declared:
            move_kind = "G0 supuesto (modal sin declarar)"
            if min(old_pos[2], pos[2]) < -0.02:
                diagnostics.append(("aviso", "El modo de movimiento no está declarado; el cálculo provisional asume G0 en una posición negativa de Z."))
        elif move_distance > 1e-9 and line_motion == 0:
            move_kind = "G0 rápido"
            totals["g0_count"] += 1
            totals["rapid_distance_mm"] += move_distance
            # A vertical retract out of the cut is the normal, safe exit move.
            vertical_retract = (math.hypot(pos[0] - old_pos[0], pos[1] - old_pos[1]) <= 1e-6
                                and pos[2] > old_pos[2])
            if min(old_pos[2], pos[2]) < -0.02 and not vertical_retract:
                diagnostics.append(("peligro", "Movimiento rápido G0 por debajo de Z0: comprueba que no atraviese el material."))
        elif move_distance > 1e-9 and line_motion == 1:
            move_kind = "G1 avance/corte"
            totals["g1_count"] += 1
            totals["cut_distance_mm"] += move_distance
            if feed_value_for_block is None:
                diagnostics.append(("aviso", "G1 sin avance F definido para el modo de avance activo."))
            if spindle in ("Parado", "Parado (supuesto)") and abs(pos[2]) > 0.02:
                diagnostics.append(("aviso", "Hay un G1 en profundidad sin husillo declarado en marcha; comprueba M3/M4 y el estado real."))
            if feed_value_for_block and feed_value_for_block > 0:
                if feed_mode.startswith("G93"):
                    totals["estimated_seconds"] += 60.0 / feed_value_for_block
                else:
                    totals["estimated_seconds"] += move_distance / feed_value_for_block * 60.0
        elif line_has_axes and line_motion in (2, 3) and not cycle_active:
            # The trajectory parser approximates valid G17 XY arcs using I/J or
            # signed R. The inspector does not duplicate geometric validation,
            # so this is deliberately labelled as a candidate, not guaranteed.
            arc_words = {key for key, _value in words if key in {"I", "J", "K", "R"}}
            p_values = [value for key, value in words if key == "P"]
            p_turns = p_values[-1] if p_values else 1.0
            p_invalid = (not math.isfinite(p_turns) or p_turns < 1 or
                         abs(p_turns - round(p_turns)) > 1e-8 or p_turns > 32 or
                         (p_turns > 1 and "R" in arc_words))
            plane_specs = {
                "XY (G17)": ("XY", {"I", "J"}, "K"),
                "XZ (G18)": ("XZ", {"I", "K"}, "J"),
                "YZ (G19)": ("YZ", {"J", "K"}, "I"),
            }
            plane_spec = plane_specs.get(plane)
            if plane_spec:
                plane_label, center_letters, forbidden_letter = plane_spec
                arc_has_center = bool(arc_words & (center_letters | {"R"}))
                arc_has_radius_and_center = bool(arc_words & center_letters) and "R" in arc_words
                used_center_letters = arc_words & center_letters
            else:
                plane_label, center_letters, forbidden_letter = (plane, set(), "")
                arc_has_center = False
                arc_has_radius_and_center = False
                used_center_letters = set()
            if plane_spec and arc_has_center and not arc_has_radius_and_center and forbidden_letter not in arc_words and not p_invalid:
                move_kind = f"G{line_motion} arco {plane_label} aproximado"
                center_note = (
                    f"{'/'.join(sorted(used_center_letters))} se interpretan como "
                    f"{'coordenadas absolutas' if arc_center_absolute else 'desplazamientos incrementales'} del centro."
                    if used_center_letters
                    else "El radio R define la curva; su signo puede seleccionar el arco menor o mayor."
                )
                turn_note = (f" P{int(round(p_turns))} solicita {int(round(p_turns))} vueltas totales con la convención tipo LinuxCNC; comprueba que el control físico use la misma semántica." if p_turns > 1 else "")
                descriptions.append(
                    f"G{line_motion} en {plane}: el motor de trayectoria aproxima el arco {plane_label} "
                    f"con segmentos lineales si la definición geométrica es válida. {center_note}{turn_note} "
                    "La distancia mostrada entre extremos es la cuerda, no la longitud real del arco."
                )
            else:
                move_kind = f"G{line_motion} arco (sin simular)"
                if not plane_spec:
                    diagnostics.append(("aviso", f"G{line_motion} en {plane}: el simulador no interpreta arcos en este plano." ))
                elif arc_has_radius_and_center:
                    diagnostics.append(("aviso", f"G{line_motion}: no combines {'/'.join(sorted(center_letters))} y R en el mismo bloque de arco." ))
                elif forbidden_letter in arc_words:
                    diagnostics.append(("aviso", f"G{line_motion} en {plane}: la palabra {forbidden_letter} no pertenece a este plano de arco; no se simula la curva." ))
                elif p_invalid:
                    diagnostics.append(("aviso", "P en G2/G3 debe ser un entero de 1 a 32; P>1 requiere centro I/J/K y no admite R en este perfil."))
                else:
                    expected_letters = "/".join(sorted(center_letters))
                    diagnostics.append(("aviso", f"G{line_motion} en {plane}: falta definir el centro con {expected_letters} o el radio R; el simulador conserva el punto final, pero no traza la curva." ))
            totals["g2_g3_count"] += 1

        if cycle_active and not cycle_selected_this_line and line_has_axes and cycle_dwell_seconds > 0:
            totals["estimated_seconds"] += cycle_dwell_seconds
            descriptions.append(f"Pausa G82 heredada: {cycle_dwell_seconds:g} s añadidos para este taladro.")
        # G0 XY and Z-only moves are separated in the editor legend/summary.
        if "G0" in raw.upper() and move_distance <= 1e-9:
            pass
        totals["max_depth_mm"] = max(float(totals["max_depth_mm"]), max(0.0, -min(pos[2], old_pos[2])))
        totals["min_x"] = min(float(totals["min_x"]), pos[0])
        totals["max_x"] = max(float(totals["max_x"]), pos[0])
        totals["min_y"] = min(float(totals["min_y"]), pos[1])
        totals["max_y"] = max(float(totals["max_y"]), pos[1])

        if not cleaned or cleaned.startswith("#"):
            if re.search(r"#\s*DGWZ\b", raw, flags=re.I):
                explanations = ["#DGWZ define los límites X/Y/Z de la zona gráfica o bloque prismático en controles Fagor compatibles."]
            else:
                explanations = ["Comentario o línea vacía."]
        else:
            explanations = descriptions[:]
            if line_has_axes:
                coords = ", ".join(f"{axis}={pos[idx]:.3f} mm" for axis, idx in (("X",0),("Y",1),("Z",2)) if axis in axes)
                if move_kind != "—":
                    explanations.append(f"Destino calculado: {coords}. Distancia del bloque: {move_distance:.3f} mm.")
                else:
                    explanations.append(f"Coordenadas/objetivos: {coords}.")
            if fs:
                if feed_mode.startswith("G93"):
                    inverse_feed = feed_value_for_block
                    duration = (60.0 / inverse_feed) if inverse_feed and inverse_feed > 0 else None
                    suffix = f" Duración del bloque: {duration:.3f} s." if duration is not None else ""
                    explanations.append(f"Avance inverso F{fs[-1]:g} = {inverse_feed:.3f} 1/min.{suffix}")
                else:
                    explanations.append(f"Avance F{fs[-1]:g} = {feed_mm_min:.3f} mm/min en el modo de unidades actual.")
            if ss:
                explanations.append(f"Velocidad de husillo S{ss[-1]:g} rpm.")
            if cycle_active and line_has_axes and not move_distance:
                explanations.append("Los ejes pertenecen a un ciclo fijo activo; no se convierten en un tramo lineal ficticio.")
            if not explanations:
                explanations = ["Bloque NC sin instrucción reconocida por el inspector."]
        if not units_declared:
            units_display = "mm (provisional; falta G20/G21)"
        else:
            units_display = units
        distance_display = ("Absolutas (G90)" if absolute else "Incrementales (G91)") if distance_mode_declared else "Sin declarar (cálculo provisional G90)"
        plane_display = plane if plane_declared else "Sin declarar (cálculo provisional XY)"
        motion_display = f"G{motion}" if motion_declared else "Sin declarar (cálculo provisional G0)"
        feed_mode_display = feed_mode if feed_mode_declared else "Sin declarar (cálculo provisional G94)"
        spindle_display = spindle if spindle_declared else "Sin declarar"
        coolant_display = coolant if coolant_declared else "Sin declarar"
        wcs_display = wcs if wcs_declared else "Sin declarar"
        state = {
            "units": units_display,
            "distance_mode": distance_display,
            "plane": plane_display,
            "arc_center_mode": ("Absoluto (G90.1)" if arc_center_absolute else "Incremental (G91.1)") if arc_center_mode_declared else "Sin declarar (predeterminado incremental G91.1)",
            "motion": motion_display,
            "feed_mode": feed_mode_display,
            "feed_mm_min": feed_mm_min,
            "spindle_rpm": spindle_rpm,
            "spindle": spindle_display,
            "coolant": coolant_display,
            "work_offset": wcs_display,
            "tool_number": tool_number,
            "position": tuple(pos),
        }
        insight = LineInsight(number, raw, "\n".join(explanations), state, diagnostics,
                              tuple(pos), move_kind, move_distance)
        line_results.append(insight)
        for severity, message in diagnostics:
            all_diagnostics.append((number, severity, message))

    totals["line_count"] = len(line_results)
    totals["diagnostic_count"] = len(all_diagnostics)
    totals["warning_count"] = sum(1 for _line, severity, _msg in all_diagnostics if severity == "aviso")
    totals["danger_count"] = sum(1 for _line, severity, _msg in all_diagnostics if severity == "peligro")
    for key in ("min_x", "max_x", "min_y", "max_y"):
        if not math.isfinite(float(totals[key])):
            totals[key] = 0.0
    return NCAnalysis(line_results, all_diagnostics, totals)
