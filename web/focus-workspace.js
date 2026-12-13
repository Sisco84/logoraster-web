(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const app = () => window.LogoRasterApp;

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
    header.appendChild(nav);
    syncWorkspaceNavigation();
  }

  function syncWorkspaceNavigation() {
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

  function init() {
    document.body.classList.add('focus-workspace-on');
    buildWorkspaceNavigation();
    const v = $('mode-vcarve');
    const z = $('mode-zdepth');
    buildAdvancedPanel(v, ['vTip','vCutLength','vFeed','vPlunge','vRapid','vSpindle']);
    buildAdvancedPanel(z, ['zResolution','zGamma','zContrast','zAngleField','zTipField','zCutLength','zFeed','zPlunge'], ['#zBlackMaskOptions']);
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
