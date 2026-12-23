"""LogoRaster G-code visualisation and 2.5D stock-removal simulation.

Supports modal 3-axis milling moves, G17/G18/G19 circular and helical arcs, and a documented subset of
ISO drilling cycles (G73/G81/G82/G83) expanded to explicit G0/G1 moves before
the geometric parser. Arcs are sampled into short linear chords. Probing,
macros, subprograms, controller offsets and other controller-specific cycles
remain explicitly unsupported unless a dedicated adapter is implemented.
"""
from __future__ import annotations

from dataclasses import dataclass
import bisect
import math
import re
import time
from typing import Iterable

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from nc_time import estimate_move_duration_seconds


def machine_xyz_to_opengl(points, vertical_exaggeration: float = 1.0):
    """Map CNC XYZ (Z positive up) to the OpenGL view basis, display only.

    The default compatibility camera uses +Y as screen-up. The stock plane is
    mapped into X/-Z-depth and CNC Z becomes screen-up, so negative Z cuts are
    always shown below the original Z=0 stock surface.
    """
    arr = np.asarray(points, dtype=np.float32)
    if arr.shape == () or arr.shape[-1] != 3:
        raise ValueError("Se esperaban coordenadas XYZ con tres componentes.")
    factor = float(vertical_exaggeration)
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError("La exageración vertical debe ser positiva.")
    return np.stack((arr[..., 0], arr[..., 2] * factor, -arr[..., 1]), axis=-1).astype(np.float32)


def stock_machine_xy_to_local(x: float, y: float, result) -> tuple[float, float]:
    """Map a machine XY position to the centered stock mesh coordinates.

    Stock row zero is the maximum machine Y edge. Keeping this transform in
    one place prevents the cutter marker from being mirrored relative to the
    heightfield in the OpenGL renderer.
    """
    return (float(x) - float(result.x_min) - float(result.width) * 0.5,
            float(y) - float(result.y_min) - float(result.height) * 0.5)


def trajectory_xyz_to_display(position, center_x: float, center_y: float,
                              z_scale: float = 1.0, z_direction: int = 1):
    """Convert machine XYZ to the 3D trajectory renderer's X/up/depth basis."""
    x, y, z = (float(v) for v in position)
    direction = -1 if int(z_direction) < 0 else 1
    factor = float(z_scale)
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError("La escala Z visual debe ser positiva.")
    return (x - float(center_x), z * factor * direction, -(y - float(center_y)))


def clamp_ribbon_scroll_offset(previous_offset: float, content_height: float,
                               viewport_height: float) -> float:
    """Preserve a ribbon's absolute scroll position when its contents reflow."""
    maximum = max(0.0, float(content_height) - max(0.0, float(viewport_height)))
    try:
        previous = float(previous_offset)
    except (TypeError, ValueError):
        previous = 0.0
    if not math.isfinite(previous):
        previous = 0.0
    return min(maximum, max(0.0, previous))


@dataclass(frozen=True, slots=True)
class Move:
    index: int
    source_line: int
    code: int
    start: tuple[float, float, float]
    end: tuple[float, float, float]
    feed: float | None = None
    cutting: bool = False
    source_motion: int | None = None
    dwell_seconds: float = 0.0
    feed_mode: str = "G94"
    duration_seconds: float | None = None

    @property
    def xy_length(self) -> float:
        return math.hypot(self.end[0] - self.start[0], self.end[1] - self.start[1])

    @property
    def length(self) -> float:
        return math.dist(self.start, self.end)


def infer_gcode_depth_sign(moves: Iterable[Move]) -> int:
    """Infer whether cutting depth is encoded with positive or negative Z.

    Returns +1 for positive-Z depth and -1 for the usual negative-Z depth.
    Only G1 planar moves vote, weighted by their XY length, so safe-height
    rapids and pure-Z retracts cannot dominate the decision.
    """
    votes = {-1: 0.0, 1: 0.0}
    pure_z_votes = {-1: 0.0, 1: 0.0}
    for move in moves:
        if move.code != 1:
            continue
        if move.xy_length > 1e-8:
            z_mid = (float(move.start[2]) + float(move.end[2])) * 0.5
            if abs(z_mid) > 1e-4:
                votes[1 if z_mid > 0 else -1] += max(move.xy_length, 0.05)
        elif abs(move.end[2] - move.start[2]) > 1e-8:
            # A plunge that starts at the surface is a useful fallback when
            # the file has no planar G1 cutting moves (for example a spot cut).
            if abs(float(move.start[2])) <= 0.02 and abs(float(move.end[2])) > 0.02:
                pure_z_votes[1 if move.end[2] > 0 else -1] += abs(move.end[2]-move.start[2])
    if abs(votes[1] - votes[-1]) > 1e-8:
        return 1 if votes[1] > votes[-1] else -1
    if abs(pure_z_votes[1] - pure_z_votes[-1]) > 1e-8:
        return 1 if pure_z_votes[1] > pure_z_votes[-1] else -1
    return -1


def infer_move_cutting(move: Move, depth_sign: int) -> bool:
    """Classify a linear move as material cutting under the inferred Z sign."""
    if move.code != 1:
        return False
    sign = 1 if int(depth_sign) >= 0 else -1
    start_depth = sign * float(move.start[2])
    end_depth = sign * float(move.end[2])
    if move.xy_length > 1e-8:
        return max(start_depth, end_depth) >= -1e-4
    # Pure Z only removes material while moving farther into the workpiece.
    return end_depth > start_depth + 1e-7 and end_depth >= -1e-4


def interpolate_move(move: Move, progress: float) -> tuple[float, float, float]:
    """Linear XYZ position along a move for smooth visual playback."""
    t = min(1.0, max(0.0, float(progress)))
    return tuple(a + (b - a) * t for a, b in zip(move.start, move.end))


def move_duration_seconds(move: Move, *, rapid_feed: float = 5000.0,
                          default_feed: float = 3000.0,
                          default_entry_feed: float = 800.0,
                          axis_max_rates=None) -> float:
    """Use the shared G-code timing rules for playback and stock simulation."""
    return estimate_move_duration_seconds(
        move, rapid_feed=rapid_feed,
        default_cut_feed=default_feed,
        default_entry_feed=default_entry_feed,
        axis_max_rates=axis_max_rates,
    )


def move_timeline_seconds(moves: Iterable[Move], *, rapid_feed: float = 5000.0,
                          default_feed: float = 3000.0,
                          default_entry_feed: float = 800.0,
                          axis_max_rates=None) -> np.ndarray:
    """Return cumulative G-code times in a compact float64 array."""
    move_list = moves if isinstance(moves, list) else list(moves)
    timeline = np.empty(len(move_list) + 1, dtype=np.float64)
    timeline[0] = 0.0
    for index, move in enumerate(move_list):
        timeline[index + 1] = timeline[index] + move_duration_seconds(
            move, rapid_feed=rapid_feed, default_feed=default_feed,
            default_entry_feed=default_entry_feed, axis_max_rates=axis_max_rates)
    return timeline


def position_at_time(moves: Iterable[Move], timeline: Iterable[float], elapsed: float):
    """Locate the current G-code move and interpolate XYZ at elapsed seconds."""
    move_list = moves if isinstance(moves, list) else list(moves)
    times = timeline if isinstance(timeline, (list, np.ndarray)) else list(timeline)
    if not move_list:
        return None, 0.0, None
    t = max(0.0, float(elapsed))
    index = max(0, min(len(move_list)-1, bisect.bisect_right(times, t)-1))
    start_t = times[index]
    end_t = times[index+1]
    duration = max(1e-9, end_t-start_t)
    progress = min(1.0, max(0.0, (t-start_t)/duration))
    return index, progress, interpolate_move(move_list[index], progress)


def frame_elapsed_seconds(moves: Iterable[Move], frame_move_indices: Iterable[int],
                          *, rapid_feed: float = 5000.0, default_feed: float = 3000.0,
                          default_entry_feed: float = 800.0,
                          axis_max_rates=None,
                          frame_elapsed_times: Iterable[float] | None = None) -> list[float]:
    """Cumulative simulated time for snapshots, preferring exact in-move timestamps."""
    frame_indices = list(frame_move_indices)
    if frame_elapsed_times is not None:
        exact = [max(0.0, float(value)) for value in frame_elapsed_times]
        if len(exact) == len(frame_indices):
            return exact
    move_list = moves if isinstance(moves, list) else list(moves)
    if not frame_indices:
        return []
    cumulative = move_timeline_seconds(
        move_list, rapid_feed=rapid_feed, default_feed=default_feed,
        default_entry_feed=default_entry_feed, axis_max_rates=axis_max_rates,
    )
    result = []
    for index in frame_indices:
        completed = max(0, min(len(move_list), int(index) + 1))
        result.append(float(cumulative[completed]))
    # The first snapshot is the uncut stock, regardless of its sentinel index.
    result[0] = 0.0
    return result


MAX_TRAJECTORY_DISPLAY_SEGMENTS = 80_000


def infer_trajectory_z_direction(moves: Iterable[Move]) -> int:
    """Return the display sign that makes cutting depth point below Z0."""
    return -infer_gcode_depth_sign(moves)


def _trajectory_move_category(move: Move, z_direction: int = 1) -> str:
    """Separate Z-only plunges/retracts from planar travel for legibility."""
    # Positive-depth files can mark their first plunge as cutting, then follow
    # with planar G1 passes whose Z stays above zero. Once that convention is
    # established by a genuine cut move, display those passes as cuts too.
    positive_depth_cut = (z_direction == -1 and move.code == 1 and
                          move.xy_length > 1e-8 and
                          min(move.start[2], move.end[2]) > 1e-4)
    is_cut = bool(move.cutting or positive_depth_cut)
    if move.xy_length <= 1e-8 and abs(move.end[2] - move.start[2]) > 1e-8:
        return "z_rapid" if move.code == 0 else "z_cut" if is_cut else "z_other"
    return "rapid" if move.code == 0 else "cut" if is_cut else "other"


def build_trajectory_batches(moves: Iterable[Move], z_scale: float = 1.0,
                             max_segments: int = MAX_TRAJECTORY_DISPLAY_SEGMENTS):
    """Build memory-bounded OpenGL XYZ batches without requiring a context.

    Only the *display* is decimated. The source moves, playback clock, stock
    simulation and exported NC remain complete. Z polarity is inferred from
    G1 XY moves so either positive- or negative-depth jobs are shown cutting
    below the Z0 datum. Pure Z moves get their own subdued batches.
    """
    move_list = moves if isinstance(moves, list) else list(moves)
    factor = float(z_scale)
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError("La escala Z visual debe ser positiva.")
    if not isinstance(max_segments, int) or max_segments < 1:
        raise ValueError("El límite de segmentos visuales debe ser positivo.")
    keys = ("rapid", "cut", "other", "z_rapid", "z_cut", "z_other")
    if not move_list:
        empty = {key: (np.empty((0, 3), np.float32), []) for key in keys}
        return empty, (0.0, 0.0, 1.0)

    # Stream bounds; do not create two Python lists containing every endpoint.
    xmin = ymin = float("inf")
    xmax = ymax = float("-inf")
    zmin = zmax = 0.0
    for move in move_list:
        for point in (move.start, move.end):
            x, y, z = map(float, point)
            xmin = min(xmin, x); xmax = max(xmax, x)
            ymin = min(ymin, y); ymax = max(ymax, y)
            zmin = min(zmin, z); zmax = max(zmax, z)
    cx = (xmin + xmax) * 0.5
    cy = (ymin + ymax) * 0.5
    z_direction = infer_trajectory_z_direction(move_list)

    # A hard display budget prevents enormous Python lists and VRAM uploads.
    # The stride preserves the overall path shape and first/last positions.
    if len(move_list) <= max_segments:
        selected_positions = None
    elif max_segments == 1:
        selected_positions = np.array([0], dtype=np.int64)
    else:
        selected_positions = np.linspace(
            0, len(move_list)-1, max_segments, dtype=np.int64
        )

    def selected_moves():
        if selected_positions is None:
            yield from enumerate(move_list)
            return
        selected_index = 0
        for ordinal, move in enumerate(move_list):
            if selected_index < selected_positions.size and ordinal == selected_positions[selected_index]:
                yield ordinal, move
                selected_index += 1

    # Count first, then allocate exact typed buffers. Building Python lists of
    # one tuple per vertex briefly costs many times more memory than the final
    # Float32Array payload on large NC files.
    counts = {key: 0 for key in keys}
    for _ordinal, move in selected_moves():
        counts[_trajectory_move_category(move, z_direction)] += 1
    vertices_by_key = {
        key: np.empty((counts[key] * 2, 3), dtype=np.float32) for key in keys
    }
    indices = {key: [] for key in keys}
    offsets = {key: 0 for key in keys}
    for _ordinal, move in selected_moves():
        key = _trajectory_move_category(move, z_direction)
        offset = offsets[key]
        vertices = vertices_by_key[key]
        vertices[offset] = trajectory_xyz_to_display(
            move.start, cx, cy, factor, z_direction
        )
        vertices[offset + 1] = trajectory_xyz_to_display(
            move.end, cx, cy, factor, z_direction
        )
        offsets[key] = offset + 2
        indices[key].append(int(move.index))

    batches = {key: (vertices_by_key[key], indices[key]) for key in keys}
    extent = max(xmax-xmin, ymax-ymin, (zmax-zmin)*factor, 1.0)
    return batches, (cx, cy, extent)


@dataclass
class ParsedProgram:
    moves: list[Move]
    warnings: list[str]
    line_count: int
    units: str
    metadata: dict[str, str] | None = None


@dataclass
class StockResult:
    surface: np.ndarray
    x_min: float
    y_min: float
    step: float
    width: float
    height: float
    frames: list[np.ndarray]
    frame_move_indices: list[int]
    moves: list[Move]
    warnings: list[str]
    removed_cells: int
    minimum_z: float
    grid_shape: tuple[int, int]
    tool_type: str = "V-bit"
    tool_diameter: float = 3.175
    tool_angle: float = 90.0
    tool_tip_diameter: float = 0.2
    tool_cut_length: float = 12.0
    tool_max_depth: float = 12.0
    depth_sign: int = -1
    removed_volume_mm3: float = 0.0
    stock_thickness_mm: float = 18.0
    # Exact simulated time for every stock snapshot, including fractions of a G-code move.
    frame_elapsed_times: list[float] | None = None


@dataclass
class StockPlaybackState:
    """Mutable live heightfield advanced by newly traversed cutter samples."""
    surface: np.ndarray
    move_index: int = -1
    sample_index: int = -1
    elapsed: float = 0.0
    offsets: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None



ARC_CHORD_ERROR_MM = 0.05
ARC_MAX_STEP_DEGREES = 5.0
ARC_MAX_SEGMENTS = 4096
# LinuxCNC-style P total-turn extension; deliberately bounded.
ARC_MAX_TURNS = 32


def _directed_arc_sweep(start_angle: float, end_angle: float, clockwise: bool) -> float:
    """Return a signed sweep: negative for G2, positive for G3."""
    turn = 2.0 * math.pi
    if clockwise:
        sweep = -((start_angle - end_angle) % turn)
    else:
        sweep = (end_angle - start_angle) % turn
    if abs(sweep) < 1e-10:
        return -turn if clockwise else turn
    return sweep


def _xy_arc_geometry(start, end, *, clockwise: bool, i=None, j=None, radius_word=None,
                     center_absolute: bool = False, coord_offset=(0.0, 0.0)):
    """Resolve a G17 arc centre and signed sweep from I/J or signed R.

    I/J offsets are incremental by default (G91.1). G90.1 treats supplied I/J
    values as absolute work coordinates, applying any active G92 offset.
    Positive R selects the minor arc; negative R selects the major arc.
    """
    sx, sy = float(start[0]), float(start[1])
    ex, ey = float(end[0]), float(end[1])
    chord_x, chord_y = ex - sx, ey - sy
    chord = math.hypot(chord_x, chord_y)
    same_xy = chord <= 1e-8
    has_ij = i is not None or j is not None

    if radius_word is not None:
        if has_ij:
            raise ValueError("no combines I/J y R en el mismo arco")
        radius = abs(float(radius_word))
        if not math.isfinite(radius) or radius <= 1e-9:
            raise ValueError("el radio R debe ser distinto de cero")
        if same_xy:
            raise ValueError("un círculo completo debe definir su centro mediante I/J")
        if chord > 2.0 * radius + max(1e-6, radius * 1e-7):
            raise ValueError("la cuerda entre inicio y final supera el diámetro R")
        half = chord * 0.5
        height = math.sqrt(max(0.0, radius * radius - half * half))
        mid_x, mid_y = (sx + ex) * 0.5, (sy + ey) * 0.5
        perp_x, perp_y = -chord_y / chord, chord_x / chord
        candidates = []
        for sign in (-1.0, 1.0):
            cx = mid_x + sign * height * perp_x
            cy = mid_y + sign * height * perp_y
            a0 = math.atan2(sy - cy, sx - cx)
            a1 = math.atan2(ey - cy, ex - cx)
            sweep = _directed_arc_sweep(a0, a1, clockwise)
            candidates.append((cx, cy, a0, sweep))
        # R<0 selects the greater-than-180-degree solution. At exactly 180°
        # both candidate centres coincide and either solution is equivalent.
        selected = (max if float(radius_word) < 0 else min)(
            candidates, key=lambda item: abs(item[3]))
        return selected[0], selected[1], radius, selected[2], selected[3]

    if not has_ij:
        raise ValueError("falta el centro I/J o el radio R")
    if center_absolute:
        cx = float(i) + float(coord_offset[0]) if i is not None else sx
        cy = float(j) + float(coord_offset[1]) if j is not None else sy
    else:
        cx = sx + (float(i) if i is not None else 0.0)
        cy = sy + (float(j) if j is not None else 0.0)
    radius_start = math.hypot(sx - cx, sy - cy)
    radius_end = math.hypot(ex - cx, ey - cy)
    if radius_start <= 1e-9:
        raise ValueError("el centro I/J coincide con el punto inicial")
    if not same_xy and abs(radius_start - radius_end) > max(0.01, radius_start * 0.001):
        raise ValueError("los radios inicial y final definidos por I/J no coinciden")
    a0 = math.atan2(sy - cy, sx - cx)
    a1 = math.atan2(ey - cy, ex - cx)
    sweep = (-1.0 if clockwise else 1.0) * 2.0 * math.pi if same_xy else _directed_arc_sweep(a0, a1, clockwise)
    return cx, cy, radius_start, a0, sweep



# Plane-local right-handed coordinate bases. G2/G3 direction is defined while
# looking from the positive end of the axis normal to the selected plane:
# G17: X x Y = +Z; G18: Z x X = +Y; G19: Y x Z = +X.
_ARC_PLANE_AXES = {
    17: (0, 1, 2, "I", "J", "K"),  # U=X, V=Y, W=Z
    18: (2, 0, 1, "K", "I", "J"),  # U=Z, V=X, W=Y
    19: (1, 2, 0, "J", "K", "I"),  # U=Y, V=Z, W=X
}


def _plane_arc_geometry(start, end, *, plane: int, clockwise: bool,
                        arc_words: dict[str, float], center_absolute: bool = False,
                        coord_offset=(0.0, 0.0, 0.0)):
    """Resolve a G17/G18/G19 arc using the selected plane's I/J/K offsets.

    The plane basis is right-handed, so clockwise/counter-clockwise retains
    the controller convention when viewed from the positive plane normal.
    Returns the axis mapping, centre, radius, start angle and signed sweep.
    """
    if plane not in _ARC_PLANE_AXES:
        raise ValueError(f"G{plane} (plano de arco no soportado)")
    u_idx, v_idx, w_idx, u_offset, v_offset, forbidden_offset = _ARC_PLANE_AXES[plane]
    if forbidden_offset in arc_words:
        raise ValueError(
            f"la palabra {forbidden_offset} no pertenece a un arco del plano G{plane}"
        )
    planar_start = (float(start[u_idx]), float(start[v_idx]), float(start[w_idx]))
    planar_end = (float(end[u_idx]), float(end[v_idx]), float(end[w_idx]))
    center_data = {
        "i": arc_words.get(u_offset),
        "j": arc_words.get(v_offset),
        "radius_word": arc_words.get("R"),
        "center_absolute": center_absolute,
        "coord_offset": (float(coord_offset[u_idx]), float(coord_offset[v_idx])),
    }
    cx, cy, radius, start_angle, sweep = _xy_arc_geometry(
        planar_start, planar_end, clockwise=clockwise, **center_data
    )
    return (u_idx, v_idx, w_idx), (cx, cy), radius, start_angle, sweep


def _linearize_plane_arc(start, end, axes, center, radius: float,
                         start_angle: float, sweep: float, *,
                         max_error: float = ARC_CHORD_ERROR_MM,
                         max_segments: int = ARC_MAX_SEGMENTS):
    """Approximate a circular/helical arc in any principal CNC plane as XYZ."""
    u_idx, v_idx, w_idx = axes
    planar_start = (start[u_idx], start[v_idx], start[w_idx])
    planar_end = (end[u_idx], end[v_idx], end[w_idx])
    planar_points, capped = _linearize_xy_arc(
        planar_start, planar_end, center, radius, start_angle, sweep,
        max_error=max_error, max_segments=max_segments
    )
    points = []
    for u_value, v_value, w_value in planar_points:
        xyz = [0.0, 0.0, 0.0]
        xyz[u_idx] = u_value
        xyz[v_idx] = v_value
        xyz[w_idx] = w_value
        points.append(tuple(xyz))
    return points, capped

def _linearize_xy_arc(start, end, center, radius: float, start_angle: float,
                      sweep: float, *, max_error: float = ARC_CHORD_ERROR_MM,
                      max_segments: int = ARC_MAX_SEGMENTS):
    """Return XYZ points approximating the arc with a bounded chord error."""
    radius = float(radius)
    if not math.isfinite(radius) or radius <= 0:
        raise ValueError("radio de arco no válido")
    if not math.isfinite(float(sweep)) or abs(float(sweep)) <= 1e-10:
        raise ValueError("ángulo de arco no válido")
    error = max(1e-6, float(max_error))
    ratio = min(1.0, error / radius)
    max_angle_for_error = 2.0 * math.acos(max(-1.0, min(1.0, 1.0 - ratio)))
    max_angle = min(math.radians(ARC_MAX_STEP_DEGREES), max_angle_for_error)
    if not math.isfinite(max_angle) or max_angle <= 1e-6:
        max_angle = math.radians(0.1)
    requested = max(1, int(math.ceil(abs(float(sweep)) / max_angle)))
    capped = requested > int(max_segments)
    count = min(requested, int(max_segments))
    cx, cy = float(center[0]), float(center[1])
    points = []
    for index in range(1, count + 1):
        t = index / count
        if index == count:
            point = (float(end[0]), float(end[1]), float(end[2]))
        else:
            angle = float(start_angle) + float(sweep) * t
            point = (
                cx + radius * math.cos(angle),
                cy + radius * math.sin(angle),
                float(start[2]) + (float(end[2]) - float(start[2])) * t,
            )
        points.append(point)
    return points, capped


def parse_gcode_text(text: str) -> ParsedProgram:
    """Parse LogoRaster's documented 3-axis milling subset into work mm.

    Supported drilling cycles are first expanded into geometric G0/G1 moves
    while preserving the original NC source-line mapping. Valid G2/G3 arcs in
    G17/G18/G19 arcs, using plane-specific I/J/K offsets or signed R, are
    approximated as short chords, including helical interpolation.
    Unsupported offsets, macros and controller-specific blocks are
    omitted with explicit warnings; the source NC text is never rewritten.
    """
    words_re = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))")
    pos = [0.0, 0.0, 0.0]  # canonical work-coordinate position, in mm
    coord_offset = [0.0, 0.0, 0.0]  # programmed absolute value -> work mm
    absolute = True
    arc_center_absolute = False  # G91.1 is the common default.
    unit_scale = 1.0
    plane = 17
    mode: int | None = None
    feed: float | None = None
    feed_mode = "G94"
    g93_missing_feed_blocks = 0
    g93_invalid_feed_blocks = 0
    moves: list[Move] = []
    warnings: list[str] = []
    unsupported: set[str] = set()
    omitted_arcs = 0
    approximated_arcs = 0
    capped_arcs = 0
    arc_segments = 0
    multi_turn_arcs = 0
    arc_plane_counts: dict[int, int] = {}
    arc_issue_counts: dict[str, int] = {}
    omitted_coordinate_blocks = 0
    dwell_count = 0
    dwell_total_seconds = 0.0
    metadata: dict[str, str] = {}
    from iso_canned_cycles import expand_drilling_cycles
    expansion = expand_drilling_cycles(text.splitlines())
    lines = expansion.lines
    source_line_count = expansion.original_line_count
    warnings = list(expansion.warnings)
    program_end_line: int | None = None
    ignored_after_end = 0
    for expanded_index, raw in enumerate(lines):
        source_line_no = expansion.source_line_map[expanded_index]
        for key, value in re.findall(r"\(\s*LR_META:([A-Z0-9_]+)=([^)]*)\)", raw, flags=re.I):
            # Older LogoRaster exports can contain empty optional metadata fields;
            # never let those blanks erase useful values from the Area header.
            if value.strip():
                metadata[key.upper()] = value.strip()
        # LogoRaster's own header records the intended machining area and its
        # XY centre. Use it as the raw blank when re-opening an exported NC.
        area = re.search(
            r"\(\s*Area\s*:\s*([-+]?\d+(?:\.\d+)?)\s*[x×]\s*"
            r"([-+]?\d+(?:\.\d+)?)\s*mm\s*,\s*centro\s*"
            r"X\s*([-+]?\d+(?:\.\d+)?)\s*Y\s*([-+]?\d+(?:\.\d+)?)",
            raw, flags=re.I)
        if area:
            # Empty LR_META values must not mask the older human-readable Area header.
            for key, value in (("STOCK_X", area.group(1)), ("STOCK_Y", area.group(2)),
                               ("STOCK_CENTER_X", area.group(3)), ("STOCK_CENTER_Y", area.group(4))):
                if metadata.get(key) in (None, ""):
                    metadata[key] = value
        # Fagor 8060/8065 #DGWZ RECT defines the actual graphical work zone.
        # LogoRaster writes it as a parenthesised comment for GRBL portability;
        # removing those parentheses activates the statement in Fagor.
        dgwz = re.search(
            r"#\s*DGWZ\s*(?:RECT\s*)?\[\s*"
            r"([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*,\s*"
            r"([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*,\s*"
            r"([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*\]",
            raw, flags=re.I)
        if dgwz:
            x_min, x_max, y_min, y_max, z_min, z_max = map(float, dgwz.groups())
            if x_max > x_min and y_max > y_min and z_max > z_min:
                # DGWZ is more explicit than the descriptive Area comment and
                # therefore takes precedence when a user edits the stock limits.
                metadata.update({
                    "STOCK_X": f"{x_max - x_min:g}",
                    "STOCK_Y": f"{y_max - y_min:g}",
                    "STOCK_CENTER_X": f"{(x_min + x_max) / 2:g}",
                    "STOCK_CENTER_Y": f"{(y_min + y_max) / 2:g}",
                    "STOCK_THICKNESS": f"{z_max - z_min:g}",
                    "STOCK_SOURCE": "DGWZ",
                    "STOCK_X_MIN": f"{x_min:g}", "STOCK_X_MAX": f"{x_max:g}",
                    "STOCK_Y_MIN": f"{y_min:g}", "STOCK_Y_MAX": f"{y_max:g}",
                    "STOCK_Z_MIN": f"{z_min:g}", "STOCK_Z_MAX": f"{z_max:g}",
                })
        cleaned = re.sub(r"\([^)]*\)", "", raw).split(";")[0].strip().upper()
        if not cleaned or cleaned == "%":
            continue
        words = [(m.group(1).upper(), float(m.group(2))) for m in words_re.finditer(cleaned)]
        if not words:
            continue

        if program_end_line is not None and source_line_no > program_end_line:
            # M2/M30 stop the control: later blocks are never executed.
            if any(k in "XYZ" for k, _ in words):
                ignored_after_end += 1
            continue
        if any(k == "M" and v in (2, 30) for k, v in words):
            program_end_line = source_line_no

        raw_g = [v for k, v in words if k == "G"]
        g_codes: list[int] = []
        fractional_g: list[str] = []
        for value in raw_g:
            rounded = int(round(value))
            if abs(value - rounded) < 1e-7:
                g_codes.append(rounded)
            elif abs(value - 92.1) < 1e-7:
                # G92.1 cancels the G92 origin shift and is handled below.
                continue
            elif abs(value - 90.1) < 1e-7:
                arc_center_absolute = True
            elif abs(value - 91.1) < 1e-7:
                arc_center_absolute = False
            else:
                fractional_g.append(f"G{value:g}")
                unsupported.add(f"G{value:g}")

        machine_block = 53 in g_codes
        home_block = any(g in (28, 30) for g in g_codes)
        opaque_coordinate_block = any(g in (10, 43, 44, 41, 42) for g in g_codes)
        reset_block = 92 in g_codes
        cancel_g92 = any(abs(v - 92.1) < 1e-7 for v in raw_g)

        for g in g_codes:
            if g == 20:
                unit_scale = 25.4
            elif g == 21:
                unit_scale = 1.0
            elif g == 90:
                absolute = True
            elif g == 91:
                absolute = False
            elif g == 93:
                feed_mode = "G93"
            elif g == 94:
                feed_mode = "G94"
            elif g in (0, 1, 2, 3):
                mode = g
            elif g in (17, 18, 19):
                plane = g
            elif g == 4:
                # Non-modal dwell; its P word is handled as an event below.
                pass
            elif g in (40, 49, 80, 98, 99):
                # Compensation cancellation and feed mode are modal but do
                # not alter the programmed work-coordinate position.
                pass
            elif g in (54, 55, 56, 57, 58, 59):
                # Coordinates are still shown in the selected WCS, but its
                # controller-side machine offset is not available here.
                unsupported.add(f"G{g}")
            elif g in (28, 30, 53, 10, 43, 44, 41, 42):
                unsupported.add(f"G{g}")
            elif g == 92:
                # G92 is handled below as a coordinate-origin update.
                pass
            elif g not in (90, 91):
                unsupported.add(f"G{g}")

        axes = {k: v * unit_scale for k, v in words if k in "XYZ"}
        arc_words = {k: v * unit_scale for k, v in words if k in ("I", "J", "K", "R")}
        p_words = [v for k, v in words if k == "P"]
        fs = [v for k, v in words if k == "F"]
        if feed_mode == "G93":
            # G93 F applies only to this motion block; it is not the G94
            # modal feed register and must never overwrite that value.
            block_feed = fs[-1] if fs else None
        else:
            if fs:
                feed = fs[-1] * unit_scale
            block_feed = feed

        if cancel_g92:
            coord_offset = [0.0, 0.0, 0.0]
            continue
        if reset_block:
            # G92 says the current physical point has the supplied coordinate.
            for axis, idx in (("X", 0), ("Y", 1), ("Z", 2)):
                if axis in axes:
                    coord_offset[idx] = pos[idx] - axes[axis]
            continue
        if machine_block or home_block or opaque_coordinate_block:
            # These blocks need controller machine offsets / tool-length or
            # cutter-compensation state that is not present in the NC file.
            # Do not draw a fabricated segment from stale coordinates.
            omitted_coordinate_blocks += 1
            continue
        if 4 in g_codes:
            dwell_values = p_words
            mixed_motion = any(g in (0, 1, 2, 3) for g in g_codes)
            dwell_value = dwell_values[-1] if dwell_values else float("nan")
            if (mixed_motion or len(dwell_values) != 1 or axes or arc_words or fs or
                    not math.isfinite(dwell_value) or dwell_value <= 0 or dwell_value > 3600):
                warnings.append(
                    f"Línea {source_line_no}: G4 requiere un único P en segundos, mayor que 0 y hasta 3600; "
                    "no se ha añadido una pausa a la reproducción."
                )
                continue
            dwell_seconds = float(dwell_value)
            moves.append(Move(len(moves), source_line_no, 4, tuple(pos), tuple(pos),
                              None, False, 4, dwell_seconds))
            dwell_count += 1
            dwell_total_seconds += dwell_seconds
            continue
        if mode not in (0, 1, 2, 3):
            continue
        if mode in (2, 3):
            has_arc_words = bool(axes or arc_words)
            if not has_arc_words:
                continue
            start = tuple(pos)
            target = pos.copy()
            for axis, idx in (("X", 0), ("Y", 1), ("Z", 2)):
                if axis in axes:
                    target[idx] = (axes[axis] + coord_offset[idx]) if absolute else target[idx] + axes[axis]
            end = tuple(target)
            try:
                axes_map, center, radius, start_angle, sweep = _plane_arc_geometry(
                    start, end, plane=plane, clockwise=(mode == 2),
                    arc_words=arc_words, center_absolute=arc_center_absolute,
                    coord_offset=coord_offset
                )
                turns = p_words[-1] if p_words else 1.0
                if not math.isfinite(turns) or turns < 1 or abs(turns - round(turns)) > 1e-8:
                    raise ValueError("P en G2/G3 debe ser un entero positivo (número de vueltas)")
                turns = int(round(turns))
                if turns > ARC_MAX_TURNS:
                    raise ValueError(f"P en G2/G3 supera el límite de {ARC_MAX_TURNS} vueltas")
                if turns > 1 and "R" in arc_words:
                    raise ValueError("P con varias vueltas requiere centro I/J/K; no se admite junto a R")
                if turns > 1:
                    sweep += math.copysign(2.0 * math.pi * (turns - 1), sweep)
                    multi_turn_arcs += 1
                points, was_capped = _linearize_plane_arc(
                    start, end, axes_map, center, radius, start_angle, sweep
                )
                arc_segments_for_block = []
                previous = start
                for point in points:
                    segment_length = math.dist(previous, point)
                    if segment_length > 1e-10:
                        arc_segments_for_block.append((previous, point, segment_length))
                    previous = point
                arc_feed = block_feed
                if feed_mode == "G93":
                    if not fs:
                        g93_missing_feed_blocks += 1
                    elif arc_feed is None or not math.isfinite(float(arc_feed)) or float(arc_feed) <= 0:
                        g93_invalid_feed_blocks += 1
                arc_total_seconds = (
                    60.0 / float(arc_feed)
                    if feed_mode == "G93" and arc_feed is not None and
                    math.isfinite(float(arc_feed)) and float(arc_feed) > 0
                    else None
                )
                arc_chord_total = sum(segment[2] for segment in arc_segments_for_block)
                for segment_start, segment_end, segment_length in arc_segments_for_block:
                    segment_seconds = (
                        arc_total_seconds * segment_length / arc_chord_total
                        if arc_total_seconds is not None and arc_chord_total > 1e-12
                        else None
                    )
                    # Preserve the source G2/G3 block's single inverse-time
                    # duration across its tessellated display/cutter segments.
                    moves.append(Move(
                        len(moves), source_line_no, 1, segment_start, segment_end,
                        arc_feed, False, mode, 0.0, feed_mode, segment_seconds
                    ))
                approximated_arcs += 1
                arc_segments += len(points)
                arc_plane_counts[plane] = arc_plane_counts.get(plane, 0) + 1
                if was_capped:
                    capped_arcs += 1
            except ValueError as exc:
                omitted_arcs += 1
                reason = str(exc)
                arc_issue_counts[reason] = arc_issue_counts.get(reason, 0) + 1
            # Even an unsupported arc has a determinable endpoint. Retain it
            # so any following linear move starts at the programmed position.
            pos[:] = target
            continue
        if not axes:
            continue

        start = tuple(pos)
        target = pos.copy()
        for axis, idx in (("X", 0), ("Y", 1), ("Z", 2)):
            if axis in axes:
                target[idx] = (axes[axis] + coord_offset[idx]) if absolute else target[idx] + axes[axis]
        end = tuple(target)
        moved = math.dist(start, end) > 1e-10
        if moved:
            # Inverse-time F is specified once per G93 motion block. The
            # duration is stored on the move so every player uses the same clock.
            if mode != 0 and feed_mode == "G93":
                if not fs:
                    g93_missing_feed_blocks += 1
                elif block_feed is None or not math.isfinite(float(block_feed)) or float(block_feed) <= 0:
                    g93_invalid_feed_blocks += 1
            g93_duration = (
                60.0 / float(block_feed)
                if mode != 0 and feed_mode == "G93" and block_feed is not None and
                math.isfinite(float(block_feed)) and float(block_feed) > 0
                else None
            )
            # Cutting is classified after parsing the complete file, once its
            # positive/negative depth convention is known.
            moves.append(Move(
                len(moves), source_line_no, mode, start, end, block_feed, False,
                None, 0.0, feed_mode, g93_duration
            ))
        pos[:] = target

    depth_sign = infer_gcode_depth_sign(moves)
    moves = [Move(m.index, m.source_line, m.code, m.start, m.end, m.feed,
                  infer_move_cutting(m, depth_sign), m.source_motion, m.dwell_seconds,
                  m.feed_mode, m.duration_seconds) for m in moves]

    if ignored_after_end:
        warnings.append(
            f"{ignored_after_end} bloque(s) con coordenadas aparecen después del fin de programa "
            f"(M2/M30, línea {program_end_line}); el control no los ejecuta y no se simulan."
        )
    if g93_missing_feed_blocks:
        warnings.append(
            f"{g93_missing_feed_blocks} bloque(s) G93 no declaran F en el propio movimiento; "
            "su tiempo se estima provisionalmente con el avance de respaldo."
        )
    if g93_invalid_feed_blocks:
        warnings.append(
            f"{g93_invalid_feed_blocks} bloque(s) G93 contienen F no positivo o no válido; "
            "su tiempo se estima provisionalmente con el avance de respaldo."
        )
    if dwell_count:
        warnings.append(
            f"{dwell_count} pausa(s) G4 añadidas a la reproducción: {dwell_total_seconds:.3f} s en total. "
            "El perfil didáctico interpreta P en segundos, con convención tipo LinuxCNC; verifica tu control."
        )
    if approximated_arcs:
        warnings.append(
            f"{approximated_arcs} arco(s) G2/G3 en los planos "
            f"{', '.join('G'+str(code) for code in sorted(arc_plane_counts))} "
            f"se han aproximado mediante {arc_segments} segmentos lineales "
            f"(error de cuerda objetivo {ARC_CHORD_ERROR_MM:.2f} mm). "
            "Es una aproximación para visualización y simulación 2.5D, no una reescritura del NC."
        )
    if multi_turn_arcs:
        warnings.append(
            f"{multi_turn_arcs} arco(s) usan P para vueltas múltiples. Se aplica la convención de vueltas totales tipo LinuxCNC; "
            "la interpretación de P debe verificarse en el control físico."
        )
    if capped_arcs:
        warnings.append(
            f"{capped_arcs} arco(s) han alcanzado el límite de {ARC_MAX_SEGMENTS} segmentos; "
            "en ellos el error de aproximación puede ser superior al objetivo."
        )
    if omitted_arcs:
        reasons = "; ".join(
            f"{reason} ({count})" for reason, count in list(arc_issue_counts.items())[:3]
        )
        suffix = f" Motivos: {reasons}." if reasons else ""
        warnings.append(
            f"{omitted_arcs} arco(s) G2/G3 no se han simulado; se conserva(n) su(s) punto(s) final(es).{suffix}"
        )
    if omitted_coordinate_blocks:
        warnings.append(f"{omitted_coordinate_blocks} bloque(s) de coordenadas máquina/origen, retorno o compensación (G53/G28/G30/G10/G43/G44/G41/G42) se han omitido porque faltan offsets del controlador.")
    if unsupported:
        warnings.append("Códigos no interpretados: " + ", ".join(sorted(unsupported)) + ". Revisa el programa original; no se simulan ciclos, macros ni transformaciones desconocidas.")
    low_rapids = [m for m in moves if m.code == 0 and m.xy_length > 1e-8 and
                  max(depth_sign*m.start[2], depth_sign*m.end[2]) >= -0.001]
    if low_rapids:
        warnings.append(f"ATENCIÓN: {len(low_rapids)} desplazamientos rápidos G0 cruzan o rozan el plano Z0. Revisa las alturas de retirada antes de usar este programa.")
    if not moves:
        warnings.append("No se encontraron movimientos G0/G1 ni arcos admitidos en G17/G18/G19 con coordenadas.")
    # The normalized parser always stores mm; the label is informational.
    return ParsedProgram(moves, warnings, source_line_count, "mm", metadata)


def parse_gcode_file(path: str) -> ParsedProgram:
    with open(path, "r", encoding="utf-8-sig", errors="replace") as stream:
        return parse_gcode_text(stream.read())


def _tool_offsets(step: float, tool_type: str, diameter: float,
                  angle: float, tip_diameter: float, cut_length: float = 12.0,
                  *, max_x_offset: int | None = None,
                  max_y_offset: int | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build the relevant cutter footprint without allocating beyond the stock.

    Offsets outside the blank can never alter its heightfield. When stock bounds
    are supplied, clip each footprint axis before constructing the distance
    matrix; this prevents an oversized cutter or very fine grid from allocating
    a huge square temporary for cells that will immediately be discarded.
    """
    radius = max(0.1, float(diameter) / 2.0)
    family = str(tool_type).lower().replace("_", "-").replace(" ", "")
    tip_radius = max(0.0, float(tip_diameter) / 2.0)
    tan_half = math.tan(math.radians(max(1.0, min(179.0, float(angle))) / 2.0))
    is_vbit = family in ("v-bit", "vbit", "v", "fresav", "fresatipov")
    is_ball = family in ("esférica", "esferica", "ball", "ballnose", "ball-nose", "bola")
    if is_vbit:
        from vbit_tool_model import vbit_profile
        profile = vbit_profile({"tool_type":"V-bit", "diameter":diameter,
            "angle":angle, "tip_diameter":tip_diameter, "cut_length":cut_length})
        radius = float(profile["cone_top_radius"])
        tip_radius = float(profile["tip_radius"])
        tan_half = float(profile["tan_half"])

    lim = int(math.ceil(radius / step))
    lim_y = min(lim, max(0, int(max_y_offset))) if max_y_offset is not None else lim
    lim_x = min(lim, max(0, int(max_x_offset))) if max_x_offset is not None else lim
    coordinates_y = np.arange(-lim_y, lim_y + 1, dtype=np.int32)
    coordinates_x = np.arange(-lim_x, lim_x + 1, dtype=np.int32)
    # Broadcast one-dimensional coordinate views instead of materialising two
    # full meshgrid arrays. Stock-bounded axes also avoid allocating footprint
    # cells that can never intersect the finite workpiece.
    dy = coordinates_y[:, None].astype(np.float64)
    dx = coordinates_x[None, :].astype(np.float64)
    radial_squared = dy * dy + dx * dx
    radial_squared *= step * step
    edge_tolerance = 1e-9 if is_vbit else step * 0.35
    mask = radial_squared <= (radius + edge_tolerance) ** 2
    oy, ox = np.nonzero(mask)
    # nonzero returns int64 matrix indices. Shift those arrays in place before
    # narrowing them, avoiding two additional int32 temporaries at peak memory.
    oy -= lim_y
    ox -= lim_x
    oy = oy.astype(np.int32)
    ox = ox.astype(np.int32)
    np.sqrt(radial_squared, out=radial_squared, where=mask)
    distances = radial_squared[mask]
    if not oy.size:
        oy = np.array([0], dtype=np.int32)
        ox = np.array([0], dtype=np.int32)
        rise = np.array([0.0], dtype=np.float32)
    elif is_ball:
        # Distances are no longer needed after this point; reuse their buffer
        # for the spherical cutter profile instead of chaining full-size arrays.
        np.minimum(distances, radius, out=distances)
        np.square(distances, out=distances)
        np.subtract(radius * radius, distances, out=distances)
        np.maximum(distances, 0.0, out=distances)
        np.sqrt(distances, out=distances)
        np.subtract(radius, distances, out=distances)
        rise = distances
    elif is_vbit:
        # Apply the cone profile in place to keep only one float64 footprint
        # vector alive before the final float32 conversion.
        np.subtract(distances, tip_radius, out=distances)
        np.maximum(distances, 0.0, out=distances)
        np.divide(distances, max(tan_half, 1e-6), out=distances)
        rise = distances
    else:
        rise = np.zeros(oy.shape, dtype=np.float32)
    return (np.asarray(oy, dtype=np.int32), np.asarray(ox, dtype=np.int32),
            np.asarray(rise, dtype=np.float32))


def _move_sample_count(move: Move, step: float) -> int:
    """Same path sampling density used by the stock-removal solver."""
    nxy = int(math.ceil(move.xy_length / max(step * 0.55, 0.08)))
    nz = int(math.ceil(abs(move.end[2]-move.start[2]) / max(step * 0.5, 0.08)))
    return min(15000, max(1, nxy, nz))


def _playback_checkpoint_targets(moves: Iterable[Move], step: float,
                                 frame_count: int) -> np.ndarray:
    """Place stock checkpoints at even intervals of cutter-path progress.

    Time-based checkpoints can bunch up on slow/short moves and leave fast or
    long moves visually jumping from one complete line to the next. The
    simulation samples each cutting move spatially, so checkpoint positions
    are distributed over that same cumulative sample count. Their timestamps
    are still mapped back to the exact G-code clock during stock generation.
    """
    requested = max(2, min(240, int(frame_count)))
    total_samples = sum(_move_sample_count(move, step)
                        for move in moves if move.cutting)
    if total_samples <= 0:
        return np.empty(0, dtype=np.float64)
    # A sampled path with N cutter samples can have at most N+1 distinct
    # surfaces (the untouched blank plus one after each sample). Clamp the
    # requested snapshots so rounding cannot collapse several targets onto
    # the same cutter sample on very short NC programs.
    effective_frames = min(requested, total_samples + 1)
    if effective_frames <= 2:
        return np.empty(0, dtype=np.float64)
    # frame_count is the total number of snapshots, including the
    # untouched blank and final surface. Reserve those two endpoints here.
    return np.linspace(0.0, float(total_samples), effective_frames,
                       dtype=np.float64)[1:-1]


# Keep the broadcasted cutter-sweep working set bounded. Large cutters on
# fine grids can have thousands of footprint cells, so a fixed path chunk
# multiplies into unexpectedly large temporary rr/cc/valid/cut arrays.
_STOCK_SWEEP_MAX_CHUNK_SAMPLES = 256
_STOCK_SWEEP_MAX_TEMP_ELEMENTS = 262_144


def _stock_sweep_chunk_size(footprint_cells: int) -> int:
    """Return a path chunk whose sample × footprint matrix stays bounded."""
    footprint = max(1, int(footprint_cells))
    return max(1, min(_STOCK_SWEEP_MAX_CHUNK_SAMPLES,
                      _STOCK_SWEEP_MAX_TEMP_ELEMENTS // footprint))


def _apply_move_sample_range(surface: np.ndarray, result: StockResult, move: Move,
                             offsets: tuple[np.ndarray, np.ndarray, np.ndarray],
                             first_sample: int, last_sample: int) -> None:
    """Apply newly traversed cutter samples using chunked NumPy accumulation.

    This is the shared removal kernel for both the offline stock solver and
    interactive playback. Chunking keeps temporary arrays bounded while
    replacing the Python-per-sample loop with vectorized raster operations.
    """
    if not move.cutting or last_sample < first_sample:
        return
    oy, ox, rise = offsets
    samples = _move_sample_count(move, result.step)
    first = max(0, int(first_sample)); last = min(samples, int(last_sample))
    if last < first:
        return
    x0, y0, z0 = move.start
    x1, y1, z1 = move.end
    ny, nx = surface.shape
    # Adapt the path batch to the actual cutter footprint. This preserves the
    # fast 256-sample path for normal tools while bounding temporary broadcast
    # matrices for large cutters and fine simulation grids.
    chunk_size = _stock_sweep_chunk_size(len(oy))
    for start in range(first, last + 1, chunk_size):
        js = np.arange(start, min(last + 1, start + chunk_size), dtype=np.float64)
        t = js / float(samples)
        xs = x0 + (x1 - x0) * t
        ys = y0 + (y1 - y0) * t
        machine_z = z0 + (z1 - z0) * t
        # The stock heightfield is always canonical: Z=0 is the untouched
        # surface and negative values are removed material. Normalize NCs
        # that encode depth with positive Z before applying the V-bit envelope.
        zs = -float(result.depth_sign) * machine_z
        centers_x = np.rint((xs - result.x_min) / result.step).astype(np.int32)
        centers_y = np.rint((result.y_min + result.height - ys) / result.step).astype(np.int32)
        rr = centers_y[:, None] + oy[None, :]
        cc = centers_x[:, None] + ox[None, :]
        valid = (rr >= 0) & (rr < ny) & (cc >= 0) & (cc < nx)
        if not np.any(valid):
            continue
        # Store the envelope directly as float32, matching the stock
        # heightfield. Supplying out= avoids a full-size float64 sum/max
        # temporary while preserving the float64 addition before conversion.
        cut_surface = np.empty((zs.size, rise.size), dtype=np.float32)
        np.add(zs[:, None], rise[None, :], out=cut_surface, casting="unsafe")
        np.maximum(cut_surface, -float(result.tool_max_depth), out=cut_surface)
        # The cutter can remove material only down to the physical bottom of
        # the configured blank. Deeper NC motion is reported as a warning.
        np.maximum(cut_surface, -float(result.stock_thickness_mm), out=cut_surface)
        # Mask invalid contacts in place and clamp their indices to the
        # nearest edge. Since the stock surface is never above Z0, a zero-depth
        # update cannot remove material. This avoids three large boolean-index
        # copies (two coordinate arrays and the cutter envelope) per chunk.
        np.multiply(cut_surface, valid, out=cut_surface, casting="unsafe")
        np.clip(rr, 0, ny - 1, out=rr)
        np.clip(cc, 0, nx - 1, out=cc)
        # np.minimum.at is intentional: several samples can touch the same
        # cell, and every contact must contribute the deepest envelope value.
        np.minimum.at(surface, (rr, cc), cut_surface)


def create_stock_playback_state(result: StockResult) -> StockPlaybackState:
    """Create an untouched block and cache the cutter footprint for live playback."""
    offsets=_tool_offsets(result.step,result.tool_type,result.tool_diameter,
                          result.tool_angle,result.tool_tip_diameter,result.tool_cut_length,
                          max_x_offset=result.grid_shape[1]-1,
                          max_y_offset=result.grid_shape[0]-1)
    initial=np.asarray(result.frames[0],dtype=np.float32).copy()
    return StockPlaybackState(initial,-1,-1,0.0,offsets)


def restore_stock_playback_state(result: StockResult, frame_index: int,
                                 elapsed: float = 0.0) -> StockPlaybackState:
    """Restore a saved stock checkpoint for timeline scrubbing or rewind."""
    index=max(0,min(len(result.frames)-1,int(frame_index)))
    move_index=int(result.frame_move_indices[index])
    sample_index=-1
    if move_index >= 0:
        move=result.moves[move_index]
        count=_move_sample_count(move,result.step)
        if move.cutting:
            timeline=move_timeline_seconds(result.moves)
            duration=max(0.0,timeline[move_index+1]-timeline[move_index])
            progress=(1.0 if duration<=1e-12 else
                      min(1.0,max(0.0,(float(elapsed)-timeline[move_index])/duration)))
            sample_index=min(count,max(-1,int(math.floor(progress*count+1e-9))))
        else:
            sample_index=count
    offsets=_tool_offsets(result.step,result.tool_type,result.tool_diameter,
                          result.tool_angle,result.tool_tip_diameter,result.tool_cut_length,
                          max_x_offset=result.grid_shape[1]-1,
                          max_y_offset=result.grid_shape[0]-1)
    surface=np.asarray(result.frames[index],dtype=np.float32).copy()
    return StockPlaybackState(surface,move_index,sample_index,float(elapsed),offsets)


def create_stock_final_display_state(result: StockResult):
    """Return the completed material state for the post-calculation preview."""
    index = max(0, len(result.frames) - 1)
    times = frame_elapsed_seconds(result.moves, result.frame_move_indices)
    elapsed = times[index] if index < len(times) else 0.0
    state = restore_stock_playback_state(result, index, elapsed)
    return index, elapsed, state


def advance_stock_playback(result: StockResult, state: StockPlaybackState, elapsed: float,
                            *, timeline: np.ndarray | list[float] | None = None,
                            frame_times: list[float] | None = None) -> tuple[StockPlaybackState, tuple[float,float,float] | None]:
    """Cut only newly reached tool samples and return the interpolated cutter XYZ.

    Unlike blending final images, this advances the actual heightfield with the
    same cutter footprint/sampling algorithm used to build the final simulation.
    """
    moves=result.moves
    if not moves:return state,None
    if timeline is None:timeline=move_timeline_seconds(moves)
    if frame_times is None:frame_times=frame_elapsed_seconds(moves,result.frame_move_indices)
    total=timeline[-1] if len(timeline) else 0.0
    t=max(0.0,min(float(total),float(elapsed)))

    # Rewinding restores the nearest earlier computed snapshot, then replays only
    # the small remainder between that checkpoint and the requested time.
    if t < state.elapsed-1e-9:
        checkpoint=max(0,min(len(result.frames)-1,bisect.bisect_right(frame_times,t)-1))
        restored=restore_stock_playback_state(result,checkpoint,frame_times[checkpoint])
        state.surface=restored.surface;state.move_index=restored.move_index
        state.sample_index=restored.sample_index;state.elapsed=restored.elapsed
        state.offsets=restored.offsets

    move_index,progress,position=position_at_time(moves,timeline,t)
    if move_index is None:return state,None
    if state.offsets is None:
        state.offsets=_tool_offsets(result.step,result.tool_type,result.tool_diameter,
                                    result.tool_angle,result.tool_tip_diameter,result.tool_cut_length)

    if move_index > state.move_index:
        # Finish the previous move before crossing into the next G-code block.
        if state.move_index >= 0:
            previous=moves[state.move_index]
            previous_count=_move_sample_count(previous,result.step)
            _apply_move_sample_range(state.surface,result,previous,state.offsets,
                                     state.sample_index+1,previous_count)
            state.sample_index=previous_count
        # Complete any fully traversed intermediate moves exactly once.
        for idx in range(state.move_index+1,move_index):
            intermediate=moves[idx];count=_move_sample_count(intermediate,result.step)
            _apply_move_sample_range(state.surface,result,intermediate,state.offsets,0,count)
            state.move_index=idx;state.sample_index=count
        current=moves[move_index]
        count=_move_sample_count(current,result.step)
        target=min(count,max(0,int(math.floor(progress*count+1e-9))))
        _apply_move_sample_range(state.surface,result,current,state.offsets,0,target)
        state.move_index=move_index;state.sample_index=target
    elif move_index == state.move_index:
        current=moves[move_index]
        count=_move_sample_count(current,result.step)
        target=min(count,max(0,int(math.floor(progress*count+1e-9))))
        _apply_move_sample_range(state.surface,result,current,state.offsets,
                                 state.sample_index+1,target)
        state.sample_index=max(state.sample_index,target)

    state.elapsed=t
    return state,position


def simulate_stock_removal(moves: Iterable[Move], *, tool_type="V-bit", diameter=3.175,
                           angle=90.0, tip_diameter=0.2, tool_cut_length=12.0, grid_step=0.75,
                           max_cells=180_000, frame_count=24, stock_size=None,
                           stock_center=(0.0, 0.0), stock_thickness=None,
                           axis_max_rates=None, progress=None) -> StockResult:
    """Simulate a V-bit against an explicit rectangular raw blank.

    ``stock_size`` is (X, Y) in mm. If omitted, the blank is inferred from
    cutting moves only (never from G0 positioning moves), with a modest edge
    margin. Z=0 denotes the top face; removed material is negative internally.
    """
    # Parsed NC programs already own a list; retain it rather than copying
    # another O(moves) array of Python references for large toolpaths.
    if not isinstance(moves, list):
        moves = list(moves)
    if not moves:
        raise ValueError("El G-code no contiene movimientos que se puedan simular.")
    dia = float(diameter)
    cut_length = float(tool_cut_length)
    requested_step = float(grid_step)
    tip_dia = float(tip_diameter)
    tool_angle = float(angle)
    tool_key = str(tool_type).strip().lower().replace("_", "-").replace(" ", "")
    if tool_key in ("v-bit", "vbit", "v", "fresav", "fresatipov"):
        tool_family = "V-bit"
        from vbit_tool_model import vbit_profile, normalise_vbit_settings
        normalised_tool = normalise_vbit_settings({"tool_type": "V-bit", "diameter": dia,
            "angle": tool_angle, "tip_diameter": tip_dia, "cut_length": cut_length})
        tool_profile = vbit_profile(normalised_tool)
        tool_max_depth = float(tool_profile["cone_height"])
    elif tool_key in ("flat", "endmill", "flat-end-mill", "plan", "plana", "cilindrica"):
        tool_family = "flat"
        tool_max_depth = cut_length
    elif tool_key in ("ball", "ballnose", "ball-nose", "esferica", "esférica", "bola"):
        tool_family = "ball"
        tool_max_depth = cut_length
    else:
        raise ValueError(f"Tipo de herramienta desconocido: {tool_type}")

    if not math.isfinite(dia) or dia <= 0:
        raise ValueError("El diámetro de herramienta debe ser mayor que cero.")
    if not math.isfinite(cut_length) or cut_length <= 0:
        raise ValueError("La longitud útil de corte debe ser mayor que cero.")
    if not math.isfinite(requested_step) or requested_step <= 0:
        raise ValueError("El paso de simulación debe ser un número positivo.")
    if tool_family == "V-bit":
        if not math.isfinite(tip_dia) or tip_dia < 0 or tip_dia >= dia:
            raise ValueError("El diámetro de punta debe ser igual o mayor que cero y menor que el diámetro de herramienta.")
        if not math.isfinite(tool_angle) or not 1 <= tool_angle <= 179:
            raise ValueError("El ángulo de la V-bit debe estar entre 1° y 179°.")
    if int(max_cells) < 1000:
        raise ValueError("El límite de celdas debe ser de al menos 1.000.")

    depth_sign = infer_gcode_depth_sign(moves)
    # Scan cutting endpoints once instead of materialising cut_moves and a
    # second points list. NC programs with hundreds of thousands of segments
    # otherwise retain two additional O(moves) Python reference collections.
    cut_move_count = 0
    xmin0 = ymin0 = math.inf
    xmax0 = ymax0 = -math.inf
    max_cut_depth = 0.0
    for move in moves:
        if not move.cutting:
            continue
        cut_move_count += 1
        for point in (move.start, move.end):
            px, py = float(point[0]), float(point[1])
            xmin0 = min(xmin0, px); xmax0 = max(xmax0, px)
            ymin0 = min(ymin0, py); ymax0 = max(ymax0, py)
            max_cut_depth = max(max_cut_depth, depth_sign * float(point[2]))
    if not cut_move_count:
        raise ValueError("No se han encontrado movimientos G1 que entren en el material (Z ≤ 0). No se ha fabricado una simulación ficticia.")
    # G0 home/parking moves are deliberately excluded from the stock envelope.

    explicit_stock = stock_size is not None
    if explicit_stock:
        if len(stock_size) != 2:
            raise ValueError("El bloque bruto debe indicar tamaño X e Y.")
        blank_x, blank_y = float(stock_size[0]), float(stock_size[1])
        center_x, center_y = float(stock_center[0]), float(stock_center[1])
        if not all(math.isfinite(v) and v > 0 for v in (blank_x, blank_y)):
            raise ValueError("Las dimensiones X/Y del bloque bruto deben ser positivas y finitas.")
        if not all(math.isfinite(v) for v in (center_x, center_y)):
            raise ValueError("El centro XY del bloque bruto debe ser finito.")
        requested_xmin, requested_xmax = center_x-blank_x/2, center_x+blank_x/2
        requested_ymin, requested_ymax = center_y-blank_y/2, center_y+blank_y/2
    else:
        # A compact but visible blank around the actual cut envelope.
        pad = max(dia * 2.0, 5.0)
        requested_xmin, requested_xmax = xmin0-pad, xmax0+pad
        requested_ymin, requested_ymax = ymin0-pad, ymax0+pad
        center_x = (requested_xmin+requested_xmax)*0.5
        center_y = (requested_ymin+requested_ymax)*0.5

    width_nominal = requested_xmax-requested_xmin
    height_nominal = requested_ymax-requested_ymin
    max_cut_depth = max(0.0, max_cut_depth)
    if stock_thickness is None:
        blank_thickness = max_cut_depth + 4.0
    else:
        blank_thickness = float(stock_thickness)
    if not math.isfinite(blank_thickness) or blank_thickness <= 0:
        raise ValueError("El espesor del bloque bruto debe ser positivo y finito.")

    # Preserve a single square grid pitch while keeping the configured blank
    # centred and at its requested footprint (the final edge expansion is <1 cell).
    step = max(0.08, requested_step, math.sqrt(width_nominal*height_nominal/int(max_cells)))
    nx = max(3, int(math.ceil(width_nominal/step))+1)
    ny = max(3, int(math.ceil(height_nominal/step))+1)
    width = (nx-1)*step; height = (ny-1)*step
    x_min = center_x-width*0.5
    y_min = center_y-height*0.5
    x_max = x_min+width
    y_max = y_min+height
    surface = np.zeros((ny, nx), dtype=np.float32)
    oy, ox, rise = _tool_offsets(step, tool_type, dia, angle, tip_diameter, tool_cut_length,
                            max_x_offset=nx-1, max_y_offset=ny-1)
    requested_frames = max(2, min(240, int(frame_count)))
    snapshot_budget_bytes = 256 * 1024 * 1024
    bytes_per_frame = int(ny) * int(nx) * np.dtype(np.float16).itemsize
    frame_count = max(2, min(requested_frames, max(2, snapshot_budget_bytes // max(1, bytes_per_frame))))
    move_times = move_timeline_seconds(moves, axis_max_rates=axis_max_rates)
    # Checkpoints follow cumulative cutter-path samples rather than elapsed
    # seconds. This keeps material removal spatially coordinated with the tool
    # even when adjacent G1 moves use very different feed rates.
    target_sample_positions = _playback_checkpoint_targets(moves, step, frame_count)
    frames: list[np.ndarray] = [surface.astype(np.float16)]
    frame_move_indices: list[int] = [-1]
    frame_elapsed_times: list[float] = [0.0]
    playback_offsets=(oy,ox,rise)
    playback_result=StockResult(surface,x_min,y_min,step,width,height,frames,frame_move_indices,
        moves,[],0,0.0,surface.shape,tool_family,dia,tool_angle,tip_dia,cut_length,tool_max_depth,
        depth_sign,0.0,blank_thickness,frame_elapsed_times)
    cut_index = 0
    target_index = 0
    path_sample_elapsed = 0.0
    for move_index, move in enumerate(moves):
        if not move.cutting:
            continue
        move_start_time = move_times[move_index]
        move_duration = max(0.0, move_times[move_index+1]-move_start_time)
        # The initial checkpoint already represents the untouched blank.
        # Do not store a duplicate full surface just because cutting starts
        # after a rapid/plunge; playback holds that initial state until the
        # first cutting sample is reached.
        samples = _move_sample_count(move,step)
        last_applied = -1
        move_sample_end = path_sample_elapsed + samples
        while (target_index < len(target_sample_positions) and
               target_sample_positions[target_index] <= move_sample_end + 1e-10):
            target = float(target_sample_positions[target_index])
            target_index += 1
            fraction = min(1.0, max(0.0, (target-path_sample_elapsed)/samples))
            boundary = min(samples, max(0, int(round(fraction*samples))))
            if boundary <= last_applied:
                continue
            _apply_move_sample_range(surface,playback_result,move,playback_offsets,last_applied+1,boundary)
            last_applied = boundary
            frames.append(surface.astype(np.float16))
            frame_move_indices.append(move_index)
            # Timestamp the checkpoint at the exact discrete cutter sample
            # represented by its surface, so restoring it cannot skip/redo a sample.
            sample_fraction = boundary / float(samples)
            frame_elapsed_times.append(move_start_time + sample_fraction*move_duration)
        if last_applied < samples:
            _apply_move_sample_range(surface,playback_result,move,playback_offsets,last_applied+1,samples)
        path_sample_elapsed = move_sample_end
        cut_index += 1
        if progress and (cut_index == cut_move_count or cut_index % max(1, cut_move_count//100) == 0):
            progress(cut_index / cut_move_count)
    frames.append(surface.astype(np.float16))
    frame_move_indices.append(len(moves)-1)
    frame_elapsed_times.append(move_times[-1])
    removed = int(np.count_nonzero(surface < -1e-5))
    minimum_z = float(np.min(surface))
    warnings = []
    if not explicit_stock:
        warnings.append("Dimensiones XY del bloque estimadas desde los movimientos G1 de corte; configura el bruto real antes de tomar esta vista como referencia física.")
    if stock_thickness is None:
        warnings.append(f"Espesor del bloque no indicado; se representa un espesor estimado de {blank_thickness:.1f} mm.")
    if max_cut_depth > tool_max_depth + 1e-4:
        if tool_family == "V-bit" and tool_max_depth < cut_length - 1e-6:
            warnings.append(f"La profundidad programada ({max_cut_depth:.2f} mm) supera la profundidad geométrica de la V-bit ({tool_max_depth:.2f} mm); queda material residual.")
        else:
            warnings.append(f"La profundidad programada ({max_cut_depth:.2f} mm) supera la longitud de corte útil ({cut_length:.2f} mm) de la herramienta; queda material residual.")
    if max_cut_depth > blank_thickness + 1e-4:
        warnings.append(f"El NC profundiza {max_cut_depth:.2f} mm, más que el espesor del bloque ({blank_thickness:.2f} mm): se representa la salida por la cara inferior.")
    outside = []
    if xmin0 < requested_xmin-1e-5 or xmax0 > requested_xmax+1e-5:
        outside.append("X")
    if ymin0 < requested_ymin-1e-5 or ymax0 > requested_ymax+1e-5:
        outside.append("Y")
    if outside:
        warnings.append("La trayectoria de corte sale del bloque bruto por el eje " + "/".join(outside) + "; la parte exterior no puede retirar material del bloque.")
    if len(frames) < requested_frames:
        warnings.append(f"Se han generado {len(frames)} estados de simulación de los {requested_frames} solicitados para evitar checkpoints redundantes o limitar el uso de memoria.")
    if len(moves) > 200_000:
        warnings.append("Programa muy extenso: la simulación usa una cuadrícula limitada y puede simplificar detalles pequeños.")
    removed_volume_mm3 = float(np.sum(-np.minimum(surface, 0.0), dtype=np.float64) * step * step)
    return StockResult(surface, x_min, y_min, step, width, height, frames,
                       frame_move_indices, moves, warnings, removed, minimum_z, surface.shape,
                       tool_family,dia,tool_angle,tip_dia,cut_length,tool_max_depth,
                       depth_sign,removed_volume_mm3,blank_thickness,frame_elapsed_times)


def _splat_surface(buf, PX, PY, PD, colors):
    """Pinta la malla de alturas proyectada en ``buf`` (H, W, 3) con orden de lejos a cerca."""
    H, W, _ = buf.shape
    rows, cols = PX.shape
    spacing = 1.0
    if cols > 1 and rows > 1:
        spacing = max(float(np.abs(np.diff(PX, axis=1)).mean()), float(np.abs(np.diff(PY, axis=0)).mean()),
                      float(np.abs(np.diff(PX, axis=0)).mean()), float(np.abs(np.diff(PY, axis=1)).mean()))
    k = int(min(6, max(2, math.ceil(spacing) + 1)))
    m = k
    pad = np.zeros((H + 2 * m, W + 2 * m, 3), dtype=np.uint8)
    pad[m:m + H, m:m + W] = buf
    ix = np.clip(np.rint(PX).astype(np.int32) - k // 2 + m, 0, W + m)
    iy = np.clip(np.rint(PY).astype(np.int32) - k // 2 + m, 0, H + m)
    by_rows = (np.abs(np.diff(PD, axis=0)).mean() if rows > 1 else 0.0) >= (np.abs(np.diff(PD, axis=1)).mean() if cols > 1 else 0.0)
    if by_rows:
        order = np.argsort(-PD.mean(axis=1), kind="stable")
        lines = ((ix[i], iy[i], colors[i]) for i in order)
    else:
        order = np.argsort(-PD.mean(axis=0), kind="stable")
        lines = ((ix[:, i], iy[:, i], colors[:, i]) for i in order)
    offsets = [(dy, dx) for dy in range(k) for dx in range(k)]
    for xs, ys, cs in lines:
        for dy, dx in offsets:
            pad[ys + dy, xs + dx] = cs
    buf[:] = pad[m:m + H, m:m + W]


def render_stock_image(result: StockResult, *, frame_index=0, size=(980, 650),
                       azimuth=42.0, elevation=28.0, zoom=1.0, pan=(0.0, 0.0),
                       mesh_limit=360,
                       tool_position=None, show_grid=False, z_exaggeration=2.0,
                       tool_type="V-bit", tool_diameter=3.175, tool_angle=90.0,
                       tool_tip_diameter=0.2, tool_cut_length=12.0,
                       shank_diameter=None, tool_total_length=None,
                       tool_axis_direction=1, surface_override=None) -> Image.Image:
    """Render a Fagor-inspired shaded stock block with the milled surface visible."""
    W, H = map(int, size)
    W = max(320, W); H = max(240, H)
    frame_index = max(0, min(len(result.frames)-1, int(frame_index)))
    stock_source = result.frames[frame_index] if surface_override is None else surface_override
    if stock_source.shape != result.frames[frame_index].shape:
        raise ValueError("La superficie de reproducción no coincide con la cuadrícula del material.")
    ny0, nx0 = stock_source.shape
    # Display mesh reduction before float32 conversion. CPU fallback therefore
    # avoids expanding the full float16 live snapshot on every playback frame.
    stride = max(1, int(math.ceil(max(nx0, ny0) / max(80, int(mesh_limit)))))
    xs = np.arange(0, nx0, stride, dtype=int)
    ys = np.arange(0, ny0, stride, dtype=int)
    if xs[-1] != nx0-1: xs = np.append(xs, nx0-1)
    if ys[-1] != ny0-1: ys = np.append(ys, ny0-1)
    zmap = np.asarray(stock_source[np.ix_(ys, xs)], dtype=np.float32)
    rows, cols = zmap.shape
    # Fixed display depth avoids the stock block changing apparent proportions as it is cut.
    z_exaggeration = max(1.0, min(5.0, float(z_exaggeration)))
    zbase = -max(0.1, float(getattr(result, "stock_thickness_mm", 18.0)))
    zdisplay = zmap * z_exaggeration
    zbase_display = zbase * z_exaggeration
    az = math.radians(float(azimuth)); el = math.radians(float(elevation))
    ca, sa = math.cos(az), math.sin(az)
    ce, se = math.cos(el), math.sin(el)
    fit_z_min = zbase_display
    fit_z_max = max(0.0, float(np.max(zdisplay)))
    z_center_display = 0.0
    # Include the complete visible V-bit body in the camera fit and centre the
    # whole tool+stock assembly. Otherwise a long shank is cut off above frame.
    if tool_position is not None:
        try:
            from vbit_tool_model import vbit_profile
            fit_profile = vbit_profile({"tool_type":"V-bit", "diameter":tool_diameter,
                "angle":tool_angle, "tip_diameter":tool_tip_diameter,
                "cut_length":tool_cut_length, "total_length":tool_total_length,
                "shank_diameter":shank_diameter})
            canonical_tip = -int(result.depth_sign) * float(tool_position[2])
            tool_top_display = (canonical_tip + float(tool_total_length or fit_profile["cut_length"])) * z_exaggeration
            fit_z_max = max(fit_z_max, tool_top_display)
            z_center_display = (fit_z_min + fit_z_max) * 0.5
        except (ValueError, TypeError, KeyError, IndexError):
            pass
    fit_height = max(1.0, fit_z_max-fit_z_min + result.width*0.30 + result.height*0.30)
    render_scale = min(W/(result.width+result.height*0.35),
                       H/fit_height) * 0.82 * float(zoom)
    pan_x, pan_y = float(pan[0]), float(pan[1])
    world_x = np.linspace(-result.width/2, result.width/2, cols, dtype=np.float32)
    world_y = np.linspace(result.height/2, -result.height/2, rows, dtype=np.float32)
    X, Y = np.meshgrid(world_x, world_y)
    def project(x, y, z):
        xr = x*ca - y*sa
        yr = x*sa + y*ca
        sx = W*0.5 + pan_x + xr*render_scale
        z_view = z - z_center_display
        sy = H*0.53 + pan_y - (yr*se + z_view*ce)*render_scale
        depth = yr*ce - z_view*se
        return sx, sy, depth
    PX, PY, PD = project(X, Y, zdisplay)
    img = Image.new("RGB", (W, H), (22, 30, 42))
    draw = ImageDraw.Draw(img, "RGB")
    # Four vertical faces of the stock block. The top surface is a measured heightfield.
    top_corners = [
        (-result.width/2,  result.height/2, float(zdisplay[0,0])),
        ( result.width/2,  result.height/2, float(zdisplay[0,-1])),
        ( result.width/2, -result.height/2, float(zdisplay[-1,-1])),
        (-result.width/2, -result.height/2, float(zdisplay[-1,0])),
    ]
    bottom = zbase_display
    side_specs = [([top_corners[3], top_corners[2], (result.width/2,-result.height/2,bottom),(-result.width/2,-result.height/2,bottom)], (116,83,55)),
                  ([top_corners[2], top_corners[1], (result.width/2,result.height/2,bottom),(result.width/2,-result.height/2,bottom)], (91,66,47)),
                  ([top_corners[1], top_corners[0], (-result.width/2,result.height/2,bottom),(result.width/2,result.height/2,bottom)], (105,77,52)),
                  ([top_corners[0], top_corners[3], (-result.width/2,-result.height/2,bottom),(-result.width/2,result.height/2,bottom)], (86,64,49))]
    side_polys=[]
    for pts,color in side_specs:
        pp=[project(x,y,z) for x,y,z in pts]
        side_polys.append((sum(p[2] for p in pp)/len(pp),[(p[0],p[1]) for p in pp],color))
    for _,poly,color in sorted(side_polys,key=lambda v:-v[0]):   # V8.6: de lejos a cerca (las caras traseras no tapan las delanteras)
        draw.polygon(poly,fill=color,outline=(45,38,33))
    # Estimate lighting from the heightfield gradients.
    gy, gx = np.gradient(zdisplay, max(result.step*stride, 1e-6), max(result.step*stride, 1e-6))
    nx = -gx; ny = -gy; nz = np.ones_like(gx)
    norm = np.sqrt(nx*nx+ny*ny+nz*nz); nx/=norm; ny/=norm; nz/=norm
    light = np.array([-0.45,-0.52,0.72],dtype=np.float32)
    lum = 0.42 + 0.58*np.clip(nx*light[0]+ny*light[1]+nz*light[2],0,1)
    depth_ratio = np.clip((-zmap)/max(0.15,abs(result.minimum_z)),0,1)
    # Contrast the milled surface so shallow reliefs remain legible on screen.
    base_r = 218 - 86*depth_ratio; base_g = 184 - 94*depth_ratio; base_b = 139 - 91*depth_ratio
    colors = np.stack((base_r*lum,base_g*lum,base_b*lum),axis=-1).clip(0,255).astype(np.uint8)
    # V8.6: la superficie se pinta con un z-buffer vectorizado (líneas de la malla de lejos a cerca,
    # cada vértice como un pequeño bloque). Antes se dibujaba cada cara con un draw.polygon en Python
    # (130 000 llamadas ≈ 200–300 ms por fotograma): ese era el origen de los parones de la vista 3D.
    surface_buf = np.asarray(img, dtype=np.uint8).copy()
    _splat_surface(surface_buf, PX, PY, PD, colors)
    img.paste(Image.fromarray(surface_buf))
    if show_grid:
        for r in range(0, rows, max(1, rows // 24)):
            draw.line([(float(PX[r, c]), float(PY[r, c])) for c in range(0, cols, max(1, cols // 48))],
                      fill=(109, 88, 65), width=1)
        for c in range(0, cols, max(1, cols // 24)):
            draw.line([(float(PX[r, c]), float(PY[r, c])) for r in range(0, rows, max(1, rows // 48))],
                      fill=(109, 88, 65), width=1)
    # Avoid drawing a wireframe on every sampled cell: it creates a false
    # cross-hatch effect and makes a smooth machined surface look fractured.
    # The heightfield shading itself carries the relief; only the outer stock
    # silhouette is drawn below by the block faces.
    # Render the actual cutter family declared by the NC. The CPU preview is
    # also used when WebGL2 is unavailable, so it must not silently omit flat
    # and ball cutters.
    if tool_position is not None:
        tool_family = str(tool_type).strip().lower().replace("_", "-")
        tx, ty, tz = tool_position
        local_tx, local_ty = stock_machine_xy_to_local(tx, ty, result)
        try:
            if tool_family in ("v-bit", "vbit", "v", "fresa tipo v", "fresa v"):
                from vbit_tool_model import build_vbit_mesh
                profile_settings = {"tool_type": "V-bit", "diameter": tool_diameter,
                    "angle": tool_angle, "tip_diameter": tool_tip_diameter,
                    "cut_length": tool_cut_length, "total_length": tool_total_length,
                    "shank_diameter": shank_diameter}
                tool_vertices, tool_indices, tool_bands, _profile = build_vbit_mesh(
                    profile_settings, radial_segments=48)
                tool_vertices = np.asarray(tool_vertices, dtype=np.float32)
                tool_indices = np.asarray(tool_indices, dtype=np.int32)
            else:
                segments = 48
                diameter = max(0.1, float(tool_diameter))
                radius = diameter * 0.5
                cut_len = max(0.1, float(tool_cut_length))
                rings = []
                if tool_family in ("ball", "ballnose", "ball-nose", "esférica", "esferica", "bola"):
                    # Hemisphere starts at its lowest point and grows to the
                    # equator; above it, the ball nose has a cylindrical flute.
                    for k in range(13):
                        phi = (k / 12.0) * (math.pi * 0.5)
                        rings.append((radius * math.sin(phi),
                                      radius * (1.0 - math.cos(phi)), "flute"))
                    if cut_len > radius + 1e-8:
                        rings.append((radius, cut_len, "flute"))
                elif tool_family in ("flat", "endmill", "flat-end-mill", "plana", "plan", "cilindrica"):
                    rings = [(radius, 0.0, "flute"), (radius, cut_len, "flute")]
                else:
                    raise ValueError(f"Familia de herramienta no compatible para render: {tool_type}")

                # Add a separately declared shank. No shaft dimensions are
                # fabricated when the NC does not provide them.
                if shank_diameter and tool_total_length and float(tool_total_length) > cut_len:
                    shank_radius = max(0.05, float(shank_diameter) * 0.5)
                    rings.append((shank_radius, cut_len, "shoulder"))
                    rings.append((shank_radius, float(tool_total_length), "shank"))

                vertices = []
                for ring_radius, height, _band in rings:
                    for k in range(segments):
                        a = 2.0 * math.pi * k / segments
                        vertices.append((ring_radius * math.cos(a), ring_radius * math.sin(a), height))
                indices = []
                bands = []
                for ring_i in range(len(rings) - 1):
                    lower = ring_i * segments
                    upper = (ring_i + 1) * segments
                    for k in range(segments):
                        nxt = (k + 1) % segments
                        indices.extend((lower+k, lower+nxt, upper+nxt,
                                        lower+k, upper+nxt, upper+k))
                        bands.extend((rings[ring_i+1][2], rings[ring_i+1][2]))
                # Flat cutter has a real planar cutting face; ball nose ends at
                # a spherical point and therefore needs no invented flat tip.
                if tool_family in ("flat", "endmill", "flat-end-mill", "plana", "plan", "cilindrica"):
                    center_i = len(vertices)
                    vertices.append((0.0, 0.0, 0.0))
                    for k in range(segments):
                        nxt = (k + 1) % segments
                        indices.extend((center_i, nxt, k))
                        bands.append("tip_face")
                top_center = len(vertices)
                vertices.append((0.0, 0.0, rings[-1][1]))
                top_ring = (len(rings)-1) * segments
                for k in range(segments):
                    nxt = (k + 1) % segments
                    indices.extend((top_center, top_ring+k, top_ring+nxt))
                    bands.append("top_cap")
                tool_vertices = np.asarray(vertices, dtype=np.float32)
                tool_indices = np.asarray(indices, dtype=np.int32)
                tool_bands = tuple(bands)

            canonical_tip_z = -int(result.depth_sign) * float(tz)
            tool_world = np.empty_like(tool_vertices, dtype=np.float32)
            tool_world[:, 0] = local_tx + tool_vertices[:, 0]
            tool_world[:, 1] = local_ty + tool_vertices[:, 1]
            tool_world[:, 2] = (canonical_tip_z + tool_vertices[:, 2]) * z_exaggeration
            TX, TY, TD = project(tool_world[:, 0], tool_world[:, 1], tool_world[:, 2])
            triangles = tool_indices.reshape((-1, 3))
            tri_depth = TD[triangles].mean(axis=1)
            tool_order = np.argsort(tri_depth, kind="stable")
            base_palette = {
                "cone": (188, 205, 220), "flute": (139, 162, 184),
                "shoulder": (214, 224, 233), "shank": (111, 137, 161),
                "tip": (190, 207, 222), "tip_face": (239, 244, 249),
                "top_cap": (188, 202, 216),
            }
            light_vec = np.array([-0.42, -0.55, 0.72], dtype=np.float32)
            tri_v = tool_vertices[triangles]
            normals = np.cross(tri_v[:, 1] - tri_v[:, 0], tri_v[:, 2] - tri_v[:, 0])
            lengths = np.linalg.norm(normals, axis=1)
            ok = lengths > 1e-10
            normals[ok] /= lengths[ok, None]
            illumination = np.where(ok, 0.50 + 0.50 * np.abs(normals @ light_vec), 0.50)
            bases = np.array([base_palette.get(b, (178, 195, 211)) for b in tool_bands], dtype=np.float32)
            tri_colors = np.clip(bases * illumination[:, None], 0, 255).astype(np.int32).tolist()
            tri_polys = np.stack((TX, TY), axis=-1)[triangles].tolist()
            for tri_id in tool_order:
                draw.polygon([tuple(p) for p in tri_polys[tri_id]], fill=tuple(tri_colors[tri_id]))
        except (ValueError, TypeError, KeyError, IndexError):
            # Invalid/incomplete tool metadata is not replaced with fake geometry.
            pass
    return img


class StockPlaybackWorker:
    """Advance the live 2.5D cutter simulation off the Tk/UI thread.

    The UI clock only publishes a target timestamp. This worker applies cutter
    samples in short simulated-time slices and publishes at most ~8 heightfield
    snapshots per second through a one-item queue. Slow stock calculations can
    therefore lag the visual clock slightly, but can no longer freeze Tk's event
    loop or stop the path playhead.
    """
    def __init__(self, result: StockResult, timeline: list[float],
                 frame_times: list[float], start_elapsed: float = 0.0):
        import queue
        import threading
        self.result = result
        self.timeline = list(timeline)
        self.frame_times = list(frame_times)
        self.total_time = self.timeline[-1] if self.timeline else 0.0
        start = min(self.total_time, max(0.0, float(start_elapsed)))
        checkpoint = max(0, min(len(result.frames)-1,
            bisect.bisect_right(self.frame_times, start)-1))
        self.state = restore_stock_playback_state(
            result, checkpoint, self.frame_times[checkpoint] if self.frame_times else 0.0)
        self._condition = threading.Condition()
        self._target = start
        self._force_publish = False
        self._closed = False
        self._done = start >= self.total_time-1e-9
        self._updates = queue.Queue(maxsize=1)
        self._thread = threading.Thread(target=self._run, name="LogoRasterStockPlayback", daemon=True)
        self._thread.start()

    @property
    def is_busy(self):
        with self._condition:
            return (not self._closed) and (self._target > self.state.elapsed + 1e-7)

    @property
    def is_done(self):
        with self._condition:
            return self._done

    def request(self, elapsed: float, *, force_publish: bool = False):
        value = min(self.total_time, max(0.0, float(elapsed)))
        with self._condition:
            if self._closed:
                return
            self._target = max(self._target, value)
            self._force_publish = self._force_publish or bool(force_publish)
            self._condition.notify()

    def take_latest(self):
        latest = None
        while True:
            try:
                latest = self._updates.get_nowait()
            except Exception:
                break
        return latest

    def close(self, wait: bool = False):
        with self._condition:
            self._closed = True
            self._condition.notify_all()
        if wait and self._thread.is_alive():
            self._thread.join(timeout=0.25)

    def _publish(self, position, done=False):
        # float16 snapshots halve transfer/memory bandwidth. The renderer
        # samples this array to its display mesh before converting to float32.
        snapshot = self.state.surface.astype(np.float16, copy=True)
        item = (float(self.state.elapsed), snapshot, position, bool(done))
        try:
            self._updates.put_nowait(item)
        except Exception:
            try:
                self._updates.get_nowait()
            except Exception:
                pass
            try:
                self._updates.put_nowait(item)
            except Exception:
                pass

    def _run(self):
        last_publish = time.monotonic()
        last_position = None
        while True:
            with self._condition:
                while (not self._closed and self._target <= self.state.elapsed + 1e-7
                       and not self._force_publish):
                    self._condition.wait(timeout=0.25)
                if self._closed:
                    return
                target = self._target
                force_now = self._force_publish and target <= self.state.elapsed + 1e-7
                if force_now:
                    self._force_publish = False
            if force_now:
                _idx,_progress,last_position=position_at_time(
                    self.result.moves,self.timeline,self.state.elapsed)
                self._publish(last_position,done=self._done)
                last_publish=time.monotonic()
                continue

            while self.state.elapsed < target - 1e-7:
                # Bound each solver call. A long raster line or a burst of many
                # short NC moves is split into small slices instead of one
                # expensive UI-thread operation.
                next_time = min(target, self.state.elapsed + 0.030)
                self.state, last_position = advance_stock_playback(
                    self.result, self.state, next_time,
                    timeline=self.timeline, frame_times=self.frame_times)
                with self._condition:
                    if self._closed:
                        return
                    target = max(target, self._target)
                    force_now = self._force_publish and target <= self.state.elapsed + 1e-7
                    if force_now:
                        self._force_publish = False
                now = time.monotonic()
                done = self.state.elapsed >= self.total_time - 1e-7
                if now - last_publish >= 0.055 or done or force_now:
                    self._publish(last_position, done=done)
                    last_publish = now
                if done:
                    with self._condition:
                        self._done = True
                        self._condition.notify_all()
                    return


class PathRaster:
    """Rasteriza toda la trayectoria en una imagen RGBA con NumPy (V8.6).

    Sustituye a miles de create_line del lienzo por fotograma: la proyección se cachea por
    cámara y, al reproducir, solo se recalcula qué tramos están ya ejecutados.
    """
    PAL2D = {0: ((41, 61, 82), (78, 149, 200), 1, True), 3: ((214, 169, 78), (72, 213, 172), 2, False),
             4: ((70, 83, 99), (179, 190, 203), 1, False)}
    PAL3D = {1: ((81, 66, 118), (169, 139, 255), 2, True), 0: ((21, 80, 113), (54, 197, 255), 2, True),
             2: ((113, 48, 77), (255, 99, 165), 2, False), 3: ((155, 91, 22), (255, 181, 71), 2, False),
             4: ((67, 82, 102), (212, 220, 231), 1, False)}
    ORDER = (4, 0, 1, 2, 3)

    def __init__(self, moves):
        self.n = len(moves)
        self.P0 = np.array([m.start for m in moves], dtype=np.float64).reshape(-1, 3)
        self.P1 = np.array([m.end for m in moves], dtype=np.float64).reshape(-1, 3)
        self.code = np.array([m.code for m in moves], dtype=np.int8)
        self.cutting = np.array([bool(m.cutting) for m in moves], dtype=bool)
        self.xy_len = np.array([m.xy_length for m in moves], dtype=np.float64)
        dz = np.abs(self.P1[:, 2] - self.P0[:, 2]) if self.n else np.zeros(0)
        self.z_only = (self.xy_len <= 1e-8) & (dz > 1e-8)
        self._key = None

    def z_extent(self, direction):
        if not self.n:
            return 0.0, 0.0
        mapped = np.concatenate((self.P0[:, 2], self.P1[:, 2])) * direction
        return min(0.0, float(mapped.min())), max(0.0, float(mapped.max()))

    def classes(self, mode, zdir):
        if mode == "2d":
            return np.select([self.code == 0, self.cutting], [0, 3], 4)
        positive = ((zdir < 0) & (self.code == 1) & (self.xy_len > 1e-8)
                    & (np.minimum(self.P0[:, 2], self.P1[:, 2]) > 1e-4))
        return np.select([(self.code == 0) & self.z_only, self.code == 0, self.z_only & self.cutting,
                          self.cutting | positive], [1, 0, 2, 3], 4)

    def _build(self, sx0, sy0, sx1, sy1, size, mode, zdir):
        W, H = size
        keep = ~(((sx0 < 0) & (sx1 < 0)) | ((sx0 > W) & (sx1 > W)) | ((sy0 < 0) & (sy1 < 0)) | ((sy0 > H) & (sy1 > H)))
        ids = np.nonzero(keep)[0]
        length = np.maximum(np.abs(sx1[ids] - sx0[ids]), np.abs(sy1[ids] - sy0[ids]))
        count = np.minimum(np.ceil(length).astype(np.int64) + 1, 3 * (W + H))
        total = int(count.sum())
        seg_local = np.repeat(np.arange(ids.size), count)
        start = np.cumsum(count) - count
        k = np.arange(total) - np.repeat(start, count)
        t = k / np.maximum(np.repeat(count, count) - 1, 1)
        seg = ids[seg_local]
        x = sx0[seg] + (sx1[seg] - sx0[seg]) * t
        y = sy0[seg] + (sy1[seg] - sy0[seg]) * t
        inside = (x >= 0) & (x < W - 1) & (y >= 0) & (y < H - 1)
        self._seg = seg[inside]
        self._px = np.rint(x[inside]).astype(np.int32)
        self._py = np.rint(y[inside]).astype(np.int32)
        self._ord = k[inside]
        self._cls_s = self.classes(mode, zdir)[self._seg]

    def render(self, sx0, sy0, sx1, sy1, key, mode, zdir, current, size):
        W, H = int(size[0]), int(size[1])
        full_key = (key, mode, zdir, W, H)
        if full_key != self._key:
            self._build(sx0, sy0, sx1, sy1, (W, H), mode, zdir)
            self._key = full_key
        done_s = self._seg <= int(current)
        buf = np.zeros((H + 2, W + 2, 4), dtype=np.uint8)
        pal = self.PAL2D if mode == "2d" else self.PAL3D
        for cls in self.ORDER:
            if cls not in pal:
                continue
            pending, done, width, dotted = pal[cls]
            sel_c = self._cls_s == cls
            if dotted:
                sel_c &= ((self._ord // 4) % 2 == 0)
            for flag, color in ((False, pending), (True, done)):
                m = sel_c & (done_s == flag)
                if not m.any():
                    continue
                xs, ys = self._px[m], self._py[m]
                rgba = (color[0], color[1], color[2], 255)
                buf[ys, xs] = rgba
                if width >= 2 and (flag or cls in (2, 3)):
                    buf[ys + 1, xs] = rgba
                    buf[ys, xs + 1] = rgba
        return Image.fromarray(buf[:H, :W], "RGBA")


class GCodeSimulationWindow:
    """Tk interface with a UGS-style path view and Fagor-inspired 2.5D stock view."""

    def __init__(self, master, path: str, tool_settings: dict | None = None, initial_tab="path",
                 embedded_parent=None, on_line_change=None):
        import tkinter as tk
        from tkinter import ttk, messagebox
        from PIL import ImageTk
        import queue
        import threading

        self.tk = tk; self.ttk = ttk; self.messagebox = messagebox
        self.ImageTk = ImageTk; self.queue = queue; self.threading = threading
        self.master = master
        self.embedded = embedded_parent is not None
        self.on_line_change = on_line_change
        self.path = str(path)
        self.stock_renderer_preference = self._load_stock_renderer_preference()
        self.base_tool_settings = dict(tool_settings or {})
        self.tool = dict(self.base_tool_settings)
        self.program = parse_gcode_file(self.path)
        self.stock_blank_override = None
        self.stock_blank = self._stock_blank_from_metadata(self.program.metadata)
        if not self.program.moves:
            raise ValueError("El archivo no contiene movimientos G0/G1 simulables.")
        if self.embedded:
            self.win = embedded_parent
            self.win.configure(background="#111923")
        else:
            self.win = tk.Toplevel(master)
            self.win.title("LogoRaster · Simulación CNC")
            screen_w=self.win.winfo_screenwidth();screen_h=self.win.winfo_screenheight()
            win_w=min(1420,max(1000,screen_w-40));win_h=min(900,max(680,screen_h-70))
            self.win.geometry(f"{win_w}x{win_h}+10+10")
            self.win.minsize(1000, 680)
            self.win.configure(background="#111923")
        self._closed = False
        self.current_index = 0
        self.path_play_accum = 0.0
        self.path_anim_move = None
        self.path_anim_elapsed = 0.0
        self.path_anim_last_tick = None
        self.stock_play_accum = 0.0
        self.stock_play_time = 0.0
        self.stock_play_last_tick = None
        self.stock_play_tool_position = None
        self.stock_play_surface = None
        self.stock_play_state: StockPlaybackState | None = None
        self.stock_playback_worker: StockPlaybackWorker | None = None
        self.stock_worker_poll_after = None
        self.stock_display_final = False
        self._stock_slider_internal = False
        self._auto_play_when_ready = False
        self._auto_play_path_when_ready = False
        self._speed_value_labels = []
        self.stock_move_times = [0.0]
        self.stock_total_time = 0.0
        self.path_playing = False
        self.stock_playing = False
        self.path_after = None
        self.stock_after = None
        self.path_zoom = 1.0; self.path_pan = [0.0, 0.0]; self.path_drag = None
        self.path_view_mode = tk.StringVar(value="2D")
        self.path3d_camera = {"azimuth":42.0,"elevation":30.0,"zoom":1.0,"pan_x":0.0,"pan_y":0.0}
        self.path3d_drag = None
        self.path3d_z_scale = tk.StringVar(value="1×")
        self.path3d_project = None
        self.path3d_gpu = None
        self.path3d_status = tk.StringVar(value="3D trayectoria: CPU")
        self.camera = {"azimuth":42.0,"elevation":28.0,"zoom":1.0,"pan_x":0.0,"pan_y":0.0}
        self.stock_drag = None
        self.stock_result: StockResult | None = None
        self.stock_frame = 0
        self.stock_photo = None
        self.path_photo = None
        self.sim_queue = queue.Queue()
        self.sim_thread = None
        self.speed_var = tk.DoubleVar(value=2.0)
        self.path_status = tk.StringVar(value="Preparado · selecciona reproducir o desplázate por los bloques")
        self.stock_status = tk.StringVar(value="Calcula la retirada de material a partir de los movimientos G-code.")
        self.file_var = tk.StringVar(value=self.path)
        self.metadata_status = ""
        self._apply_embedded_tool_metadata()
        self.tool["axis_direction"] = infer_trajectory_z_direction(self.program.moves)
        self._build()
        self._draw_path()
        if self.program.warnings:
            self.path_status.set(" · ".join(self.program.warnings) + " · " + self.metadata_status)
        else:
            self.path_status.set(self.metadata_status)
        self.tabs.select(self.stock_tab if initial_tab == "stock" else self.path_tab)
        if not self.embedded:
            self.win.protocol("WM_DELETE_WINDOW", self.close)

    @staticmethod
    def _stock_renderer_settings_path():
        """Per-user renderer preference; never stores project paths or CNC data."""
        import os
        from pathlib import Path
        base = Path(os.environ.get("APPDATA", str(Path.home() / ".config")))
        folder = base / "LogoRaster"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / "simulation_settings.json"

    def _load_stock_renderer_preference(self):
        import json
        try:
            data = json.loads(self._stock_renderer_settings_path().read_text(encoding="utf-8"))
            value = str(data.get("stock_renderer", "GPU")).upper()
            return value if value in ("GPU", "CPU") else "GPU"
        except (OSError, ValueError, TypeError, AttributeError):
            return "GPU"

    def _save_stock_renderer_preference(self, value):
        import json
        from pathlib import Path
        choice = str(value).upper()
        if choice not in ("GPU", "CPU"):
            return
        self.stock_renderer_preference = choice
        try:
            path = self._stock_renderer_settings_path()
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps({"stock_renderer": choice}, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(path)
        except OSError:
            # Preference persistence is best-effort and must never block the simulator.
            try:
                if "temp" in locals(): temp.unlink(missing_ok=True)
            except OSError:
                pass

    @staticmethod
    def _stock_blank_from_metadata(metadata):
        """Read the NC's XY stock footprint without inventing its Z thickness."""
        meta = metadata or {}
        try:
            size_x = float(meta.get("STOCK_X", ""))
            size_y = float(meta.get("STOCK_Y", ""))
            center_x = float(meta.get("STOCK_CENTER_X", 0.0))
            center_y = float(meta.get("STOCK_CENTER_Y", 0.0))
            raw_thickness = meta.get("STOCK_THICKNESS", meta.get("STOCK_Z"))
            thickness = float(raw_thickness) if raw_thickness not in (None, "") else None
            valid_thickness = thickness is None or (math.isfinite(thickness) and thickness > 0)
            if all(math.isfinite(v) and v > 0 for v in (size_x, size_y)) and all(
                math.isfinite(v) for v in (center_x, center_y)) and valid_thickness:
                return {"size_x":size_x,"size_y":size_y,"center_x":center_x,
                        "center_y":center_y,"thickness":thickness,
                        "thickness_known":thickness is not None,
                        "source": "NC / #DGWZ" if str(meta.get("STOCK_SOURCE", "")).upper() == "DGWZ" else "NC / metadatos"}
        except (TypeError, ValueError):
            pass
        return None

    def _default_stock_blank(self):
        """Build a practical blank estimate around cutting moves, excluding rapids."""
        cuts = [m for m in self.program.moves if m.cutting]
        if not cuts:
            return {"size_x":100.0,"size_y":100.0,"center_x":0.0,"center_y":0.0,
                    "thickness":18.0,"thickness_known":False,"source":"estimación"}
        pts = [p for move in cuts for p in (move.start, move.end)]
        pad = max(float(self.tool.get("diameter", 3.175))*2.0, 5.0)
        xmin=min(p[0] for p in pts)-pad; xmax=max(p[0] for p in pts)+pad
        ymin=min(p[1] for p in pts)-pad; ymax=max(p[1] for p in pts)+pad
        return {"size_x":max(1.0,xmax-xmin),"size_y":max(1.0,ymax-ymin),
                "center_x":(xmin+xmax)/2,"center_y":(ymin+ymax)/2,
                "thickness":max(18.0,max(abs(float(p[2])) for move in cuts for p in (move.start,move.end))+4.0),
                "thickness_known":False,"source":"estimación desde el corte"}

    def configure_stock_blank(self):
        """Let the operator define the physical raw blank used by the 3D view."""
        import tkinter as tk
        current = dict(self.stock_blank or self._default_stock_blank())
        if current.get("thickness") in (None, ""):
            current["thickness"] = self._default_stock_blank().get("thickness", 18.0)
        win = tk.Toplevel(self.win)
        win.title("NC Studio · Bloque en bruto")
        win.configure(bg="#111B28")
        win.resizable(False, False)
        win.transient(self.win)
        body = tk.Frame(win, bg="#111B28", padx=16, pady=14)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="DIMENSIONES DEL MATERIAL EN BRUTO", bg="#111B28", fg="#DCE7F2",
                 font=("Segoe UI Semibold", 10)).grid(row=0,column=0,columnspan=2,sticky="w",pady=(0,10))
        fields = (("Ancho X (mm)","size_x"),("Largo Y (mm)","size_y"),
                  ("Espesor Z (mm)","thickness"),("Centro X (mm)","center_x"),
                  ("Centro Y (mm)","center_y"))
        vars_ = {}
        for row,(label,key) in enumerate(fields,1):
            tk.Label(body,text=label,bg="#111B28",fg="#9FB1C4",font=("Segoe UI",9)).grid(row=row,column=0,sticky="w",pady=4,padx=(0,16))
            var=tk.StringVar(value=f"{float(current[key]):g}");vars_[key]=var
            tk.Entry(body,textvariable=var,width=16,bg="#0B121C",fg="#EAF1F8",insertbackground="#FFFFFF",
                     relief="flat",font=("Consolas",10)).grid(row=row,column=1,sticky="ew",pady=4,ipady=4)
        estimate_note = "El espesor mostrado es una estimación; confirma el valor físico." if not current.get("thickness_known", False) else "Espesor declarado en el NC."
        note = "Origen Z0 = cara superior · centro XY editable. " + estimate_note
        tk.Label(body,text=note,bg="#111B28",fg="#71869B",font=("Segoe UI",8)).grid(row=6,column=0,columnspan=2,sticky="w",pady=(7,10))
        actions=tk.Frame(body,bg="#111B28");actions.grid(row=7,column=0,columnspan=2,sticky="e")
        def apply():
            try:
                values={key:float(var.get().replace(",",".")) for key,var in vars_.items()}
                if any(not math.isfinite(v) for v in values.values()) or any(values[k]<=0 for k in ("size_x","size_y","thickness")):
                    raise ValueError("X, Y y espesor deben ser positivos; los centros deben ser finitos.")
            except ValueError as exc:
                self.messagebox.showerror("Bloque bruto",str(exc),parent=win);return
            values["source"]="configuración manual"
            values["thickness_known"] = True
            self.stock_blank_override=dict(values)
            self.stock_blank=dict(values)
            win.destroy()
            self.stock_status.set("Bloque bruto actualizado · recalculando material…")
            self.compute_stock()
        tk.Button(actions,text="Usar estimación",command=lambda:(win.destroy(),self._use_inferred_stock_blank()),
                  bg="#24364A",fg="#DCE7F2",relief="flat",padx=10,pady=6).pack(side="left",padx=4)
        tk.Button(actions,text="Cancelar",command=win.destroy,bg="#24364A",fg="#DCE7F2",relief="flat",padx=10,pady=6).pack(side="left",padx=4)
        tk.Button(actions,text="Aplicar",command=apply,bg="#22D3CE",fg="#062023",relief="flat",padx=12,pady=6).pack(side="left",padx=4)
        win.bind("<Return>",lambda _e:apply())
        win.bind("<Escape>",lambda _e:win.destroy())
        win.geometry(f"340x330+{self.win.winfo_rootx()+80}+{self.win.winfo_rooty()+80}")
        win.grab_set()

    def _use_inferred_stock_blank(self):
        self.stock_blank_override = None
        self.stock_blank = self._stock_blank_from_metadata(self.program.metadata) or self._default_stock_blank()
        self.compute_stock()

    def _apply_embedded_tool_metadata(self):
        """Use NC metadata as source of truth; never invent missing tool dimensions."""
        from vbit_tool_model import vbit_metadata_warnings
        meta = self.program.metadata or {}
        if not meta.get("TOOL_TYPE"):
            if self.tool:
                self.tool["tool_type"] = "V-bit"
                self.metadata_status = "NC sin metadatos: se utiliza la V-bit configurada manualmente."
            else:
                self.tool = {"tool_type": "V-bit"}
                self.metadata_status = "NC sin metadatos de herramienta: geometría V incompleta; configura la herramienta antes de evaluar la simulación."
            return
        if str(meta.get("TOOL_TYPE", "")).upper() != "VBIT":
            self.tool = {"tool_type": "V-bit"}
            self.metadata_status = f"El NC declara {meta.get('TOOL_TYPE')}, pero V8.4 solo admite V-bit. No se inventa una geometría equivalente."
            return
        self.tool["tool_type"] = "V-bit"
        field_map = (("TOOL_DIAMETER", "diameter"), ("TOOL_ANGLE", "angle"),
                     ("TOOL_TIP_DIAMETER", "tip_diameter"), ("TOOL_CUT_LENGTH", "cut_length"),
                     ("TOOL_TOTAL_LENGTH", "total_length"), ("TOOL_SHANK_DIAMETER", "shank_diameter"))
        for source, target in field_map:
            raw = meta.get(source)
            if raw in (None, ""):
                continue
            try:
                value = float(raw)
                if math.isfinite(value):
                    self.tool[target] = value
            except (TypeError, ValueError):
                pass
        missing = vbit_metadata_warnings(meta)
        try:
            from vbit_tool_model import normalise_vbit_settings
            normalise_vbit_settings(self.tool)
            known = f"V-bit {self.tool['angle']:g}° · Ø{self.tool['diameter']:g} mm · punta Ø{self.tool['tip_diameter']:g} mm · corte {self.tool['cut_length']:g} mm"
            if self.tool.get("total_length") is not None:
                known += f" · total {self.tool['total_length']:g} mm"
            if self.tool.get("shank_diameter") is not None:
                known += f" · mango Ø{self.tool['shank_diameter']:g} mm"
            if missing:
                self.metadata_status = known + " · " + missing[0]
            else:
                self.metadata_status = "Herramienta reconstruida desde el NC: " + known
        except ValueError as exc:
            self.metadata_status = "Metadatos V-bit incompletos o inválidos: " + str(exc)

    def _build(self):
        tk=self.tk; ttk=self.ttk; C="#111923"; S="#1B2939"; T="#E8EFF7"; M="#9DB0C4"; A="#12A89E"
        style=ttk.Style(self.win)
        try:
            if "clam" in style.theme_names():
                style.theme_use("clam")
        except Exception:
            pass
        style.configure("TButton",padding=(9,6),font=("Segoe UI",9),
                        background="#24364A",foreground=T,borderwidth=0,relief="flat")
        style.map("TButton",background=[("disabled","#202B38"),("pressed","#142233"),("active","#314A63")],
                  foreground=[("disabled","#718397"),("!disabled",T)])
        style.configure("TCombobox",fieldbackground="#182637",background="#263A50",
                        foreground=T,arrowcolor=T,bordercolor="#40566C",lightcolor="#40566C",darkcolor="#40566C")
        style.map("TCombobox",fieldbackground=[("readonly","#182637")],foreground=[("readonly",T)])
        style.configure("Sim.TFrame",background=C);style.configure("SimHead.TFrame",background=S)
        style.configure("Sim.TLabel",background=C,foreground="#E8EFF7",font=("Segoe UI",9))
        style.configure("SimMuted.TLabel",background=C,foreground=M,font=("Segoe UI",8))
        style.configure("SimHead.TLabel",background=S,foreground="#E8EFF7",font=("Segoe UI",10,"bold"))
        style.configure("Sim.TButton",padding=(10,6),font=("Segoe UI",9),
                        background="#24364A",foreground=T,borderwidth=0,relief="flat")
        style.map("Sim.TButton",background=[("disabled","#202B38"),("pressed","#142233"),("active","#314A63")],
                  foreground=[("disabled","#718397"),("!disabled",T)])
        style.configure("SimAccent.TButton",padding=(14,8),font=("Segoe UI",9,"bold"),
                        background=A,foreground="white",borderwidth=0,relief="flat")
        style.map("SimAccent.TButton",background=[("disabled","#265B60"),("pressed","#087D78"),("active","#19C4B7")],
                  foreground=[("disabled","#A4BFC0"),("!disabled","white")])
        style.configure("SimCompact.TButton",padding=(4,3),font=("Segoe UI",8),
                        background="#24364A",foreground=T,borderwidth=0,relief="flat")
        style.map("SimCompact.TButton",background=[("disabled","#202B38"),("pressed","#142233"),("active","#314A63")],
                  foreground=[("disabled","#718397"),("!disabled",T)])
        style.configure("SimCompactAccent.TButton",padding=(7,4),font=("Segoe UI",8,"bold"),
                        background=A,foreground="white",borderwidth=0,relief="flat")
        style.map("SimCompactAccent.TButton",background=[("disabled","#265B60"),("pressed","#087D78"),("active","#19C4B7")],
                  foreground=[("disabled","#A4BFC0"),("!disabled","white")])
        style.configure("SimPanel.TFrame",background="#1B2939")
        style.configure("SimPanelTitle.TLabel",background="#1B2939",foreground="#E8EFF7",font=("Segoe UI",10,"bold"))
        style.configure("SimPanelLabel.TLabel",background="#1B2939",foreground="#91A7BD",font=("Segoe UI",8,"bold"))
        style.configure("SimPanelValue.TLabel",background="#1B2939",foreground="#18D5D0",font=("Segoe UI",17,"bold"))
        style.configure("SimPanelBody.TLabel",background="#1B2939",foreground="#D0DCE7",font=("Segoe UI",8))
        style.configure("Sim.TNotebook",background=C,borderwidth=0)
        style.configure("Sim.TNotebook.Tab",padding=(18,9),font=("Segoe UI",9,"bold"),
                        background="#24364A",foreground="#A8B9CC",borderwidth=0)
        style.map("Sim.TNotebook.Tab",background=[("selected",A),("active","#314A63")],
                  foreground=[("selected","#FFFFFF"),("!selected","#A8B9CC")])
        root=ttk.Frame(self.win,padding=(4 if self.embedded else 10),style="Sim.TFrame");root.pack(fill="both",expand=True)
        head=ttk.Frame(root,padding=(12,8),style="SimHead.TFrame");head.pack(fill="x",pady=(0,8))
        left=ttk.Frame(head,style="SimHead.TFrame");left.pack(side="left",fill="x",expand=True)
        ttk.Label(left,text="SIMULACIÓN CNC",style="SimHead.TLabel").pack(anchor="w")
        ttk.Label(left,textvariable=self.file_var,style="SimMuted.TLabel").pack(anchor="w")
        if not self.embedded:
            ttk.Button(head,text="Abrir otro G-code…",command=self._open_other).pack(side="right",padx=3)
        self.tabs=ttk.Notebook(root,style="Sim.TNotebook")
        self.tabs.pack(fill="both",expand=True)
        self.path_tab=ttk.Frame(self.tabs,style="Sim.TFrame");self.stock_tab=ttk.Frame(self.tabs,style="Sim.TFrame")
        self.tabs.add(self.path_tab,text="TRAYECTORIAS · UGS")
        self.tabs.add(self.stock_tab,text="MATERIAL RETIRADO · 3D")
        self._build_path_tab();self._build_stock_tab()
        self.tabs.bind("<<NotebookTabChanged>>", self._on_tab_changed)

    def _build_speed_panel(self, parent):
        """Create the shared vertical playback-speed control on the right."""
        tk=self.tk;ttk=self.ttk
        panel=ttk.Frame(parent,padding=(5,8),style="SimHead.TFrame",width=66)
        panel.pack(side="right",fill="y",padx=(4,0))
        panel.pack_propagate(False)
        ttk.Label(panel,text="RITMO",style="SimHead.TLabel",anchor="center").pack(fill="x",pady=(2,6))
        value_label=ttk.Label(panel,text=f"{self.speed_var.get():.1f}×",style="SimHead.TLabel",anchor="center")
        value_label.pack(fill="x",pady=(0,5))
        self._speed_value_labels.append(value_label)
        ttk.Label(panel,text="20×",style="SimMuted.TLabel",anchor="center").pack(fill="x")
        scale=tk.Scale(panel,from_=20.0,to=0.1,resolution=0.1,orient="vertical",
                       variable=self.speed_var,length=250,width=19,sliderlength=19,
                       showvalue=False,command=self._on_speed_change,
                       background="#1B2939",foreground="#E8EFF7",
                       troughcolor="#40566C",activebackground="#12A89E",
                       highlightthickness=0,bd=0)
        scale.pack(fill="y",expand=True,padx=5)
        ttk.Label(panel,text="0,1×",style="SimMuted.TLabel",anchor="center").pack(fill="x",pady=(0,3))
        return scale

    def _on_speed_change(self, value=None):
        try:speed=max(0.1,min(20.0,float(self.speed_var.get())))
        except (TypeError,ValueError):speed=1.0
        label=f"{speed:.1f}×"
        for item in getattr(self,"_speed_value_labels",[]):
            try:item.configure(text=label)
            except Exception:pass

    def _stock_tab_visible(self):
        try:return self.tabs.select()==str(self.stock_tab)
        except Exception:return True

    def _path_tab_visible(self):
        try:return self.tabs.select()==str(self.path_tab)
        except Exception:return True

    def _on_tab_changed(self, _event=None):
        if not self._stock_tab_visible():
            return
        if self.stock_result is not None:
            self._schedule_stock_render(full=True)
        elif (getattr(self, "auto_stock_on_tab", False) and self.program.moves
              and len(self.program.moves) <= getattr(self, "auto_stock_limit", 30000)
              and not (self.sim_thread and self.sim_thread.is_alive())):
            # Material bajo demanda: solo se calcula al abrir la pestaña 3D (V8.6).
            self.compute_stock(quality_override="Rápida")

    def _open_other(self):
        from tkinter import filedialog
        path=filedialog.askopenfilename(parent=self.win,title="Abrir programa CNC",filetypes=[("G-code / NC","*.nc *.gcode *.tap *.ngc"),("Todos","*.*")])
        if not path:return
        if self.sim_thread and self.sim_thread.is_alive():
            self.messagebox.showwarning("Simulación en curso","Espera a que termine el cálculo de material antes de cambiar de G-code.",parent=self.win)
            return
        try:
            program=parse_gcode_file(path)
            if not program.moves:raise ValueError("No se encontraron movimientos G0/G1.")
            self.stop_path();self.stop_stock()
            self._auto_play_when_ready=False;self._auto_play_path_when_ready=False;self.stock_play_surface=None;self.stock_play_state=None
            self.path=path;self.program=program;self.current_index=0;self.stock_result=None;self.stock_frame=0
            self.stock_blank_override=None;self.stock_blank=self._stock_blank_from_metadata(program.metadata)
            self.tool=dict(self.base_tool_settings);self._apply_embedded_tool_metadata()
            self.tool["axis_direction"] = infer_trajectory_z_direction(self.program.moves)
            self.file_var.set(path);self.stock_status.set("Nuevo programa cargado. Pulsa «Simular mecanizado» para calcular y reproducir.\n"+self.metadata_status)
            if hasattr(self, "stock_volume_var"):
                self.stock_volume_var.set("Pendiente de cálculo")
                self.stock_resolution_var.set("—")
                self.stock_tool_var.set(self.metadata_status or "V-bit · metadatos NC")
                self.stock_depth_var.set("0.000 mm")
                self.stock_position_var.set("X —   Y —   Z —")
                self.stock_move_var.set("ESPERANDO MOVIMIENTO")
            self.stock_compute_btn.configure(state="normal");self.stock_result_btn.configure(state="disabled")
            if self.path3d_gpu is not None:
                self.path3d_gpu.set_program(self.program.moves,tool_settings=self.tool,
                    z_scale=float(self.path3d_z_scale.get().replace("×","")))
            self._draw_path();self._clear_stock()
            base_status = " · ".join(program.warnings) if program.warnings else f"{len(program.moves):,} movimientos cargados"
            self.path_status.set(base_status + " · " + self.metadata_status)
        except Exception as exc:self.messagebox.showerror("No se pudo abrir el G-code",str(exc),parent=self.win)

    def _build_path_tab(self):
        ttk=self.ttk;tk=self.tk
        compact = bool(getattr(self, "embedded", False))
        bar=ttk.Frame(self.path_tab,padding=((4,3) if compact else (7,6)),style="Sim.TFrame");bar.pack(fill="x")
        button_style = "SimCompactAccent.TButton" if compact else "SimAccent.TButton"
        secondary_style = "SimCompact.TButton" if compact else "Sim.TButton"
        ttk.Button(bar,text=("▶" if compact else "▶ Simular"),style=button_style,command=self.play_path).pack(side="left",padx=2)
        ttk.Button(bar,text=("Ⅱ" if compact else "Ⅱ Pausa"),style=secondary_style,command=self.stop_path).pack(side="left",padx=2)
        ttk.Button(bar,text=("◀" if compact else "◀ Paso"),style=secondary_style,command=lambda:self.seek_path(self.current_index-1)).pack(side="left",padx=(5 if compact else 10,2))
        ttk.Button(bar,text=("▶" if compact else "Paso ▶"),style=secondary_style,command=lambda:self.seek_path(self.current_index+1)).pack(side="left",padx=2)
        ttk.Button(bar,text=("↺" if compact else "Reiniciar"),style=secondary_style,command=lambda:self.seek_path(0)).pack(side="left",padx=2)
        if not compact:
            ttk.Label(bar,text="Vista:",style="SimMuted.TLabel").pack(side="left",padx=(10,3))
        self.path_view_2d_btn=ttk.Button(bar,text=("2D" if compact else "2D · XY"),style=secondary_style,command=lambda:self._set_path_view("2D"))
        self.path_view_2d_btn.pack(side="left",padx=2)
        self.path_view_3d_btn=ttk.Button(bar,text=("3D" if compact else "3D · XYZ"),style=secondary_style,command=lambda:self._set_path_view("3D"))
        self.path_view_3d_btn.pack(side="left",padx=2)
        if not compact:
            ttk.Label(bar,text="Escala Z:",style="SimMuted.TLabel").pack(side="left",padx=(7,2))
        self.path3d_z_combo=ttk.Combobox(bar,textvariable=self.path3d_z_scale,values=("1×","2×","4×","8×"),state="readonly",width=3 if compact else 4)
        self.path3d_z_combo.pack(side="left",padx=2)
        self.path3d_z_combo.bind("<<ComboboxSelected>>",lambda _e:self._draw_path_3d())
        if not compact:
            ttk.Label(bar,textvariable=self.path3d_status,style="SimMuted.TLabel").pack(side="left",padx=(8,2))
            ttk.Label(bar,text=f"{len(self.program.moves):,} movimientos · G0 rápidos · G1 avance",style="SimMuted.TLabel").pack(side="right",padx=8)
        self.path_view_region=ttk.Frame(self.path_tab,style="Sim.TFrame")
        self.path_view_region.pack(fill="both",expand=True,padx=5,pady=4)
        self.path_view_host=ttk.Frame(self.path_view_region,style="Sim.TFrame")
        self.path_view_host.pack(side="left",fill="both",expand=True)
        self._build_speed_panel(self.path_view_region)
        self.path_canvas=tk.Canvas(self.path_view_host,background="#0D1724",highlightthickness=1,highlightbackground="#34495F",bd=0)
        self.path_canvas.pack(fill="both",expand=True)
        self.path_canvas.bind("<Configure>",lambda _e:self._draw_path())
        self.path_canvas.bind("<MouseWheel>",self._path_zoom_event)
        self.path_canvas.bind("<Button-4>",lambda e:self._path_zoom_event(e,1.12))
        self.path_canvas.bind("<Button-5>",lambda e:self._path_zoom_event(e,1/1.12))
        self.path_canvas.bind("<ButtonPress-3>",self._path_pan_start);self.path_canvas.bind("<B3-Motion>",self._path_pan_move)
        self.path_canvas.bind("<Double-Button-1>",lambda _e:self._reset_path_view())
        try:
            from gpu_stock_renderer import GPUPathRenderer
            self.path3d_canvas=GPUPathRenderer(
                self.path_view_host,moves=self.program.moves,tool_settings=self.tool,
                z_scale=float(self.path3d_z_scale.get().replace("×","")),
                on_status=self._gpu_path_renderer_status,width=600,height=400)
            self.path3d_gpu=self.path3d_canvas
        except Exception as path_gpu_exc:
            self.path3d_canvas=tk.Canvas(self.path_view_host,background="#0D1724",highlightthickness=1,highlightbackground="#34495F",bd=0)
            self.path3d_canvas.bind("<Configure>",lambda _e:self._draw_path_3d())
            self.path3d_canvas.bind("<ButtonPress-1>",self._path3d_rotate_start);self.path3d_canvas.bind("<B1-Motion>",self._path3d_rotate_move)
            self.path3d_canvas.bind("<ButtonPress-2>",self._path3d_pan_start);self.path3d_canvas.bind("<B2-Motion>",self._path3d_pan_move)
            self.path3d_canvas.bind("<ButtonPress-3>",self._path3d_pan_start);self.path3d_canvas.bind("<B3-Motion>",self._path3d_pan_move)
            self.path3d_canvas.bind("<MouseWheel>",self._path3d_zoom_event)
            self.path3d_canvas.bind("<Button-4>",lambda e:self._path3d_zoom_event(e,1.12))
            self.path3d_canvas.bind("<Button-5>",lambda e:self._path3d_zoom_event(e,1/1.12))
            self.path3d_canvas.bind("<Double-Button-1>",lambda _e:self._reset_path3d_view())
            self.path3d_status.set("3D trayectoria: CPU · "+str(path_gpu_exc)[:60])
        nav=ttk.Frame(self.path_tab,padding=(7,3),style="Sim.TFrame");nav.pack(fill="x")
        self.path_scale=tk.Scale(nav,from_=0,to=max(1,len(self.program.moves)-1),orient="horizontal",showvalue=False,
                                 resolution=1,command=self._path_scale_changed,background="#111923",foreground="#E8EFF7",
                                 troughcolor="#40566C",highlightthickness=0,bd=0)
        self.path_scale.pack(fill="x",expand=True)
        ttk.Label(self.path_tab,textvariable=self.path_status,style="SimMuted.TLabel",padding=(8,4)).pack(fill="x")
        self._update_path_view_buttons()

    def _set_path_view(self, mode):
        mode = "3D" if str(mode).upper() == "3D" else "2D"
        self.path_view_mode.set(mode)
        if mode == "3D":
            self.path_canvas.pack_forget()
            self.path3d_canvas.pack(fill="both",expand=True)
            self._draw_path_3d()
        else:
            self.path3d_canvas.pack_forget()
            self.path_canvas.pack(fill="both",expand=True)
            self._draw_path()
        self._update_path_view_buttons()

    def _update_path_view_buttons(self):
        if not hasattr(self,"path_view_2d_btn"):return
        self.path_view_2d_btn.configure(style="SimAccent.TButton" if self.path_view_mode.get()=="2D" else "Sim.TButton")
        self.path_view_3d_btn.configure(style="SimAccent.TButton" if self.path_view_mode.get()=="3D" else "Sim.TButton")

    def _path3d_projector(self):
        c=self.path3d_canvas;w=max(100,c.winfo_width());h=max(100,c.winfo_height())
        xmin,xmax,ymin,ymax=self._path_bounds()
        z_direction=infer_trajectory_z_direction(self.program.moves)
        self.path3d_z_direction=z_direction
        mapped_zmin,mapped_zmax=self._path_raster_obj().z_extent(z_direction)
        tool_len=min(5.0,max(3.0,float((self.tool or {}).get("cut_length",10.0))))
        # The cutter body always extends away from the workpiece (visual +Y).
        mapped_zmax += tool_len
        zmin=mapped_zmin*z_direction;zmax=mapped_zmax*z_direction
        zscale=float(self.path3d_z_scale.get().replace("×",""))
        cam=self.path3d_camera;az=math.radians(cam["azimuth"]);el=math.radians(cam["elevation"])
        ca,sa=math.cos(az),math.sin(az);ce,se=math.cos(el),math.sin(el)
        corners=[]
        for x in (xmin,xmax):
            for y in (ymin,ymax):
                for z in (zmin,zmax):
                    xr=x*ca-y*sa;yr=x*sa+y*ca
                    corners.append((xr,yr*se+(z*z_direction)*zscale*ce))
        px=[p[0] for p in corners];py=[p[1] for p in corners]
        range_x=max(1e-6,max(px)-min(px));range_y=max(1e-6,max(py)-min(py))
        scale=min((w-100)/range_x,(h-100)/range_y)*cam["zoom"]
        cx=w/2-(min(px)+max(px))*0.5*scale+cam["pan_x"]
        cy=h/2+(min(py)+max(py))*0.5*scale+cam["pan_y"]
        def project(p):
            x,y,z=p;xr=x*ca-y*sa;yr=x*sa+y*ca
            vertical=yr*se+(z*z_direction)*zscale*ce
            depth=yr*ce-(z*z_direction)*se
            return cx+xr*scale,cy-vertical*scale,depth
        return project,(xmin,xmax,ymin,ymax,zmin,zmax),scale

    def _gpu_path_renderer_status(self, message):
        msg=str(message)
        if msg.startswith("Render GPU trayectoria:"):
            self.path3d_status.set("● GPU trayectoria activa · "+msg.partition(":")[2].strip()[:28])
        elif msg.startswith("Error OpenGL:"):
            self.path3d_status.set("● 3D trayectoria CPU · OpenGL no disponible")
            # A second OpenGL context may fail on some drivers. Replace the failed
            # widget with the established Canvas fallback instead of leaving a blank view.
            if self.path3d_gpu is not None:
                old=self.path3d_gpu
                try:old.pack_forget()
                except Exception:pass
                try:old.destroy()
                except Exception:pass
                self.path3d_gpu=None
                tk=self.tk
                self.path3d_canvas=tk.Canvas(self.path_view_host,background="#0D1724",
                    highlightthickness=1,highlightbackground="#34495F",bd=0)
                self.path3d_canvas.bind("<Configure>",lambda _e:self._draw_path_3d())
                self.path3d_canvas.bind("<ButtonPress-1>",self._path3d_rotate_start);self.path3d_canvas.bind("<B1-Motion>",self._path3d_rotate_move)
                self.path3d_canvas.bind("<ButtonPress-2>",self._path3d_pan_start);self.path3d_canvas.bind("<B2-Motion>",self._path3d_pan_move)
                self.path3d_canvas.bind("<ButtonPress-3>",self._path3d_pan_start);self.path3d_canvas.bind("<B3-Motion>",self._path3d_pan_move)
                self.path3d_canvas.bind("<MouseWheel>",self._path3d_zoom_event)
                self.path3d_canvas.bind("<Button-4>",lambda e:self._path3d_zoom_event(e,1.12))
                self.path3d_canvas.bind("<Button-5>",lambda e:self._path3d_zoom_event(e,1/1.12))
                self.path3d_canvas.bind("<Double-Button-1>",lambda _e:self._reset_path3d_view())
                if self.path_view_mode.get()=="3D":
                    self.path3d_canvas.pack(fill="both",expand=True)
                    self._draw_path_3d()

    def _path_raster_obj(self):
        """Rasterizador de la trayectoria, cacheado mientras no cambie el programa cargado."""
        obj = getattr(self, "_path_raster", None)
        if obj is None or getattr(self, "_path_raster_prog", None) is not self.program:
            obj = PathRaster(self.program.moves)
            self._path_raster, self._path_raster_prog = obj, self.program
        return obj

    def _draw_path_3d(self):
        if not hasattr(self,"path3d_canvas") or self._closed:return
        if getattr(self,"path3d_gpu",None) is not None:
            try:
                z_scale=float(self.path3d_z_scale.get().replace("×",""))
                self.path3d_gpu.set_program(self.program.moves,tool_settings=self.tool,z_scale=z_scale)
                self.path3d_gpu.set_playhead(self.current_index)
                direction=getattr(self.path3d_gpu,"z_direction",1)
                shown=getattr(self.path3d_gpu,"_displayed_segments",len(self.program.moves))
                suffix="Z+ = profundidad" if direction < 0 else "Z− = profundidad"
                if shown < len(self.program.moves):suffix += f" · vista simplificada {shown:,}/{len(self.program.moves):,}"
                self.path3d_status.set("● GPU trayectoria activa · "+suffix)
            except Exception as exc:
                self.path3d_status.set("3D trayectoria CPU · "+str(exc)[:65])
            return
        c=self.path3d_canvas;c.delete("all")
        w=max(100,c.winfo_width());h=max(100,c.winfo_height())
        project,bounds,scale=self._path3d_projector()
        self.path3d_project=project
        xmin,xmax,ymin,ymax,zmin,zmax=bounds
        corners={(x,y,z):project((x,y,z)) for x in (xmin,xmax) for y in (ymin,ymax) for z in (zmin,zmax)}
        edges=[]
        for y in (ymin,ymax):
            for z in (zmin,zmax):edges.append(((xmin,y,z),(xmax,y,z)))
        for x in (xmin,xmax):
            for z in (zmin,zmax):edges.append(((x,ymin,z),(x,ymax,z)))
        for x in (xmin,xmax):
            for y in (ymin,ymax):edges.append(((x,y,zmin),(x,y,zmax)))
        for a,b in edges:
            pa,pb=corners[a],corners[b]
            c.create_line(pa[0],pa[1],pb[0],pb[1],fill="#34495F",dash=(4,4),width=1)
        # Datum plane Z=0 represents the original top face of the stock.
        datum=[project((xmin,ymin,0.0)),project((xmax,ymin,0.0)),
               project((xmax,ymax,0.0)),project((xmin,ymax,0.0))]
        for i in range(4):
            a,b=datum[i],datum[(i+1)%4]
            c.create_line(a[0],a[1],b[0],b[1],fill="#9A805A",dash=(3,3),width=1.2)
        grid_step=10.0 if max(xmax-xmin,ymax-ymin)<220 else 25.0 if max(xmax-xmin,ymax-ymin)<550 else 50.0
        for x in np.arange(math.ceil(xmin/grid_step)*grid_step,xmax,grid_step):
            a,b=project((float(x),ymin,0.0)),project((float(x),ymax,0.0))
            c.create_line(a[0],a[1],b[0],b[1],fill="#1C2A3A",width=1)
        for y in np.arange(math.ceil(ymin/grid_step)*grid_step,ymax,grid_step):
            a,b=project((xmin,float(y),0.0)),project((xmax,float(y),0.0))
            c.create_line(a[0],a[1],b[0],b[1],fill="#1C2A3A",width=1)
        # A visible Z reference axis makes shallow negative depths easier to read.
        z_axis_a=project((xmin,ymin,zmin));z_axis_b=project((xmin,ymin,zmax))
        c.create_line(z_axis_a[0],z_axis_a[1],z_axis_b[0],z_axis_b[1],fill="#B64C50",width=2)
        c.create_text(z_axis_b[0]+5,z_axis_b[1],anchor="w",fill="#E5A4A4",font=("Segoe UI",8,"bold"),text="Z")
        c.create_text(14,12,anchor="nw",fill="#A8B9CC",font=("Segoe UI",9),
                      text=f"Trayectoria XYZ · Z visual ×{self.path3d_z_scale.get()} · plano Z0 = superficie original")
        c.create_text(w-14,12,anchor="ne",fill="#8296AA",font=("Segoe UI",8),
                      text="Arrastrar izq.: rotar · rueda: zoom · der.: desplazar · doble clic: centrar")
        zdir=getattr(self,"path3d_z_direction",1)
        raster = self._path_raster_obj()
        if raster.n:
            from PIL import ImageTk
            ax, ay, _ = project((raster.P0[:, 0], raster.P0[:, 1], raster.P0[:, 2]))
            bx, by, _ = project((raster.P1[:, 0], raster.P1[:, 1], raster.P1[:, 2]))
            cam = self.path3d_camera
            key = (round(cam["azimuth"], 3), round(cam["elevation"], 3), round(cam["zoom"], 4),
                   round(cam["pan_x"], 2), round(cam["pan_y"], 2), self.path3d_z_scale.get())
            img = raster.render(ax, ay, bx, by, key, "3d", zdir, self.current_index, (w, h))
            self._path3d_photo = ImageTk.PhotoImage(img)
            c.create_image(0, 0, image=self._path3d_photo, anchor="nw")
        if self.program.moves:
            move=self.program.moves[min(self.current_index,len(self.program.moves)-1)]
            pos=move.end;px,py,_=project(pos)
            c.create_oval(px-8,py-8,px+8,py+8,fill="#F3F6FB",outline="#0A111B",width=2,tags="playhead3d")
            c.create_oval(px-3,py-3,px+3,py+3,fill="#12B9B0",outline="",tags="playhead3d")
            c.create_text(14,34,anchor="nw",fill="#E5EDF6",font=("Segoe UI",10,"bold"),
                          text=f"X {pos[0]:.3f}   Y {pos[1]:.3f}   Z {pos[2]:.3f} mm",tags="playhead_coordinates3d")
            self._draw_path3d_tool(pos)
        legend=(
            ("Corte XY · G1","#FFB547",None),
            ("Rápido XY · G0","#36C5FF",(5,4)),
            ("Movimientos Z","#FF63A5",None),
            ("Otros / pendientes","#8A98AA",None),
        )
        for i,(label,color,dash) in enumerate(legend):
            x=16+i*170;c.create_line(x,h-20,x+25,h-20,fill=color,width=3,dash=dash)
            c.create_text(x+32,h-20,text=label,fill="#D1DCE8",anchor="w",font=("Segoe UI",8))

    def _draw_path3d_tool(self, pos):
        """Draw the same metadata-driven V-bit profile in the Canvas fallback."""
        if not hasattr(self,"path3d_canvas") or not hasattr(self,"path3d_project"):
            return
        from vbit_tool_model import vbit_profile
        c=self.path3d_canvas;c.delete("tool3d")
        x,y,z=(float(v) for v in pos)
        tool=self.tool or {}
        try:
            profile=vbit_profile(tool)
        except (ValueError,TypeError,KeyError):
            return
        z_direction=infer_trajectory_z_direction(self.program.moves)
        tip_r=profile["tip_radius"];cone_r=profile["cone_top_radius"]
        cone_h=profile["cone_height"];cut_length=profile["cut_length"]
        shank_r=profile.get("shank_radius");total=profile.get("total_length")
        def project(dx, height):
            return self.path3d_project((x+dx,y,z+z_direction*height))
        # Side elevation polygon: real truncated tip, V cone, flute land,
        # shoulder and shank. No generic cylinder or guessed shaft length.
        left=[(-tip_r,0.0),(-cone_r,cone_h)]
        if cut_length>cone_h+1e-8:
            left.append((-cone_r,cut_length))
        if total is not None and shank_r is not None:
            left.extend(((-shank_r,cut_length),(-shank_r,total)))
            right=[(shank_r,total),(shank_r,cut_length)]
        else:
            right=[]
        if cut_length>cone_h+1e-8:
            right.append((cone_r,cut_length))
        right.extend(((cone_r,cone_h),(tip_r,0.0)))
        outline=left+right
        screen=[]
        for dx,height in outline:
            q=project(dx,height);screen.extend((q[0],q[1]))
        c.create_polygon(*screen,fill="#8FA4B8",outline="#E0EAF2",width=2,tags="tool3d")
        # Separate the conical cutting edge and the shank visually.
        a=project(-tip_r,0.0);b=project(-cone_r,cone_h)
        d=project(tip_r,0.0);e=project(cone_r,cone_h)
        c.create_line(a[0],a[1],b[0],b[1],fill="#F0F5F9",width=2,tags="tool3d")
        c.create_line(d[0],d[1],e[0],e[1],fill="#40566C",width=2,tags="tool3d")
        if total is not None and shank_r is not None:
            q1=project(-shank_r,cut_length);q2=project(shank_r,cut_length)
            c.create_line(q1[0],q1[1],q2[0],q2[1],fill="#F3F6F9",width=2,tags="tool3d")
        tip_l=project(-tip_r,0.0);tip_rp=project(tip_r,0.0)
        c.create_line(tip_l[0],tip_l[1],tip_rp[0],tip_rp[1],fill="#FFFFFF",width=2,tags="tool3d")

    def _path3d_rotate_start(self,event):self.path3d_drag=("rotate",event.x,event.y,self.path3d_camera["azimuth"],self.path3d_camera["elevation"])
    def _path3d_rotate_move(self,event):
        if not self.path3d_drag or self.path3d_drag[0]!="rotate":return
        _,x,y,az,el=self.path3d_drag;self.path3d_camera["azimuth"]=az+(event.x-x)*.55
        self.path3d_camera["elevation"]=min(82,max(8,el-(event.y-y)*.4));self._draw_path_3d()
    def _path3d_pan_start(self,event):self.path3d_drag=("pan",event.x,event.y,self.path3d_camera["pan_x"],self.path3d_camera["pan_y"])
    def _path3d_pan_move(self,event):
        if not self.path3d_drag or self.path3d_drag[0]!="pan":return
        _,x,y,px,py=self.path3d_drag;self.path3d_camera["pan_x"]=px+event.x-x;self.path3d_camera["pan_y"]=py+event.y-y;self._draw_path_3d()
    def _path3d_zoom_event(self,event,factor=None):
        factor=factor or (1.12 if getattr(event,"delta",0)>0 else 1/1.12)
        self.path3d_camera["zoom"]=max(.15,min(20.0,self.path3d_camera["zoom"]*factor));self._draw_path_3d();return "break"
    def _reset_path3d_view(self):
        if getattr(self,"path3d_gpu",None) is not None:
            self.path3d_gpu.reset_camera()
            return
        self.path3d_camera.update({"azimuth":42.0,"elevation":30.0,"zoom":1.0,"pan_x":0.0,"pan_y":0.0})
        self._draw_path_3d()

    def _path_bounds(self):
        xmin=ymin=float("inf");xmax=ymax=float("-inf")
        for move in self.program.moves:
            for point in (move.start,move.end):
                x,y=float(point[0]),float(point[1])
                xmin=min(xmin,x);xmax=max(xmax,x);ymin=min(ymin,y);ymax=max(ymax,y)
        if not math.isfinite(xmin):return (0.0,1.0,0.0,1.0)
        return (xmin,xmax,ymin,ymax)

    def _draw_path(self):
        if not hasattr(self,"path_canvas") or self._closed:return
        if getattr(self,"path_view_mode",None) is not None and self.path_view_mode.get()=="3D":
            self._draw_path_3d()
            return
        c=self.path_canvas;c.delete("all")
        w=max(100,c.winfo_width());h=max(100,c.winfo_height())
        xmin,xmax,ymin,ymax=self._path_bounds();dx=max(1e-6,xmax-xmin);dy=max(1e-6,ymax-ymin)
        margin=48;fit=min((w-2*margin)/dx,(h-2*margin)/dy)
        scale=fit*self.path_zoom
        cx=w/2+self.path_pan[0]-(xmin+xmax)/2*scale
        cy=h/2+self.path_pan[1]+(ymin+ymax)/2*scale
        def xy(p):return (cx+p[0]*scale,cy-p[1]*scale)
        # Dark CAD grid, with 10 mm minor spacing and coordinate axes.
        world_step=10.0
        if scale*world_step<24:world_step=25.0
        if scale*world_step<24:world_step=50.0
        left=(w/2-self.path_pan[0]-(xmax+xmin)/2*scale)/scale if scale else xmin
        right=left+w/scale if scale else xmax
        bottom=(h/2+self.path_pan[1]+(ymax+ymin)/2*scale)/scale if scale else ymin
        top=bottom-h/scale if scale else ymax
        for x in np.arange(math.floor(left/world_step)*world_step,right+world_step,world_step):
            sx,_=xy((float(x),0,0));c.create_line(sx,0,sx,h,fill="#1C2A3A")
        for y in np.arange(math.floor(top/world_step)*world_step,bottom+world_step,world_step):
            _,sy=xy((0,float(y),0));c.create_line(0,sy,w,sy,fill="#1C2A3A")
        # Axes and work extent.
        if xmin<=0<=xmax:
            sx,_=xy((0,0,0));c.create_line(sx,0,sx,h,fill="#B64C50",width=1.2)
        if ymin<=0<=ymax:
            _,sy=xy((0,0,0));c.create_line(0,sy,w,sy,fill="#C7A74B",width=1.2)
        c.create_rectangle(*xy((xmin,ymin,0)),*xy((xmax,ymax,0)),outline="#546B84",dash=(5,4),width=1)
        current=min(self.current_index,len(self.program.moves)-1)
        # Trayectoria completa en una sola imagen (V8.6): pendiente atenuada, ejecutada resaltada.
        raster = self._path_raster_obj()
        if raster.n:
            from PIL import ImageTk
            img = raster.render(cx + raster.P0[:, 0] * scale, cy - raster.P0[:, 1] * scale,
                                cx + raster.P1[:, 0] * scale, cy - raster.P1[:, 1] * scale,
                                (round(cx, 3), round(cy, 3), round(scale, 6)), "2d", 1, current, (w, h))
            self._path_photo = ImageTk.PhotoImage(img)
            c.create_image(0, 0, image=self._path_photo, anchor="nw")
        if self.program.moves:
            start=xy(self.program.moves[0].start);end=xy(self.program.moves[-1].end)
            c.create_oval(start[0]-5,start[1]-5,start[0]+5,start[1]+5,fill="#65D88D",outline="#0B2615")
            c.create_oval(end[0]-5,end[1]-5,end[0]+5,end[1]+5,fill="#E05B5B",outline="#311010")
            pos=self.program.moves[current].end;px,py=xy(pos)
            c.create_oval(px-8,py-8,px+8,py+8,fill="#F3F6FB",outline="#0A111B",width=2,tags="playhead")
            c.create_oval(px-3,py-3,px+3,py+3,fill="#12B9B0",outline="",tags="playhead")
            c.create_text(14,14,anchor="nw",fill="#E5EDF6",font=("Segoe UI",10,"bold"),
                          text=f"X {pos[0]:.3f}   Y {pos[1]:.3f}   Z {pos[2]:.3f} mm",tags="playhead_coordinates")
            c.create_text(14,36,anchor="nw",fill="#A8B9CC",font=("Segoe UI",9),
                          text=f"Bloque {current+1}/{len(self.program.moves)}  ·  línea NC {self.program.moves[current].source_line}",tags="playhead_block")
            self.path_transform=(cx,cy,scale)
        # Legend.
        legend=(
            ("Corte XY · G1","#FFB547",None),
            ("Rápido XY · G0","#36C5FF",(5,4)),
            ("Movimientos Z","#FF63A5",None),
            ("Otros / pendientes","#8A98AA",None),
        )
        for i,(label,color,dash) in enumerate(legend):
            x=16+i*170;c.create_line(x,h-20,x+25,h-20,fill=color,width=3,dash=dash)
            c.create_text(x+32,h-20,text=label,fill="#D1DCE8",anchor="w",font=("Segoe UI",8))
        if hasattr(self,"path_scale"):
            self._set_path_scale_silent(current)

    def _set_path_scale_silent(self, value):
        """Update the timeline thumb without invoking its expensive user callback."""
        if not hasattr(self, "path_scale"):
            return
        self._path_scale_internal = True
        try:
            self.path_scale.set(value)
        finally:
            self._path_scale_internal = False

    def _notify_source_line(self, line_number):
        callback = getattr(self, "on_line_change", None)
        if callback is not None:
            try:
                callback(int(line_number))
            except Exception:
                pass

    def seek_source_line(self, line_number):
        """Seek the preview to the nearest parsed move originating on this NC line."""
        if not self.program.moves:
            return
        target = int(line_number)
        chosen = min(range(len(self.program.moves)),
                     key=lambda i: (abs(self.program.moves[i].source_line - target),
                                    self.program.moves[i].source_line < target))
        self.seek_path(chosen)
        self._notify_source_line(self.program.moves[chosen].source_line)

    def load_program_text(self, source_text: str, display_name="NC Studio · sin guardar", parsed_program=None,
                          preserve_source_line=None):
        """Replace the live NC program without reopening or rebuilding the simulator UI.

        NC Studio may pass its already-parsed program so a large source file is
        not interpreted twice on the GUI thread.
        """
        if self.sim_thread and self.sim_thread.is_alive():
            raise RuntimeError("La simulación anterior todavía está calculando el material.")
        program = parsed_program if parsed_program is not None else parse_gcode_text(str(source_text))
        if not program.moves:
            raise ValueError("El programa todavía no contiene movimientos G0/G1 simulables.")
        # Discard any completed-but-not-yet-consumed result from the prior NC
        # before a new asynchronous stock calculation can be launched.
        try:
            while True:
                self.sim_queue.get_nowait()
        except self.queue.Empty:
            pass
        self.stop_path(); self.stop_stock(); self._discard_stock_playback_worker()
        self._auto_play_when_ready = False
        self._auto_play_path_when_ready = False
        self.stock_play_surface = None
        self.stock_play_state = None
        self.path = str(display_name)
        self.program = program
        if self.stock_blank_override is None:
            self.stock_blank = self._stock_blank_from_metadata(program.metadata)
        self.current_index = 0
        self.stock_result = None
        self.stock_frame = 0
        self.tool = dict(self.base_tool_settings)
        self._apply_embedded_tool_metadata()
        self.tool["axis_direction"] = infer_trajectory_z_direction(self.program.moves)
        self.file_var.set(str(display_name))
        self.stock_status.set("Programa actualizado. Calculando vista de material…\n" + self.metadata_status)
        if hasattr(self, "stock_volume_var"):
            self.stock_volume_var.set("Pendiente de cálculo")
            self.stock_resolution_var.set("—")
            self.stock_tool_var.set(self.metadata_status or "V-bit · metadatos NC")
            self.stock_depth_var.set("0.000 mm")
            self.stock_position_var.set("X —   Y —   Z —")
            self.stock_move_var.set("ESPERANDO MOVIMIENTO")
        self.stock_compute_btn.configure(state="normal")
        self.stock_result_btn.configure(state="disabled")
        if hasattr(self, "stock_play_btn"):
            self.stock_play_btn.configure(state="normal", text=("▶ Sim" if self.embedded else "▶ SIMULAR MECANIZADO"))
        if self.path3d_gpu is not None:
            self.path3d_gpu.set_program(self.program.moves, tool_settings=self.tool,
                z_scale=float(self.path3d_z_scale.get().replace("×", "")))
        if hasattr(self, "path_scale"):
            self.path_scale.configure(to=max(1, len(self.program.moves)-1))
            self._set_path_scale_silent(0)
        self._draw_path()
        self._clear_stock()
        warning_text = " · ".join(program.warnings) if program.warnings else f"{len(program.moves):,} movimientos cargados"
        self.path_status.set(warning_text + " · " + self.metadata_status)
        if preserve_source_line is not None:
            # V8.6: recargar tras editar no devuelve la simulación al inicio.
            self.seek_source_line(preserve_source_line)
        else:
            self._notify_source_line(self.program.moves[0].source_line)
        return program

    def _path_scale_changed(self,value):
        if getattr(self, "_path_scale_internal", False):
            return
        try:self.current_index=int(float(value))
        except Exception:return
        if hasattr(self,"path_status"):
            m=self.program.moves[self.current_index]
            self.path_status.set(f"Bloque {self.current_index+1:,}/{len(self.program.moves):,}  ·  Línea {m.source_line}  ·  {'Corte' if m.cutting else 'Rápido' if m.code==0 else 'Avance'}  ·  F{m.feed or 0:g}")
            self._notify_source_line(m.source_line)
        if self.path_view_mode.get()=="3D":self._draw_path_3d()
        else:self._draw_path()

    def seek_path(self,index):
        self.stop_path();self.stop_stock();self._discard_stock_playback_worker()
        self.current_index=max(0,min(len(self.program.moves)-1,int(index)))
        self._set_path_scale_silent(self.current_index)
        self._notify_source_line(self.program.moves[self.current_index].source_line)
        if self.path_view_mode.get()=="3D":self._draw_path_3d()
        else:self._draw_path()
        if self.stock_result is not None and hasattr(self,"stock_move_times"):
            self._sync_playback_position(self.stock_move_times[self.current_index],render=self._stock_tab_visible())

    def play_path(self):
        if self.path_playing:return
        if self.stock_result is None:
            self._auto_play_path_when_ready=True
            self.compute_stock();return
        self.stop_stock()
        if self.current_index >= len(self.program.moves)-1:
            self.seek_path(0)
        self.path_playing=True
        self.stock_display_final=False
        if self.stock_result is not None and hasattr(self,"stock_move_times") and hasattr(self,"stock_frame_times"):
            start_time=self.stock_move_times[min(self.current_index,len(self.stock_move_times)-1)]
            self._ensure_stock_playback_worker(start_time)
        # Play the selected block itself; from the initial state this includes
        # the program's first safe-Z/approach move instead of silently skipping it.
        self.path_anim_move=max(0,self.current_index)
        self.path_anim_elapsed=0.0
        self.path_anim_last_tick=time.monotonic()
        self._tick_path()

    def stop_path(self):
        self.path_playing=False
        self.path_anim_move=None
        self.path_anim_last_tick=None
        if self.path_after:
            try:self.win.after_cancel(self.path_after)
            except Exception:pass
            self.path_after=None
        if self.stock_result is not None and self._stock_tab_visible():
            self._schedule_stock_render(full=True)

    def _update_path_playhead(self, move, progress):
        self._notify_source_line(move.source_line)
        pos=interpolate_move(move,progress)
        if getattr(self,"path_view_mode",None) is not None and self.path_view_mode.get()=="3D":
            if self.path3d_gpu is not None:
                self.path3d_gpu.set_playhead(move.index,position=pos,progress=progress)
                return
            if not hasattr(self,"path3d_project") or not hasattr(self,"path3d_canvas"):return
            px,py,_=self.path3d_project(pos);c=self.path3d_canvas
            c.coords("playhead3d",px-8,py-8,px+8,py+8)
            items=c.find_withtag("playhead3d")
            if len(items)>1:c.coords(items[1],px-3,py-3,px+3,py+3)
            c.itemconfigure("playhead_coordinates3d",text=f"X {pos[0]:.3f}   Y {pos[1]:.3f}   Z {pos[2]:.3f} mm  ·  {progress*100:.0f}%")
            self._draw_path3d_tool(pos)
            return
        if not hasattr(self,"path_transform") or not hasattr(self,"path_canvas"):return
        cx,cy,scale=self.path_transform
        pos=interpolate_move(move,progress)
        px,py=cx+pos[0]*scale,cy-pos[1]*scale
        c=self.path_canvas
        c.coords("playhead",px-8,py-8,px+8,py+8)
        # second marker is smaller; tag item positions updated by tag coordinates
        items=c.find_withtag("playhead")
        if len(items)>1:c.coords(items[1],px-3,py-3,px+3,py+3)
        c.itemconfigure("playhead_coordinates",text=f"X {pos[0]:.3f}   Y {pos[1]:.3f}   Z {pos[2]:.3f} mm")
        c.itemconfigure("playhead_block",text=f"Bloque {move.index+1}/{len(self.program.moves)}  ·  línea NC {move.source_line}  ·  {progress*100:.0f}%")

    def _tick_path(self):
        if not self.path_playing or self._closed:return
        idx=self.path_anim_move
        if idx is None or idx>=len(self.program.moves):
            self.stop_path();return
        now=time.monotonic()
        if self.path_anim_last_tick is None:self.path_anim_last_tick=now
        delta=max(0.0,now-self.path_anim_last_tick)
        self.path_anim_last_tick=now
        speed=max(0.1,float(self.speed_var.get()))
        move=self.program.moves[idx]
        duration=max(0.001,move_duration_seconds(move))
        self.path_anim_elapsed += delta*speed
        progress=min(1.0,self.path_anim_elapsed/duration)
        self._update_path_playhead(move,progress)
        if self.stock_result is not None and hasattr(self,"stock_move_times"):
            synced_time=self.stock_move_times[idx]+self.path_anim_elapsed
            self._queue_stock_playback(synced_time, render=self._stock_tab_visible())
        if progress>=1.0:
            self.current_index=idx
            self._set_path_scale_silent(idx)
            self.path_anim_move=idx+1
            self.path_anim_elapsed=0.0
            if self.current_index>=len(self.program.moves)-1:
                if self.stock_result is not None:
                    self._queue_stock_playback(self.stock_total_time,render=False)
                self.stop_path()
                self._draw_path()
                return
            # Geometry is static during playback; only move the playhead.
            if idx + 1 < len(self.program.moves):
                next_move = self.program.moves[idx + 1]
                self._update_path_playhead(next_move, 0.0)
        # 30 Hz is visually smooth while avoiding a complete path VBO redraw
        # at 60 Hz for tens of thousands of segments. The monotonic clock keeps
        # motion duration independent from this UI refresh interval.
        self.path_after=self.win.after(33,self._tick_path)

    def _path_zoom_event(self,event,factor=None):
        factor=factor or (1.12 if getattr(event,"delta",0)>0 else 1/1.12)
        self.path_zoom=max(0.15,min(20.0,self.path_zoom*factor));self._draw_path();return "break"

    def _path_pan_start(self,event):self.path_drag=(event.x,event.y,self.path_pan[0],self.path_pan[1])
    def _path_pan_move(self,event):
        if self.path_drag:
            a,b,px,py=self.path_drag;self.path_pan=[px+event.x-a,py+event.y-b];self._draw_path()
    def _reset_path_view(self):self.path_zoom=1.0;self.path_pan=[0.0,0.0];self._draw_path()

    def _build_stock_tab(self):
        ttk=self.ttk;tk=self.tk
        compact = bool(getattr(self, "embedded", False))
        compact_btn = "SimCompact.TButton" if compact else "Sim.TButton"
        compact_accent = "SimCompactAccent.TButton" if compact else "SimAccent.TButton"
        bar=ttk.Frame(self.stock_tab,padding=((5,4) if compact else (10,8)),style="SimHead.TFrame");bar.pack(fill="x")
        self.stock_compute_btn=ttk.Button(bar,text=("Malla" if compact else "↻ RECALCULAR MALLA"),style=compact_btn,command=self.compute_stock,
                                          width=(6 if compact else 0))
        self.stock_compute_btn.pack(side="left",padx=(0,4))
        ttk.Label(bar,text=("CAL." if compact else "CALIDAD"),style="SimMuted.TLabel").pack(side="left",padx=(5,3))
        self.stock_quality=tk.StringVar(value="Alta")
        self.stock_quality_combo=ttk.Combobox(bar,textvariable=self.stock_quality,
            values=("Rápida","Normal","Alta","Ultra"),state="readonly",width=(6 if compact else 9))
        self.stock_quality_combo.pack(side="left",padx=2)
        ttk.Button(bar,text=("Bruto" if compact else "BLOQUE BRUTO…"),style=compact_btn,
                   command=self.configure_stock_blank,width=(6 if compact else 0)).pack(side="left",padx=(4,2))
        self.stock_play_btn=ttk.Button(bar,text=("▶ Sim" if compact else "▶ SIMULAR MECANIZADO"),style=compact_accent,command=self.play_stock,
                                       width=(6 if compact else 0))
        self.stock_play_btn.pack(side="left",padx=((5,2) if compact else (14,4)))
        ttk.Button(bar,text=("Ⅱ" if compact else "Ⅱ PAUSA"),style=compact_btn,command=self.stop_stock,
                   width=(3 if compact else 0)).pack(side="left",padx=2 if compact else 3)
        ttk.Button(bar,text=("↺" if compact else "↺ REINICIAR"),style=compact_btn,command=lambda:self.seek_stock(0),
                   width=(3 if compact else 0)).pack(side="left",padx=2 if compact else 3)
        self.stock_result_btn=ttk.Button(bar,text=("Fin" if compact else "RESULTADO FINAL"),style=compact_btn,command=self._show_stock_result,state="disabled",
                                        width=(4 if compact else 0))
        self.stock_result_btn.pack(side="left",padx=2 if compact else 3)
        ttk.Button(bar,text=("⌂" if compact else "⌂ VISTA INICIAL"),style=compact_btn,command=self._reset_stock_camera,
                   width=(3 if compact else 0)).pack(side="left",padx=2 if compact else 3)
        if not compact:
            ttk.Label(bar,text="Girar: arrastrar · Zoom: rueda · Desplazar: botón central/derecho",
                      style="SimMuted.TLabel").pack(side="right",padx=(8,2))

        self.stock_view_host=ttk.Frame(self.stock_tab,style="Sim.TFrame")
        self.stock_view_host.pack(fill="both",expand=True,padx=7,pady=6)
        self.stock_display_host=ttk.Frame(self.stock_view_host,style="Sim.TFrame")
        self.stock_display_host.pack(side="left",fill="both",expand=True)

        # Aether side HUD: the live tool position, depth, motion class and
        # material volume stay visible without covering the 3D viewport.
        self.stock_depth_var=tk.StringVar(value="0.000 mm")
        self.stock_position_var=tk.StringVar(value="X —   Y —   Z —")
        self.stock_move_var=tk.StringVar(value="ESPERANDO MOVIMIENTO")
        self.stock_tool_var=tk.StringVar(value=self.metadata_status or "V-bit · metadatos NC")
        self.stock_volume_var=tk.StringVar(value="Pendiente de cálculo")
        self.stock_resolution_var=tk.StringVar(value="—")
        self.stock_info_panel=ttk.Frame(self.stock_view_host,padding=(14,12),style="SimPanel.TFrame",width=232)
        self.stock_info_panel.pack(side="right",fill="y",padx=(6,0))
        self.stock_info_panel.pack_propagate(False)
        ttk.Label(self.stock_info_panel,text="ESTADO DEL MECANIZADO",style="SimPanelTitle.TLabel").pack(anchor="w")
        ttk.Separator(self.stock_info_panel).pack(fill="x",pady=(9,11))
        ttk.Label(self.stock_info_panel,text="PROFUNDIDAD ACTUAL",style="SimPanelLabel.TLabel").pack(anchor="w")
        ttk.Label(self.stock_info_panel,textvariable=self.stock_depth_var,style="SimPanelValue.TLabel").pack(anchor="w",pady=(2,10))
        ttk.Label(self.stock_info_panel,text="POSICIÓN XYZ",style="SimPanelLabel.TLabel").pack(anchor="w")
        ttk.Label(self.stock_info_panel,textvariable=self.stock_position_var,style="SimPanelBody.TLabel",justify="left").pack(anchor="w",pady=(4,11))
        ttk.Label(self.stock_info_panel,text="MOVIMIENTO ACTUAL",style="SimPanelLabel.TLabel").pack(anchor="w")
        ttk.Label(self.stock_info_panel,textvariable=self.stock_move_var,style="SimPanelBody.TLabel",justify="left").pack(anchor="w",pady=(4,11))
        ttk.Separator(self.stock_info_panel).pack(fill="x",pady=(0,10))
        ttk.Label(self.stock_info_panel,text="HERRAMIENTA REAL",style="SimPanelLabel.TLabel").pack(anchor="w")
        ttk.Label(self.stock_info_panel,textvariable=self.stock_tool_var,style="SimPanelBody.TLabel",justify="left",wraplength=205).pack(anchor="w",pady=(4,10))
        ttk.Label(self.stock_info_panel,text="MATERIAL RETIRADO",style="SimPanelLabel.TLabel").pack(anchor="w")
        ttk.Label(self.stock_info_panel,textvariable=self.stock_volume_var,style="SimPanelBody.TLabel",justify="left").pack(anchor="w",pady=(4,5))
        ttk.Label(self.stock_info_panel,textvariable=self.stock_resolution_var,style="SimMuted.TLabel",justify="left",wraplength=205).pack(anchor="w",pady=(2,10))
        ttk.Separator(self.stock_info_panel).pack(fill="x",pady=(0,9))
        ttk.Label(self.stock_info_panel,text="CONTROLES 3D",style="SimPanelLabel.TLabel").pack(anchor="w")
        ttk.Label(self.stock_info_panel,text="Girar · botón izquierdo\nDesplazar · botón central/derecho\nZoom · rueda del ratón\nDoble clic · vista inicial",
                  style="SimPanelBody.TLabel",justify="left").pack(anchor="w",pady=(5,0))

        self._build_speed_panel(self.stock_view_host)
        self.stock_gpu=None;self.stock_render_mode="CPU"
        self.stock_canvas=tk.Canvas(self.stock_display_host,background="#0D1724",highlightthickness=1,
                                    highlightbackground="#34495F",bd=0)
        self.stock_canvas.bind("<Configure>",lambda _e:self._schedule_stock_render())
        self.stock_canvas.bind("<ButtonRelease-1>",lambda _e:self._schedule_stock_render(full=True))
        self.stock_canvas.bind("<ButtonRelease-2>",lambda _e:self._schedule_stock_render(full=True))
        self.stock_canvas.bind("<ButtonRelease-3>",lambda _e:self._schedule_stock_render(full=True))
        self.stock_canvas.bind("<Double-Button-1>",lambda _e:self._reset_stock_camera())
        self.stock_canvas.bind("<ButtonPress-1>",self._stock_rotate_start);self.stock_canvas.bind("<B1-Motion>",self._stock_rotate_move)
        self.stock_canvas.bind("<ButtonPress-2>",self._stock_pan_start);self.stock_canvas.bind("<B2-Motion>",self._stock_pan_move)
        self.stock_canvas.bind("<ButtonPress-3>",self._stock_pan_start);self.stock_canvas.bind("<B3-Motion>",self._stock_pan_move)
        self.stock_canvas.bind("<MouseWheel>",self._stock_zoom);self.stock_canvas.bind("<Button-4>",lambda e:self._stock_zoom(e,1.12));self.stock_canvas.bind("<Button-5>",lambda e:self._stock_zoom(e,1/1.12))
        try:
            from gpu_stock_renderer import GPUStockRenderer
            self.stock_gpu=GPUStockRenderer(self.stock_display_host,width=600,height=400,on_status=self._gpu_renderer_status)
            self.stock_render_mode="GPU_PENDING"
            self.stock_gpu.pack(fill="both",expand=True)
            self.stock_renderer_name=""
            if not compact:
                self.stock_renderer_label=ttk.Label(bar,text="◌ GPU INICIANDO…",style="SimMuted.TLabel")
                self.stock_renderer_label.pack(side="right",padx=(8,3))
                self.stock_render_toggle=ttk.Button(bar,text="ESPERANDO GPU",state="disabled",command=self._toggle_stock_renderer)
                self.stock_render_toggle.pack(side="right",padx=4)
        except Exception as gpu_exc:
            self.stock_render_mode="CPU"
            self.stock_canvas.pack(fill="both",expand=True)
            if not compact:
                self.stock_renderer_label=ttk.Label(bar,text="● CPU ACTIVA",style="SimMuted.TLabel")
                self.stock_renderer_label.pack(side="right",padx=(8,3))
                self.stock_render_toggle=ttk.Button(bar,text="GPU NO DISPONIBLE",state="disabled")
                self.stock_render_toggle.pack(side="right",padx=4)
            self.stock_status.set("Render CPU (GPU opcional no disponible): "+str(gpu_exc)[:110])
        nav=ttk.Frame(self.stock_tab,padding=(8,4),style="Sim.TFrame");nav.pack(fill="x")
        self.stock_scale=tk.Scale(nav,from_=0,to=1,orient="horizontal",showvalue=False,resolution=1,
                                  command=self._stock_scale_changed,background="#111923",foreground="#E8EFF7",
                                  troughcolor="#40566C",highlightthickness=0,bd=0)
        self.stock_scale.pack(fill="x",expand=True)
        ttk.Label(self.stock_tab,textvariable=self.stock_status,style="SimMuted.TLabel",padding=(9,4)).pack(fill="x")

    def compute_stock(self, quality_override=None):
        # If the user has already requested playback, retain that intent even
        # when a calculation is currently running.
        if self.sim_thread and self.sim_thread.is_alive():
            return
        self.stock_compute_btn.configure(state="disabled")
        if hasattr(self, "stock_play_btn"):
            self.stock_play_btn.configure(state="disabled", text=("Calc." if self.embedded else "CALCULANDO…"))
        self.stock_status.set("Calculando envolvente geométrica de la V-bit y retirada de material…")
        settings=dict(self.tool)
        from vbit_tool_model import normalise_vbit_settings
        try:
            normalise_vbit_settings(settings)
        except ValueError as exc:
            self.stock_compute_btn.configure(state="normal")
            if hasattr(self, "stock_play_btn"):
                self.stock_play_btn.configure(state="normal", text=("▶ Sim" if self.embedded else "▶ SIMULAR MECANIZADO"))
            self.stock_status.set("Herramienta V-bit incompleta: " + str(exc))
            self.messagebox.showerror("Geometría de herramienta", str(exc), parent=self.win)
            self._auto_play_when_ready=False
            return
        quality_profiles={
            "Rápida": (0.80, 320_000, 24),
            "Normal": (0.40, 1_000_000, 36),
            "Alta": (0.20, 2_500_000, 48),
            "Ultra": (0.10, 6_500_000, 48),
        }
        quality = str(quality_override or self.stock_quality.get())
        self.stock_quality_used=quality
        grid_step,max_cells,frame_count=quality_profiles.get(quality,quality_profiles["Alta"])
        # Snapshot mutable UI state before starting the worker. A newly opened
        # document or edited stock definition must never leak into an in-flight
        # calculation for the previous NC file.
        moves_snapshot = list(self.program.moves)
        blank_snapshot = dict(self.stock_blank) if self.stock_blank else None
        def worker():
            try:
                result=simulate_stock_removal(moves_snapshot,
                    tool_type=settings.get("tool_type","V-bit"),
                    diameter=float(settings["diameter"]),
                    angle=float(settings["angle"]),
                    tip_diameter=float(settings["tip_diameter"]),
                    tool_cut_length=float(settings["cut_length"]),
                    grid_step=grid_step, max_cells=max_cells, frame_count=frame_count,
                    stock_size=((blank_snapshot or {}).get("size_x"), (blank_snapshot or {}).get("size_y")) if blank_snapshot else None,
                    stock_center=((blank_snapshot or {}).get("center_x",0.0), (blank_snapshot or {}).get("center_y",0.0)),
                    stock_thickness=(blank_snapshot or {}).get("thickness"),
                    progress=lambda v:self.sim_queue.put(("progress",v)))
                self.sim_queue.put(("done",result))
            except Exception as exc:self.sim_queue.put(("error",str(exc)))
        self.sim_thread=self.threading.Thread(target=worker,daemon=True);self.sim_thread.start()
        self._poll_sim_queue()

    def _poll_sim_queue(self):
        if self._closed:return
        try:
            while True:
                kind,value=self.sim_queue.get_nowait()
                if kind=="progress":self.stock_status.set(f"Calculando material… {value*100:.0f}%")
                elif kind=="done":
                    self.stock_result=value
                    self.stock_frame_times=frame_elapsed_seconds(value.moves,value.frame_move_indices)
                    self.stock_move_times=move_timeline_seconds(value.moves)
                    self.stock_total_time=float(self.stock_move_times[-1]) if len(self.stock_move_times) else 0.0
                    # After calculation, show the completed relief. Playback explicitly
                    # rewinds to the untouched stock before the first tick.
                    self.stock_frame,self.stock_play_time,self.stock_play_state=create_stock_final_display_state(value)
                    self.stock_play_last_tick=None;self.stock_play_tool_position=None
                    self.stock_play_surface=self.stock_play_state.surface
                    self.stock_display_final=True
                    self.stock_scale.configure(to=max(1,len(value.frames)-1));self._set_stock_slider(self.stock_frame)
                    self.stock_compute_btn.configure(state="normal")
                    if hasattr(self, "stock_play_btn"):
                        self.stock_play_btn.configure(state="normal", text=("▶ Sim" if self.embedded else "▶ SIMULAR MECANIZADO"))
                    self.stock_result_btn.configure(state="normal")
                    warning_list=list(value.warnings)+list(self.program.warnings)
                    warning=("  ·  "+" ".join(warning_list)) if warning_list else ""
                    memory_mb=(value.surface.nbytes + sum(f.nbytes for f in value.frames))/1024/1024
                    quality_label=getattr(self,"stock_quality_used",self.stock_quality.get())
                    self.stock_status.set(f"Simulación {quality_label} · {value.grid_shape[1]}×{value.grid_shape[0]} muestras · paso {value.step:.3f} mm · profundidad final {abs(value.minimum_z):.3f} mm · volumen retirado {value.removed_volume_mm3:.1f} mm³ · {len(value.frames)} estados · memoria aprox. {memory_mb:.0f} MB\n{self.metadata_status}{warning}")
                    self.stock_volume_var.set(f"{value.removed_volume_mm3:.1f} mm³\n{value.removed_cells:,} celdas retiradas")
                    thickness_estimated = (not self.stock_blank or not self.stock_blank.get("thickness_known", False))
                    thickness_note = " · espesor estimado" if thickness_estimated else ""
                    self.stock_resolution_var.set(f"Bruto {value.width:.1f} × {value.height:.1f} × {value.stock_thickness_mm:.1f} mm{thickness_note}\nMalla {value.grid_shape[1]} × {value.grid_shape[0]} · paso {value.step:.3f} mm")
                    self.stock_tool_var.set(f"V-bit {value.tool_angle:g}°\nØ máx. {value.tool_diameter:g} mm · punta Ø{value.tool_tip_diameter:g} mm\nCono {value.tool_max_depth:.3f} mm · corte axial {value.tool_cut_length:g} mm")
                    self._update_stock_hud(None)
                    if self._auto_play_when_ready:
                        self._auto_play_when_ready=False
                        # Start on the very next Tk idle cycle. This is one
                        # button action: calculate -> rewind -> playback.
                        self.win.after_idle(self._start_stock_playback)
                    elif self._auto_play_path_when_ready:
                        self._auto_play_path_when_ready=False
                        self.win.after_idle(self.play_path)
                    else:
                        self._render_stock(full=True)
                elif kind=="error":
                    self._auto_play_when_ready=False;self._auto_play_path_when_ready=False
                    self.stock_compute_btn.configure(state="normal")
                    if hasattr(self, "stock_play_btn"):
                        self.stock_play_btn.configure(state="normal", text=("▶ Sim" if self.embedded else "▶ SIMULAR MECANIZADO"))
                    self.stock_status.set("No se pudo simular el material: "+value)
                    self.messagebox.showerror("Simulación 3D",value,parent=self.win)
        except self.queue.Empty:pass
        if self.sim_thread and self.sim_thread.is_alive():self.win.after(80,self._poll_sim_queue)

    def _gpu_renderer_status(self, message):
        """Reflect only confirmed OpenGL state; never label a pending context as active."""
        msg = str(message)
        if hasattr(self, "stock_status"):
            self.stock_status.set(msg)
        if msg.startswith("Render GPU:"):
            self.stock_renderer_name = msg.partition(":")[2].strip()
            if self.stock_renderer_preference == "CPU":
                # Respect the last user choice while keeping GPU available for manual activation.
                if self.stock_gpu is not None:
                    self.stock_gpu.pack_forget()
                if hasattr(self, "stock_canvas"):
                    self.stock_canvas.pack(fill="both", expand=True)
                self.stock_render_mode = "CPU"
            else:
                self.stock_render_mode = "GPU"
            self._update_stock_renderer_controls()
            if self.stock_result is not None:
                self._render_stock(full=True)
            return
        if msg.startswith("Error OpenGL:") or msg.startswith("OpenGL inicialización fallida"):
            if self.stock_gpu is not None:
                self.stock_gpu._ready=False
                try:self.stock_gpu.pack_forget()
                except Exception:pass
            if hasattr(self, "stock_canvas"):
                self.stock_canvas.pack(fill="both",expand=True)
            self.stock_render_mode = "CPU"
            self.stock_renderer_name = ""
            self._save_stock_renderer_preference("CPU")
            self._update_stock_renderer_controls()

    def _update_stock_renderer_controls(self):
        if not hasattr(self, "stock_render_toggle"):
            return
        if self.stock_render_mode == "GPU":
            renderer = (self.stock_renderer_name or "OpenGL")[:30]
            self.stock_renderer_label.configure(text="● GPU ACTIVA · " + renderer)
            self.stock_render_toggle.configure(text="Usar CPU",state="normal")
        elif self.stock_render_mode == "GPU_PENDING":
            self.stock_renderer_label.configure(text="◌ GPU INICIANDO…")
            self.stock_render_toggle.configure(text="Esperando GPU",state="disabled")
        else:
            self.stock_renderer_label.configure(text="● CPU ACTIVA")
            if self.stock_gpu is None:
                self.stock_render_toggle.configure(text="GPU no disponible",state="disabled")
            else:
                self.stock_render_toggle.configure(text="Reintentar GPU" if not getattr(self.stock_gpu,"_ready",False) else "Activar GPU",state="normal")

    def _recreate_gpu_renderer(self):
        """Recreate a failed OpenGL widget so retry does not reuse a dead context."""
        try:
            if self.stock_gpu is not None:
                try:self.stock_gpu.destroy()
                except Exception:pass
            from gpu_stock_renderer import GPUStockRenderer
            self.stock_gpu=GPUStockRenderer(self.stock_display_host,width=600,height=400,on_status=self._gpu_renderer_status)
            self.stock_render_mode="GPU_PENDING"
            self.stock_gpu.pack(fill="both",expand=True)
            self.stock_canvas.pack_forget()
            self._update_stock_renderer_controls()
        except Exception as exc:
            self.stock_gpu=None
            self.stock_render_mode="CPU"
            self._save_stock_renderer_preference("CPU")
            self.stock_canvas.pack(fill="both",expand=True)
            self.stock_status.set("No se pudo reactivar OpenGL: "+str(exc)[:150])
            self._update_stock_renderer_controls()

    def _toggle_stock_renderer(self):
        if self.stock_render_mode == "GPU_PENDING":
            return
        if self.stock_render_mode == "GPU":
            if self.stock_gpu is not None:
                self.stock_gpu.pack_forget()
            self.stock_canvas.pack(fill="both",expand=True)
            self.stock_render_mode="CPU"
            self._save_stock_renderer_preference("CPU")
        elif self.stock_gpu is not None and getattr(self.stock_gpu,"_ready",False):
            self.stock_canvas.pack_forget()
            self.stock_gpu.pack(fill="both",expand=True)
            self.stock_render_mode="GPU"
            self._save_stock_renderer_preference("GPU")
        else:
            self._save_stock_renderer_preference("GPU")
            self._recreate_gpu_renderer()
            return
        self._update_stock_renderer_controls()
        if self.stock_result is not None:self._render_stock(full=True)

    def _clear_stock(self):
        self.stock_play_surface=None
        self.stock_play_state=None
        self.stock_play_tool_position=None
        if self.stock_gpu is not None and self.stock_render_mode=="GPU":
            self.stock_gpu.result=None;self.stock_gpu._vertices=None;self.stock_gpu.redraw()
        if hasattr(self, "stock_canvas"):
            self.stock_canvas.delete("all")
            self.stock_canvas.create_text(24, 24, anchor="nw", fill="#AFC0D0",
                text="Carga un G-code y calcula la retirada de material para ver el bloque 3D.",
                font=("Segoe UI", 11))

    def _schedule_stock_render(self, full=False):
        if self._closed or self.stock_result is None:return
        pending=getattr(self,"_stock_render_after",None)
        if pending:
            if not full:
                # One pending draw is enough: it will render the newest state.
                return
            try:self.win.after_cancel(pending)
            except Exception:pass
        playing=self.stock_playing or self.path_playing
        # The CPU renderer deliberately uses a smaller, predictable display
        # mesh during animation; full-resolution stock physics is unaffected.
        delay=(42 if self.stock_render_mode=="GPU" else 52) if playing and not full else (55 if not full else 5)
        def perform_render():
            self._stock_render_after=None
            self._render_stock(fast_preview=not full)
        self._stock_render_after=self.win.after(delay, perform_render)

    def _render_stock(self, fast_preview=False, full=False):
        if self._closed or self.stock_result is None:return
        move_idx=self.stock_result.frame_move_indices[min(self.stock_frame,len(self.stock_result.frame_move_indices)-1)]
        tool_pos=None if self.stock_display_final else self.stock_play_tool_position
        if not self.stock_display_final and tool_pos is None and 0<=move_idx<len(self.program.moves):
            candidate=self.program.moves[move_idx].end
            if candidate[2] <= 1.5:tool_pos=candidate
        if self.stock_render_mode == "GPU_PENDING":
            return
        surface_override=getattr(self,"stock_play_surface",None)
        playback=self.stock_playing or self.path_playing
        if self.stock_render_mode=="GPU" and self.stock_gpu is not None:
            try:
                settings=self.tool
                if hasattr(self.stock_gpu,"set_playback_mode"):
                    self.stock_gpu.set_playback_mode(playback, rebuild=False)
                if self.stock_gpu.result is not self.stock_result:
                    self.stock_gpu.set_result(self.stock_result,self.stock_frame,tool_pos,settings)
                if surface_override is not None:
                    self.stock_gpu.set_surface(surface_override,self.stock_frame,tool_pos,settings)
                elif self.stock_gpu.frame_index != self.stock_frame:
                    self.stock_gpu.set_frame(self.stock_frame,tool_pos,settings)
                else:
                    self.stock_gpu.set_tool_position(tool_pos,settings)
                return
            except Exception as gpu_exc:
                self.stock_status.set("OpenGL falló; se cambia automáticamente a CPU: "+str(gpu_exc)[:140])
                self.stock_gpu.pack_forget();self.stock_canvas.pack(fill="both",expand=True)
                self.stock_gpu._ready=False
                self.stock_render_mode="CPU"
                self._save_stock_renderer_preference("CPU")
                self._update_stock_renderer_controls()
                self._render_stock(full=True)
                return
        if not hasattr(self,"stock_canvas"):return
        from PIL import ImageTk
        w=max(320,self.stock_canvas.winfo_width());h=max(260,self.stock_canvas.winfo_height())
        img=render_stock_image(self.stock_result,frame_index=self.stock_frame,size=(w,h),
            azimuth=self.camera["azimuth"],elevation=self.camera["elevation"],zoom=self.camera["zoom"],
            pan=(self.camera["pan_x"],self.camera["pan_y"]),tool_position=tool_pos,
            tool_type=self.tool.get("tool_type","V-bit"),
            tool_diameter=float(self.tool.get("diameter",3.175)),
            tool_angle=float(self.tool.get("angle",90.0)),
            tool_tip_diameter=float(self.tool.get("tip_diameter",0.2)),
            tool_cut_length=float(self.tool.get("cut_length",12.0)),
            shank_diameter=float(self.tool.get("shank_diameter",self.tool.get("diameter",3.175))),
            tool_total_length=self.tool.get("total_length"),
            tool_axis_direction=int(self.tool.get("axis_direction",1)),
            mesh_limit=(78 if playback else (105 if fast_preview else 148)),
            surface_override=surface_override)
        self.stock_photo=ImageTk.PhotoImage(img)
        self.stock_canvas.delete("all");self.stock_canvas.create_image(0,0,anchor="nw",image=self.stock_photo)

    def _update_stock_hud(self, position=None, move=None):
        """Update the compact Aether HUD without touching the 3D renderer."""
        if not hasattr(self, "stock_depth_var"):
            return
        if position is None and self.stock_play_tool_position is not None:
            position = self.stock_play_tool_position
        if position is None:
            if self.stock_result is not None and self.stock_display_final:
                depth = abs(float(self.stock_result.minimum_z))
                self.stock_depth_var.set(f"{depth:.3f} mm")
                self.stock_position_var.set("Resultado final · herramienta retraída")
                self.stock_move_var.set("MATERIAL COMPLETADO")
            else:
                self.stock_depth_var.set("0.000 mm")
                self.stock_position_var.set("X —     Y —     Z —")
                self.stock_move_var.set("ESPERANDO MOVIMIENTO")
            return
        try:
            x, y, z = (float(v) for v in position)
            if move is not None:
                self._notify_source_line(move.source_line)
            sign = int(self.stock_result.depth_sign) if self.stock_result is not None else -1
            depth = max(0.0, sign*z)
            self.stock_depth_var.set(f"{depth:.3f} mm")
            self.stock_position_var.set(f"X {x:.3f}   Y {y:.3f}\nZ {z:.3f}")
            if move is None:
                idx, _progress, _pos = position_at_time(self.program.moves, self.stock_move_times, self.stock_play_time)
                move = self.program.moves[idx] if idx is not None else None
            if move is None:
                label = "SIN MOVIMIENTO"
            elif move.code == 4:
                label = f"G4 · PAUSA {move.dwell_seconds:.3f} s"
            elif move.code == 0:
                label = "G0 · MOVIMIENTO RÁPIDO"
            elif move.cutting:
                label = "G1 · CORTE V-BIT"
            else:
                label = "G1 · AVANCE / TRANSICIÓN"
            self.stock_move_var.set(label)
        except (TypeError, ValueError, AttributeError):
            self.stock_depth_var.set("—")
            self.stock_position_var.set("Coordenadas no disponibles")

    def _set_stock_slider(self,index):
        self._stock_slider_internal=True
        try:self.stock_scale.set(index)
        finally:self._stock_slider_internal=False

    def _stock_scale_changed(self,value):
        if self.stock_result is None or self._stock_slider_internal:return
        requested=max(0,min(len(self.stock_result.frames)-1,int(float(value))))
        # Tk.Scale may deliver its command callback after .set() has returned.
        # Ignore that delayed callback when it merely reports the frame already
        # selected by the program; otherwise it can stop the just-started player.
        if requested == self.stock_frame:
            return
        self.stop_stock();self.stop_path();self._discard_stock_playback_worker()
        self.stock_frame=requested
        if hasattr(self,"stock_frame_times") and len(self.stock_frame_times)>self.stock_frame:
            self.stock_play_time=float(self.stock_frame_times[self.stock_frame])
        self.stock_play_state=restore_stock_playback_state(
            self.stock_result,self.stock_frame,self.stock_play_time)
        self.stock_play_surface=self.stock_play_state.surface
        self.stock_display_final=(self.stock_frame==len(self.stock_result.frames)-1)
        self._sync_playback_position(self.stock_play_time,render=False)
        if self.stock_display_final:self.stock_play_tool_position=None
        self._schedule_stock_render(full=True)

    def seek_stock(self,index):
        if self.stock_result is None:return
        self.stop_stock();self.stop_path();self._discard_stock_playback_worker()
        self.stock_frame=max(0,min(len(self.stock_result.frames)-1,int(index)))
        if hasattr(self,"stock_frame_times") and len(self.stock_frame_times)>self.stock_frame:
            self.stock_play_time=float(self.stock_frame_times[self.stock_frame])
        self.stock_play_state=restore_stock_playback_state(
            self.stock_result,self.stock_frame,self.stock_play_time)
        self.stock_play_surface=self.stock_play_state.surface
        self._set_stock_slider(self.stock_frame)
        self.stock_display_final=(self.stock_frame==len(self.stock_result.frames)-1)
        self._sync_playback_position(self.stock_play_time,render=False)
        if self.stock_display_final:self.stock_play_tool_position=None
        self._schedule_stock_render(full=True)

    def _show_stock_result(self):
        if self.stock_result is not None:self.seek_stock(len(self.stock_result.frames)-1)

    def _discard_stock_playback_worker(self):
        worker=getattr(self,"stock_playback_worker",None)
        self.stock_playback_worker=None
        if worker is not None:
            worker.close(wait=False)
        pending=getattr(self,"stock_worker_poll_after",None)
        if pending:
            try:self.win.after_cancel(pending)
            except Exception:pass
        self.stock_worker_poll_after=None

    def _ensure_stock_playback_worker(self, start_elapsed=None):
        if self.stock_result is None:return None
        worker=getattr(self,"stock_playback_worker",None)
        if worker is None or worker.result is not self.stock_result:
            if worker is not None:worker.close(wait=False)
            start=self.stock_play_time if start_elapsed is None else float(start_elapsed)
            self.stock_playback_worker=StockPlaybackWorker(
                self.stock_result,self.stock_move_times,self.stock_frame_times,start)
            worker=self.stock_playback_worker
        return worker

    def _queue_stock_playback(self, elapsed, *, render=True):
        """Non-blocking UI path: advance the cutter on the playback worker."""
        if self.stock_result is None:return
        t=min(self.stock_total_time,max(0.0,float(elapsed)))
        self.stock_play_time=t
        worker=self._ensure_stock_playback_worker(t if self.stock_playback_worker is None else None)
        if worker is not None:worker.request(t)
        if self.stock_frame_times:
            frame=max(0,min(len(self.stock_result.frames)-1,
                bisect.bisect_right(self.stock_frame_times,t)-1))
            if frame != self.stock_frame:
                self.stock_frame=frame;self._set_stock_slider(frame)
        move_idx,progress,position=position_at_time(
            self.program.moves,self.stock_move_times,t)
        self.stock_play_tool_position=position
        self.stock_display_final=False
        current_move = self.program.moves[move_idx] if move_idx is not None else None
        self._update_stock_hud(position, current_move)
        if move_idx is not None:
            self.current_index=move_idx
            try:self._set_path_scale_silent(move_idx)
            except Exception:pass
            if self._path_tab_visible() and not getattr(self,"path_playing",False):
                try:self._update_path_playhead(self.program.moves[move_idx],progress)
                except Exception:pass
        self._consume_stock_worker_update(render=render)
        self._schedule_stock_worker_poll()

    def _consume_stock_worker_update(self, *, render=True):
        worker=getattr(self,"stock_playback_worker",None)
        if worker is None:return False
        update=worker.take_latest()
        if update is None:return False
        elapsed,surface,_position,done=update
        self.stock_play_surface=surface
        self.stock_worker_elapsed=elapsed
        if done:
            self.stock_worker_done=True
            if not self.stock_playing and not self.path_playing:
                self.stock_display_final=True
                self.stock_play_tool_position=None
        if render and self._stock_tab_visible():
            self._schedule_stock_render(full=False)
        return True

    def _schedule_stock_worker_poll(self):
        if self._closed or self.stock_worker_poll_after is not None:return
        self.stock_worker_poll_after=self.win.after(35,self._poll_stock_worker)

    def _poll_stock_worker(self):
        self.stock_worker_poll_after=None
        if self._closed:return
        changed=self._consume_stock_worker_update(render=True)
        worker=getattr(self,"stock_playback_worker",None)
        if worker is not None and (worker.is_busy or self.stock_playing or self.path_playing):
            self._schedule_stock_worker_poll()

    def _sync_playback_position(self, elapsed, *, render=True):
        """Synchronize material snapshots and cutter position to one G-code clock."""
        if self.stock_result is None:return
        self.stock_play_time=max(0.0,min(float(self.stock_total_time),float(elapsed)))
        frame_times=getattr(self,"stock_frame_times",[])
        if frame_times:
            self.stock_frame=max(0,min(len(self.stock_result.frames)-1,
                bisect.bisect_right(frame_times,self.stock_play_time)-1))
            self._set_stock_slider(self.stock_frame)
        if self.stock_play_state is None:
            self.stock_play_state=create_stock_playback_state(self.stock_result)
        self.stock_play_state,position=advance_stock_playback(
            self.stock_result,self.stock_play_state,self.stock_play_time,
            timeline=self.stock_move_times,frame_times=frame_times)
        self.stock_play_surface=self.stock_play_state.surface
        playback_active=getattr(self,"stock_playing",False) or getattr(self,"path_playing",False)
        self.stock_display_final=(self.stock_play_time >= self.stock_total_time-1e-9 and not playback_active)
        self.stock_play_tool_position=None if self.stock_display_final else position
        move_idx,progress,_position=position_at_time(
            self.program.moves,self.stock_move_times,self.stock_play_time)
        if move_idx is not None:
            self.current_index=move_idx
            try:self._set_path_scale_silent(move_idx)
            except Exception:pass
            # During path playback _tick_path updates this marker itself. During
            # stock playback, update it only when the path tab is actually visible;
            # hidden OpenGL widgets should not redraw in the background.
            if self._path_tab_visible() and not getattr(self, "path_playing", False):
                try:self._update_path_playhead(self.program.moves[move_idx],progress)
                except Exception:pass
        if render and self._stock_tab_visible():
            self._schedule_stock_render(full=False)

    def _start_stock_playback(self):
        """Start/resume playback after the stock solver is ready."""
        if self._closed or self.stock_result is None or self.stock_playing:
            return
        self.stop_path()
        if self.stock_play_time >= self.stock_total_time-1e-9 or self.stock_display_final:
            self.stock_play_time=0.0
            self.stock_frame=0
            self.stock_play_tool_position=None
            self.stock_play_surface=np.asarray(self.stock_result.frames[0],dtype=np.float16).copy()
            self.stock_play_state=create_stock_playback_state(self.stock_result)
            self.stock_display_final=False
            self._set_stock_slider(0)
            self._discard_stock_playback_worker()
        self.stock_worker_done=False
        self._ensure_stock_playback_worker(self.stock_play_time)
        self.stock_playing=True
        self.stock_play_last_tick=time.monotonic()
        self._queue_stock_playback(self.stock_play_time,render=True)
        self._tick_stock()

    def play_stock(self):
        if self.stock_result is None:
            # Latch the user's intent before starting the background solver.
            self._auto_play_when_ready=True
            if self.sim_thread and self.sim_thread.is_alive():
                self.stock_status.set("Cálculo en curso · la reproducción comenzará automáticamente al terminar…")
                return
            self.compute_stock()
            return
        self._start_stock_playback()

    def stop_stock(self):
        was_playing=self.stock_playing
        self.stock_playing=False
        self.stock_play_last_tick=None
        worker=getattr(self,"stock_playback_worker",None)
        if worker is not None:
            worker.request(self.stock_play_time,force_publish=True)
            self._schedule_stock_worker_poll()
        if self.stock_after:
            try:self.win.after_cancel(self.stock_after)
            except Exception:pass
            self.stock_after=None
        if was_playing and self.stock_result is not None and self._stock_tab_visible():
            self._schedule_stock_render(full=True)

    def _tick_stock(self):
        if not self.stock_playing or self._closed:return
        now=time.monotonic()
        if self.stock_play_last_tick is None:self.stock_play_last_tick=now
        delta=max(0.0,now-self.stock_play_last_tick)
        self.stock_play_last_tick=now
        target=min(self.stock_total_time,self.stock_play_time+delta*max(0.1,float(self.speed_var.get())))
        self._queue_stock_playback(target,render=False)
        if target >= self.stock_total_time-1e-9:
            worker=getattr(self,"stock_playback_worker",None)
            if worker is not None and worker.is_done:
                self._consume_stock_worker_update(render=False)
                self.stock_display_final=True
                self.stock_play_tool_position=None
                self._update_stock_hud(None)
                self.stop_stock()
                self._schedule_stock_render(full=True)
                return
        # The playback clock remains responsive. Cutter-envelope calculations
        # and heightfield snapshots are handled by StockPlaybackWorker.
        self.stock_after=self.win.after(16,self._tick_stock)

    def _stock_rotate_start(self,event):self.stock_drag=("rotate",event.x,event.y,self.camera["azimuth"],self.camera["elevation"])
    def _stock_pan_start(self,event):self.stock_drag=("pan",event.x,event.y,self.camera["pan_x"],self.camera["pan_y"])
    def _stock_rotate_move(self,event):
        if not self.stock_drag or self.stock_drag[0]!="rotate":return
        _,x,y,az,el=self.stock_drag;self.camera["azimuth"]=az+(event.x-x)*0.55
        self.camera["elevation"]=min(82,max(8,el-(event.y-y)*0.4));self._schedule_stock_render()
    def _stock_pan_move(self,event):
        if not self.stock_drag or self.stock_drag[0]!="pan":return
        _,x,y,px,py=self.stock_drag;self.camera["pan_x"]=px+event.x-x;self.camera["pan_y"]=py+event.y-y;self._schedule_stock_render()
    def _stock_zoom(self,event,factor=None):
        factor=factor or (1.12 if getattr(event,"delta",0)>0 else 1/1.12)
        self.camera["zoom"]=max(0.25,min(4.0,self.camera["zoom"]*factor));self._schedule_stock_render(full=True);return "break"
    def _reset_stock_camera(self):
        self.camera.update({"azimuth":42.0,"elevation":28.0,"zoom":1.0,"pan_x":0.0,"pan_y":0.0})
        if self.stock_gpu is not None and self.stock_render_mode=="GPU":self.stock_gpu.reset_camera()
        self._schedule_stock_render(full=True)

    def close(self):
        self._closed=True;self.stop_path();self.stop_stock();self._discard_stock_playback_worker()
        try:self.win.destroy()
        except Exception:pass
