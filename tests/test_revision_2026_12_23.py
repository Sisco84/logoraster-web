"""Regressions found in the general review of 2026-12-23."""
import importlib
import math
import struct
import sys
import zlib
from datetime import timedelta
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))

import gcode_simulator as GS
import nc_analysis as NA
import zdepth_v6 as Z


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("LOGORASTER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "test.db").replace("\\", "/"))
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SECRET_KEY", "x" * 48)
    for name in ("EMAIL", "PASSWORD", "NAME"):
        monkeypatch.delenv(f"BOOTSTRAP_TEACHER_{name}", raising=False)
    for name in ("app", "accounts"):
        sys.modules.pop(name, None)
    app_module = importlib.import_module("app")
    with TestClient(app_module.app) as client:
        yield app_module, sys.modules["accounts"], client
    for name in ("app", "accounts"):
        sys.modules.pop(name, None)


def holes(text):
    return [tuple(round(v, 6) for v in m.end[:2])
            for m in GS.parse_gcode_text(text).moves if m.code == 1 and m.end[2] < 0]


# ------------------------------------------------------------ canned cycles
def test_cycle_after_modal_incremental_moves_starts_at_the_real_position():
    text = "G21 G90 G0 X0 Y0 Z5\nG91\nX10\nX10\nG81 X10 R-3 Z-4 L2 F100\nG80"
    assert holes(text) == [(30.0, 0.0), (40.0, 0.0)]


def test_g98_returns_to_the_level_set_by_a_modal_z_move():
    moves = GS.parse_gcode_text("G21 G90 G0 Z5\nZ20\nG98 G81 X10 Y0 Z-3 R2 F100\nG80").moves
    assert moves[-1].end == pytest.approx((10.0, 0.0, 20.0))


def test_move_after_g80_updates_the_next_cycle_reference():
    text = ("G21 G90 G0 X0 Y0 Z5\nG81 X5 Z-1 R1 F100\nG80\nX50\n"
            "G91 G81 X5 Z-2 R-4 F100\nG80")
    assert holes(text) == [(5.0, 0.0), (55.0, 0.0)]


# --------------------------------------------------------------- program end
@pytest.mark.parametrize("end", ["M30", "M2", "M02"])
def test_blocks_after_program_end_are_not_simulated(end):
    parsed = GS.parse_gcode_text(f"G21 G90 G0 Z5\nG1 X10 Z-1 F300\n{end}\nG1 X500")
    assert max(m.end[0] for m in parsed.moves) == 10.0
    assert any("después del fin de programa" in w for w in parsed.warnings)


def test_motion_in_the_program_end_block_is_still_executed():
    parsed = GS.parse_gcode_text("G21 G90 G1 X10 Z-1 F300\nG0 Z5 M30")
    assert parsed.moves[-1].end[2] == 5.0
    assert not any("fin de programa" in w for w in parsed.warnings)


# ------------------------------------------------------------------ analysis
def dangers(text):
    return [line for line, kind, _ in NA.analyze_nc_source(text).diagnostics if kind == "peligro"]


def test_vertical_retract_is_not_a_danger_but_unsafe_rapids_are():
    start = "G21 G90 G54 G0 X0 Y0 Z5\nS1000 M3\nG1 Z-1 F100\n"
    assert dangers(start + "G0 Z5") == []
    assert dangers(start + "G0 X10") == [4]            # crossing the material
    assert dangers(start + "G0 X10 Z5") == [4]         # diagonal exit
    assert dangers("G21 G90 G54 G0 Z5\nG0 Z-1") == [2]  # rapid plunge


def test_g92_and_machine_blocks_are_not_counted_as_displacements():
    text = "G21 G90 G54 G0 X10 Y10 Z5\nG92 X0 Y0\nG53 G0 Z0\nG0 X5\nG92.1\nG0 X0"
    analysis, moves = NA.analyze_nc_source(text), GS.parse_gcode_text(text).moves
    assert analysis.lines[1].distance_mm == 0
    assert analysis.lines[2].distance_mm == 0
    assert analysis.lines[-1].position == pytest.approx(moves[-1].end)
    assert sum(line.distance_mm for line in analysis.lines) == pytest.approx(sum(m.length for m in moves))


# ---------------------------------------------------- exact sweep clearance
@pytest.mark.parametrize("tool,angle,tip", [
    ("V-bit", 30, 0.0), ("V-bit", 90, 0.2), ("V-bit", 120, 1.0), ("ball", 90, 0.0), ("flat", 90, 0.0)])
def test_closed_form_clearance_matches_dense_sampling(tool, angle, tip):
    rng = np.random.default_rng(7)
    diameter, step = 4.0, 0.5
    target = -rng.uniform(0.0, 2.0, (24, 24)).astype(np.float32)
    conflicts = 0
    for _ in range(60):
        row, col = rng.integers(6, 17, 2)
        p0 = (col * step + step / 2, -(row * step + step / 2), -float(rng.uniform(0, 2)))
        p1 = (p0[0] + step, p0[1], -float(rng.uniform(0, 2)))
        lifts = Z._segment_sweep_clearance_lift(
            p0, p1, target, step, step, 0.0, 0.0, tool, diameter, angle, tip, 20.0)
        # Independent check: brute-force the swept surface over 4001 positions.
        t = np.linspace(0, 1, 4001)
        rows, cols = np.mgrid[0:24, 0:24]
        d = np.hypot((cols.ravel() + .5)[:, None] * step - (p0[0] + t * (p1[0] - p0[0])),
                     (-(rows.ravel() + .5) * step)[:, None] - p0[1])
        if tool == "ball":
            rise = 2.0 - np.sqrt(np.maximum(0, 4.0 - d * d))
        elif tool == "flat":
            rise = np.zeros_like(d)
        else:
            rise = np.maximum(0, d - tip / 2) / math.tan(math.radians(angle / 2))
        surface = np.where(d <= 2.0, p0[2] + t * (p1[2] - p0[2]) + rise, np.inf).min(axis=1)
        deficit = np.maximum(0, target.ravel() - surface)
        if deficit.max() > 1e-3:
            conflicts += 1
            assert max(lifts) > 0
        # Lifting an endpoint pair by (l0, l1) raises position t by (1-t)l0 + t*l1;
        # the reported lift can never be below the worst deficit it must remove.
        assert lifts[0] + lifts[1] >= deficit.max() - 2e-3
    assert conflicts > 5


# -------------------------------------------------------------------- server
def test_security_headers_are_sent_without_the_caddy_proxy(server):
    _app, _accounts, client = server
    page = client.get("/")
    assert page.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert "<script>" not in page.text  # inline scripts would be blocked


def test_huge_image_is_rejected_from_its_header(server):
    _app, _accounts, client = server
    client.post("/api/auth/guest")
    chunk = lambda kind, data: (struct.pack(">I", len(data)) + kind + data
                                + struct.pack(">I", zlib.crc32(kind + data)))
    for size, status in ((9000, 413), (60000, 413)):
        bomb = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 0, 0, 0, 0))
                + chunk(b"IDAT", b"") + chunk(b"IEND", b""))
        for endpoint in ("/api/vcarve", "/api/vcarve/preview", "/api/vcarve/geometry", "/api/zdepth"):
            r = client.post(endpoint, files={"file": ("a.png", bomb)},
                            headers={"X-CSRF-Token": client.cookies["lr_csrf"]})
            assert r.status_code == status, (endpoint, r.text)
    r = client.post("/api/zdepth", files={"file": ("a.png", b"no soy una imagen")},
                    headers={"X-CSRF-Token": client.cookies["lr_csrf"]})
    assert r.status_code == 400 and "imagen" in r.json()["detail"]


def setup_class(client):
    client.post("/api/auth/setup", json={"name": "Profe", "email": "p@example.com", "password": "contraseña-larga-1"})
    r = client.post("/api/classrooms", json={"name": "FM1"}, headers={"X-CSRF-Token": client.cookies["lr_csrf"]})
    return r.json()["classroom"]["join_code"]


def test_a_whole_class_can_register_from_one_ip(server):
    app_module, accounts, client = server
    code = setup_class(client)
    student = TestClient(app_module.app)
    for i in range(20):
        r = student.post("/api/auth/register", json={
            "name": f"Alumno {i}", "email": f"a{i}@example.com", "password": "contraseña-larga-2", "class_code": code})
        assert r.status_code == 200, (i, r.text)
    # Sign-ups without a valid class keep the strict limit.
    r = student.post("/api/auth/register", json={
        "name": "Bot", "email": "bot@example.com", "password": "contraseña-larga-2", "class_code": "XXXX-XXXX"})
    assert r.status_code == 429


def test_login_ignores_spaces_around_the_email(server):
    _app, _accounts, client = server
    setup_class(client)
    r = client.post("/api/auth/login", json={"email": " P@example.com ", "password": "contraseña-larga-1"})
    assert r.status_code == 200


def test_only_unreachable_guests_are_purged(server):
    app_module, accounts, client = server
    setup_class(client)
    old, active, recent = (TestClient(app_module.app) for _ in range(3))
    ids = []
    for guest in (old, active, recent):
        ids.append(guest.post("/api/auth/guest").json()["user"]["id"])
        r = guest.post("/api/projects", json={"title": "x", "content": "G21"},
                       headers={"X-CSRF-Token": guest.cookies["lr_csrf"]})
        assert r.status_code == 200
    with accounts.SessionLocal() as db:
        for user_id in ids[:2]:
            db.get(accounts.User, user_id).created_at = accounts.utcnow() - timedelta(days=5)
        db.query(accounts.UserSession).filter(accounts.UserSession.user_id.in_([ids[0], ids[2]])).delete()
        # A registered user without open sessions must survive as well.
        teacher = db.query(accounts.User).filter_by(role="teacher").one()
        teacher.created_at = accounts.utcnow() - timedelta(days=400)
        db.query(accounts.UserSession).filter_by(user_id=teacher.id).delete()
        db.commit()
        assert accounts.purge_unreachable_guests(db) == 1
        db.commit()
        assert {u.id for u in db.query(accounts.User)} == {ids[1], ids[2], teacher.id}
        assert {p.owner_id for p in db.query(accounts.Project)} == {ids[1], ids[2]}


# ----------------------------------------------------------------- interface
def test_interface_has_no_call_to_the_removed_breakdown_function():
    source = (ROOT / "web" / "ui-aether.js").read_text(encoding="utf-8")
    assert "refreshCamBreakdown" not in source
    assert "function renderCamBreakdown(prefix)" in source


def test_phone_layout_lets_the_page_scroll_to_the_results():
    css = (ROOT / "web" / "ui-aether.css").read_text(encoding="utf-8")
    assert ".app-shell>.main-area{height:auto!important;overflow:visible!important}" in css
