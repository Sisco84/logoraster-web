from pathlib import Path


def test_existing_cam_projects_autosave_edits_and_stop_on_revision_conflict():
    app = Path("web/app.js").read_text(encoding="utf-8")
    account = Path("web/account.js").read_text(encoding="utf-8")

    assert "function scheduleProjectAutosave" in app
    assert "async function performProjectAutosave" in app
    assert "state.currentProjectId" in app
    assert "state.currentProjectRevision" in app
    assert "state.autosaveConflict=true" in app
    assert "error.status===409" in app
    assert "Cambios pendientes" in app
    assert "PROJECT_PARAM_IDS.forEach" in app
    assert "element.addEventListener('input',mark)" in app
    assert "element.addEventListener('change',mark)" in app
    assert "flushAutosave" in account
    assert "Guardando…" in app
    assert "Guardado automáticamente" in app
