"""Anonymous usage totals and their administrator-only report."""
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from test_revision_2026_12_23 import server, setup_class  # noqa: F401


def headers(client):
    return {"X-CSRF-Token": client.cookies["lr_csrf"]}


def report(client, days=30):
    response = client.get(f"/api/admin/usage?days={days}")
    assert response.status_code == 200, response.text
    return response.json()


def test_report_counts_visits_programs_and_errors(server):
    app_module, _accounts, admin = server
    setup_class(admin)
    before = report(admin)["totals"]
    guest = TestClient(app_module.app)
    guest.post("/api/auth/guest")
    assert guest.get("/api/auth/me").status_code == 200
    image = Image.new("L", (60, 60), 255)
    ImageDraw.Draw(image).rectangle((15, 15, 45, 45), fill=0)
    data = io.BytesIO()
    image.save(data, "PNG")
    form = {"size_x_mm": 20, "size_y_mm": 20}
    assert guest.post("/api/vcarve", files={"file": ("a.png", data.getvalue())}, data=form,
                      headers=headers(guest)).status_code == 200
    assert guest.post("/api/zdepth", files={"file": ("a.png", b"mal")}, data=form,
                      headers=headers(guest)).status_code == 400
    # Anonymous noise is neither a visit nor an error.
    stranger = TestClient(app_module.app)
    assert stranger.get("/api/auth/me").status_code == 401
    assert stranger.post("/api/vcarve", files={"file": ("a.png", b"x")}).status_code in (401, 403)

    data = report(admin)
    totals = data["totals"]
    assert totals["visit_guest"]["count"] == 2
    assert totals["visit_registered"]["count"] == before["visit_registered"]["count"]
    assert (totals["vcarve"]["count"], totals["vcarve"]["errors"]) == (1, 0)
    assert totals["vcarve"]["average_seconds"] is not None
    assert (totals["zdepth"]["count"], totals["zdepth"]["errors"]) == (0, 1)
    assert data["accounts"] == {"teacher": 1, "student": 0, "guest": 1}
    assert len(data["days"]) == 1


def test_report_is_only_for_the_administrator(server):
    app_module, _accounts, admin = server
    code = setup_class(admin)
    guest, student, nobody = (TestClient(app_module.app) for _ in range(3))
    guest.post("/api/auth/guest")
    student.post("/api/auth/register", json={"name": "Alumna", "email": "a@example.com",
                                             "password": "contraseña-larga-2", "class_code": code})
    assert guest.get("/api/admin/usage").status_code == 403
    assert student.get("/api/admin/usage").status_code == 403
    assert nobody.get("/api/admin/usage").status_code == 401


def test_only_anonymous_totals_are_stored(server):
    _app, accounts, _client = server
    assert set(accounts.UsageDaily.__table__.columns.keys()) == {"day", "event", "count", "errors", "total_ms"}


def test_simultaneous_requests_are_all_counted_and_period_is_respected(server):
    _app, accounts, admin = server
    setup_class(admin)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: accounts.record_usage("stock"), range(40)))
    old = (accounts.usage_today() - timedelta(days=20)).isoformat()
    with accounts.SessionLocal() as db:
        db.add(accounts.UsageDaily(day=old, event="stock", count=5, errors=0, total_ms=0))
        db.commit()
    assert report(admin, 7)["totals"]["stock"]["count"] == 40
    assert report(admin, 30)["totals"]["stock"]["count"] == 45


def test_statistics_failure_never_breaks_the_request(server):
    _app, accounts, client = server
    accounts.UsageDaily.__table__.drop(accounts.engine)
    assert client.post("/api/auth/guest").status_code == 200


def test_guest_cleanup_is_recorded(server):
    app_module, accounts, admin = server
    setup_class(admin)
    TestClient(app_module.app).post("/api/auth/guest")
    with accounts.SessionLocal() as db:
        guest = db.query(accounts.User).filter_by(role="guest").one()
        guest.created_at = accounts.utcnow() - timedelta(days=5)
        db.query(accounts.UserSession).filter_by(user_id=guest.id).delete()
        db.commit()
    accounts.init_db()
    assert report(admin)["totals"]["guests_purged"]["count"] == 1
