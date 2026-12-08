import base64
import io
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

from app import app
from accounts import init_db


def _login_teacher():
    client = TestClient(app)
    client.get("/api/health")
    response = client.post("/api/auth/login", json={
        "email": "admin-test@logoraster.invalid",
        "password": "TestOnly-Admin-Password-932!",
    })
    assert response.status_code == 200, response.text
    return client


def _csrf(client):
    return {"X-CSRF-Token": client.cookies.get("lr_csrf", "")}


def test_classroom_submission_versions_keep_immutable_cam_artifacts_and_permissions():
    init_db()
    teacher = _login_teacher()
    suffix = uuid4().hex[:10]

    classroom_response = teacher.post(
        "/api/classrooms",
        json={"name": f"Entrega CAM {suffix}"},
        headers=_csrf(teacher),
    )
    assert classroom_response.status_code == 200, classroom_response.text
    classroom = classroom_response.json()["classroom"]

    student = TestClient(app)
    registration = student.post("/api/auth/register", json={
        "name": f"Alumno CAM {suffix}",
        "email": f"cam-{suffix}@example.test",
        "password": "Student-CAM-Password-123!",
        "role": "student",
        "class_code": classroom["join_code"],
    })
    assert registration.status_code == 200, registration.text

    exercise_response = teacher.post(
        f"/api/classrooms/{classroom['id']}/exercises",
        json={
            "title": "Logo CAM versionado",
            "instructions": "Entrega el proyecto CAM completo.",
            "starter_nc": "G21\\nG90\\nM30",
        },
        headers=_csrf(teacher),
    )
    assert exercise_response.status_code == 200, exercise_response.text
    exercise_id = exercise_response.json()["exercise"]["id"]

    image = Image.new("RGB", (9, 6), (210, 80, 35))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    original_image = buffer.getvalue()
    first_payload = {
        "nc_text": "G21\\nG90\\nG0 X0 Y0\\nM30",
        "mode": "vcarve",
        "filename": "logo-vcarve.nc",
        "project_title": "Logo original",
        "snapshot": {
            "schema_version": 1,
            "mode": "vcarve",
            "params": {"vAngle": 120, "vDepth": 1.2},
            "origins": {"v": [0.5, 0.5]},
            "image_role": "design",
        },
        "source_image_base64": base64.b64encode(original_image).decode("ascii"),
        "source_image_mime_type": "image/png",
        "source_image_name": "logo-original.png",
    }
    first = student.post(
        f"/api/exercises/{exercise_id}/submit",
        json=first_payload,
        headers=_csrf(student),
    )
    assert first.status_code == 200, first.text
    assert first.json()["version"] == 1

    listed = teacher.get(f"/api/exercises/{exercise_id}/submissions")
    assert listed.status_code == 200, listed.text
    current = listed.json()["submissions"][0]
    submission_id = current["id"]
    assert current["version"] == 1
    assert current["mode"] == "vcarve"
    assert current["has_snapshot"] is True
    assert current["has_source_image"] is True
    assert [version["version"] for version in current["versions"]] == [1]

    feedback = teacher.post(
        f"/api/submissions/{submission_id}/feedback",
        json={"feedback": "Buena geometría.", "score": 92},
        headers=_csrf(teacher),
    )
    assert feedback.status_code == 200, feedback.text

    second_payload = {
        "nc_text": "G21\\nG90\\nG1 X12 Y8 F500\\nM30",
        "mode": "nc",
        "filename": "revision-final.nc",
        "project_title": "Revisión NC final",
        "snapshot": {
            "schema_version": 1,
            "mode": "nc",
            "image_role": "none",
        },
        "source_image_base64": None,
        "source_image_mime_type": None,
        "source_image_name": None,
    }
    second = student.post(
        f"/api/exercises/{exercise_id}/submit",
        json=second_payload,
        headers=_csrf(student),
    )
    assert second.status_code == 200, second.text
    assert second.json()["version"] == 2

    updated = teacher.get(f"/api/exercises/{exercise_id}/submissions")
    assert updated.status_code == 200, updated.text
    current = updated.json()["submissions"][0]
    assert current["version"] == 2
    assert current["mode"] == "nc"
    assert current["filename"] == "revision-final.nc"
    assert current["has_source_image"] is False
    assert current["feedback"] == ""
    assert current["score"] is None
    assert [version["version"] for version in current["versions"]] == [1, 2]
    assert current["versions"][0]["has_source_image"] is True
    assert current["versions"][1]["current"] is True

    first_artifact = teacher.get(
        f"/api/submissions/{submission_id}/artifact",
        params={"version": 1},
    )
    assert first_artifact.status_code == 200, first_artifact.text
    original = first_artifact.json()
    assert original["mode"] == "vcarve"
    assert original["filename"] == "logo-vcarve.nc"
    assert original["content"] == first_payload["nc_text"]
    assert original["snapshot"]["params"]["vAngle"] == 120
    assert base64.b64decode(original["source_image_base64"]) == original_image

    second_artifact = teacher.get(
        f"/api/submissions/{submission_id}/artifact",
        params={"version": 2},
    )
    assert second_artifact.status_code == 200, second_artifact.text
    final = second_artifact.json()
    assert final["mode"] == "nc"
    assert final["content"] == second_payload["nc_text"]
    assert final["source_image_base64"] is None

    # Students cannot use the teacher review endpoint, even for their own submission.
    denied = student.get(
        f"/api/submissions/{submission_id}/artifact",
        params={"version": 1},
    )
    assert denied.status_code == 403


def test_submission_cam_artifact_migration_columns_exist():
    from sqlalchemy import inspect
    from accounts import engine

    init_db()
    columns = {column["name"] for column in inspect(engine).get_columns("submissions")}
    assert {
        "version", "project_mode", "project_filename", "project_title",
        "project_snapshot_json", "source_image", "source_image_mime_type",
        "source_image_name", "source_image_sha256",
    } <= columns
    assert "submission_versions" in inspect(engine).get_table_names()
