from pathlib import Path


def test_project_recovery_uses_account_scoped_indexeddb_and_safe_cloud_revision_check():
    recovery = Path("web/project-recovery.js").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    account = Path("web/account.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert "indexedDB.open(DB_NAME, DB_VERSION)" in recovery
    assert "objectStore(STORE).put(record)" in recovery
    assert "owner_id: ownerId || null" in recovery
    assert "filter(record => (record.owner_id || null) === (ownerId || null))" in recovery
    assert "window.LogoRasterRecovery.save(payload" in app
    assert "scheduleLocalRecovery" in app
    assert "⚠ NC pendiente de regenerar" in app
    assert "Genera de nuevo el NC antes de mecanizar" in app
    assert "clearTimeout(state.recoveryTimer)" in app
    assert "window.addEventListener('online'" in app
    assert "clearLocalRecovery('workspace')" in app
    assert "offerLocalRecovery" in account
    assert "Number(cloud.revision) !== Number(draft.revision)" in account
    assert "project.title = `Recuperación de ${draft.title || 'proyecto'}`" in account
    assert 'src="/assets/project-recovery.js?v=project-recovery-2"' in html

    assert "allowEmpty:true" in app
    assert "requires_regeneration:!!state.camNeedsGeneration" in app
    assert "state.camNeedsGeneration" in app
    assert "state.vOrigin=p;state.camNeedsGeneration=true" in app
    assert "state.zOrigin=p;state.camNeedsGeneration=true" in app
    assert "Genera de nuevo el NC antes de mecanizar" in app
    assert "project.content?null:{moves:[],bounds:null,metadata:{}}" in app
    assert "state.camNeedsGeneration)return true" in app
