(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const app = () => window.LogoRasterApp;

  let toolLauncher = null;

  // V-Carve and Z-Depth calculate with the values typed in their own panels, which
  // can differ from the library selection: show what will really be used.
  function activeTool() {
    const mode = document.querySelector('.mode-view.active')?.id;
    const value = id => Number($(id)?.value || 0);
    const number = v => v.toLocaleString('es-ES', { maximumFractionDigits: 3 });
    if (mode === 'mode-vcarve') {
      return { name: 'V ' + number(value('vAngle')) + '°', type: 'V-bit', diameter: value('vDiameter') };
    }
    if (mode === 'mode-zdepth' && $('zToolType')) {
      const type = $('zToolType').value;
      const name = type === 'V-bit' ? 'V ' + number(value('zAngle')) + '°' : type === 'ball' ? 'Fresa esférica' : 'Fresa plana';
      return { name, type, diameter: value('zDiameter') };
    }
    return window.LogoRasterNCLibrary?.getSelectedTool?.();
  }

  function updateToolLauncher() {
    if (!toolLauncher) return;
    const tool = activeTool();
    const label = toolLauncher.querySelector('.focus-tool-current');
    const detail = toolLauncher.querySelector('.focus-tool-spec');
    if (label) label.textContent = tool?.name || 'Seleccionar herramienta';
    if (detail) {
      const type = tool?.type === 'V-bit' ? 'V-bit' : tool?.type === 'flat' ? 'Plana' : tool?.type === 'ball' ? 'Esférica' : '';
      const geometry = tool ? (type + ' · Ø ' + Number(tool.diameter || 0).toLocaleString('es-ES') + ' mm') : 'Biblioteca CAM';
      detail.textContent = geometry;
    }
    toolLauncher.title = tool
      ? 'Herramienta seleccionada: ' + tool.name + '. Abrir gestor unificado.'
      : 'Abrir gestor unificado de herramientas';
    toolLauncher.setAttribute('aria-label', tool ? 'Gestor de herramientas. Seleccionada: ' + tool.name : 'Abrir gestor de herramientas');
  }

  function buildWorkspaceNavigation() {
    const header = document.querySelector('.header-center');
    const source = document.querySelector('.sidebar');
    if (!header || !source || header.querySelector('.focus-mode-nav')) return;
    const nav = document.createElement('nav');
    nav.className = 'focus-mode-nav';
    nav.setAttribute('aria-label', 'Espacios de trabajo');
    source.querySelectorAll('.nav-item[data-mode], #navAula').forEach(original => {
      const tab = original.cloneNode(true);
      tab.removeAttribute('id');
      tab.classList.add('focus-mode-tab');
      const mode = tab.dataset.mode;
      tab.addEventListener('click', () => {
        if (mode && app() && typeof app().setMode === 'function') {
          app().setMode(mode);
        } else if (original.id === 'navAula' && $('dashboardOpen')) {
          $('dashboardOpen').click();
        }
      });
      nav.appendChild(tab);
    });
    toolLauncher = document.createElement('button');
    toolLauncher.type = 'button';
    toolLauncher.className = 'focus-tool-launcher';
    toolLauncher.innerHTML = '<span class="focus-tool-icon" aria-hidden="true">⚒</span><span class="focus-tool-copy"><b class="focus-tool-current">Cargando herramienta…</b><small class="focus-tool-spec">Biblioteca CAM</small></span><span class="focus-tool-chevron" aria-hidden="true">⌄</span>';
    toolLauncher.addEventListener('click', () => {
      if (window.LogoRasterNCLibrary?.open) {
        window.LogoRasterNCLibrary.open('tools');
      } else {
        const fallback = $('vOpenToolLibrary') || $('zOpenToolLibrary') || $('ncToolToggle');
        if (fallback) fallback.click();
      }
    });
    header.append(nav, toolLauncher);
    updateToolLauncher();
    syncWorkspaceNavigation();
  }

  function compactToolManager() {
    const pane = $('ncToolsPane');
    if (!pane) return;
    const cloud = pane.querySelector('.nc-tool-cloud-actions');
    if (cloud && !cloud.parentElement?.classList.contains('focus-tool-sync')) {
      const details = document.createElement('details');
      details.className = 'focus-tool-fold focus-tool-sync';
      const summary = document.createElement('summary');
      summary.textContent = 'Sincronización de cuenta';
      cloud.parentNode.insertBefore(details, cloud);
      details.append(summary, cloud);
    }
    const form = pane.querySelector('.nc-tool-form');
    if (!form) return;
    const profile = form.querySelector('.nc-tool-material-profile');
    if (profile && !profile.parentElement?.classList.contains('focus-tool-profiles')) {
      const details = document.createElement('details');
      details.className = 'focus-tool-fold focus-tool-profiles';
      const summary = document.createElement('summary');
      summary.textContent = 'Parámetros de corte por material · opcional';
      profile.parentNode.insertBefore(details, profile);
      details.append(summary, profile);
    }
    const notes = Array.from(form.querySelectorAll(':scope > .nc-library-footnote'));
    if (notes.length && !form.querySelector('.focus-tool-notes')) {
      const details = document.createElement('details');
      details.className = 'focus-tool-fold focus-tool-notes';
      const summary = document.createElement('summary');
      summary.textContent = 'Información y advertencias';
      notes[0].parentNode.insertBefore(details, notes[0]);
      details.appendChild(summary);
      notes.forEach(note => details.appendChild(note));
    }
  }

  function observeToolLibrary() {
    const list = $('ncToolLibraryList');
    if (list) new MutationObserver(updateToolLauncher).observe(list, {childList:true,subtree:true});
    const name = $('ncToolName');
    if (name) name.addEventListener('input', updateToolLauncher);
    ['ncToolSave','ncToolDuplicate','ncToolDelete','ncToolApplyCam','ncToolApply'].forEach(id => {
      const button = $(id);
      if (button) button.addEventListener('click', () => window.setTimeout(updateToolLauncher, 0));
    });
    const backdrop = $('ncLibraryBackdrop');
    if (backdrop) {
      const observer = new MutationObserver(() => {
        if (!backdrop.hidden && backdrop.dataset.tab === 'tools') compactToolManager();
      });
      observer.observe(backdrop, {attributes:true,attributeFilter:['hidden','data-tab']});
    }
    ['vAngle','vDiameter','zToolType','zAngle','zDiameter'].forEach(id => {
      ['input','change'].forEach(type => $(id)?.addEventListener(type, updateToolLauncher));
    });
    ['vImage','vImageAlt','vPreviewImage'].forEach(id => $(id)?.addEventListener(id === 'vPreviewImage' ? 'load' : 'change', () => window.setTimeout(updateToolLauncher, 0)));
    updateToolLauncher();
  }

  function syncWorkspaceNavigation() {
    updateToolLauncher();
    const active = document.querySelector('.mode-view.active');
    const mode = active ? active.id.replace('mode-', '') : 'vcarve';
    const dashboard = $('dashboardOverlay');
    const aulaOpen = !!(dashboard && !dashboard.hidden);
    document.querySelectorAll('.focus-mode-tab').forEach(tab => {
      const selected = tab.classList.contains('nav-aula')
        ? aulaOpen
        : tab.dataset.mode === mode;
      tab.classList.toggle('active', selected);
      tab.setAttribute('aria-selected', selected ? 'true' : 'false');
    });
  }

  function buildAdvancedPanel(view, ids, extraSelectors = []) {
    const column = view && view.querySelector('.settings-column');
    if (!column || column.querySelector('.focus-advanced-details')) return;
    const fields = document.createElement('div');
    fields.className = 'focus-advanced-fields';
    let count = 0;
    ids.forEach(id => {
      const input = $(id);
      if (!input) return;
      const field = input.matches('.field') ? input : input.closest('.field');
      if (!field || fields.contains(field)) return;
      field.classList.add('focus-advanced-field');
      fields.appendChild(field);
      count++;
    });
    extraSelectors.forEach(selector => {
      const node = view.querySelector(selector);
      if (node && !fields.contains(node)) {
        fields.appendChild(node);
        count++;
      }
    });
    if (!count) return;
    const details = document.createElement('details');
    details.className = 'focus-advanced-details';
    const summary = document.createElement('summary');
    summary.textContent = 'Parámetros avanzados';
    details.append(summary, fields);
    column.appendChild(details);
    column.querySelectorAll('.form-grid').forEach(grid => {
      if (!grid.children.length) grid.hidden = true;
    });
  }

  function addSettingsToggle(view) {
    const previewHead = view && view.querySelector('.preview-panel>.panel-head');
    const column = view && view.querySelector('.settings-column');
    if (!previewHead || !column || previewHead.querySelector('.focus-settings-toggle')) return;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'focus-settings-toggle';
    button.textContent = 'Ocultar ajustes';
    button.setAttribute('aria-expanded', 'true');
    button.addEventListener('click', () => {
      const hidden = view.classList.toggle('focus-settings-hidden');
      button.textContent = hidden ? 'Mostrar ajustes' : 'Ocultar ajustes';
      button.setAttribute('aria-expanded', hidden ? 'false' : 'true');
    });
    previewHead.appendChild(button);
  }

  // Without an image there is nothing to calculate: the same button asks for it.
  function guideEmptyState(view, prefix) {
    const empty = $(prefix + 'Empty'), generate = $(prefix + 'Generate'), file = $(prefix + 'Image');
    if (!view || !empty || !generate || !file) return;
    const sync = () => {
      view.classList.toggle('is-empty', !empty.hidden);
      generate.title = empty.hidden ? '' : 'Primero importa una imagen';
      window.dispatchEvent(new Event('logoraster:cam-state'));
    };
    new MutationObserver(sync).observe(empty, { attributes: true, attributeFilter: ['hidden'] });
    generate.addEventListener('click', event => {
      if (empty.hidden) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      file.click();
    }, true);
    sync();
  }

  function init() {
    document.body.classList.add('focus-workspace-on');
    buildWorkspaceNavigation();
    observeToolLibrary();
    const v = $('mode-vcarve');
    const z = $('mode-zdepth');
    buildAdvancedPanel(v, ['vTip','vCutLength','vFeed','vPlunge','vRapid','vSpindle']);
    buildAdvancedPanel(z, ['zResolution','zGamma','zContrast','zAngleField','zTipField','zCutLength','zFeed','zPlunge'], ['#zBlackMaskOptions']);
    const zExcludeBlack = $('zExcludeBlack');
    if (zExcludeBlack) zExcludeBlack.addEventListener('change', () => {
      const advanced = z && z.querySelector('.focus-advanced-details');
      if (zExcludeBlack.checked && advanced) advanced.open = true;
    });
    guideEmptyState(v, 'v');
    guideEmptyState(z, 'z');
    [v,z].forEach(view => {
      addSettingsToggle(view);
      if (!view) return;
      const observer = new MutationObserver(syncWorkspaceNavigation);
      observer.observe(view, {attributes:true, attributeFilter:['class']});
    });
    ['vOpenToolLibrary','zOpenToolLibrary'].forEach(id => {
      const button = $(id);
      if (button) button.textContent = 'Herramientas…';
    });
    const dashboard = $('dashboardOverlay');
    if (dashboard) {
      new MutationObserver(syncWorkspaceNavigation).observe(dashboard, {
        attributes:true, attributeFilter:['hidden']
      });
    }
    document.querySelectorAll('.mode-view').forEach(view => {
      const observer = new MutationObserver(syncWorkspaceNavigation);
      observer.observe(view, {attributes:true, attributeFilter:['class']});
    });
    syncWorkspaceNavigation();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, {once:true});
  } else {
    init();
  }
})();
