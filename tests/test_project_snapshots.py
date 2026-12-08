import base64
import io
import os

from fastapi.testclient import TestClient
from PIL import Image

from app import app
from accounts import init_db


def test_cam_project_restores_snapshot_and_original_image():
    init_db()
    client = TestClient(app)
    client.get("/api/health")
    login = client.post("/api/auth/login", json={
        "email": os.environ["BOOTSTRAP_TEACHER_EMAIL"],
        "password": os.environ["BOOTSTRAP_TEACHER_PASSWORD"],
    })
    assert login.status_code == 200, login.text
    csrf = {"X-CSRF-Token": client.cookies.get("lr_csrf", "")}

    image = Image.new("RGB", (24, 16), "navy")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    original = buffer.getvalue()
    payload = {
        "title": "CAM project round-trip",
        "mode": "zdepth",
        "filename": "relief.nc",
        "content": "G21\nG90\nM30",
        "snapshot": {
            "schema_version": 1,
            "params": {"zDepth": "1.2", "zStep": "0.4"},
            "tool": {"type": "ball", "diameter": 3.175},
        },
        "source_image_base64": base64.b64encode(original).decode("ascii"),
        "source_image_mime_type": "image/png",
        "source_image_name": "heightmap.png",
    }
    saved = client.post("/api/projects", json=payload, headers=csrf)
    assert saved.status_code == 200, saved.text
    record = saved.json()["project"]
    assert record["has_snapshot"] and record["has_source_image"]

    opened = client.get(f"/api/projects/{record['id']}")
    assert opened.status_code == 200, opened.text
    restored = opened.json()
    assert restored["snapshot"]["tool"]["type"] == "ball"
    assert restored["snapshot"]["params"]["zDepth"] == "1.2"
    assert base64.b64decode(restored["source_image_base64"]) == original
    assert restored["source_image_mime_type"] == "image/png"



def test_updating_cam_project_to_nc_clears_explicitly_null_source_image():
    init_db()
    client = TestClient(app)
    client.get("/api/health")
    login = client.post("/api/auth/login", json={
        "email": os.environ["BOOTSTRAP_TEACHER_EMAIL"],
        "password": os.environ["BOOTSTRAP_TEACHER_PASSWORD"],
    })
    assert login.status_code == 200, login.text
    csrf = {"X-CSRF-Token": client.cookies.get("lr_csrf", "")}

    image = Image.new("RGB", (20, 12), "white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    original = buffer.getvalue()
    created = client.post("/api/projects", json={
        "title": "Project with CAM image",
        "mode": "vcarve",
        "filename": "design.nc",
        "content": "G21\\nG90\\nM30",
        "source_image_base64": base64.b64encode(original).decode("ascii"),
        "source_image_mime_type": "image/png",
        "source_image_name": "design.png",
    }, headers=csrf)
    assert created.status_code == 200, created.text
    project_id = created.json()["project"]["id"]
    assert created.json()["project"]["has_source_image"] is True

    updated = client.post("/api/projects", json={
        "project_id": project_id,
        "title": "NC-only project",
        "mode": "nc",
        "filename": "external.nc",
        "content": "G21\\nG90\\nM30",
        "snapshot": {"schema_version": 1, "mode": "nc", "image_role": "none"},
        "source_image_base64": None,
        "source_image_mime_type": None,
        "source_image_name": None,
    }, headers=csrf)
    assert updated.status_code == 200, updated.text
    assert updated.json()["project"]["has_source_image"] is False
    assert updated.json()["project"]["source_image_sha256"] is None

    restored = client.get(f"/api/projects/{project_id}")
    assert restored.status_code == 200, restored.text
    assert restored.json()["source_image_base64"] is None
    assert restored.json()["source_image_mime_type"] is None
    assert restored.json()["source_image_name"] is None


def test_legacy_project_update_without_image_field_preserves_existing_image():
    init_db()
    client = TestClient(app)
    client.get("/api/health")
    login = client.post("/api/auth/login", json={
        "email": os.environ["BOOTSTRAP_TEACHER_EMAIL"],
        "password": os.environ["BOOTSTRAP_TEACHER_PASSWORD"],
    })
    assert login.status_code == 200, login.text
    csrf = {"X-CSRF-Token": client.cookies.get("lr_csrf", "")}

    image = Image.new("RGB", (18, 14), "navy")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    original = buffer.getvalue()
    created = client.post("/api/projects", json={
        "title": "Legacy-compatible project",
        "mode": "zdepth",
        "filename": "height.nc",
        "content": "G21\\nG90\\nM30",
        "source_image_base64": base64.b64encode(original).decode("ascii"),
        "source_image_mime_type": "image/png",
    }, headers=csrf)
    assert created.status_code == 200, created.text
    project_id = created.json()["project"]["id"]

    # Older clients omit the image key entirely; omission must keep the original.
    updated = client.post("/api/projects", json={
        "project_id": project_id,
        "title": "Legacy-compatible project updated",
        "mode": "zdepth",
        "filename": "height.nc",
        "content": "G21\\nG90\\nM30",
    }, headers=csrf)
    assert updated.status_code == 200, updated.text
    assert updated.json()["project"]["has_source_image"] is True
    restored = client.get(f"/api/projects/{project_id}")
    assert base64.b64decode(restored.json()["source_image_base64"]) == original


def test_project_saves_use_optimistic_revisions_and_reject_stale_devices():
    init_db()
    client = TestClient(app)
    client.get("/api/health")
    login = client.post("/api/auth/login", json={
        "email": os.environ["BOOTSTRAP_TEACHER_EMAIL"],
        "password": os.environ["BOOTSTRAP_TEACHER_PASSWORD"],
    })
    assert login.status_code == 200, login.text
    csrf = {"X-CSRF-Token": client.cookies.get("lr_csrf", "")}

    created = client.post("/api/projects", json={
        "title": "Revision controlled",
        "mode": "nc",
        "filename": "revision.nc",
        "content": "G21\\nG90\\nM30",
        "snapshot": {"schema_version": 1, "mode": "nc"},
    }, headers=csrf)
    assert created.status_code == 200, created.text
    project = created.json()["project"]
    project_id = project["id"]
    assert project["revision"] == 1

    listed = client.get("/api/projects")
    assert listed.status_code == 200
    assert next(item for item in listed.json()["projects"] if item["id"] == project_id)["revision"] == 1

    updated = client.post("/api/projects", json={
        "project_id": project_id,
        "revision": 1,
        "title": "Revision controlled updated",
        "mode": "nc",
        "filename": "revision.nc",
        "content": "G21\\nG90\\nG1 X10 F300\\nM30",
        "snapshot": {"schema_version": 1, "mode": "nc", "params": {"feed": "300"}},
    }, headers=csrf)
    assert updated.status_code == 200, updated.text
    assert updated.json()["project"]["revision"] == 2

    stale = client.post("/api/projects", json={
        "project_id": project_id,
        "revision": 1,
        "title": "Stale device overwrite",
        "mode": "nc",
        "filename": "revision.nc",
        "content": "G21\\nG90\\nM30",
        "snapshot": {"schema_version": 1, "mode": "nc"},
    }, headers=csrf)
    assert stale.status_code == 409
    assert stale.json()["detail"]["current_revision"] == 2
    assert stale.json()["detail"]["submitted_revision"] == 1

    opened = client.get(f"/api/projects/{project_id}")
    assert opened.status_code == 200
    assert opened.json()["revision"] == 2
    assert opened.json()["title"] == "Revision controlled updated"
    assert "X10" in opened.json()["content"]


def test_legacy_project_save_without_revision_remains_compatible_and_increments_revision():
    init_db()
    client = TestClient(app)
    client.get("/api/health")
    login = client.post("/api/auth/login", json={
        "email": os.environ["BOOTSTRAP_TEACHER_EMAIL"],
        "password": os.environ["BOOTSTRAP_TEACHER_PASSWORD"],
    })
    assert login.status_code == 200, login.text
    csrf = {"X-CSRF-Token": client.cookies.get("lr_csrf", "")}

    created = client.post("/api/projects", json={
        "title": "Legacy revision",
        "mode": "nc",
        "filename": "legacy.nc",
        "content": "G21\\nM30",
    }, headers=csrf)
    project_id = created.json()["project"]["id"]
    assert created.json()["project"]["revision"] == 1

    legacy_update = client.post("/api/projects", json={
        "project_id": project_id,
        "title": "Legacy revision updated",
        "mode": "nc",
        "filename": "legacy.nc",
        "content": "G21\\nG90\\nM30",
    }, headers=csrf)
    assert legacy_update.status_code == 200, legacy_update.text
    assert legacy_update.json()["project"]["revision"] == 2
