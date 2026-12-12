(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const app = () => window.LogoRasterApp;
  const isMobile = () => window.matchMedia('(max-width: 820px)').matches;
  const isDesktopWorkspace = () => window.matchMedia('(min-width: 981px)').matches;
  const svg = (body, viewBox='0 0 24 24') => '<svg viewBox="' + viewBox + '" aria-hidden="true" focusable="false" xmlns="http://www.w3.org/2000/svg"><g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + body + '</g></svg>';
  const icons = {
    vcarve: svg('<path d="M4 5h16M4 19h16M5 5l7 14L19 5"/>'),
    zdepth: svg('<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 9h16M4 14h16M9 4v16M14 4v16"/>'),
    nc: svg('<path d="m8 6-5 6 5 6M16 6l5 6-5 6M14 4l-4 16"/>'),
    aula: svg('<path d="M4 4h16v16H4zM8 8h8M8 12h8M8 16h5"/>'),
    undo: svg('<path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-2"/>'),
    redo: svg('<path d="m15 14 5-5-5-5"/><path d="M20 9H10a6 6 0 0 0 0 12h2"/>'),
    search: svg('<circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 5 5"/>'),
    play: svg('<path d="m7 4 13 8-13 8z"/>'),
    pause: svg('<path d="M8 5h3v14H8zM15 5h3v14h-3z"/>'),
    sun: svg('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.42 1.42M17.65 17.65l1.42 1.42M2 12h2M20 12h2M4.93 19.07l1.42-1.42M17.65 6.35l1.42-1.42"/>'),
    code: svg('<path d="m8 6-5 6 5 6M16 6l5 6-5 6M14 4l-4 16"/>'),
    simulation: svg('<path d="M3 4h18v16H3zM3 9h18M8 4v5M16 4v5"/>'),
    previous: svg('<path d="M6 5v14M19 5 8 12l11 7z"/>'),
    next: svg('<path d="M18 5v14M5 5l11 7-11 7z"/>'),
    reset: svg('<path d="M4 12a8 8 0 1 0 2.4-5.7L4 8"/><path d="M4 3v5h5"/>')
  };

  function node(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function button(className, label, action) {
    const el = node('button', className, label);
    el.type = 'button';
    if (action) el.addEventListener('click', action);
    return el;
  }
  function setIcon(el, markup, label) {
    if (!el) return;
    el.innerHTML = markup;
    if (label) {
      el.setAttribute('aria-label', label);
      el.title = label;
    }
  }
  function formatTime(seconds) {
    const total = Math.max(0, Math.round(Number(seconds) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    return h ? h + ' h ' + String(m).padStart(2, '0') + ' min' : (m ? m + ' min ' : '') + String(s).padStart(2, '0') + ' s';
  }
  function safeJson(value) {
    try { return JSON.parse(value || '{}'); } catch (_) { return {}; }
  }
  let mobileThemeAction = null;
  function setTheme(theme) {
    const chosen = theme === 'aula' ? 'aula' : 'dark';
    document.body.dataset.theme = chosen;
    const label = chosen === 'aula' ? 'Modo oscuro' : 'Modo claro';
    const toggle = $('aetherThemeToggle');
    if (toggle) {
      toggle.innerHTML = icons.sun + '<span>' + label + '</span>';
      toggle.setAttribute('aria-label', 'Cambiar a ' + label.toLowerCase());
      toggle.title = 'Cambiar a ' + label.toLowerCase();
      toggle.setAttribute('aria-pressed', chosen === 'aula' ? 'true' : 'false');
    }
    if (mobileThemeAction) mobileThemeAction.textContent = 'Cambiar a ' + label.toLowerCase();
    try { localStorage.setItem('logoraster-theme', chosen); } catch (_) {}
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = chosen === 'aula' ? '#f3f6fa' : '#0a0f1b';
  }

  function buildThemeAndAccount() {
    const header = document.querySelector('.top-header');
    if (!header) return;
    const themeButton = button('aether-theme-toggle', '', () => setTheme(document.body.dataset.theme === 'aula' ? 'dark' : 'aula'));
    themeButton.id = 'aetherThemeToggle';
    const headerRight = header.querySelector('.header-right');
    const aboutButton = $('aboutBtn');
    if (headerRight) headerRight.insertBefore(themeButton, aboutButton || null);
    else header.appendChild(themeButton);

    const mobileMenu = node('details', 'aether-account-menu');
    const summary = node('summary', '', 'Cuenta ▾');
    summary.setAttribute('aria-label', 'Abrir menú de cuenta');
    const menu = node('div', 'aether-account-popover');
    const account = $('accountName');
    const name = node('div', 'aether-account-name', account ? account.textContent : 'Cuenta');
    const actions = [
      ['Aula', () => $('dashboardOpen') && $('dashboardOpen').click()],
      ['Guardar proyecto', () => $('saveProjectTop') && $('saveProjectTop').click()],
      ['Salir', () => $('signOutBtn') && $('signOutBtn').click()]
    ];
    menu.appendChild(name);
    actions.forEach(([label, run]) => menu.appendChild(button('aether-account-action', label, () => { run(); mobileMenu.open = false; })));
    mobileThemeAction = button('aether-account-action', '', () => { setTheme(document.body.dataset.theme === 'aula' ? 'dark' : 'aula'); mobileMenu.open = false; });
    menu.appendChild(mobileThemeAction);
    mobileMenu.append(summary, menu);
    header.appendChild(mobileMenu);
    setTheme(document.body.dataset.theme || 'dark');
    if (account) {
      const observer = new MutationObserver(() => { name.textContent = account.textContent || 'Cuenta'; });
      observer.observe(account, { childList: true, characterData: true, subtree: true });
    }
  }

  function buildBottomNavigation() {
    const nav = node('nav', 'aether-bottom-nav');
    nav.setAttribute('aria-label', 'Navegación principal');
    const destinations = [
      { mode: 'vcarve', label: 'V-Carve', icon: icons.vcarve },
      { mode: 'zdepth', label: 'Z-Depth', icon: icons.zdepth },
      { mode: 'nc', label: 'NC Studio', icon: icons.nc },
      { mode: 'aula', label: 'Aula', icon: icons.aula }
    ];
    destinations.forEach(item => {
      const b = button('aether-bottom-item', '', () => {
        if (item.mode === 'aula') {
          if ($('dashboardOpen')) $('dashboardOpen').click();
        } else if (app()) app().setMode(item.mode);
        updateBottomNav();
        if (item.mode === 'nc') setNcLayout('simulation');
      });
      b.dataset.mode = item.mode;
      b.innerHTML = item.icon + '<span>' + item.label + '</span>';
      nav.appendChild(b);
    });
    document.body.appendChild(nav);
    updateBottomNav();
  }
  function updateBottomNav() {
    const dashboard = $('dashboardOverlay');
    const dashboardOpen = !!(dashboard && !dashboard.hidden);
    const mode = document.querySelector('.mode-view.active');
    const active = dashboardOpen ? 'aula' : (mode ? mode.id.replace('mode-', '') : 'vcarve');
    document.querySelectorAll('.aether-bottom-item').forEach(b => {
      const selected = b.dataset.mode === active;
      b.classList.toggle('active', selected);
      b.setAttribute('aria-current', selected ? 'page' : 'false');
    });
  }

  let currentCamStep = { v: 'image', z: 'image' };
  let actionbar;
  function setCamStep(prefix, step) {
    if (prefix !== 'v' && prefix !== 'z') return;
    currentCamStep[prefix] = step;
    const view = $('mode-' + (prefix === 'v' ? 'vcarve' : 'zdepth'));
    if (!view) return;
    view.dataset.aetherStep = step;
    const activeView = document.querySelector('.mode-view.active');
    document.body.classList.toggle('aether-sheet-open', isMobile() && activeView === view && step === 'settings');
    view.classList.remove('aether-step-image', 'aether-step-settings', 'aether-step-result');
    view.classList.add('aether-step-' + step);
    view.querySelectorAll('.aether-cam-step').forEach(b => {
      const active = b.dataset.step === step;
      b.classList.toggle('active', active);
      b.setAttribute('aria-current', active ? 'step' : 'false');
    });
    const close = view.querySelector('.aether-sheet-close');
    if (close) close.hidden = step !== 'settings';
    updateActionbar();
  }
  function closeCamSheet() {
    const prefix = document.querySelector('.mode-view.active#mode-vcarve') ? 'v' : 'z';
    setCamStep(prefix, 'image');
  }
  function addCamSteps(prefix, id) {
    const mode = $(id);
    if (!mode) return;
    // Keep the mobile image/settings/result state machine without rendering
    // the redundant 01/02/03 stepper on desktop.
    const preview = mode.querySelector('.preview-panel');
    const stage = mode.querySelector('.image-stage');
    const switcher = mode.querySelector('#vPreviewSwitch');
    if (prefix === 'v' && preview && stage && switcher) {
      // The view switch is moved out of the picture stage so it cannot cover the image.
      preview.insertBefore(switcher, stage.nextSibling);
    }
    mode.querySelectorAll('input[type="number"]').forEach(input => {
      if (!input.hasAttribute('inputmode')) input.setAttribute('inputmode', 'decimal');
    });
    const imageInput = $(prefix === 'v' ? 'vImage' : 'zImage');
    if (imageInput) imageInput.addEventListener('change', () => {
      // On phones, keep the uploaded workpiece visible. The lower contextual
      // action button opens the settings sheet only when the user asks for it.
      setCamStep(prefix, isMobile() ? 'image' : 'settings');
    });
    const output = $(prefix === 'v' ? 'vTime' : 'zTime');
    if (output) {
      const observer = new MutationObserver(() => {
        if (output.textContent && output.textContent !== '—') setCamStep(prefix, 'result');
        refreshCamBreakdown(prefix);
      });
      observer.observe(output, { childList: true, characterData: true, subtree: true, attributes: true });
    }
    setCamStep(prefix, 'image');
  }

  function buildCamRibbon(prefix, id) {
    const mode = $(id);
    const column = mode && mode.querySelector('.settings-column');
    if (!column || column.querySelector('.aether-cam-ribbon')) return;
    const panels = Array.from(column.querySelectorAll('.settings-panel'));
    if (!panels.length) return;

    const ribbon = node('div', 'aether-cam-ribbon');
    ribbon.setAttribute('role', 'region');
    ribbon.setAttribute('aria-label', prefix === 'v' ? 'Panel contextual de V-Carve' : 'Panel contextual de Z-Depth');

    const nav = node('div', 'aether-cam-ribbon-nav');
    nav.setAttribute('role', 'toolbar');
    nav.setAttribute('aria-label', 'Navegación de parámetros CAM');
    const navButtons = [];
    let activeIndex = 0;
    const setActive = index => {
      activeIndex = Math.max(0, Math.min(panels.length - 1, index));
      navButtons.forEach((item, i) => {
        const active = i === activeIndex;
        item.classList.toggle('active', active);
        item.setAttribute('aria-pressed', active ? 'true' : 'false');
      });
    };

    panels.forEach((panel, index) => {
      if (!panel.id) panel.id = 'aether-cam-' + prefix + '-section-' + (index + 1);
      const kicker = panel.querySelector('.panel-kicker');
      const heading = panel.querySelector('.panel-head h2');
      const rawLabel = kicker ? kicker.textContent.replace(/^\s*\d+\s*\/\s*/, '').trim() : '';
      const label = rawLabel || (heading ? heading.textContent.trim() : 'Sección ' + (index + 1));
      const tab = button('aether-cam-ribbon-tab', label.toLocaleLowerCase('es-ES').replace(/^./, ch => ch.toLocaleUpperCase('es-ES')), () => {
        const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        panel.scrollIntoView({ behavior: reducedMotion ? 'auto' : 'smooth', block: 'start' });
        setActive(index);
      });
      tab.setAttribute('aria-controls', panel.id);
      tab.setAttribute('aria-pressed', 'false');
      navButtons.push(tab);
      nav.appendChild(tab);
    });

    const toolLine = node('div', 'aether-cam-ribbon-tools');
    const toolMeta = node('div', 'aether-cam-tool-meta');
    const toolMark = node('span', 'aether-cam-tool-mark');
    toolMark.innerHTML = svg('<path d="M8 3h8v5l-2 2v5l-2 6-2-6v-5L8 8z"/><path d="M6 3h12"/>');
    const toolCopy = node('div', 'aether-cam-tool-copy');
    toolCopy.appendChild(node('span', 'aether-cam-tool-caption', 'Herramienta activa'));
    const toolSummary = node('span', 'aether-cam-tool-summary');
    toolSummary.setAttribute('aria-live', 'polite');
    toolCopy.appendChild(toolSummary);
    toolMeta.append(toolMark, toolCopy);

    const picker = node('div', 'aether-cam-ribbon-picker');
    const typeSelect = prefix === 'z' ? $('zToolType') : null;
    const typeField = typeSelect && typeSelect.closest('.field');
    if (typeField) {
      typeField.classList.add('aether-cam-ribbon-type-field');
      picker.appendChild(typeField);
    } else {
      picker.appendChild(node('span', 'aether-cam-ribbon-static-tool', 'Fresa en V'));
    }

    const libraryTrigger = $(prefix === 'v' ? 'vOpenToolLibrary' : 'zOpenToolLibrary');
    const libraryButton = button('aether-cam-library-btn', 'Biblioteca', () => {
      if (libraryTrigger) libraryTrigger.click();
    });
    libraryButton.setAttribute('aria-label', 'Abrir biblioteca de herramientas');
    libraryButton.title = 'Abrir biblioteca de herramientas';

    toolLine.append(toolMeta, picker, libraryButton);
    ribbon.append(nav, toolLine);
    column.insertBefore(ribbon, column.firstChild);

    const readNumber = fieldId => {
      const field = $(fieldId);
      if (!field || field.value === '') return null;
      const value = Number(field.value);
      return Number.isFinite(value) ? value : null;
    };
    const format = (value, digits = 2) => value === null ? '—' : value.toLocaleString('es-ES', { maximumFractionDigits: digits });
    const updateToolSummary = () => {
      const kind = prefix === 'v' ? 'V-bit' : (typeSelect ? typeSelect.value : 'V-bit');
      const labels = { 'V-bit': 'Fresa en V', flat: 'Fresa plana', ball: 'Fresa esférica' };
      const parts = [];
      if (kind === 'V-bit') {
        const angle = readNumber(prefix === 'v' ? 'vAngle' : 'zAngle');
        if (angle !== null) parts.push(format(angle, 0) + '°');
      }
      const diameter = readNumber(prefix === 'v' ? 'vDiameter' : 'zDiameter');
      if (diameter !== null) parts.push('Ø ' + format(diameter, 3) + ' mm');
      if (kind === 'V-bit') {
        const tip = readNumber(prefix === 'v' ? 'vTip' : 'zTip');
        if (tip !== null) parts.push('punta ' + format(tip, 2) + ' mm');
      }
      const length = readNumber(prefix === 'v' ? 'vCutLength' : 'zCutLength');
      if (length !== null) parts.push('Lc ' + format(length, 1) + ' mm');
      toolSummary.textContent = [labels[kind] || 'Herramienta', ...parts].join(' · ');
    };
    const watched = prefix === 'v'
      ? ['vAngle', 'vDiameter', 'vTip', 'vCutLength']
      : ['zToolType', 'zAngle', 'zDiameter', 'zTip', 'zCutLength'];
    watched.forEach(fieldId => {
      const field = $(fieldId);
      if (field) {
        field.addEventListener('input', updateToolSummary);
        field.addEventListener('change', updateToolSummary);
      }
    });
    updateToolSummary();
    setActive(0);

    let scrollFrame = 0;
    const updateActiveFromScroll = () => {
      if (scrollFrame) return;
      scrollFrame = requestAnimationFrame(() => {
        scrollFrame = 0;
        const bounds = column.getBoundingClientRect();
        const referenceY = bounds.top + Math.min(ribbon.offsetHeight + 36, Math.max(24, bounds.height * 0.34));
        let bestIndex = 0;
        let bestDistance = Infinity;
        panels.forEach((panel, index) => {
          const rect = panel.getBoundingClientRect();
          const distance = referenceY < rect.top ? rect.top - referenceY : referenceY > rect.bottom ? referenceY - rect.bottom : 0;
          if (distance < bestDistance) {
            bestDistance = distance;
            bestIndex = index;
          }
        });
        setActive(bestIndex);
      });
    };
    column.addEventListener('scroll', updateActiveFromScroll, { passive: true });
    window.addEventListener('resize', updateActiveFromScroll, { passive: true });
  }

  function addSheetBackdrop() {
    const backdrop = node('div', 'aether-sheet-backdrop');
    backdrop.id = 'aetherSheetBackdrop';
    backdrop.addEventListener('click', closeCamSheet);
    document.body.appendChild(backdrop);
  }

  function createActionbar() {
    actionbar = node('div', 'aether-mobile-actionbar');
    actionbar.id = 'aetherMobileActionbar';
    const action = button('aether-mobile-primary', 'Generar G-code', () => {
      const mode = document.querySelector('.mode-view.active');
      if (!mode) return;
      if (mode.id === 'mode-vcarve' && $('vGenerate')) $('vGenerate').click();
      else if (mode.id === 'mode-zdepth' && $('zGenerate')) $('zGenerate').click();
      else if (mode.id === 'mode-nc' && $('playBtn')) $('playBtn').click();
    });
    action.id = 'aetherMobilePrimary';
    // The active action is assigned centrally in updateActionbar().
    // Do not add a second click listener here: it used to toggle the CAM
    // sheet open and then immediately closed it in the onclick handler.
    const settings = button('aether-mobile-secondary', 'Ajustes');
    settings.id = 'aetherMobileSecondary';
    const speedWrap = node('label','aether-speed-wrap');
    speedWrap.appendChild(node('span','','Velocidad'));
    const speed = node('input','aether-speed-slider');
    speed.type = 'range'; speed.min = '0'; speed.max = '4'; speed.step = '1'; speed.value = '1';
    speed.id = 'aetherMobileSpeed'; speed.setAttribute('aria-label','Velocidad de simulación');
    const speedValues = ['0.5','1','2','5','10'];
    speed.addEventListener('input',() => {
      const select = $('ncSpeed');
      if (!select) return;
      select.value = speedValues[Number(speed.value)] || '1';
      select.dispatchEvent(new Event('change',{bubbles:true}));
    });
    const nativeSpeed = $('ncSpeed');
    if (nativeSpeed) nativeSpeed.addEventListener('change',() => {
      const index = speedValues.indexOf(nativeSpeed.value);
      speed.value = String(index < 0 ? 1 : index);
    });
    speedWrap.appendChild(speed);
    actionbar.append(action, speedWrap, settings);
    document.body.appendChild(actionbar);
    updateActionbar();
  }
  function updateActionbar() {
    if (!actionbar) return;
    const mode = document.querySelector('.mode-view.active');
    const isV = mode && mode.id === 'mode-vcarve';
    const isZ = mode && mode.id === 'mode-zdepth';
    const isNc = mode && mode.id === 'mode-nc';
    const primary = $('aetherMobilePrimary');
    const secondary = $('aetherMobileSecondary');
    if (isV || isZ) {
      primary.textContent = 'Generar G-code';
      secondary.textContent = currentCamStep[isV ? 'v' : 'z'] === 'settings' ? 'Cerrar ajustes' : 'Ajustes';
      secondary.onclick = () => {
        const prefix = isV ? 'v' : 'z';
        setCamStep(prefix, currentCamStep[prefix] === 'settings' ? 'image' : 'settings');
      };
    } else if (isNc) {
      const playing = $('playBtn') && $('playBtn').getAttribute('aria-label') === 'Pausar simulación';
      primary.innerHTML = (playing ? icons.pause : icons.play) + '<span>' + (playing ? 'Pausar' : 'Reproducir') + '</span>';
      primary.onclick = () => $('playBtn') && $('playBtn').click();
      secondary.innerHTML = '<span>+1 bloque</span>';
      secondary.onclick = () => $('nextBtn') && $('nextBtn').click();
    } else {
      primary.textContent = 'Abrir V-Carve';
      primary.onclick = () => app() && app().setMode('vcarve');
      secondary.textContent = 'Cerrar';
      secondary.onclick = () => $('dashboardClose') && $('dashboardClose').click();
    }
    actionbar.classList.toggle('is-nc', !!isNc);
    const speedWrap = actionbar.querySelector('.aether-speed-wrap');
    if (speedWrap) speedWrap.hidden = !isNc;
    document.body.classList.toggle('aether-sheet-open', isMobile() && ((isV && currentCamStep.v === 'settings') || (isZ && currentCamStep.z === 'settings')));
    actionbar.hidden = !(isV || isZ || isNc);
  }

  let ncLayout = isMobile() ? 'simulation' : 'split';
  let ratio = 0.46;
  function setNcLayout(layout, persist=true) {
    if (!['code','simulation','split'].includes(layout)) layout = 'split';
    ncLayout = layout;
    const container = document.querySelector('#mode-nc .nc-layout');
    if (container) container.dataset.aetherLayout = layout;
    document.querySelectorAll('.aether-layout-choice').forEach(b => {
      const active = b.dataset.layout === layout;
      b.classList.toggle('active', active);
      b.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    if (persist) {
      try { localStorage.setItem(isMobile() ? 'logoraster-nc-layout-mobile' : 'logoraster-nc-layout-desktop', layout); } catch (_) {}
    }
    if (layout !== 'code' && persist && app()) app().setMode('nc');
    window.dispatchEvent(new Event('resize'));
  }
  function buildNcLayoutControls() {
    const mode = $('mode-nc');
    const toolbar = mode && mode.querySelector('.nc-toolbar');
    const layout = mode && mode.querySelector('.nc-layout');
    if (!toolbar || !layout) return;
    const controls = node('div', 'aether-nc-layout-controls');
    controls.setAttribute('aria-label', 'Distribución del espacio de trabajo');
    [['code','Código',icons.code],['simulation','Simulación',icons.simulation],['split','Dividido',svg('<rect x="3" y="4" width="8" height="16" rx="1"/><rect x="13" y="4" width="8" height="16" rx="1"/>')]].forEach(([value,label,icon]) => {
      const b = button('aether-layout-choice', '', () => setNcLayout(value));
      b.dataset.layout = value;
      b.innerHTML = icon + '<span>' + label + '</span>';
      controls.appendChild(b);
    });
    const focus = button('aether-focus-toggle', 'Enfoque', () => {
      const focused = layout.classList.toggle('aether-focus-mode');
      focus.classList.toggle('active', focused);
      focus.setAttribute('aria-pressed', focused ? 'true' : 'false');
      if (focused) setNcLayout('simulation', false);
    });
    focus.setAttribute('aria-pressed','false');
    controls.appendChild(focus);
    toolbar.insertAdjacentElement('afterend', controls);

    const editor = layout.querySelector('.editor-panel');
    const simulation = layout.querySelector('.sim-panel');
    const divider = node('div', 'aether-nc-divider');
    divider.setAttribute('role','separator');
    divider.setAttribute('aria-orientation','vertical');
    divider.setAttribute('aria-label','Redimensionar editor y simulación');
    divider.tabIndex = 0;
    layout.insertBefore(divider, simulation);
    const applyRatio = (next) => {
      ratio = Math.max(0.28, Math.min(0.72, next));
      layout.style.setProperty('--aether-editor-ratio', ratio + 'fr');
      layout.style.setProperty('--aether-sim-ratio', (1 - ratio) + 'fr');
      try { localStorage.setItem('logoraster-nc-ratio', String(ratio)); } catch (_) {}
    };
    try {
      const stored = Number(localStorage.getItem('logoraster-nc-ratio'));
      if (Number.isFinite(stored) && stored >= .28 && stored <= .72) ratio = stored;
    } catch (_) {}
    applyRatio(ratio);
    let drag = null;
    divider.addEventListener('pointerdown', event => {
      if (isMobile() || layout.dataset.aetherLayout !== 'split') return;
      event.preventDefault();
      divider.setPointerCapture(event.pointerId);
      drag = { startX: event.clientX, startRatio: ratio, width: layout.getBoundingClientRect().width };
      divider.classList.add('dragging');
    });
    divider.addEventListener('pointermove', event => {
      if (!drag) return;
      applyRatio(drag.startRatio + (event.clientX - drag.startX) / Math.max(1, drag.width));
    });
    const stopDrag = () => { drag = null; divider.classList.remove('dragging'); };
    divider.addEventListener('pointerup', stopDrag);
    divider.addEventListener('pointercancel', stopDrag);
    divider.addEventListener('lostpointercapture', stopDrag);
    divider.addEventListener('keydown', event => {
      if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
      event.preventDefault();
      applyRatio(ratio + (event.key === 'ArrowRight' ? .025 : -.025));
    });

    const actions = toolbar.querySelector('.toolbar-actions');
    const file = actions && actions.querySelector('.file-btn');
    const save = $('ncSave');
    const validate = $('ncValidate');
    const stock = $('ncStock');
    const more = toolbar.querySelector('.nc-toolbar-more');
    const library = $('ncLibraryOpen');
    const groups = node('div','aether-command-groups');
    const group = (name, children) => {
      const g = node('div','aether-command-group');
      g.dataset.group = String(name).toLowerCase();
      g.appendChild(node('span','aether-command-label',name));
      children.forEach(child => { if (child) g.appendChild(child); });
      return g;
    };
    const layoutButtons = Array.from(controls.children);
    const editButtons = ['ncUndo','ncRedo','ncFind','ncExplain'].map(id => $(id)).filter(Boolean);
    const viewGroup = group('Vista', layoutButtons);
    const editGroup = group('Edición', editButtons);
    groups.append(group('Archivo',[file,save]),editGroup);
    if (actions && file && save) toolbar.insertBefore(groups, actions);

    const editorTools = layout.querySelector('.editor-tools');
    if(editorTools)[validate,library,$('ncDownload'),$('ncBlockToggle'),$('ncToolToggle')].forEach(el=>{if(el)editorTools.appendChild(el);});
    if(more)more.remove();
    const editorStatus = $('ncDirty');
    const editorHeadRight = layout.querySelector('.editor-head-right');
    const syncDesktopNcToolbar = () => {
      if (isDesktopWorkspace()) {
        if (viewGroup.parentElement !== groups) groups.appendChild(viewGroup);
        if (editGroup.parentElement !== groups) groups.appendChild(editGroup);
        editButtons.forEach(b => { if (b.parentElement !== editGroup) editGroup.appendChild(b); });
        if (more) more.remove();
        if (controls.parentElement) controls.remove();
        if (editorStatus && editorHeadRight && editorStatus.parentElement !== editorHeadRight) {
          editorStatus.classList.add('nc-editor-status-inline');
          editorHeadRight.appendChild(editorStatus);
        }
        if (editorTools) editorTools.classList.remove('nc-editor-tools-empty');
        document.body.classList.add('aether-desktop-workspace');
      } else {
        layoutButtons.forEach(b => controls.appendChild(b));
        if (viewGroup.parentElement) viewGroup.remove();
        if (editGroup.parentElement) editGroup.remove();
        if (more) more.remove();
        if (controls.parentElement !== toolbar) toolbar.insertAdjacentElement('afterend', controls);
        editButtons.forEach(b => { if (editorTools) editorTools.appendChild(b); });
        if (editorStatus && editorTools && editorStatus.parentElement !== editorTools) {
          editorStatus.classList.remove('nc-editor-status-inline');
          editorTools.appendChild(editorStatus);
        }
        if (editorTools) editorTools.classList.remove('nc-editor-tools-empty');
        document.body.classList.remove('aether-desktop-workspace');
      }
    };
    syncDesktopNcToolbar();
    window.addEventListener('resize', syncDesktopNcToolbar);

    let storedLayout = null;
    try { storedLayout = localStorage.getItem(isMobile() ? 'logoraster-nc-layout-mobile' : 'logoraster-nc-layout-desktop'); } catch (_) {}
    setNcLayout(storedLayout || (isMobile() ? 'simulation' : 'split'), false);
  }

  function organizeDesktopCamBars() {
    const modes = [
      { id:'mode-vcarve', filename:'vFilename', generate:'vGenerate', download:'vDownload' },
      { id:'mode-zdepth', filename:'zFilename', generate:'zGenerate', download:'zDownload' }
    ].map(cfg => {
      const mode = $(cfg.id);
      const toolbarActions = mode && mode.querySelector('.mode-toolbar .toolbar-actions');
      const dock = mode && mode.querySelector('.bottom-dock');
      const dockActions = dock && dock.querySelector('.dock-actions');
      const preview = cfg.id === 'mode-vcarve' && mode.querySelector('.preview-panel');
      const footer = preview && preview.querySelector('.preview-footer');
      const switcher = cfg.id === 'mode-vcarve' && $('vPreviewSwitch');
      return {
        ...cfg, mode, toolbarActions, dock, dockActions,
        file: toolbarActions && toolbarActions.querySelector('.file-btn'),
        filenameNode: $(cfg.filename), generateNode: $(cfg.generate), downloadNode: $(cfg.download),
        footer, switcher,
        toggles: footer && footer.querySelector('.toggle-line'),
        dimensions: $('vImageDimensions')
      };
    });
    const sync = () => {
      const desktop = isDesktopWorkspace();
      modes.forEach(cfg => {
        const {mode,toolbarActions,dock,dockActions,file,filenameNode,generateNode,downloadNode} = cfg;
        if (!toolbarActions || !dockActions || !file || !filenameNode || !generateNode || !downloadNode) return;
        if (desktop) {
          dock.classList.add('cam-command-dock');
          mode.classList.add('cam-desktop-compact');
          [file,filenameNode,generateNode].forEach(el => dockActions.insertBefore(el,downloadNode));
        } else {
          toolbarActions.append(file,filenameNode,generateNode);
          dock.classList.remove('cam-command-dock');
          mode.classList.remove('cam-desktop-compact');
        }
        if (cfg.id === 'mode-vcarve') {
          const {switcher,footer,toggles,dimensions} = cfg;
          if (switcher && footer && toggles && dimensions) {
            if (desktop) {
              toggles.classList.add('v-preview-options');
              dimensions.classList.add('v-preview-dimensions');
              switcher.append(toggles,dimensions);
              footer.classList.add('cam-preview-footer-relocated');
            } else {
              footer.append(toggles,dimensions);
              toggles.classList.remove('v-preview-options');
              dimensions.classList.remove('v-preview-dimensions');
              footer.classList.remove('cam-preview-footer-relocated');
            }
          }
        }
      });
    };
    sync();
    window.addEventListener('resize',sync);
  }

  function addPlaybackReadout() {
    const panel = document.querySelector('#mode-nc .sim-panel');
    const toolbar = panel && panel.querySelector('.sim-toolbar');
    const controls = $('trajectoryViewControls');
    if (!panel || !toolbar || !controls) return;

    const readout = node('div','aether-sim-readout');
    readout.innerHTML = '<span class="aether-sim-coords">X — · Y — · Z —</span><span class="aether-sim-modal">F — · S —</span>';
    toolbar.appendChild(readout);

    const timePanel = node('section','aether-time-estimate-panel');
    timePanel.setAttribute('aria-label','Tiempo estimado de ejecución del programa NC');
    timePanel.setAttribute('aria-live','polite');
    timePanel.innerHTML = '<div class="aether-time-estimate-main"><span>TIEMPO TOTAL ESTIMADO</span><strong class="aether-time-estimate-total">—</strong></div><div class="aether-time-estimate-detail"><span>Transcurrido <b class="aether-time-estimate-elapsed">—</b></span><span>Restante <b class="aether-time-estimate-remaining">—</b></span></div><div class="aether-time-estimate-track"><i></i></div>';
    const ncToolbar = document.querySelector('#mode-nc .nc-toolbar');
    if(ncToolbar)ncToolbar.appendChild(timePanel);else controls.appendChild(timePanel);
    const resetSimulation = $('resetBtn');
    if(resetSimulation&&controls.parentElement!==toolbar)resetSimulation.insertAdjacentElement('afterend',controls);

    const coordsLabel = readout.querySelector('.aether-sim-coords');
    const modalLabel = readout.querySelector('.aether-sim-modal');
    const totalLabel = timePanel.querySelector('.aether-time-estimate-total');
    const elapsedLabel = timePanel.querySelector('.aether-time-estimate-elapsed');
    const remainingLabel = timePanel.querySelector('.aether-time-estimate-remaining');
    const progressBar = timePanel.querySelector('.aether-time-estimate-track i');
    let cachedMoves = null, cachedDurations = [], cachedPlaybackDurations = [], cachedTotal = 0;

    function estimateProgramMoveSeconds(move) {
      const code = Number(move && move.code);
      if (code === 4) return Math.max(0, Number(move.dwell_seconds) || 0);
      const start = move && Array.isArray(move.start) ? move.start : [0,0,0];
      const end = move && Array.isArray(move.end) ? move.end : start;
      const dx = Number(end[0] || 0) - Number(start[0] || 0);
      const dy = Number(end[1] || 0) - Number(start[1] || 0);
      const dz = Number(end[2] || 0) - Number(start[2] || 0);
      if (code === 0) return Math.max(Math.abs(dx),Math.abs(dy),Math.abs(dz)) / 5000 * 60;
      const xy = Math.hypot(dx,dy);
      const distance = Math.hypot(dx,dy,dz);
      let feed = Number(move.feed) || 0;
      if (!(feed > 0)) feed = Math.abs(dz) > 1e-9 && xy <= .03 ? 800 : 3000;
      return distance / Math.max(feed,1) * 60;
    }
    function durationData(moves, Playback) {
      if (moves !== cachedMoves) {
        cachedMoves = moves;
        cachedDurations = [];
        cachedPlaybackDurations = [];
        cachedTotal = 0;
        const opts = { rapidFeed: 5000, defaultFeed: 3000 };
        moves.forEach(move => {
          const duration = estimateProgramMoveSeconds(move);
          cachedDurations.push(duration);
          cachedPlaybackDurations.push(Playback ? Playback.moveDuration(move,opts) : duration);
          cachedTotal += duration;
        });
      }
      return { durations: cachedDurations, playbackDurations: cachedPlaybackDurations, total: cachedTotal };
    }
    function update() {
      const snapshot = app() && app().getSimulationSnapshot ? app().getSimulationSnapshot() : null;
      if (!snapshot) return;
      const moves = snapshot.moves || [];
      const current = moves.length ? Math.max(0, Math.min(moves.length - 1, snapshot.currentMove || 0)) : -1;
      const move = current >= 0 ? moves[current] : null;
      if (move && move.end) coordsLabel.textContent = 'X ' + Number(move.end[0]).toFixed(3) + ' · Y ' + Number(move.end[1]).toFixed(3) + ' · Z ' + Number(move.end[2]).toFixed(3);
      let f = '—', s = '—';
      const code = $('ncCode') ? $('ncCode').value : '';
      const lines = code.split(/\r?\n/);
      const lineNumber = move ? Number(move.line) : 0;
      const modalText = lines.slice(0, Math.max(0,lineNumber)).join('\n');
      const fMatches = [...modalText.matchAll(/(?:^|\s)F\s*(-?\d+(?:\.\d+)?)/gi)];
      const sMatches = [...modalText.matchAll(/(?:^|\s)S\s*(-?\d+(?:\.\d+)?)/gi)];
      if (fMatches.length) f = fMatches[fMatches.length - 1][1];
      if (sMatches.length) s = sMatches[sMatches.length - 1][1];
      modalLabel.textContent = 'F ' + f + ' · S ' + s;

      const Playback = window.LogoRasterPlayback;
      const timing = durationData(moves, Playback);
      let elapsed = 0;
      for (let index = 0; index < current; index++) elapsed += timing.durations[index] || 0;
      if (current >= 0) {
        const expectedDuration = timing.durations[current] || 0;
        const playbackDuration = timing.playbackDurations[current] || expectedDuration;
        const fraction = playbackDuration > 0
          ? Math.max(0,Math.min(1,(Number(snapshot.moveElapsed)||0)/playbackDuration))
          : 1;
        elapsed += expectedDuration * fraction;
      }
      elapsed = Math.min(timing.total, elapsed);
      const remaining = Math.max(0, timing.total - elapsed);
      const hasMoves = moves.length > 0;
      totalLabel.textContent = hasMoves ? formatTime(timing.total) : '—';
      elapsedLabel.textContent = hasMoves ? formatTime(elapsed) : '—';
      remainingLabel.textContent = hasMoves ? formatTime(remaining) : '—';
      progressBar.style.width = (timing.total > 0 ? elapsed / timing.total * 100 : 0) + '%';
      timePanel.classList.toggle('has-program',hasMoves);
      updateTimelineMarkers(moves,Math.max(0,current));
    }
    const observer = new MutationObserver(update);
    ['ncPosition','nc3dPosition','ncLineLabel','ncBlockLabel','ncParseState'].forEach(id => {
      const el = $(id);
      if (el) observer.observe(el,{childList:true,characterData:true,subtree:true,attributes:true});
    });
    if ($('ncTimeline')) $('ncTimeline').addEventListener('input', update);
    if ($('ncCode')) $('ncCode').addEventListener('input', update);
    update();
    window.addEventListener('resize',update);
  }
    let timelineMarkerMoves = null;
  function updateTimelineMarkers(moves,current) {
    const row = document.querySelector('#mode-nc .timeline-row');
    if (!row) return;
    const marks = row.querySelector('.aether-timeline-markers') || node('div','aether-timeline-markers');
    if (timelineMarkerMoves === moves && marks.parentElement) return;
    timelineMarkerMoves = moves;
    marks.setAttribute('aria-hidden','true');
    marks.replaceChildren();
    const max = Math.max(1,moves.length - 1);
    const stride = Math.max(1,Math.floor(moves.length / 300));
    moves.forEach((move,index) => {
      if (index % stride !== 0) return;
      const mark = node('i','aether-timeline-mark ' + (move.code === 0 ? 'rapid' : (move.cutting ? 'cut' : 'other')));
      mark.style.left = (index / max * 100) + '%';
      mark.title = 'Línea ' + move.line + (move.code === 0 ? ' · rápido' : ' · avance');
      marks.appendChild(mark);
    });
    if (!marks.parentElement) row.appendChild(marks);
  }

  function renderTimeSuggestions(data, host) {
    if (!host) return;
    host.replaceChildren();
    const suggestions = Array.isArray(data.suggestions) ? data.suggestions : [];
    suggestions.forEach(value => host.appendChild(node('li','',String(value))));
  }

  function renderCamBreakdown(prefix) {
    const time = $(prefix === 'v' ? 'vTime' : 'zTime');
    if (!time) return;
    const data = safeJson(time.dataset.timeBreakdown);
    const detail = $(prefix + 'AetherTimeBreakdown');
    if (!detail) return;
    const total = Number(data.total_seconds) || 0;
    const groups = [
      ['Corte','cut_seconds','cut_text'],
      ['Entradas Z','entry_seconds','entry_text'],
      ['Rápidos','rapid_seconds','rapid_text'],
      ['Pausas','dwell_seconds','dwell_text'],
      ['Otros','other_seconds','other_text']
    ];
    const list = detail.querySelector('.aether-time-bars');
    if (!list) return;
    list.replaceChildren();
    renderTimeSuggestions(data, detail.querySelector('.aether-time-suggestions'));
    groups.forEach(([label,key,textKey]) => {
      const seconds = Number(data[key]) || 0;
      const item = node('div','aether-time-row');
      const head = node('div','aether-time-row-head');
      head.append(node('span','',label),node('b','',data[textKey] || formatTime(seconds)));
      const track = node('div','aether-time-track');
      const fill = node('span','');
      fill.style.width = (total > 0 ? seconds / total * 100 : 0) + '%';
      track.appendChild(fill);
      item.append(head,track);
      list.appendChild(item);
    });
    const totalEl = detail.querySelector('.aether-time-total');
    if (totalEl) totalEl.textContent = 'Total estimado: ' + (data.total_text || formatTime(total));
  }
  function addCamBreakdowns() {
    ['v','z'].forEach(prefix => {
      const dock = document.querySelector('#mode-' + (prefix === 'v' ? 'vcarve' : 'zdepth') + ' .bottom-dock');
      if (!dock) return;
      const detail = node('details','aether-cam-time-detail');
      detail.id = prefix + 'AetherTimeBreakdown';
      const summary = node('summary','','Desglose de tiempo de mecanizado');
      const body = node('div','aether-cam-time-body');
      const total = node('b','aether-time-total','Total estimado: —');
      const bars = node('div','aether-time-bars');
      const suggestions = node('ul','aether-time-suggestions');
      const caveat = node('small','aether-time-caveat','Estimación teórica; no incluye aceleraciones, cambios de herramienta ni retardos propios del control.');
      body.append(total,bars,suggestions,caveat);
      detail.append(summary,body);
      dock.insertAdjacentElement('afterend',detail);
      renderCamBreakdown(prefix);
    });
  }
  function collapseInspectorByDefault() {
    const body = $('inspectorBody');
    const toggle = $('inspectorToggle');
    const stockConfig = $('ncConfig');
    if (body) body.hidden = true;
    if (stockConfig) stockConfig.open = false;
    if (toggle) {
      toggle.setAttribute('aria-expanded','false');
      toggle.textContent = '＋ Inspector CNC · bajo demanda';
    }
  }

  function addInspectorExtensions() {
    const body = $('inspectorBody');
    const tabs = body && body.querySelector('.inspector-tabs');
    if (!body || !tabs) return;
    const statsTab = button('inspector-tab aether-inspector-tab','Estadísticas',() => showInspectorExtension('stats'));
    statsTab.dataset.aetherInspector = 'stats';
    const timeTab = button('inspector-tab aether-inspector-tab','Tiempos',() => showInspectorExtension('time'));
    timeTab.dataset.aetherInspector = 'time';
    tabs.append(statsTab,timeTab);

    const statsPane = node('div','inspector-pane aether-inspector-pane');
    statsPane.id = 'aetherInspectorStats';
    statsPane.hidden = true;
    statsPane.innerHTML = '<div class="aether-preflight"><h3>Preflight del programa</h3><div class="aether-preflight-items"></div><p>Comprobación de estructura e interpretación. No verifica fijaciones, colisiones reales, límites de máquina ni la seguridad del montaje.</p></div>';
    const timePane = node('div','inspector-pane aether-inspector-pane');
    timePane.id = 'aetherInspectorTime';
    timePane.hidden = true;
    timePane.innerHTML = '<div class="aether-nc-time"><h3>Desglose temporal</h3><b class="aether-time-total">Total estimado: —</b><div class="aether-time-bars"></div><ul class="aether-time-suggestions"></ul><small>Estimación geométrica teórica. No incluye aceleraciones ni retardos del control.</small></div>';
    body.append(statsPane,timePane);

    // Los cuatro tabs originales deben ocultar las dos extensiones Aether al cambiar de sección.
    document.querySelectorAll('.inspector-tab[data-inspector-tab]').forEach(tab => {
      tab.addEventListener('click', () => {
        if (tab.dataset.inspectorTab) {
          if ($('aetherInspectorStats')) $('aetherInspectorStats').hidden = true;
          if ($('aetherInspectorTime')) $('aetherInspectorTime').hidden = true;
        }
      });
    });
    const refresh = () => {
      renderPreflight();
      renderNcTime();
    };
    const observer = new MutationObserver(refresh);
    ['ncParseState','ncWarnings','ncDiagnostics','ncMoveCount'].forEach(id => {
      if ($(id)) observer.observe($(id),{childList:true,characterData:true,subtree:true,attributes:true});
    });
    if ($('ncCode')) $('ncCode').addEventListener('input',refresh);
    refresh();
  }
  function showInspectorExtension(which) {
    const body = $('inspectorBody');
    if (body && body.hidden && $('inspectorToggle')) $('inspectorToggle').click();
    document.querySelectorAll('.inspector-tab').forEach(b => b.classList.toggle('active',b.dataset.aetherInspector === which));
    document.querySelectorAll('.inspector-pane').forEach(p => p.hidden = true);
    const pane = $(which === 'stats' ? 'aetherInspectorStats' : 'aetherInspectorTime');
    if (pane) pane.hidden = false;
    if (which === 'stats') renderPreflight();
    else renderNcTime();
  }
  function renderPreflight() {
    const host = document.querySelector('#aetherInspectorStats .aether-preflight-items');
    if (!host) return;
    host.replaceChildren();
    const text = $('ncCode') ? $('ncCode').value.trim() : '';
    const parseLabel = $('ncParseState') ? $('ncParseState').textContent : '';
    const warningData = safeJson($('ncParseState') && $('ncParseState').dataset.warnings);
    const warnings = Array.isArray(warningData) ? warningData : [];
    const moveCount = app() && app().getSimulationSnapshot ? app().getSimulationSnapshot().moves.length : 0;
    const snapshot = app() && app().getPreflightSnapshot ? app().getPreflightSnapshot() : {};
    const metadata = snapshot.metadata || {};
    const analysis = snapshot.analysis;
    const diagnostics = analysis && Array.isArray(analysis.diagnostics) ? analysis.diagnostics : [];
    const dangerCount = diagnostics.filter(item => item && item[1] === 'peligro').length;
    const diagnosticWarnings = diagnostics.filter(item => item && item[1] === 'aviso').length;
    const bounds = snapshot.bounds;
    const hasToolMeta = ['TOOL_DIAMETER','TOOL_ANGLE','TOOL_TYPE','TOOL_TIP_DIAMETER']
      .some(key => metadata[key] !== undefined && metadata[key] !== null && metadata[key] !== '');
    const boundsNote = bounds
      ? 'X ' + Number(bounds.xmin).toFixed(2) + '…' + Number(bounds.xmax).toFixed(2) +
        ' · Y ' + Number(bounds.ymin).toFixed(2) + '…' + Number(bounds.ymax).toFixed(2) + ' mm'
      : 'Sin movimientos de corte con cotas';
    const checks = [
      {label:'Programa cargado', ok:!!text, pending:!text, note:text ? 'Texto NC disponible' : 'Abre o pega un programa'},
      {label:'Interpretación', ok:moveCount > 0 && parseLabel.includes('interpretado'), pending:!parseLabel || parseLabel.includes('Interpretando'), note:parseLabel || 'Pendiente'},
      {label:'Trayectoria', ok:moveCount > 0, pending:moveCount === 0, note:moveCount ? moveCount.toLocaleString('es-ES') + ' movimientos interpretados' : 'Sin movimientos interpretados'},
      {label:'Avisos del intérprete', ok:warnings.length === 0 && !!text, pending:!text, note:warnings.length ? warnings.length + ' avisos' : (text ? 'Sin avisos de interpretación' : 'Pendiente')},
      {label:'Diagnóstico CNC', ok:!!analysis && dangerCount === 0 && diagnosticWarnings === 0, pending:!analysis, note:!analysis ? 'Pulsa Validar para analizar' : dangerCount + ' peligros · ' + diagnosticWarnings + ' avisos'},
      {label:'Metadatos de herramienta', ok:hasToolMeta, pending:!hasToolMeta, note:hasToolMeta ? 'Hay metadatos de herramienta en el NC' : 'No incluidos; verifica la herramienta en el simulador'},
      {label:'Cotas de corte', ok:!!bounds, pending:!bounds, note:boundsNote}
    ];
    checks.forEach(item => {
      const row = node('div','aether-preflight-item ' + (item.ok ? 'ok' : item.pending ? 'pending' : 'warn'));
      const icon = node('b','aether-preflight-status',item.ok ? '✓' : item.pending ? '○' : '▲');
      row.append(icon,node('strong','',item.label),node('span','',item.note));
      host.appendChild(row);
    });
  }
  function renderNcTime() {
    const pane = $('aetherInspectorTime');
    if (!pane) return;
    const data = safeJson($('ncParseState') && $('ncParseState').dataset.timeBreakdown);
    const groups = [
      ['Corte','cut_seconds','cut_text'],
      ['Entradas Z','entry_seconds','entry_text'],
      ['Rápidos','rapid_seconds','rapid_text'],
      ['Pausas','dwell_seconds','dwell_text'],
      ['Otros','other_seconds','other_text']
    ];
    const list = pane.querySelector('.aether-time-bars');
    if (!list) return;
    list.replaceChildren();
    const total = Number(data.total_seconds) || 0;
    renderTimeSuggestions(data, pane.querySelector('.aether-time-suggestions'));
    groups.forEach(([label,key,textKey]) => {
      const seconds = Number(data[key]) || 0;
      const row = node('div','aether-time-row');
      const head = node('div','aether-time-row-head');
      head.append(node('span','',label),node('b','',data[textKey] || formatTime(seconds)));
      const track = node('div','aether-time-track');
      const fill = node('span','');
      fill.style.width = (total > 0 ? seconds / total * 100 : 0) + '%';
      track.appendChild(fill);
      row.append(head,track);
      list.appendChild(row);
    });
    const totalEl = pane.querySelector('.aether-time-total');
    if (totalEl) totalEl.textContent = 'Total estimado: ' + (data.total_text || '—');
  }

  function addToolProfileDiagram() {
    const form = document.querySelector('.nc-tool-form');
    if (!form) return;
    const panel = node('section','aether-tool-visual');
    panel.innerHTML = '<div class="aether-tool-visual-head"><b>Geometría de herramienta</b><span>Vista esquemática · no a escala</span></div><div class="aether-tool-visual-art"></div><p class="aether-tool-visual-caption"></p>';
    const fields = form.querySelector('.nc-tool-fields');
    if (fields) fields.insertAdjacentElement('afterend',panel);
    const update = () => {
      const kind = $('ncToolKind') ? $('ncToolKind').value : 'V-bit';
      const dia = Number($('ncToolDiameter') && $('ncToolDiameter').value) || 3.175;
      const angle = Number($('ncToolAngleLib') && $('ncToolAngleLib').value) || 90;
      const tip = Number($('ncToolTipLib') && $('ncToolTipLib').value) || 0;
      const length = Number($('ncToolCutLib') && $('ncToolCutLib').value) || 12;
      let shape = '<path d="M45 16 H75 L72 70 H48 Z" fill="rgba(68,195,192,.18)" stroke="currentColor" stroke-width="2"/>';
      let label = 'Fresa cilíndrica plana · Ø ' + dia + ' mm';
      if (kind === 'V-bit') {
        shape = '<path d="M45 14 H75 L61 67 L59 78 H61 L59 84 L56 78 H59 L45 67 Z" fill="rgba(68,195,192,.18)" stroke="currentColor" stroke-width="2"/><path d="M45 67 L59 84 L75 67" stroke="currentColor" stroke-width="1.5" fill="none"/>';
        label = 'V-bit ' + angle + '° · Ø ' + dia + ' mm · punta ' + tip + ' mm';
      } else if (kind === 'ball') {
        shape = '<path d="M45 14 H75 V63 Q75 82 60 82 Q45 82 45 63 Z" fill="rgba(68,195,192,.18)" stroke="currentColor" stroke-width="2"/>';
        label = 'Fresa esférica · Ø ' + dia + ' mm';
      }
      panel.querySelector('.aether-tool-visual-art').innerHTML = '<svg viewBox="0 0 120 100" role="img" aria-label="Perfil esquemático de la herramienta">' + shape + '<path d="M12 88 H108" stroke="currentColor" opacity=".45"/><path d="M90 14 V82 M87 14 H93 M87 82 H93" stroke="currentColor" opacity=".5" fill="none"/><text x="96" y="50" fill="currentColor" font-size="7">' + length.toFixed(1) + '</text></svg>';
      panel.querySelector('.aether-tool-visual-caption').textContent = label + ' · longitud de corte ' + length + ' mm';
    };
    ['ncToolKind','ncToolDiameter','ncToolAngleLib','ncToolTipLib','ncToolCutLib'].forEach(id => {
      if ($(id)) { $(id).addEventListener('input',update); $(id).addEventListener('change',update); }
    });
    update();
  }

  const planeDiagram = '<svg viewBox="0 0 180 110" role="img" aria-label="Planos de interpolación G17, G18 y G19"><g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M26 80V22M26 80h54M26 80l-15 12" /><path d="M100 80V22M100 80h54M100 80l-15 12"/><path d="M26 80h54M26 80V22M100 80h54M100 80V22"/></g><g fill="currentColor" font-size="9"><text x="10" y="15">G17 · XY</text><text x="90" y="15">G18 · XZ</text><text x="11" y="105">G19 · YZ</text></g></svg>';
  const arcDiagram = '<svg viewBox="0 0 180 110" role="img" aria-label="Direcciones de arco G2 y G3"><g fill="none" stroke="currentColor" stroke-width="2"><path d="M17 76 A48 48 0 0 1 111 76"/><path d="M111 76 A48 48 0 0 1 17 76" stroke-dasharray="4 3"/></g><path d="m104 69 8 7-10 4M23 67l-7 9 10 2" fill="none" stroke="currentColor" stroke-width="2"/><g fill="currentColor" font-size="10"><text x="23" y="20">G3 · antihorario</text><text x="23" y="101">G2 · horario</text></g></svg>';
  const cycleDiagram = '<svg viewBox="0 0 180 110" role="img" aria-label="Comparación ilustrativa de ciclos G81 y G83"><g fill="none" stroke="currentColor" stroke-width="2"><path d="M18 22H162M40 22V42L40 82M90 22V42L90 82M140 22V42L140 82"/><path d="M30 82H50M80 82H100M130 82H150" stroke-dasharray="3 3"/><path d="M90 40v12m-5-5 5 5 5-5M140 40v8m-5-5 5 5 5-5M140 58v-8m-5 5 5-5 5 5" /></g><g fill="currentColor" font-size="9"><text x="22" y="101">G81 · taladro</text><text x="103" y="101">G83 · peck</text></g></svg>';
  function addTutorialDiagrams() {
    const pane = $('ncTutorialsPane');
    if (!pane || pane.querySelector('.aether-lesson-diagrams')) return;
    const grid = node('div','aether-lesson-diagrams');
    [
      ['Planos de trabajo',planeDiagram],
      ['Interpolación circular',arcDiagram],
      ['Ciclos de taladrado',cycleDiagram]
    ].forEach(([title,markup]) => {
      const card = node('article','aether-diagram-card');
      card.append(node('b','',title));
      const art = node('div','aether-diagram-art');
      art.innerHTML = markup;
      card.appendChild(art);
      grid.appendChild(card);
    });
    pane.appendChild(grid);
  }
  function addTutorialInsertAction() {
    const detail = $('ncTutorialDetail');
    if (!detail || detail.querySelector('.aether-tutorial-insert')) return;
    const code = detail.querySelector('.nc-tutorial-code');
    if (!code) return;
    const heading = detail.querySelector('.nc-tutorial-code-heading') || code.parentElement;
    if (!heading) return;
    const insert = button('btn primary aether-tutorial-insert','Insertar y probar en NC Studio',() => {
      const value = code.textContent || '';
      if (app() && app().loadProgram) {
        app().loadProgram(value,'tutorial-aether.nc');
        if ($('ncLibraryBackdrop')) $('ncLibraryBackdrop').hidden = true;
      }
    });
    heading.appendChild(insert);
  }

  function addGutterMarkers() {
    const gutter = $('ncGutter');
    const code = $('ncCode');
    if (!gutter || !code || gutter.querySelector('.aether-gutter-marks')) return;
    const marks = node('div','aether-gutter-marks');
    marks.setAttribute('aria-hidden','true');
    gutter.appendChild(marks);
    let lastLength = -1;
    const render = () => {
      const text = code.value || '';
      if (text.length === lastLength) return;
      lastLength = text.length;
      marks.replaceChildren();
      const lines = text.split(/\r?\n/);
      lines.forEach((line,index) => {
        const code = line.replace(/\([^)]*\)/g,' ').replace(/;.*/,' ').trim();
        if (!code) return;
        let kind = '';
        if (/\bG0\b/i.test(code)) kind = 'rapid';
        else if (/\bG1\b/i.test(code)) kind = /(?:^|\s)Z\s*-?\d/i.test(code) && !/(?:^|\s)[XY]\s*-?\d/i.test(code) ? 'entry' : 'cut';
        if (!kind) return;
        const mark = node('i','aether-gutter-mark ' + kind);
        mark.style.top = (index * 19 + 17) + 'px';
        mark.title = 'Línea ' + (index + 1) + ' · ' + (kind === 'rapid' ? 'rápido' : kind === 'entry' ? 'entrada Z' : 'corte');
        marks.appendChild(mark);
      });
    };
    code.addEventListener('input',render);
    render();
  }

  function improveIconsAndControls() {
    document.querySelectorAll('.nav-item[data-mode="vcarve"] .nav-icon').forEach(el => el.innerHTML = icons.vcarve);
    document.querySelectorAll('.nav-item[data-mode="zdepth"] .nav-icon').forEach(el => el.innerHTML = icons.zdepth);
    document.querySelectorAll('.nav-item[data-mode="nc"] .nav-icon').forEach(el => el.innerHTML = icons.nc);
    document.querySelectorAll('.nav-aula .nav-icon').forEach(el => el.innerHTML = icons.aula);
    setIcon($('ncUndo'),icons.undo+'<span>Deshacer</span>','Deshacer');
    setIcon($('ncRedo'),icons.redo+'<span>Rehacer</span>','Rehacer');
    setIcon($('ncFind'),icons.search+'<span>Buscar</span>','Buscar en el programa');
    if ($('playBtn') && !$('playBtn').dataset.playing) {
      $('playBtn').innerHTML = icons.play;
      $('playBtn').setAttribute('aria-label','Reproducir simulación');
      $('playBtn').title = 'Reproducir simulación';
    }
    setIcon($('prevBtn'),icons.previous,'Movimiento anterior');
    setIcon($('nextBtn'),icons.next,'Siguiente movimiento');
    setIcon($('resetBtn'),icons.reset,'Reiniciar simulación');
    document.querySelectorAll('input[type="number"]').forEach(input => {
      if (!input.hasAttribute('inputmode')) input.setAttribute('inputmode','decimal');
    });
    document.querySelectorAll('.toggle-line input[type="checkbox"], .follow-label input[type="checkbox"]').forEach(input => {
      input.classList.add('aether-switch-input');
    });
  }

  function makeWarningInteractive() {
    const warning = $('ncWarnings');
    if (!warning) return;
    warning.setAttribute('role','button');
    warning.tabIndex = 0;
    warning.setAttribute('aria-label','Abrir avisos del programa NC');
    warning.title = 'Abrir avisos y diagnósticos del programa';
    const open = () => {
      const toggle = $('inspectorToggle');
      const body = $('inspectorBody');
      if (body && body.hidden && toggle) toggle.click();
      const tab = document.querySelector('.inspector-tab[data-inspector-tab="warnings"]');
      if (tab) tab.click();
      else {
        const pane = $('inspectorWarningsPane');
        if (pane) pane.hidden = false;
      }
    };
    warning.addEventListener('click',open);
    warning.addEventListener('keydown',event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); open(); }
    });
  }

  function updateMobileActionbarFromPlayback() {
    const play = $('playBtn');
    if (!play) return;
    const observer = new MutationObserver(updateActionbar);
    observer.observe(play,{attributes:true,attributeFilter:['aria-label']});
    if ($('ncTimeline')) $('ncTimeline').addEventListener('input',updateActionbar);
  }

  function init() {
    try {
      const saved = localStorage.getItem('logoraster-theme');
      setTheme(saved || 'dark');
    } catch (_) { setTheme('dark'); }
    buildThemeAndAccount();
    addSheetBackdrop();
    addCamSteps('v','mode-vcarve');
    addCamSteps('z','mode-zdepth');
    buildCamRibbon('v','mode-vcarve');
    buildCamRibbon('z','mode-zdepth');
    organizeDesktopCamBars();
    buildNcLayoutControls();
    buildBottomNavigation();
    createActionbar();
    addCamBreakdowns();
    addInspectorExtensions();
    collapseInspectorByDefault();
    addPlaybackReadout();
    addToolProfileDiagram();
    addTutorialDiagrams();
    const lessonObserver = $('ncTutorialDetail') ? new MutationObserver(addTutorialInsertAction) : null;
    if (lessonObserver) lessonObserver.observe($('ncTutorialDetail'),{childList:true,subtree:true});
    addTutorialInsertAction();
    addGutterMarkers();
    improveIconsAndControls();
    makeWarningInteractive();
    updateMobileActionbarFromPlayback();
    document.querySelectorAll('.nav-item[data-mode]').forEach(item => item.addEventListener('click',updateBottomNav));
    document.querySelectorAll('.mode-view').forEach(view => {
      const observer = new MutationObserver(() => { updateBottomNav(); updateActionbar(); });
      observer.observe(view,{attributes:true,attributeFilter:['class']});
    });
    const appShell = $('appShell');
    if (appShell) {
      const authObserver = new MutationObserver(() => document.body.classList.toggle('aether-auth-active', appShell.hidden));
      authObserver.observe(appShell,{attributes:true,attributeFilter:['hidden']});
      document.body.classList.toggle('aether-auth-active', appShell.hidden);
    }
    const observeOverlay = (id, bodyClass) => {
      const overlay = $(id);
      if (!overlay) return;
      const refresh = () => {
        document.body.classList.toggle(bodyClass, !overlay.hidden);
        updateBottomNav();
        updateActionbar();
      };
      new MutationObserver(refresh).observe(overlay,{attributes:true,attributeFilter:['hidden']});
      refresh();
    };
    observeOverlay('dashboardOverlay','aether-dashboard-active');
    observeOverlay('ncLibraryBackdrop','aether-library-active');
    window.addEventListener('resize',() => {
      const container = document.querySelector('#mode-nc .nc-layout');
      if (container && isMobile() && container.dataset.aetherLayout === 'split') {
        // Keep split mode user-selectable on phones, but simulation is the safe default.
      }
    });
    window.addEventListener('orientationchange',() => setNcLayout(ncLayout,false));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',init,{once:true});
  else init();
})();