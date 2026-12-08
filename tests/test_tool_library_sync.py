import math
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app import app
from accounts import engine, init_db


def _teacher():
    client = TestClient(app)
    client.get("/api/health")
    result = client.post("/api/auth/login", json={
        "email": "admin-test@logoraster.invalid",
        "password": "TestOnly-Admin-Password-932!",
    })
    assert result.status_code == 200, result.text
    return client


def _csrf(client):
    return {"X-CSRF-Token": client.cookies.get("lr_csrf", "")}


def _sample_tools():
    return [
        {
            "id": "seed-v120",
            "name": "V-bit 120° · Ø3.175",
            "type": "V-bit",
            "diameter": 3.175,
            "angle": 120,
            "tip": 0.2,
            "cutLength": 12,
            "shank": 3.175,
            "totalLength": 38,
            "cutProfiles": {
                "birch-plywood": {
                    "spindleRpm": 10000,
                    "feedXY": 1800,
                    "plunge": 400,
                    "stepDown": 0.8,
                    "stepOver": 0.5,
                    "source": "Ensayo propio",
                }
            },
        },
        {
            "id": "flat-3",
            "name": "Fresa plana Ø3",
            "type": "flat",
            "diameter": 3,
            "angle": 90,
            "tip": 0,
            "cutLength": 12,
            "shank": 3,
            "totalLength": 38,
            "cutProfiles": {},
        },
        {
            "id": "ball-3",
            "name": "Fresa esférica Ø3",
            "type": "ball",
            "diameter": 3,
            "angle": 90,
            "tip": 3,
            "cutLength": 12,
            "shank": 3,
            "totalLength": 38,
            "cutProfiles": {},
        },
    ]


def _student(class_code):
    client = TestClient(app)
    suffix = uuid4().hex[:12]
    result = client.post("/api/auth/register", json={
        "name": f"Alumno sync {suffix}",
        "email": f"sync-{suffix}@example.test",
        "password": "Student-Sync-Password-123!",
        "role": "student",
        "class_code": class_code,
    })
    assert result.status_code == 200, result.text
    return client


def test_tool_library_sync_is_account_scoped_and_uses_atomic_revisions():
    init_db()
    teacher = _teacher()

    unauthenticated = TestClient(app)
    assert unauthenticated.get("/api/tool-library").status_code == 401

    empty = teacher.get("/api/tool-library")
    assert empty.status_code == 200, empty.text
    assert empty.json() == {"tools": [], "revision": 0, "updated_at": None}

    tools = _sample_tools()
    no_csrf = teacher.put("/api/tool-library", json={"revision": 0, "tools": tools})
    assert no_csrf.status_code == 403

    first = teacher.put(
        "/api/tool-library",
        json={"revision": 0, "tools": tools},
        headers=_csrf(teacher),
    )
    assert first.status_code == 200, first.text
    assert first.json()["revision"] == 1
    assert first.json()["tools"][0]["cutProfiles"]["birch-plywood"]["feedXY"] == 1800

    loaded = teacher.get("/api/tool-library")
    assert loaded.status_code == 200
    assert loaded.json()["revision"] == 1
    assert [tool["type"] for tool in loaded.json()["tools"]] == ["V-bit", "flat", "ball"]

    second_tools = _sample_tools()
    second_tools[0]["name"] = "V-bit 120° revisada"
    second = teacher.put(
        "/api/tool-library",
        json={"revision": 1, "tools": second_tools},
        headers=_csrf(teacher),
    )
    assert second.status_code == 200, second.text
    assert second.json()["revision"] == 2

    stale = teacher.put(
        "/api/tool-library",
        json={"revision": 1, "tools": tools},
        headers=_csrf(teacher),
    )
    assert stale.status_code == 409
    assert "revisión actual 2" in stale.json()["detail"]

    classroom = teacher.post(
        "/api/classrooms",
        json={"name": "Biblioteca " + uuid4().hex[:8]},
        headers=_csrf(teacher),
    )
    assert classroom.status_code == 200, classroom.text
    student = _student(classroom.json()["classroom"]["join_code"])
    isolated = student.get("/api/tool-library")
    assert isolated.status_code == 200
    assert isolated.json()["revision"] == 0
    assert isolated.json()["tools"] == []
    assert student.put(
        "/api/tool-library",
        json={"revision": 0, "tools": tools},
        headers=_csrf(student),
    ).status_code == 200
    assert teacher.get("/api/tool-library").json()["tools"][0]["name"] == "V-bit 120° revisada"


def test_tool_library_rejects_unsafe_or_malformed_tool_geometry_and_profiles():
    init_db()
    teacher = _teacher()
    invalid_tools = _sample_tools()
    invalid_tools[0]["diameter"] = -3.175
    response = teacher.put(
        "/api/tool-library",
        json={"revision": 0, "tools": invalid_tools},
        headers=_csrf(teacher),
    )
    assert response.status_code == 422

    invalid_profiles = _sample_tools()
    invalid_profiles[0]["cutProfiles"]["birch-plywood"]["feedXY"] = 0
    response = teacher.put(
        "/api/tool-library",
        json={"revision": 0, "tools": invalid_profiles},
        headers=_csrf(teacher),
    )
    assert response.status_code == 422

    non_finite = _sample_tools()
    non_finite[0]["diameter"] = math.nan
    response = teacher.put(
        "/api/tool-library",
        json={"revision": 0, "tools": non_finite},
        headers=_csrf(teacher),
    )
    assert response.status_code == 422

    duplicate = _sample_tools()
    duplicate.append({**duplicate[0], "name": "Duplicada"})
    response = teacher.put(
        "/api/tool-library",
        json={"revision": 0, "tools": duplicate},
        headers=_csrf(teacher),
    )
    assert response.status_code == 422


def test_guest_cannot_sync_account_tool_library_and_schema_exists():
    init_db()
    guest = TestClient(app)
    created = guest.post("/api/auth/guest")
    assert created.status_code == 200, created.text
    assert guest.get("/api/tool-library").status_code == 403

    inspector = inspect(engine)
    assert "user_tool_libraries" in inspector.get_table_names()


def test_tool_library_ui_offers_explicit_upload_and_restore_without_removing_local_storage():
    from pathlib import Path

    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    assert "logoraster.nc.tools.v1" in library
    assert "ncToolCloudPush" in library and "ncToolCloudPull" in library
    assert "revision:remote.revision" in library
    assert "window.confirm" in library
    assert "logoraster.nc.tools.cloud.v1" in library
    assert 'id="ncToolCloudPush"' in html
    assert 'id="ncToolCloudPull"' in html
