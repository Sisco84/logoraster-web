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
