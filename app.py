from __future__ import annotations

import base64
import io
import time
import math
import os
import sys
import tempfile
import secrets
import zlib
from threading import BoundedSemaphore
import numpy as np
from PIL import Image, ImageOps
from pathlib import Path
from typing import Any
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

APP_ENV = os.getenv("APP_ENV", "development").lower()
if APP_ENV == "production":
    if len(os.getenv("SECRET_KEY", "")) < 32:
        raise RuntimeError("En producción debes definir SECRET_KEY con al menos 32 caracteres aleatorios.")
    if os.getenv("COOKIE_SECURE", "0").lower() not in {"1", "true", "yes"}:
        raise RuntimeError("En producción debes definir COOKIE_SECURE=true para proteger las cookies de sesión.")
    database_url = os.getenv("DATABASE_URL", "").lower()
    if not database_url.startswith(("postgresql://", "postgresql+psycopg://")):
        raise RuntimeError("En producción debes configurar DATABASE_URL con PostgreSQL. SQLite queda reservado al uso local.")

from accounts import router as accounts_router, init_db, current_user, record_usage, validate_csrf_cookie, User

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
sys.path.insert(0, str(ROOT / "engine"))
import lr_engine as E
import zdepth_v6 as Z
import gcode_simulator as GS
import nc_analysis as NA
from nc_time import estimate_time_breakdown, normalise_axis_max_rates

MAX_UPLOAD = 25 * 1024 * 1024
MAX_VCARVE_PREVIEW_CELLS = 2_500_000
MAX_IMAGE_PIXELS = 64_000_000  # Same limit as images stored in projects.
MAX_NC_CHARS = 15_000_000
MAX_INTERACTIVE_MOVES = 250_000
CAM_SEMAPHORE = BoundedSemaphore(int(os.getenv("MAX_PARALLEL_CAM", "2")))

@asynccontextmanager
async def lifespan(application):
    init_db()
    yield


app = FastAPI(title="LogoRaster Web", version="3.1.0", docs_url=None if APP_ENV == "production" else "/api/docs",
              redoc_url=None if APP_ENV == "production" else "/api/redoc", lifespan=lifespan)
app.include_router(accounts_router)


@app.middleware("http")
async def csrf_guard(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if request.url.path not in {"/api/auth/login", "/api/auth/register", "/api/auth/setup", "/api/auth/guest"}:
            cookie_token = request.cookies.get("lr_csrf", "")
            header_token = request.headers.get("x-csrf-token", "")
            session_token = request.cookies.get("lr_session", "")
            if (not cookie_token or not header_token or not secrets.compare_digest(cookie_token, header_token)
                    # Database lookup: keep it off the event loop.
                    or not await run_in_threadpool(validate_csrf_cookie, session_token, cookie_token)):
                return JSONResponse({"detail": "Validación CSRF fallida. Recarga la página e inténtalo de nuevo."}, status_code=403)
    return await call_next(request)


# Same policy as the Caddyfile: Render serves the app without that proxy.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; "
    "frame-ancestors 'none'; form-action 'self'"
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if request.url.path not in {"/api/docs", "/api/redoc"}:  # Swagger loads its UI from a CDN.
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    return response


USAGE_ROUTES = {
    ("POST", "/api/vcarve"): "vcarve",
    ("POST", "/api/zdepth"): "zdepth",
    ("POST", "/api/nc/stock"): "stock",
    ("POST", "/api/auth/guest"): "visit_guest",
    ("POST", "/api/auth/login"): "visit_registered",
    ("POST", "/api/auth/register"): "visit_registered",
    ("GET", "/api/auth/me"): "visit",
}


@app.middleware("http")
async def count_usage(request: Request, call_next):
    """Keep anonymous daily totals: only which feature ran, its result and duration."""
    event = USAGE_ROUTES.get((request.method, request.url.path))
    if event is None:
        return await call_next(request)
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        if event == "visit":  # A browser that comes back with its session still open.
            role = getattr(request.state, "user_role", None)
            event = "visit_guest" if role == "guest" else "visit_registered"
        is_visit = event.startswith("visit_")
        # Rejected sessions and mistyped passwords are not application errors.
        if status < 400:
            elapsed = 0 if is_visit else int((time.perf_counter() - started) * 1000)
            await run_in_threadpool(record_usage, event, 1, 0, elapsed)
        elif not is_visit and status not in (401, 403):
            await run_in_threadpool(record_usage, event, 0, 1)


app.mount("/assets", StaticFiles(directory=WEB), name="assets")


def _encode_stock_playback_frames(frames) -> bytes:
    """Compress float16 stock checkpoints incrementally.

    Avoid stacking every float32 frame into one large array and then creating
    a second full-size float16 copy. Each frame is converted and fed to the
    same zlib stream independently, keeping temporary conversion memory to a
    single checkpoint while preserving the browser's zlib-float16-le format.
    """
    compressor = zlib.compressobj(level=3)
    compressed = bytearray()
    for frame in frames:
        frame16 = np.asarray(frame, dtype="<f2")
        compressed.extend(compressor.compress(frame16.tobytes(order="C")))
    compressed.extend(compressor.flush())
    return bytes(compressed)


def _store_image(path: Path, data: bytes) -> None:
    """Write an upload to disk after checking its real pixel size.

    A small, highly compressed file can expand to gigabytes when decoded. Only
    the header is read here, before any pixel memory is allocated.
    """
    try:
        with Image.open(io.BytesIO(data)) as image:
            pixels = image.width * image.height
    except Image.DecompressionBombError:
        pixels = MAX_IMAGE_PIXELS + 1
    except (OSError, ValueError, SyntaxError) as exc:
        raise HTTPException(400, "El archivo no es una imagen válida o está dañado.") from exc
    if pixels > MAX_IMAGE_PIXELS:
        raise HTTPException(413, "La imagen supera el límite de 64 megapíxeles. Reduce su resolución y vuelve a intentarlo.")
    path.write_bytes(data)


def _image_b64(image) -> str:
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")



def _residual_mask_preview(machinable_mask: np.ndarray | None,
                           too_narrow_mask: np.ndarray | None) -> str | None:
    """Encode safe-cleanup candidates and too-narrow components in one overlay."""
    if machinable_mask is None and too_narrow_mask is None:
        return None
    shape = np.asarray(
        machinable_mask if machinable_mask is not None else too_narrow_mask,
        dtype=bool,
    ).shape
    machinable = (np.asarray(machinable_mask, dtype=bool)
                  if machinable_mask is not None else np.zeros(shape, dtype=bool))
    too_narrow = (np.asarray(too_narrow_mask, dtype=bool)
                  if too_narrow_mask is not None else np.zeros(shape, dtype=bool))
    if machinable.shape != too_narrow.shape or np.any(machinable & too_narrow):
        raise ValueError("Las capas residuales deben ser del mismo tamaño y no solaparse.")
    rgba = np.zeros((*shape, 4), dtype=np.uint8)
    rgba[machinable] = (245, 72, 58, 118)
    rgba[too_narrow] = (242, 170, 54, 150)
    return _image_b64(Image.fromarray(rgba, mode="RGBA"))

def _mask_crop_bounds(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    """Use the shared V-Carve engine helper for preview crop alignment."""
    return E._mask_crop_bounds(mask)


def _vcarve_aligned_color_preview(input_path: str, width: int, height: int,
                                threshold: int, invert: bool, crop: bool,
                                keep_ratio: bool) -> Image.Image:
    """Color preview fitted exactly like the V-Carve mask in the physical XY frame.

    This is important when automatic crop changes the source aspect ratio: NC
    coordinates always span the complete stock frame, including any white bands.
    """
    with Image.open(input_path) as opened:
        oriented = ImageOps.exif_transpose(opened)
        if oriented.mode in ("RGBA", "LA") or "transparency" in oriented.info:
            rgba = oriented.convert("RGBA")
            background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            color = Image.alpha_composite(background, rgba).convert("RGB")
        else:
            color = oriented.convert("RGB")
        gray = E.load_gray(input_path)
        if crop:
            source_mask = np.asarray(gray, dtype=np.uint8) < int(threshold)
            if invert:
                source_mask = ~source_mask
            bounds = _mask_crop_bounds(source_mask)
            if bounds is not None:
                color = color.crop(bounds)
    width, height = max(1, int(width)), max(1, int(height))
    if keep_ratio:
        scale = min(width / color.width, height / color.height)
        new_width = min(width, max(1, round(color.width * scale)))
        new_height = min(height, max(1, round(color.height * scale)))
        fitted = color.resize((new_width, new_height), Image.Resampling.BOX)
        output = Image.new("RGB", (width, height), (255, 255, 255))
        output.paste(fitted, ((width - new_width) // 2, (height - new_height) // 2))
        return output
    return color.resize((width, height), Image.Resampling.BOX)


def _as_float(value: Any, name: str, minimum: float | None = None,
              maximum: float | None = None) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise HTTPException(400, f"{name}: valor no numérico.")
    if not math.isfinite(result):
        raise HTTPException(400, f"{name}: debe ser finito.")
    if minimum is not None and result < minimum:
        raise HTTPException(400, f"{name}: mínimo {minimum}.")
    if maximum is not None and result > maximum:
        raise HTTPException(400, f"{name}: máximo {maximum}.")
    return result


def _origin(fx: float, fy: float) -> tuple[float, float]:
    vals = (float(fx), float(fy))
    if any(v not in (0.0, 0.5, 1.0) for v in vals):
        raise HTTPException(400, "El origen XY debe corresponder a uno de los nueve puntos de la cuadrícula.")
    return vals


def _normalise_tool_type(value: str | None) -> str:
    raw = str(value or "VBIT").strip().lower().replace("_", "-").replace(" ", "")
    aliases = {
        "vbit": "V-bit", "v-bit": "V-bit", "v": "V-bit", "fresav": "V-bit",
        "flat": "flat", "endmill": "flat", "flat-end-mill": "flat",
        "plan": "flat", "plana": "flat", "cilindrica": "flat",
        "ball": "ball", "ballnose": "ball", "ball-nose": "ball",
        "bola": "ball", "esferica": "ball", "esférica": "ball",
    }
    try:
        return aliases[raw]
    except KeyError as exc:
        raise HTTPException(400, f"Tipo de herramienta no compatible: {value}. Usa V-bit, plana o esférica.") from exc


def _json_safe(value: Any) -> Any:
    """Convert NumPy scalar values recursively before returning API payloads."""
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _tool_meta(meta: dict[str, str] | None) -> dict[str, Any]:
    meta = meta or {}
    def num(key: str, default: float) -> float:
        try:
            v = float(meta.get(key, default))
            return v if math.isfinite(v) else default
        except (ValueError, TypeError):
            return default
    def optional_num(key: str):
        try:
            value = float(meta[key])
            return value if math.isfinite(value) and value > 0 else None
        except (KeyError, ValueError, TypeError):
            return None
    return {
        "type": _normalise_tool_type(meta.get("TOOL_TYPE", "VBIT")),
        "diameter": num("TOOL_DIAMETER", 3.175),
        "angle": num("TOOL_ANGLE", 120.0),
        "tip_diameter": num("TOOL_TIP_DIAMETER", 0.2),
        "cut_length": num("TOOL_CUT_LENGTH", 12.0),
        # Never invent shank/overall dimensions when the NC does not declare them.
        "shank_diameter": optional_num("TOOL_SHANK_DIAMETER"),
        "total_length": optional_num("TOOL_TOTAL_LENGTH"),
    }


def _normalise_machine_profile(machine_profile) -> dict[str, float]:
    """Return optional GRBL per-axis max rates, validating untrusted API input."""
    if machine_profile is None:
        return {}
    if not isinstance(machine_profile, dict):
        raise HTTPException(422, "El perfil de máquina debe ser un objeto JSON.")
    try:
        return normalise_axis_max_rates(machine_profile)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _moves_json(parsed: GS.ParsedProgram, limit: int = 250_000,
                axis_max_rates: dict[str, float] | None = None) -> list[dict[str, Any]]:
    moves = parsed.moves[:limit]
    return [{
        "index": m.index, "line": m.source_line, "code": m.code,
        "source_motion": m.source_motion,
        "start": [round(float(v), 4) for v in m.start],
        "end": [round(float(v), 4) for v in m.end],
        "feed": None if m.feed is None else float(m.feed), "feed_mode": m.feed_mode,
        "duration_seconds": float(GS.move_duration_seconds(m, axis_max_rates=axis_max_rates)),
        "cutting": bool(m.cutting), "dwell_seconds": float(m.dwell_seconds),
    } for m in moves]


def _parse_summary(text: str) -> dict[str, Any]:
    """Summarise an NC program in one pass without allocating move-sized lists.

    NC Studio can receive programs with hundreds of thousands of segments. Keep
    parsing memory proportional to the parser result itself instead of creating
    additional cut, rapid and endpoint collections just to calculate statistics.
    """
    parsed = GS.parse_gcode_text(text)
    cut_moves = rapid_moves = 0
    cut_length = rapid_length = max_depth = 0.0
    bounds_min = [float("inf"), float("inf"), float("inf")]
    bounds_max = [float("-inf"), float("-inf"), float("-inf")]

    for move in parsed.moves:
        if move.code == 0:
            rapid_moves += 1
            rapid_length += float(move.length)
        if not move.cutting:
            continue
        cut_moves += 1
        cut_length += float(move.length)
        max_depth = max(max_depth, 0.0, -min(float(move.start[2]), float(move.end[2])))
        for point in (move.start, move.end):
            for axis in range(3):
                value = float(point[axis])
                if value < bounds_min[axis]:
                    bounds_min[axis] = value
                if value > bounds_max[axis]:
                    bounds_max[axis] = value

    bounds = None
    if cut_moves:
        bounds = {
            "xmin": float(bounds_min[0]), "xmax": float(bounds_max[0]),
            "ymin": float(bounds_min[1]), "ymax": float(bounds_max[1]),
            "zmin": float(bounds_min[2]), "zmax": float(bounds_max[2]),
        }
    stats = {
        "moves": len(parsed.moves), "cut_moves": cut_moves, "rapid_moves": rapid_moves,
        "cut_length_mm": float(cut_length), "rapid_length_mm": float(rapid_length),
        "max_depth_mm": float(max_depth),
    }
    return {"parsed": parsed, "stats": stats, "bounds": bounds}


def _parse_payload(text: str, machine_profile=None) -> dict[str, Any]:
    axis_max_rates = _normalise_machine_profile(machine_profile)
    summary = _parse_summary(text)
    parsed = summary["parsed"]
    if len(parsed.moves) > MAX_INTERACTIVE_MOVES:
        raise HTTPException(413, f"La vista interactiva está limitada a {MAX_INTERACTIVE_MOVES:,} movimientos.")
    return {
        "line_count": parsed.line_count,
        "moves": _moves_json(parsed, axis_max_rates=axis_max_rates),
        "metadata": parsed.metadata or {},
        "warnings": parsed.warnings,
        "stats": summary["stats"],
        "bounds": summary["bounds"],
        "tool": _tool_meta(parsed.metadata),
        "time_breakdown": estimate_time_breakdown(parsed.moves, axis_max_rates=axis_max_rates),
        "machine_profile": {"controller": "GRBL", "axis_max_rates": axis_max_rates} if axis_max_rates else None,
    }


def _count_nc_motion_blocks(nc_text: str) -> tuple[int, int]:
    """Count G0/G1 blocks without constructing ParsedProgram move objects."""
    rapid = cut = 0
    for line in io.StringIO(nc_text):
        fields = line.lstrip().split(None, 1)
        if not fields:
            continue
        command = fields[0].upper()
        if command in {"G0", "G00"}:
            rapid += 1
        elif command in {"G1", "G01"}:
            cut += 1
    return cut, rapid


def _zdepth_response_summary(nc_text: str, result: dict[str, Any],
                             metadata: dict[str, Any]) -> dict[str, Any]:
    """Keep complete large Z-Depth NC output separate from interactive move parsing.

    The interactive move limit is a rendering safeguard, not a G-code generation
    limit. Large programs remain complete and downloadable; only their in-browser
    trajectory preview is omitted to avoid allocating hundreds of thousands of
    Python move objects plus a second JSON representation on the web service.
    """
    cut_blocks, rapid_blocks = _count_nc_motion_blocks(nc_text)
    total_blocks = cut_blocks + rapid_blocks
    if total_blocks <= MAX_INTERACTIVE_MOVES:
        return _parse_payload(nc_text)

    warning = (
        f"NC completo generado: {total_blocks:,} bloques G0/G1. "
        f"La vista interactiva está limitada a {MAX_INTERACTIVE_MOVES:,} movimientos; "
        "para proteger la memoria no se carga la trayectoria en el visor. "
        "El código NC completo está disponible para descargar y simular externamente."
    )
    time_minutes = max(0.0, float(result.get("time_minutes", 0.0)))
    stats = {
        "moves": total_blocks,
        "cut_moves": cut_blocks,
        "rapid_moves": rapid_blocks,
        "cut_length_mm": float(result.get("cut_length_mm", 0.0)),
        "rapid_length_mm": float(result.get("rapid_length_mm", 0.0)),
        "max_depth_mm": float(result.get("max_path_depth", 0.0)),
    }
    return {
        "line_count": nc_text.count(chr(10)),
        "moves": [],
        "moves_truncated": True,
        "total_move_count": total_blocks,
        "visualized_move_count": 0,
        "metadata": metadata,
        "warnings": [warning],
        "stats": stats,
        "bounds": None,
        "tool": _tool_meta(metadata),
        "time_breakdown": {
            "total_seconds": round(time_minutes * 60.0, 3),
            "total_minutes": time_minutes,
            "source": "zdepth_cam_estimate",
        },
    }


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.get("/api/health")
def health():
    return {"ok": True, "version": "3.1.0", "engine": f"LogoRaster V{E.VERSION}", "modes": ["vcarve", "zdepth", "nc"]}


@app.post("/api/vcarve/geometry")
def vcarve_geometry(
    file: UploadFile = File(...),
    threshold: int = Form(128), invert: bool = Form(False), crop: bool = Form(True),
    user: User = Depends(current_user),
):
    """Return V-Carve's effective source image and aspect after the engine's exact crop."""
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "La imagen supera el límite de 25 MB.")
    suffix = Path(file.filename or "image.png").suffix.lower() or ".png"
    with tempfile.TemporaryDirectory(prefix="logoraster-vcarve-geometry-") as temp:
        src = Path(temp) / ("input" + suffix)
        _store_image(src, data)
        try:
            with CAM_SEMAPHORE:
                original = E.load_gray(str(src))
                effective = E.effective_vcarve_image(
                    str(src), threshold=int(threshold), invert=bool(invert),
                    crop=bool(crop), gray=original,
                )
            return {
                "ok": True,
                "source_width_px": original.width,
                "source_height_px": original.height,
                "width_px": effective.width,
                "height_px": effective.height,
                "aspect": effective.width / max(1, effective.height),
                "preview_png": _image_b64(effective),
            }
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc


@app.post("/api/vcarve/preview")
def vcarve_preview(
    file: UploadFile = File(...),
    size_x_mm: float = Form(250.0), size_y_mm: float = Form(250.0),
    keep_ratio: bool = Form(True), threshold: int = Form(128), invert: bool = Form(False), crop: bool = Form(True),
    depth_mm: float = Form(1.0), step_mm: float = Form(0.6), tool_angle: float = Form(120.0),
    tool_diameter: float = Form(18.0), tool_tip_diameter: float = Form(0.2), tool_cut_length: float = Form(12.0),
    fx: float = Form(0.5), fy: float = Form(0.5),
    user: User = Depends(current_user),
):
    """Fast V-bit geometric depth preview, using the same V8.6 distance-field model as CAM."""
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "La imagen supera el límite de 25 MB.")
    suffix = Path(file.filename or "image.png").suffix.lower() or ".png"
    with tempfile.TemporaryDirectory(prefix="logoraster-vcarve-preview-") as temp:
        src = Path(temp) / ("input" + suffix)
        _store_image(src, data)
        try:
            with CAM_SEMAPHORE:
                frame = E.make_frame(float(size_x_mm), float(size_y_mm), float(step_mm), _origin(fx, fy))
                nx, ny = frame.nx, frame.ny
                if nx * ny > MAX_VCARVE_PREVIEW_CELLS:
                    raise ValueError(
                        f"Resolución {nx}×{ny} excesiva (máx. {MAX_VCARVE_PREVIEW_CELLS:,} celdas). "
                        "Aumenta el paso raster."
                    )
                _source, target = E.prepare_mask(
                    str(src), nx, ny, int(threshold), bool(invert), bool(keep_ratio), bool(crop)
                )
                geometry = E.vbit_geometry(
                    float(tool_angle), float(depth_mm), float(tool_diameter),
                    float(tool_tip_diameter), float(tool_cut_length)
                )
                depth_map = E.build_vbit_depth_map(
                    target, frame.step, float(tool_angle), float(depth_mm),
                    float(tool_tip_diameter), float(tool_diameter), float(tool_cut_length)
                )
                # Mismo análisis geométrico que el motor de CAM, antes de generar NC.
                fabricability = E.analyze_vcarve_fabricability(
                    target, depth_map, frame, float(tool_angle), float(depth_mm),
                    float(geometry["effective_depth"]), float(tool_tip_diameter),
                    float(tool_diameter)
                )
                # Blanco = Z0 / sin mecanizar; negro = profundidad máxima segura.
                gray = E.depth_map_to_grayscale(depth_map, float(geometry["effective_depth"]))
                preview = Image.fromarray(gray, mode="L")
            active = depth_map[target] if target.any() else np.empty((0,), dtype=np.float32)
            return {
                "ok": True,
                "depth_preview_png": _image_b64(preview),
                "resolution": [nx, ny],
                "active_cells": int(target.sum()),
                "machined_cells": int(np.count_nonzero(depth_map >= 0.05)),
                "effective_max_depth": float(geometry["effective_depth"]),
                "deepest_depth": float(active.max()) if active.size else 0.0,
                "fabricability": fabricability,
                "tool": {
                    "angle": float(tool_angle), "diameter": float(tool_diameter),
                    "tip_diameter": float(tool_tip_diameter), "cut_length": float(tool_cut_length),
                },
            }
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc


@app.post("/api/vcarve")
def vcarve(
    file: UploadFile = File(...),
    size_x_mm: float = Form(250.0), size_y_mm: float = Form(250.0),
    keep_ratio: bool = Form(True), threshold: int = Form(128), invert: bool = Form(False), crop: bool = Form(True),
    depth_mm: float = Form(1.0), step_mm: float = Form(0.6), tool_angle: float = Form(120.0),
    tool_diameter: float = Form(18.0), tool_tip_diameter: float = Form(0.2), tool_cut_length: float = Form(12.0),
    feed_cut: float = Form(3000.0), feed_plunge: float = Form(800.0), rapid: float = Form(5000.0),
    z_safe: float = Form(10.0), z_travel: float = Form(1.0), spindle: int = Form(10000),
    fx: float = Form(0.5), fy: float = Form(0.5), planner: str = Form("islands"),
    user: User = Depends(current_user),
):
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "La imagen supera el límite de 25 MB.")
    suffix = Path(file.filename or "image.png").suffix.lower() or ".png"
    with tempfile.TemporaryDirectory(prefix="logoraster-web-") as temp:
        src = Path(temp) / ("input" + suffix)
        out = Path(temp) / "output.nc"
        _store_image(src, data)
        try:
            with CAM_SEMAPHORE:
                result = E.png_to_gcode(
                    str(src), str(out), size_mm=float(size_x_mm), size_x_mm=float(size_x_mm),
                    size_y_mm=float(size_y_mm), keep_ratio=bool(keep_ratio), threshold=int(threshold),
                    invert=bool(invert), crop=bool(crop), depth_mm=float(depth_mm), step_mm=float(step_mm),
                    tool_angle=float(tool_angle), tool_diameter=float(tool_diameter),
                    tool_tip_diameter=float(tool_tip_diameter), tool_cut_length=float(tool_cut_length),
                    feed_cut=float(feed_cut), feed_plunge=float(feed_plunge), rapid=float(rapid),
                    z_safe=float(z_safe), z_travel=float(z_travel), spindle=int(spindle),
                    origin=_origin(fx, fy), planner=str(planner),
                )
            E.embed_logoraster_metadata(out, {
                "tool_type": "V-bit", "diameter": tool_diameter, "angle": tool_angle,
                "tip_diameter": tool_tip_diameter, "cut_length": tool_cut_length,
                "shank_diameter": None, "total_length": None,
                "stock_x": size_x_mm, "stock_y": size_y_mm,
                "stock_center_x": result["frame"].center[0], "stock_center_y": result["frame"].center[1],
                "stock_depth": depth_mm, "stock_thickness": float(depth_mm) + 4.0,
                "strategy": planner,
            })
            nc_text = out.read_text(encoding="utf-8", errors="replace")
            preview = _image_b64(result["preview"])
            depth_preview = _image_b64(result["depth_preview"])
            aligned_color_preview = _vcarve_aligned_color_preview(
                str(src), result["frame"].nx, result["frame"].ny,
                int(threshold), bool(invert), bool(crop), bool(keep_ratio),
            )
            aligned_preview = _image_b64(aligned_color_preview)
            residual_preview = _residual_mask_preview(
                result.get("residual_cleanup_machinable_mask"),
                result.get("residual_cleanup_too_narrow_mask"),
            )
            moves = _parse_payload(nc_text)
            metrics = {k: result[k] for k in (
                "step", "resolution", "planner", "residual_cleanup_paths", "residual_cleanup_pixels", "residual_cleanup_skeleton_pixels", "residual_cleanup_passes", "residual_cleanup_max_rounds", "residual_cleanup_stalled", "residual_cleanup_sweep_paths", "residual_cleanup_sweep_passes", "residual_cleanup_sweep_truncated", "residual_cleanup_remaining_pixels", "residual_cleanup_machinable_pixels", "residual_cleanup_too_narrow_pixels", "residual_cleanup_machinable_components", "residual_cleanup_too_narrow_components", "rapid_moves", "chains", "pixels", "black_pixels",
                "black_percent", "runs", "lines", "cut_distance", "rapid_axis_distance", "time_minutes",
                "time_text", "time_practical_low", "time_practical_high", "effective_max_depth", "max_path_depth",
                "model_width_mm", "model_height_mm", "geometry_alerts")}
            metrics["time_breakdown"] = moves["time_breakdown"]
            return {"ok": True, "filename": Path(file.filename or "output").stem + ".nc",
                    "nc": nc_text, "preview_png": preview, "depth_preview_png": depth_preview,
                    "aligned_preview_png": aligned_preview, "residual_preview_png": residual_preview,
                    "metrics": metrics, **moves}
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc


@app.post("/api/zdepth")
def zdepth(
    file: UploadFile = File(...),
    size_x_mm: float = Form(150.0), size_y_mm: float = Form(100.0),
    resolution: int = Form(500), max_depth: float = Form(3.0), white_offset: float = Form(0.0),
    gamma: float = Form(1.0), contrast: float = Form(1.0), brightness: float = Form(0.0),
    invert: bool = Form(False), keep_ratio: bool = Form(True), crop_black: bool = Form(False),
    black_threshold: int = Form(0), exclude_black: bool = Form(False),
    black_mask_threshold: int = Form(24), step_mm: float = Form(0.5), feed_cut: float = Form(2500.0),
    feed_plunge: float = Form(700.0), rapid: float = Form(5000.0), z_safe: float = Form(10.0),
    z_travel: float = Form(1.0), spindle: int = Form(10000), tool_type: str = Form("V-bit"),
    tool_diameter: float = Form(18.0),
    tool_angle: float = Form(120.0), tool_tip_diameter: float = Form(0.2), tool_cut_length: float = Form(12.0),
    fx: float = Form(0.5), fy: float = Form(0.5),
    user: User = Depends(current_user),
):
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "La imagen supera el límite de 25 MB.")
    suffix = Path(file.filename or "heightmap.png").suffix.lower() or ".png"
    with tempfile.TemporaryDirectory(prefix="logoraster-web-z-") as temp:
        src = Path(temp) / ("input" + suffix)
        out = Path(temp) / "output.nc"
        _store_image(src, data)
        try:
            selected_tool = _normalise_tool_type(tool_type)
            with CAM_SEMAPHORE:
                result = Z.generate_zdepth_gcode(
                    str(src), str(out), size_x_mm=float(size_x_mm), size_y_mm=float(size_y_mm),
                    resolution=int(resolution), max_depth=float(max_depth), white_offset=float(white_offset),
                    gamma=float(gamma), contrast=float(contrast), brightness=float(brightness),
                    invert=bool(invert), keep_ratio=bool(keep_ratio), crop_black=bool(crop_black),
                    black_threshold=int(black_threshold), exclude_black=bool(exclude_black),
                    black_mask_threshold=int(black_mask_threshold), step_mm=float(step_mm), feed_cut=float(feed_cut),
                    feed_plunge=float(feed_plunge), rapid=float(rapid), z_safe=float(z_safe),
                    z_travel=float(z_travel), spindle=int(spindle), tool_type=selected_tool,
                    tool_diameter=float(tool_diameter), tool_angle=float(tool_angle),
                    tool_tip_diameter=float(tool_tip_diameter), tool_cut_length=float(tool_cut_length),
                    origin=_origin(fx, fy), optimize_paths=False,
                )
            center_x = -float(fx) * float(size_x_mm) + float(size_x_mm) / 2.0
            center_y = (1.0 - float(fy)) * float(size_y_mm) - float(size_y_mm) / 2.0
            metadata = {
                "TOOL_TYPE": selected_tool,
                "TOOL_DIAMETER": str(tool_diameter),
                "TOOL_ANGLE": str(tool_angle),
                "TOOL_TIP_DIAMETER": str(tool_tip_diameter),
                "TOOL_CUT_LENGTH": str(tool_cut_length),
                "STOCK_X": str(size_x_mm),
                "STOCK_Y": str(size_y_mm),
                "STOCK_CENTER_X": str(center_x),
                "STOCK_CENTER_Y": str(center_y),
                "STOCK_THICKNESS": str(float(max_depth) + 4.0),
            }
            E.embed_logoraster_metadata(out, {
                "tool_type": selected_tool, "diameter": tool_diameter, "angle": tool_angle,
                "tip_diameter": tool_tip_diameter, "cut_length": tool_cut_length,
                "shank_diameter": None, "total_length": None,
                "stock_x": size_x_mm, "stock_y": size_y_mm,
                "stock_center_x": center_x, "stock_center_y": center_y,
                "stock_depth": max_depth, "stock_thickness": float(max_depth) + 4.0,
                "strategy": "zdepth",
            })
            nc_text = out.read_text(encoding="utf-8", errors="replace")
            preview = result["mask_preview_image"] or result["gray_image"]
            summary = _zdepth_response_summary(nc_text, result, metadata)
            metrics = {k: result[k] for k in (
                "resolution", "nx", "ny", "step_x", "step_y", "time_minutes", "time_text",
                "lines", "cut_moves", "rapid_moves", "cut_length_mm", "rapid_length_mm",
                "approach_xy_length_mm", "surface_link_length_mm", "surface_link_moves",
                "retract_count", "segments", "skipped_pixels", "width_mm", "height_mm",
                "tool_radius_mm", "residual_pixels",
                "overcut_pixels", "optimized_travel_mm", "unoptimized_travel_mm", "max_path_depth",
                "excluded_pixels", "excluded_percent", "exclude_black", "black_mask_threshold",
                "linear_bottom_up", "first_line_row", "first_line_feed_mm_min")}
            metrics["time_breakdown"] = summary["time_breakdown"]
            return _json_safe({
                "ok": True, "filename": Path(file.filename or "heightmap").stem + "_zdepth.nc",
                "nc": nc_text, "preview_png": _image_b64(preview), "metrics": metrics, **summary,
            })
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc


class NCText(BaseModel):
    text: str = Field(max_length=MAX_NC_CHARS)
    machine_profile: dict[str, Any] | None = None


class StockRequest(BaseModel):
    text: str = Field(max_length=MAX_NC_CHARS)
    grid_step: float = 0.8
    stock_x: float | None = None
    stock_y: float | None = None
    stock_center_x: float | None = None
    stock_center_y: float | None = None
    stock_thickness: float | None = None
    diameter: float | None = None
    angle: float | None = None
    tip_diameter: float | None = None
    cut_length: float | None = None
    tool_type: str | None = None
    include_preview: bool = True
    machine_profile: dict[str, Any] | None = None


@app.post("/api/nc/parse")
def nc_parse(payload: NCText, user: User = Depends(current_user)):
    try:
        return {"ok": True, **_parse_payload(payload.text, payload.machine_profile)}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/nc/analyze")
def nc_analyze(payload: NCText, user: User = Depends(current_user)):
    try:
        axis_max_rates = _normalise_machine_profile(payload.machine_profile)
        analysis = NA.analyze_nc_source(payload.text)
        try:
            parsed_for_time = GS.parse_gcode_text(payload.text)
            time_breakdown = estimate_time_breakdown(
                parsed_for_time.moves, axis_max_rates=axis_max_rates
            )
        except Exception:
            # A temporal estimate must not block the educational NC diagnostics.
            time_breakdown = estimate_time_breakdown([])
            time_breakdown["basis"] = (
                "Desglose no disponible: el intérprete de trayectorias no pudo medir este programa."
            )
        return {
            "ok": True,
            "lines": [{
                "line_number": line.line_number, "source": line.source,
                "explanation": line.explanation, "state": line.state,
                "diagnostics": line.diagnostics, "position": line.position,
                "move_kind": line.move_kind, "distance_mm": line.distance_mm,
            } for line in analysis.lines],
            "diagnostics": analysis.diagnostics,
            "stats": analysis.stats,
            "time_breakdown": time_breakdown,
            "machine_profile": {"controller": "GRBL", "axis_max_rates": axis_max_rates} if axis_max_rates else None,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/nc/stock")
def nc_stock(payload: StockRequest, user: User = Depends(current_user)):
    try:
        axis_max_rates = _normalise_machine_profile(payload.machine_profile)
        parsed = GS.parse_gcode_text(payload.text)
        tool = _tool_meta(parsed.metadata)
        # Explicit request values win; otherwise the NC metadata is authoritative.
        diameter = payload.diameter or tool["diameter"]
        angle = payload.angle or tool["angle"]
        tip = payload.tip_diameter if payload.tip_diameter is not None else tool["tip_diameter"]
        cut_length = payload.cut_length or tool["cut_length"]
        tool_type = _normalise_tool_type(payload.tool_type or tool["type"])
        meta = parsed.metadata or {}
        def mfloat(key: str):
            try:
                val = float(meta[key])
                return val if math.isfinite(val) else None
            except (KeyError, ValueError, TypeError):
                return None
        stock_x = payload.stock_x or mfloat("STOCK_X")
        stock_y = payload.stock_y or mfloat("STOCK_Y")
        cx = payload.stock_center_x if payload.stock_center_x is not None else mfloat("STOCK_CENTER_X")
        cy = payload.stock_center_y if payload.stock_center_y is not None else mfloat("STOCK_CENTER_Y")
        # The blank depth is derived from the deepest actual cutting Z, with
        # exactly 4 mm of backing material. Do not trust stale STOCK_THICKNESS
        # metadata from older NC files (which used +10 mm).
        depth_sign = GS.infer_gcode_depth_sign(parsed.moves)
        depth = max((max(0.0, depth_sign*m.start[2], depth_sign*m.end[2])
                     for m in parsed.moves if m.cutting), default=1.0)
        thickness = depth + 4.0
        if stock_x and stock_y:
            stock_size = (float(stock_x), float(stock_y))
            stock_center = (float(cx or 0.0), float(cy or 0.0))
        else:
            stock_size = None
            stock_center = (0.0, 0.0)
        with CAM_SEMAPHORE:
            result = GS.simulate_stock_removal(
                parsed.moves, tool_type=tool_type, diameter=diameter, angle=angle,
                tip_diameter=tip, tool_cut_length=cut_length,
                grid_step=float(payload.grid_step), max_cells=150_000, frame_count=240,
                stock_size=stock_size, stock_center=stock_center, stock_thickness=thickness,
                axis_max_rates=axis_max_rates,
            )
        last_cut_move = next((m for m in reversed(parsed.moves) if m.cutting), None)
        tool_position = last_cut_move.end if last_cut_move is not None else None
        image = None
        if payload.include_preview:
            image = GS.render_stock_image(
                result, frame_index=len(result.frames)-1, size=(1100, 720), azimuth=42, elevation=28,
                zoom=1.0, mesh_limit=340, show_grid=True, z_exaggeration=2.0,
                tool_position=tool_position,
                tool_type=tool_type, tool_diameter=diameter, tool_angle=angle,
                tool_tip_diameter=tip, tool_cut_length=cut_length,
                shank_diameter=tool.get("shank_diameter"), tool_total_length=tool.get("total_length"),
            )
        warnings = list(result.warnings)
        declared_tool_keys = {"TOOL_TYPE", "TOOL_DIAMETER", "TOOL_CUT_LENGTH"}
        if tool_type == "V-bit":
            declared_tool_keys.update({"TOOL_ANGLE", "TOOL_TIP_DIAMETER"})
        if not declared_tool_keys.issubset(set(meta.keys())):
            warnings.append("El NC no declara todos los metadatos necesarios de la herramienta; se han utilizado valores provisionales. Comprueba la geometría antes de interpretar la simulación.")
        # Float32 heightfield lets the browser build a navigable WebGL mesh.
        # The static PNG remains as a compatibility fallback when WebGL is unavailable.
        height_bytes = np.ascontiguousarray(result.surface, dtype="<f4").tobytes(order="C")
        height_b64 = base64.b64encode(height_bytes).decode("ascii")
        # Physical checkpoints from the same cutter kernel, compressed for browser playback.
        playback_bytes = _encode_stock_playback_frames(result.frames)
        playback_b64 = base64.b64encode(playback_bytes).decode("ascii")
        playback_times = GS.frame_elapsed_seconds(
            parsed.moves, result.frame_move_indices,
            axis_max_rates=axis_max_rates,
            frame_elapsed_times=result.frame_elapsed_times)
        last_tool_position = list(last_cut_move.end) if last_cut_move is not None else None
        return {
            "ok": True, "image_png": _image_b64(image) if image is not None else None,
            "heightfield": height_b64,
            "heightfield_encoding": "float32-le",
            "playback_frames": playback_b64,
            "playback_encoding": "zlib-float16-le",
            "playback_frame_count": int(len(result.frames)),
            "playback_times": playback_times,
            "heightfield_shape": list(result.grid_shape),
            "heightfield_frame": {"x_min": result.x_min, "y_min": result.y_min,
                                   "step": result.step, "width": result.width,
                                   "height": result.height, "depth_sign": result.depth_sign},
            "tool_position": last_tool_position,
            "machine_profile": {"controller": "GRBL", "axis_max_rates": axis_max_rates} if axis_max_rates else None,
            "tool": {"type": tool_type, "diameter": diameter, "angle": angle, "tip_diameter": tip,
                     "cut_length": cut_length, "shank_diameter": tool.get("shank_diameter"),
                     "total_length": tool.get("total_length")},
            "stats": {"removed_cells": result.removed_cells, "minimum_z": result.minimum_z,
                      "removed_volume_mm3": result.removed_volume_mm3,
                      "grid": list(result.grid_shape), "grid_step": result.step,
                      "stock_x": result.width, "stock_y": result.height,
                      "stock_thickness": result.stock_thickness_mm,
                      "tool": {"type": tool_type, "diameter": diameter, "angle": angle,
                               "tip_diameter": tip, "cut_length": cut_length}},
            "warnings": warnings,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8765")), reload=False, proxy_headers=APP_ENV == "production")
