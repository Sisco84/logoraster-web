(() => {
  'use strict';
  const DB_NAME = 'logoraster-project-recovery';
  const DB_VERSION = 1;
  const STORE = 'drafts';
  let databasePromise = null;

  function openDatabase() {
    if (databasePromise) return databasePromise;
    databasePromise = new Promise((resolve, reject) => {
      if (!('indexedDB' in window)) {
        reject(new Error('Este navegador no permite almacenamiento local recuperable.'));
        return;
      }
      const request = indexedDB.open(DB_NAME, DB_VERSION);
      request.onupgradeneeded = () => {
        const db = request.result;
        if (!db.objectStoreNames.contains(STORE)) db.createObjectStore(STORE, { keyPath: 'id' });
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error || new Error('No se pudo abrir el almacén de recuperación.'));
      request.onblocked = () => reject(new Error('El almacén de recuperación está bloqueado por otra pestaña.'));
    });
    return databasePromise;
  }

  async function save(payload, ownerId) {
    if (!payload || (!String(payload.content || '').trim() && !payload.source_image_base64)) return false;
    const db = await openDatabase();
    const draftKey = payload.project_id || 'workspace';
    const id = String(ownerId || 'guest') + ':' + draftKey;
    const record = {
      id,
      owner_id: ownerId || null,
      project_id: payload.project_id || null,
      revision: Number(payload.revision) || null,
      title: payload.title || payload.filename || 'Proyecto sin nombre',
      mode: payload.mode || 'nc',
      updated_at: new Date().toISOString(),
      payload
    };
    await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, 'readwrite');
      tx.objectStore(STORE).put(record);
      tx.oncomplete = resolve;
      tx.onerror = () => reject(tx.error || new Error('No se pudo guardar el borrador local.'));
      tx.onabort = () => reject(tx.error || new Error('Se canceló el guardado local.'));
    });
    return true;
  }

  async function latest(ownerId) {
    const db = await openDatabase();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, 'readonly');
      const request = tx.objectStore(STORE).getAll();
      request.onsuccess = () => {
        const records = (request.result || []).filter(record => (record.owner_id || null) === (ownerId || null));
        records.sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)));
        resolve(records[0] || null);
      };
      request.onerror = () => reject(request.error || new Error('No se pudo leer el borrador local.'));
    });
  }

  async function remove(id, ownerId) {
    const db = await openDatabase();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, 'readwrite');
      tx.objectStore(STORE).delete(String(ownerId || 'guest') + ':' + (id || 'workspace'));
      tx.oncomplete = resolve;
      tx.onerror = () => reject(tx.error || new Error('No se pudo borrar el borrador recuperado.'));
      tx.onabort = () => reject(tx.error || new Error('Se canceló la limpieza del borrador.'));
    });
  }

  window.LogoRasterRecovery = { save, latest, remove };
})();
