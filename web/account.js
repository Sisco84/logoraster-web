(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  let me = null;
  let activeTeacherExercise = null;
  let recoveryOffered = false;

  function csrf() {
    const item = document.cookie.split('; ').find(x => x.startsWith('lr_csrf='));
    return item ? decodeURIComponent(item.slice('lr_csrf='.length)) : '';
  }
  async function req(url, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    const headers = new Headers(options.headers || {});
    if (!['GET', 'HEAD', 'OPTIONS'].includes(method) && csrf()) headers.set('X-CSRF-Token', csrf());
    const response = await fetch(url, { ...options, headers });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) { const detail=data.detail; throw new Error(typeof detail==='string'?detail:(detail?.message||`Error HTTP ${response.status}`)); }
    return data;
  }
  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }
  function authError(message) { $('authError').textContent = message; $('authError').hidden = false; }
  function setAuthTab(tab) {
    const login = tab === 'login';
    $('setupForm').hidden = true; $('authTabs').hidden = false;
    $('showLogin').classList.toggle('active', login);
    $('showRegister').classList.toggle('active', !login);
    $('loginForm').hidden = !login; $('registerForm').hidden = login;
    $('authTitle').textContent = login ? 'Accede a LogoRaster' : 'Crea tu cuenta';
    $('authCopy').textContent = login ? 'Entra con tu cuenta de profesor o alumno para acceder a tus proyectos y clases.' : 'Las cuentas de alumno se vinculan a una clase. Las cuentas de profesor requieren invitación.';
    $('authError').hidden = true;
    if($('registerRole'))updateRegisterRole();
  }
  function setSignedIn(user) {
    me = user;
    const guest = user.role === 'guest';
    $('authGate').hidden = true; $('appShell').hidden = false;
    $('accountName').textContent = guest ? 'INVITADO · MODO PRUEBA' : `${user.name} · ${user.role === 'teacher' ? 'PROFESOR' : 'ALUMNO'}`;
    $('accountName').title = guest ? 'Sesión temporal de invitado' : user.email;
    $('dashboardOpen').hidden = guest;
    $('saveProjectTop').hidden = guest;
    $('signOutBtn').textContent = guest ? 'Salir del modo invitado' : 'Salir';
    $('dashboardRole').textContent = user.is_admin ? 'ADMINISTRADOR' : guest ? 'INVITADO' : user.role === 'teacher' ? 'PROFESOR' : 'ALUMNO';
    $('dashboardWelcome').textContent = guest ? 'Modo de prueba temporal. No necesitas crear una cuenta.' : `${user.name} · ${user.email}`;
    $('createClassForm').hidden = guest || user.role !== 'teacher';
    $('adminSection').hidden = guest || !user.is_admin;
    $('joinClassForm').hidden = guest || user.role !== 'student';
    $('classSectionTitle').textContent = 'Mis clases';
    $('exerciseSectionTitle').textContent = user.role === 'teacher' ? 'Actividades creadas' : 'Actividades asignadas';
    $('dashboardOverlay').hidden = true;
    const passwordSection = $('changePasswordForm')?.closest('.password-section');
    if (passwordSection) passwordSection.hidden = guest;
    if (guest) return;
    loadDashboard().then(offerLocalRecovery).catch(err => dashboardMessage(err.message));
  }
  function dashboardMessage(message) { $('dashboardFeedback').textContent = message; }
  async function offerLocalRecovery() {
    if (recoveryOffered || !me || me.role === 'guest' || !window.LogoRasterRecovery) return;
    recoveryOffered = true;
    try {
      const draft = await window.LogoRasterRecovery.latest(me.id);
      if (!draft?.payload) return;
      const savedAt = draft.updated_at ? new Date(draft.updated_at).toLocaleString('es-ES') : 'fecha desconocida';
      if (!window.confirm(`Se ha encontrado un borrador local de «${draft.title}» guardado el ${savedAt}. ¿Quieres recuperarlo?`)) return;

      const project = { ...draft.payload, id: draft.project_id || null, revision: draft.revision || null };
      let independentCopy = false;
      if (project.id) {
        try {
          const cloud = await req(`/api/projects/${encodeURIComponent(project.id)}`);
          if (Number(cloud.revision) !== Number(draft.revision)) independentCopy = true;
        } catch (_) {
          independentCopy = true;
        }
      }
      if (independentCopy) {
        project.id = null;
        project.project_id = null;
        project.revision = null;
        project.title = `Recuperación de ${draft.title || 'proyecto'}`;
      }
      await window.LogoRasterApp?.loadProject(project);
      window.LogoRasterApp?.markProjectDirty?.();
      dashboardMessage(independentCopy
        ? 'Borrador recuperado como copia independiente: la versión de la nube había cambiado o no se pudo comprobar. Guarda la copia con otro nombre.'
        : 'Borrador local recuperado. Se volverá a sincronizar con tu proyecto.');
    } catch (error) {
      dashboardMessage(`No se pudo recuperar el borrador local: ${error.message}`);
    }
  }
  async function loadDashboard() {
    if (!me) return;
    const [projects, classes, exercises] = await Promise.all([
      req('/api/projects'), req('/api/classrooms'), req('/api/exercises')
    ]);
    if (me.is_admin) loadUsage();
    renderProjects(projects.projects || []);
    renderClassrooms(classes.classrooms || []);
    renderExercises(exercises.exercises || []);
    $('projectCount').textContent = (projects.projects || []).length;
    $('classCount').textContent = (classes.classrooms || []).length;
    $('exerciseCount').textContent = (exercises.exercises || []).length;
    $('dashboardFeedback').textContent = '';
  }
  function renderProjects(rows) {
    const host = $('projectList');
    if (!rows.length) { host.innerHTML = '<p class="muted">Aún no has guardado proyectos. Desde NC Studio utiliza «Guardar proyecto».</p>'; return; }
    host.innerHTML = rows.map(p => `<div class="dash-item"><div class="dash-item-main"><strong>${escapeHtml(p.title)}</strong><small>${escapeHtml(p.mode.toUpperCase())} · ${escapeHtml(p.filename)} · ${new Date(p.updated_at).toLocaleString('es-ES')}</small></div><div class="dash-item-actions"><button class="btn primary small" data-project-open="${escapeHtml(p.id)}">Abrir</button><button class="btn secondary small" data-project-delete="${escapeHtml(p.id)}">Borrar</button></div></div>`).join('');
    host.querySelectorAll('[data-project-open]').forEach(btn => btn.addEventListener('click', async () => {
      try { const p = await req(`/api/projects/${btn.dataset.projectOpen}`); await window.LogoRasterApp?.loadProject(p); $('dashboardOverlay').hidden = true; }
      catch (e) { dashboardMessage(e.message); }
    }));
    host.querySelectorAll('[data-project-delete]').forEach(btn => btn.addEventListener('click', async () => {
      if (!confirm('¿Borrar este proyecto guardado?')) return;
      try { await req(`/api/projects/${btn.dataset.projectDelete}`, { method: 'DELETE' }); await loadDashboard(); }
      catch (e) { dashboardMessage(e.message); }
    }));
  }
  function renderClassrooms(rows) {
    const host = $('classroomList');
    if (!rows.length) { host.innerHTML = `<p class="muted">${me.role === 'teacher' ? 'Crea una clase para compartir actividades.' : 'Introduce el código facilitado por tu profesor para unirte a una clase.'}</p>`; return; }
    host.innerHTML = rows.map(c => `<div class="dash-item"><div class="dash-item-main"><strong>${escapeHtml(c.name)}</strong><small>${me.role === 'teacher' ? `Código para alumnos: <span class="class-code">${escapeHtml(c.join_code)}</span> · ${c.member_count} alumnos` : `${c.member_count} compañeros`}</small></div><div class="dash-item-actions">${me.role === 'teacher' ? `<button class="btn secondary small" data-create-exercise="${escapeHtml(c.id)}">Nueva actividad</button><button class="btn secondary small" data-members="${escapeHtml(c.id)}">Ver alumnos</button><button class="btn secondary small" data-rotate-code="${escapeHtml(c.id)}">Nuevo código</button>` : ''}</div></div>${me.role === 'teacher' ? `<form class="dash-exercise-form" data-exercise-form="${escapeHtml(c.id)}" hidden><input name="title" placeholder="Título de la actividad" required minlength="2" maxlength="160"><input name="due_date" placeholder="Fecha límite (opcional)"><textarea name="instructions" placeholder="Instrucciones para el alumnado"></textarea><textarea name="starter_nc" placeholder="Programa NC inicial (opcional)"></textarea><button class="btn primary small" type="submit">Publicar actividad</button></form><div class="dash-list members-list" data-members-list="${escapeHtml(c.id)}" hidden></div>` : ''}`).join('');
    host.querySelectorAll('[data-create-exercise]').forEach(btn => btn.addEventListener('click', () => {
      const form = host.querySelector(`[data-exercise-form="${btn.dataset.createExercise}"]`); form.hidden = !form.hidden;
    }));
    host.querySelectorAll('[data-members]').forEach(btn => btn.addEventListener('click', async () => {
      const target=host.querySelector(`[data-members-list="${btn.dataset.members}"]`);
      if(target.dataset.loaded==='1'){target.hidden=!target.hidden;return;}
      try{const result=await req(`/api/classrooms/${btn.dataset.members}/members`);target.innerHTML=result.members.length?result.members.map(m=>`<div class="dash-item"><div class="dash-item-main"><strong>${escapeHtml(m.name)}</strong><small>${escapeHtml(m.email)}</small></div></div>`).join(''):'<p class="muted">Aún no hay alumnos en esta clase.</p>';target.dataset.loaded='1';target.hidden=false;}catch(e){dashboardMessage(e.message);}
    }));
    host.querySelectorAll('[data-rotate-code]').forEach(btn => btn.addEventListener('click', async () => {
      if(!confirm('El código anterior dejará de permitir nuevas incorporaciones. Los alumnos que ya pertenecen a la clase seguirán dentro. ¿Continuar?'))return;
      try{const result=await req(`/api/classrooms/${btn.dataset.rotateCode}/rotate-code`,{method:'POST'});await loadDashboard();dashboardMessage(`Nuevo código para compartir: ${result.join_code}`);}catch(e){dashboardMessage(e.message);}
    }));
    host.querySelectorAll('[data-exercise-form]').forEach(form => form.addEventListener('submit', async e => {
      e.preventDefault(); const f = new FormData(form);
      try { await req(`/api/classrooms/${form.dataset.exerciseForm}/exercises`, { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({title:f.get('title'), due_date:f.get('due_date') || null, instructions:f.get('instructions'), starter_nc:f.get('starter_nc')}) }); await loadDashboard(); dashboardMessage('Actividad publicada.'); }
      catch (err) { dashboardMessage(err.message); }
    }));
  }
  function renderExercises(rows) {
    const host = $('exerciseList');
    if (!rows.length) { host.innerHTML = '<p class="muted">No hay actividades disponibles todavía.</p>'; return; }
    host.innerHTML = rows.map(e => `<div class="dash-item"><div class="dash-item-main"><strong>${escapeHtml(e.title)}</strong><small>${escapeHtml(e.classroom_name)}${e.due_date ? ' · Fecha límite: ' + escapeHtml(e.due_date) : ''}${me.role === 'student' && e.submitted ? ' · ENTREGADA' : ''}</small><small>${escapeHtml(e.instructions || 'Sin instrucciones adicionales.')}</small>${me.role==='student' && e.feedback ? `<small class="class-code">Devolución: ${escapeHtml(e.feedback)}${e.score !== null ? ` · Nota ${e.score}/100` : ''}</small>` : ''}</div><div class="dash-item-actions">${me.role === 'student' ? `<button class="btn primary small" data-exercise-open="${escapeHtml(e.id)}">${e.starter_nc ? 'Abrir ejercicio' : 'Preparar entrega'}</button><button class="btn secondary small" data-exercise-submit="${escapeHtml(e.id)}">Entregar CAM/NC actual</button>` : `<button class="btn secondary small" data-submissions="${escapeHtml(e.id)}">Ver entregas</button>`}</div></div>${me.role === 'teacher' ? `<div class="dash-list" data-submission-list="${escapeHtml(e.id)}"></div>` : ''}`).join('');
    host.querySelectorAll('[data-exercise-open]').forEach(btn => btn.addEventListener('click', () => {
      const e = rows.find(x => x.id === btn.dataset.exerciseOpen);
      window.LogoRasterApp?.loadNc(e?.starter_nc || '', `${(e?.title || 'ejercicio').replace(/[^\w.-]+/g,'_')}.nc`);
      $('dashboardOverlay').hidden = true;
    }));
    host.querySelectorAll('[data-exercise-submit]').forEach(btn => btn.addEventListener('click', async () => {
      const app = window.LogoRasterApp;
      const text = app?.getCurrentNc?.() || '';
      if (!text.trim()) { dashboardMessage('Abre o escribe un programa en NC Studio antes de entregar.'); return; }
      try {
        const artifact = await app.exportProject();
        const payload = {
          nc_text: artifact.content || text,
          mode: artifact.mode || 'nc',
          filename: artifact.filename || app.getCurrentFilename?.() || 'programa.nc',
          project_title: artifact.title || '',
          snapshot: artifact.snapshot || null,
          source_image_base64: artifact.source_image_base64 || null,
          source_image_mime_type: artifact.source_image_mime_type || null,
          source_image_name: artifact.source_image_name || null
        };
        const result = await req(`/api/exercises/${btn.dataset.exerciseSubmit}/submit`, {
          method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
        });
        dashboardMessage(result.message || 'Entrega CAM/NC enviada correctamente.');
        await loadDashboard();
      } catch (e) { dashboardMessage(e.message); }
    }));
    host.querySelectorAll('[data-submissions]').forEach(btn => btn.addEventListener('click', async () => {
      const target = host.querySelector(`[data-submission-list="${btn.dataset.submissions}"]`);
      if (target.dataset.loaded === '1') { target.hidden = !target.hidden; return; }
      try {
        const result = await req(`/api/exercises/${btn.dataset.submissions}/submissions`);
        target.innerHTML = result.submissions.length ? result.submissions.map(s => {
          const versions = (s.versions || []).slice().sort((a,b)=>b.version-a.version);
          const choices = versions.map(v => `<option value="${v.version}" ${v.current?'selected':''}>v${v.version} · ${v.mode==='vcarve'?'V-Carve':v.mode==='zdepth'?'Z-Depth':'NC'} · ${escapeHtml(v.filename||'programa.nc')}${v.has_source_image?' · imagen':''}</option>`).join('');
          return `<div class="dash-item submission-item"><div class="dash-item-main"><strong>${escapeHtml(s.student.name)} · ${escapeHtml(s.student.email)}</strong><small>${new Date(s.submitted_at).toLocaleString('es-ES')} · versión actual v${s.version} · ${s.mode==='vcarve'?'V-Carve':s.mode==='zdepth'?'Z-Depth':'NC'} · ${escapeHtml(s.filename||'programa.nc')}</small><div class="submission-artifact-actions"><select aria-label="Versión de entrega" data-submission-version="${escapeHtml(s.id)}">${choices}</select><button class="btn secondary small" type="button" data-submission-artifact="${escapeHtml(s.id)}">Abrir versión CAM/NC</button></div><pre class="submission-code">${escapeHtml(s.nc_text.slice(0,100000))}</pre><form class="dash-feedback-form" data-feedback="${escapeHtml(s.id)}"><textarea name="feedback" placeholder="Devolución para el alumno">${escapeHtml(s.feedback)}</textarea><input name="score" type="number" min="0" max="100" placeholder="Nota" value="${s.score ?? ''}"><button class="btn primary small">Guardar</button></form></div></div>`;
        }).join('') : '<p class="muted">Todavía no hay entregas.</p>';
        target.dataset.loaded = '1';
        target.querySelectorAll('[data-submission-artifact]').forEach(button => button.addEventListener('click', async () => {
          const select = target.querySelector(`[data-submission-version="${button.dataset.submissionArtifact}"]`);
          const version = Number(select?.value || 0);
          try {
            const artifact = await req(`/api/submissions/${button.dataset.submissionArtifact}/artifact?version=${version}`);
            await window.LogoRasterApp?.loadProject(artifact);
            $('dashboardOverlay').hidden = true;
            dashboardMessage(`Revisión v${version} abierta como copia independiente; el original entregado permanece intacto.`);
          } catch (err) { dashboardMessage(err.message); }
        }));
        target.querySelectorAll('[data-feedback]').forEach(form => form.addEventListener('submit', async ev => { ev.preventDefault(); const f=new FormData(form); try { await req(`/api/submissions/${form.dataset.feedback}/feedback`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({feedback:f.get('feedback'),score:f.get('score') === '' ? null : Number(f.get('score'))})}); dashboardMessage('Devolución guardada.'); } catch(err){dashboardMessage(err.message);} }));
      } catch (e) { dashboardMessage(e.message); }
    }));
  }
  async function loadUsage() {
    const host = $('usageReport');
    try {
      const data = await req(`/api/admin/usage?days=${$('usageDays').value}`);
      const t = data.totals, a = data.accounts;
      const columns = [['visit_registered', 'Con cuenta'], ['visit_guest', 'Invitados'], ['vcarve', 'V-Carve'], ['zdepth', 'Z-Depth'], ['stock', 'Simul. 3D']];
      const errors = e => ['vcarve', 'zdepth', 'stock'].reduce((sum, key) => sum + (e[key]?.errors || 0), 0);
      const seconds = value => value === null ? '—' : `${value.toLocaleString('es-ES')} s`;
      const row = (label, e) => `<tr><th scope="row">${escapeHtml(label)}</th>${columns.map(([key]) => `<td>${e[key]?.count || 0}</td>`).join('')}<td class="${errors(e) ? 'has-errors' : ''}">${errors(e)}</td></tr>`;
      const day = value => new Date(`${value}T12:00:00`).toLocaleDateString('es-ES', { weekday: 'short', day: 'numeric', month: 'short' });
      host.innerHTML = `<div class="usage-table"><table><thead><tr><th scope="col">Día</th>${columns.map(([, name]) => `<th scope="col">${name}</th>`).join('')}<th scope="col">Errores</th></tr></thead><tbody>${row('Total', t)}${data.days.map(d => row(day(d.day), d.events)).join('')}</tbody></table></div>
        <p class="muted">Tiempo medio: V-Carve ${seconds(t.vcarve.average_seconds)} · Z-Depth ${seconds(t.zdepth.average_seconds)} · Simulación 3D ${seconds(t.stock.average_seconds)}</p>
        <p class="muted">Cuentas ahora: ${a.teacher} de profesor · ${a.student} de alumno · ${a.guest} de invitado. Invitados eliminados en el periodo: ${t.guests_purged.count}.</p>
        <p class="muted">Las dos primeras columnas son entradas a la web, no personas distintas. Solo se guardan recuentos${data.since ? `, desde el ${new Date(`${data.since}T12:00:00`).toLocaleDateString('es-ES')}` : ''}.</p>`;
    } catch (e) { host.innerHTML = `<p class="muted">No se pudo cargar el uso: ${escapeHtml(e.message)}</p>`; }
  }
  async function showTeacherInvite() {
    try { const result = await req('/api/admin/teacher-invites', { method:'POST' }); dashboardMessage(`Invitación para nuevo profesor (caduca ${new Date(result.expires_at).toLocaleDateString('es-ES')}): ${result.code}. Cópiala ahora; solo se mostrará una vez.`); }
    catch(e) { dashboardMessage(e.message); }
  }
  function installDashboardControls() {
    $('dashboardOpen').addEventListener('click', () => { $('dashboardOverlay').hidden = false; loadDashboard().catch(e=>dashboardMessage(e.message)); });
    $('dashboardClose').addEventListener('click', () => $('dashboardOverlay').hidden = true);
    $('dashboardOverlay').addEventListener('click', e => { if(e.target === $('dashboardOverlay')) $('dashboardOverlay').hidden = true; });
    $('signOutBtn').addEventListener('click', async () => { try { await req('/api/auth/logout',{method:'POST'}); location.reload(); } catch(e) { dashboardMessage(e.message); } });
    $('saveProjectTop').addEventListener('click', async () => {
      const suggested = (window.LogoRasterApp?.getCurrentFilename() || 'programa.nc').replace(/\.nc$/i,'');
      const title = prompt('Nombre del proyecto:', window.LogoRasterApp?.getCurrentProjectTitle?.() || suggested);
      if (!title) return;
      const button=$('saveProjectTop');button.disabled=true;
      try {
        if(window.LogoRasterApp?.flushAutosave && !await window.LogoRasterApp.flushAutosave())throw new Error('No se pudo completar el guardado automático. Comprueba el estado del proyecto antes de guardar manualmente.');
        const payload=await window.LogoRasterApp?.exportProject();
        if(!payload)throw new Error('No se pudo preparar el proyecto para guardarlo.');
        payload.title=title.trim();
        const result=await req('/api/projects',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
        window.LogoRasterApp?.projectSaved(result.project);
        dashboardMessage(result.project.has_source_image
          ? 'Proyecto completo guardado: imagen original, parámetros CAM y programa NC.'
          : 'Proyecto guardado: parámetros CAM y programa NC.');
        await loadDashboard();
      } catch(e) { dashboardMessage(e.message); $('dashboardOverlay').hidden = false; }
      finally {button.disabled=false;}
    });
    $('createClassForm').addEventListener('submit', async e => { e.preventDefault(); try { const result=await req('/api/classrooms',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:$('className').value})}); $('className').value=''; await loadDashboard(); dashboardMessage(`Clase creada. Comparte este código con tus alumnos: ${result.classroom.join_code}`); } catch(err){dashboardMessage(err.message);} });
    $('usageDays').addEventListener('change', loadUsage);
    $('createTeacherInvite').addEventListener('click',showTeacherInvite);
    $('changePasswordForm').addEventListener('submit',async e=>{e.preventDefault();if($('newPassword').value!==$('newPasswordConfirm').value){dashboardMessage('Las nuevas contraseñas no coinciden.');return;}try{await req('/api/auth/change-password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({current_password:$('currentPassword').value,new_password:$('newPassword').value})});$('currentPassword').value='';$('newPassword').value='';$('newPasswordConfirm').value='';dashboardMessage('Contraseña cambiada. Las demás sesiones han sido cerradas.');}catch(err){dashboardMessage(err.message);}});
    $('joinClassForm').addEventListener('submit', async e => { e.preventDefault(); try { const result=await req('/api/classrooms/join',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code:$('joinClassCode').value})}); $('joinClassCode').value=''; await loadDashboard(); dashboardMessage(`Te has unido a ${result.classroom.name}.`); } catch(err){dashboardMessage(err.message);} });
    document.querySelectorAll('[data-open-mode]').forEach(btn => btn.addEventListener('click',()=>{window.LogoRasterApp?.setMode(btn.dataset.openMode);$('dashboardOverlay').hidden=true;}));
  }
  function updateRegisterRole(){const teacher=$('registerRole').value==='teacher';$('registerClassCodeWrap').hidden=teacher;$('registerTeacherCodeWrap').hidden=!teacher;$('registerSubmit').textContent=teacher?'Crear cuenta de profesor':'Crear cuenta de alumno';}
  function installAuthControls() {
    $('showLogin').addEventListener('click',()=>setAuthTab('login'));
    $('showRegister').addEventListener('click',()=>setAuthTab('register'));
    $('registerRole').addEventListener('change',updateRegisterRole);
    $('guestBtn').addEventListener('click',async()=>{
      $('authError').hidden=true;$('guestBtn').disabled=true;
      try{const result=await req('/api/auth/guest',{method:'POST'});setSignedIn(result.user);}
      catch(err){authError(err.message);}
      finally{$('guestBtn').disabled=false;}
    });
    $('loginForm').addEventListener('submit',async e=>{e.preventDefault();$('authError').hidden=true;$('loginSubmit').disabled=true;try{const result=await req('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:$('loginEmail').value,password:$('loginPassword').value})});setSignedIn(result.user);}catch(err){authError(err.message);}finally{$('loginSubmit').disabled=false;}});
    $('setupForm').addEventListener('submit',async e=>{e.preventDefault();$('authError').hidden=true;$('setupSubmit').disabled=true;try{const result=await req('/api/auth/setup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:$('setupName').value,email:$('setupEmail').value,password:$('setupPassword').value})});setSignedIn(result.user);}catch(err){authError(err.message);}finally{$('setupSubmit').disabled=false;}});
    $('registerForm').addEventListener('submit',async e=>{e.preventDefault();$('authError').hidden=true;if($('registerPassword').value!==$('registerPasswordConfirm').value){authError('Las contraseñas no coinciden.');return;}$('registerSubmit').disabled=true;try{const result=await req('/api/auth/register',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:$('registerName').value,email:$('registerEmail').value,password:$('registerPassword').value,class_code:$('registerClassCode').value||null,teacher_code:$('registerTeacherCode').value||null,role:$('registerRole').value})});setSignedIn(result.user);}catch(err){authError(err.message);}finally{$('registerSubmit').disabled=false;}});
  }
  async function start() {
    installAuthControls(); installDashboardControls();
    try { const result=await req('/api/auth/me'); setSignedIn(result.user); }
    catch { $('appShell').hidden=true; $('authGate').hidden=false; try { const status=await req('/api/auth/setup-status'); if(status.needed){$('authTabs').hidden=true;$('loginForm').hidden=true;$('registerForm').hidden=true;$('setupForm').hidden=false;$('authTitle').textContent='Configura LogoRaster';$('authCopy').textContent='Crea la cuenta principal del centro para comenzar.';} else setAuthTab('login'); } catch { setAuthTab('login'); } }
  }
  window.LogoRasterAccount = { start, get user(){return me;}, refresh:loadDashboard };
})();
