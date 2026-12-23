(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const PlaybackCore = window.LogoRasterPlayback;
  if (!PlaybackCore) throw new Error('No se ha cargado el núcleo de reproducción de LogoRaster.');
  const warmStockRenderer = () => { if (window.Stock3D) window.Stock3D.supported(); };
  if ('requestIdleCallback' in window) window.requestIdleCallback(warmStockRenderer,{timeout:2200});
  else window.addEventListener('load',warmStockRenderer,{once:true});
  const state = {
    mode: 'vcarve', lastMode: 'nc', vImage: null, zImage: null, vAspect: 1, zAspect: 1,
    vOrigin: [0.5, 0.5], zOrigin: [0.5, 0.5], vPreviewMode: 'image', vPreviewTimer: null, vPreviewToken: 0, vDepthReady: false, vDepthCrop: null, vDepthGray: null, vDepthMax: 0, vFabricability: null, vCamera: {zoom:1,panX:0,panY:0,pointers:new Map(),pinch:null}, vHistogramBins: null, vToolpathMoves: [], vResidualImage: null, vResidualToken: 0, vResidualPending: false, ncText: '', ncName: '', moves: [],
    currentMove: 0, selectedLine: 1, playing: false, timer: null, lastTick: 0,
    moveElapsed: 0, hasPlaybackTime: false, followScrollFrame: null, followScrollTarget: null,
    parseTimer: null, decorTimer: null, parseToken: 0, dirty: false, simTab: 'trajectory', trajectoryView: '2d', trajectory3d: { yaw: 0.72, pitch: 0.78, zoom: 1, panX: 0, panY: 0 }, trajectory3dCache: null, trajectory3dProject: null, trajectory2d: { zoom: 1, panX: 0, panY: 0 },
    cachedCanvas: null, bounds: null, analysis: null, lastNcResult: null, operations: [], stockTimelineMoves:null, stockTimeline:null,
    editorFastMode: false, editorLines: [], virtualStart: -1, virtualEnd: -1, execHighlightEl: null, execGutterEl: null,
    undo: [], redo: [], skipInput: false, currentProjectId: null, currentProjectTitle: '', currentProjectRevision: null, projectEditToken: 0, autosaveTimer: null, autosaveRunning: false, autosaveConflict: false, recoveryTimer: null, camNeedsGeneration: false,
    vGeometryToken: 0, vGeometryTimer: null,
    stockRequestToken: 0, stockRequests: 0, machineProfile: {},
  };
  const originNames = [
    'Esquina superior izquierda','Centro superior','Esquina superior derecha',
    'Centro izquierdo','Centro','Centro derecho',
    'Esquina inferior izquierda','Centro inferior','Esquina inferior derecha'
  ];
  const originPoints = [[0,1],[.5,1],[1,1],[0,.5],[.5,.5],[1,.5],[0,0],[.5,0],[1,0]];
  let toastTimer = null;

  function toast(message, error=false) {
    const el = $('toast'); el.textContent = message; el.style.borderColor = error ? '#9a4f5b' : '#3a6179';
    el.classList.add('show'); clearTimeout(toastTimer); toastTimer=setTimeout(()=>el.classList.remove('show'),3600);
  }
  async function api(url, options={}) {
    const method=(options.method||'GET').toUpperCase();
    const headers=new Headers(options.headers||{});
    if(!['GET','HEAD','OPTIONS'].includes(method)){
      const csrf=document.cookie.split('; ').find(x=>x.startsWith('lr_csrf='))?.split('=').slice(1).join('=');
      if(csrf&&!headers.has('X-CSRF-Token'))headers.set('X-CSRF-Token',decodeURIComponent(csrf));
    }
    const response = await fetch(url, {...options,headers});
    // Read the body once: proxies answer with HTML while the server restarts.
    let body;
    try { body = await response.json(); }
    catch { body = {detail: response.ok?'El servidor ha devuelto una respuesta no válida.':`El servidor no está disponible ahora mismo (HTTP ${response.status}). Espera unos segundos y vuelve a intentarlo.`}; if(response.ok)throw new Error(body.detail); }
    if (!response.ok) { const detail=body.detail; const error=new Error(typeof detail==='string'?detail:(detail?.message||body.message||`Error HTTP ${response.status}`)); error.status=response.status; throw error; }
    return body;
  }
  function num(id) { return Number($(id).value); }
  function fmt(n, digits=1) { return Number(n || 0).toLocaleString('es-ES',{maximumFractionDigits:digits}); }
  function updateWorkflowSteps(){
    const steps=[...document.querySelectorAll('.header-center .step')];
    if(!steps.length)return;
    let active=0;
    if(state.mode==='nc')active=2;
    else{
      const prefix=state.mode==='zdepth'?'z':'v';
      const hasImage=prefix==='v'?!!state.vImage:!!state.zImage;
      const generated=!!state.lastOutput&&state.lastMode===prefix;
      active=generated?2:hasImage?1:0;
    }
    steps.forEach((step,index)=>{
      step.classList.toggle('done',index<active);
      step.classList.toggle('active',index===active);
    });
  }
  function syncRibbonActionStates() {
    document.querySelectorAll('[data-ribbon-click]').forEach(button=>{
      const target=$(button.dataset.ribbonClick);
      const nextDisabled=!!(target&&target.disabled);
      // Avoid redundant reflected-attribute writes. The observer below only
      // watches the original controls, but keeping this idempotent also makes
      // explicit refreshes cheap and prevents mutation churn.
      if(button.disabled!==nextDisabled)button.disabled=nextDisabled;
      const ariaDisabled=nextDisabled?'true':null;
      if(ariaDisabled){
        if(button.getAttribute('aria-disabled')!=='true')button.setAttribute('aria-disabled','true');
      }else if(button.hasAttribute('aria-disabled'))button.removeAttribute('aria-disabled');
    });
    document.querySelectorAll('[data-ribbon-toggle]').forEach(button=>{
      const target=$(button.dataset.ribbonToggle);
      const enabled=!!(target&&target.checked);
      button.classList.toggle('is-on',enabled);
      const ariaPressed=enabled?'true':'false';
      if(button.getAttribute('aria-pressed')!==ariaPressed)button.setAttribute('aria-pressed',ariaPressed);
    });
  }
  function focusRibbonTarget(id) {
    const target=$(id);
    if(!target)return;
    const container=target.closest('.settings-panel,.nc-config,.editor-panel')||target;
    container.scrollIntoView({block:'nearest',behavior:'smooth'});
    container.classList.add('ribbon-target-focus');
    const focusTarget=target.matches('input,select,textarea,button')
      ?target:target.querySelector('button,input,select,textarea');
    if(focusTarget)focusTarget.focus({preventScroll:true});
    window.setTimeout(()=>container.classList.remove('ribbon-target-focus'),1500);
  }
  function setMode(mode) {
    state.mode=mode;
    document.querySelectorAll('.nav-item[data-mode]').forEach(b=>{
      const selected=b.dataset.mode===mode;
      b.classList.toggle('active',selected);
      if(b.classList.contains('ribbon-mode-tab'))b.setAttribute('aria-selected',selected?'true':'false');
    });
    document.querySelectorAll('.mode-view').forEach(v=>v.classList.toggle('active',v.id===`mode-${mode}`));
    document.querySelectorAll('[data-ribbon-panel]').forEach(panel=>{
      const selected=panel.dataset.ribbonPanel===mode;
      panel.hidden=!selected;
      panel.classList.toggle('active',selected);
    });
    updateWorkflowSteps();
    syncRibbonActionStates();
    if(mode==='nc') { requestAnimationFrame(()=>state.trajectoryView==='3d'?resizeTrajectory3D():resizeTrajectory()); }
  }
  document.querySelectorAll('.nav-item[data-mode]').forEach(b=>b.addEventListener('click',()=>setMode(b.dataset.mode)));
  document.querySelectorAll('[data-ribbon-click]').forEach(button=>{
    button.addEventListener('click',()=>{
      const target=$(button.dataset.ribbonClick);
      if(target&&!target.disabled)target.click();
    });
  });
  document.querySelectorAll('[data-ribbon-focus]').forEach(button=>{
    button.addEventListener('click',()=>focusRibbonTarget(button.dataset.ribbonFocus));
  });
  document.querySelectorAll('[data-ribbon-toggle]').forEach(button=>{
    button.addEventListener('click',()=>{
      const target=$(button.dataset.ribbonToggle);
      if(target&&target.type==='checkbox')target.click();
      if(target&&target.type==='checkbox')button.classList.toggle('is-on',target.checked);
    });
  });
  const ribbonToggle=$('interfaceToggle');
  function setRibbonInterface(enabled) {
    document.body.classList.toggle('classic-interface',!enabled);
    if(ribbonToggle){
      ribbonToggle.textContent=enabled?'Interfaz clásica':'Espacio CAM';
      ribbonToggle.setAttribute('aria-label',enabled?'Cambiar a la interfaz clásica':'Volver al espacio CAM');
      ribbonToggle.title=enabled?'Cambiar a la interfaz clásica':'Volver al espacio CAM';
    }
    try{localStorage.setItem('lr-interface-mode',enabled?'ribbon':'classic');}catch(_error){}
  }
  if(ribbonToggle){
    let ribbonEnabled=true;
    try{ribbonEnabled=localStorage.getItem('lr-interface-mode')!=='classic';}catch(_error){}
    setRibbonInterface(ribbonEnabled);
    ribbonToggle.addEventListener('click',()=>setRibbonInterface(document.body.classList.contains('classic-interface')));
  }
  const ribbonStateObserver=new MutationObserver(syncRibbonActionStates);
  // Observe only the original command targets. Observing document.body also
  // sees the Ribbon's own disabled attributes, so copying a disabled state
  // back to a Ribbon button can trigger the observer repeatedly.
  const ribbonObservedTargets=[...new Set(
    [...document.querySelectorAll('[data-ribbon-click]')]
      .map(button=>$(button.dataset.ribbonClick)).filter(Boolean)
  )];
  ribbonObservedTargets.forEach(target=>{
    ribbonStateObserver.observe(target,{attributes:true,attributeFilter:['disabled']});
  });
  syncRibbonActionStates();
  $('navAula')?.addEventListener('click',()=>{$('dashboardOpen')?.click();});
  $('aboutBtn').onclick=()=>$('modalBackdrop').hidden=false;
  $('closeModal').onclick=$('modalOk').onclick=()=>$('modalBackdrop').hidden=true;
  $('modalBackdrop').addEventListener('click',e=>{if(e.target===$('modalBackdrop')) $('modalBackdrop').hidden=true;});

  function createOriginGrid(id, selected, callback, labelId) {
    const grid=$(id); grid.innerHTML='';
    originPoints.forEach((point,i)=>{
      const btn=document.createElement('button'); btn.type='button'; btn.className='origin-dot'+(i===4?' selected':'');
      btn.title=originNames[i]; btn.setAttribute('aria-label',originNames[i]); btn.innerHTML='●';
      btn.addEventListener('click',()=>{
        selected(point.slice()); [...grid.children].forEach((el,j)=>el.classList.toggle('selected',j===i));
        $(labelId).textContent=originNames[i]; callback(point.slice());
      });
      grid.appendChild(btn);
    });
    const idx=originPoints.findIndex(p=>p[0]===selected()[0]&&p[1]===selected()[1]);
    if(idx>=0){grid.children[idx].classList.add('selected');$(labelId).textContent=originNames[idx];}
  }
  createOriginGrid('vOriginGrid',()=>state.vOrigin,p=>{state.vOrigin=p;state.camNeedsGeneration=true;invalidateVToolpath();updateFrameReadout('v');renderVWorkpiece();scheduleVDepthPreview(180);setDirty(true);},'vOriginLabel');
  createOriginGrid('zOriginGrid',()=>state.zOrigin,p=>{state.zOrigin=p;state.camNeedsGeneration=true;updateFrameReadout('z');setDirty(true);},'zOriginLabel');

  function updateFrameReadout(prefix) {
    const w=num(prefix==='v'?'vWidth':'zWidth'), h=num(prefix==='v'?'vHeight':'zHeight');
    const origin=prefix==='v'?state.vOrigin:state.zOrigin;
    const x0=-origin[0]*w, y0=-origin[1]*h;
    const x1=x0+w, y1=y0+h;
    if(prefix==='v') {$('vStageDimension').textContent=`${fmt(w,2)} × ${fmt(h,2)} mm`;renderVWorkpiece();}
    else $('zCanvasInfo').textContent=`${fmt(w,2)} × ${fmt(h,2)} mm · X ${fmt(x0,1)}…${fmt(x1,1)} · Y ${fmt(y0,1)}…${fmt(y1,1)}`;
    if(prefix==='v') $('vStageOrigin').textContent=`Origen: ${originNames[originPoints.findIndex(p=>p[0]===origin[0]&&p[1]===origin[1])]}`;
  }
  function bindAspect(prefix) {
    const width=$(prefix==='v'?'vWidth':'zWidth'), height=$(prefix==='v'?'vHeight':'zHeight');
    let aspect=1;
    const uploadAspect=()=>prefix==='v'?state.vAspect:state.zAspect;
    width.addEventListener('input',()=>{if($(prefix==='v'?'vKeepRatio':'zKeepRatio').checked&&aspect>0)height.value=(num(prefix==='v'?'vWidth':'zWidth')/aspect).toFixed(2);updateFrameReadout(prefix);});
    height.addEventListener('input',()=>{if($(prefix==='v'?'vKeepRatio':'zKeepRatio').checked&&aspect>0)width.value=(num(prefix==='v'?'vHeight':'zHeight')*aspect).toFixed(2);updateFrameReadout(prefix);});
    const updateAspect=()=>{aspect=uploadAspect();};
    return updateAspect;
  }
  const updateVAspect=bindAspect('v'), updateZAspect=bindAspect('z');
  $('vKeepRatio').addEventListener('change',()=>{if($('vKeepRatio').checked&&state.vAspect>0)$('vHeight').value=(num('vWidth')/state.vAspect).toFixed(2);updateFrameReadout('v');});
  $('zKeepRatio').addEventListener('change',()=>{if($('zKeepRatio').checked&&state.zAspect>0)$('zHeight').value=(num('zWidth')/state.zAspect).toFixed(2);updateFrameReadout('z');});
  ['vWidth','vHeight','zWidth','zHeight'].forEach(id=>$(id).addEventListener('input',()=>updateFrameReadout(id[0])));

  function renderVWorkpiece(){
    const stage=$('vStage'),wrap=$('vWorkpieceViewport'),img=$('vPreviewImage'),depth=$('vDepthCanvas'),overlay=$('vOverlayCanvas');
    if(!stage||!wrap||!overlay)return;
    const useDepth=state.vPreviewMode==='depth'&&state.vDepthReady;
    const source=useDepth?depth:img;
    if(!state.vImage||!source||(!useDepth&&(!img.naturalWidth||!img.naturalHeight))||(useDepth&&(!depth.width||!depth.height))){wrap.hidden=true;return;}
    const width=useDepth?depth.width:img.naturalWidth,height=useDepth?depth.height:img.naturalHeight;
    const aspect=width/Math.max(1,height),maxW=stage.clientWidth*.9;
    const mobile=window.matchMedia('(max-width:720px)').matches;
    const switchPanel=$('vPreviewSwitch');
    const availableH=mobile&&!switchPanel.hidden&&stage.contains(switchPanel)?stage.clientHeight-switchPanel.offsetHeight-24:stage.clientHeight*.82;
    const maxH=Math.max(100,availableH);
    let drawW=Math.min(maxW,maxH*aspect),drawH=drawW/aspect;
    if(!Number.isFinite(drawW)||drawW<=0||drawH<=0)return;
    wrap.hidden=false;wrap.style.width=drawW+'px';wrap.style.height=drawH+'px';
    img.hidden=useDepth;depth.hidden=!useDepth;
    overlay.width=width;overlay.height=height;overlay.style.width='100%';overlay.style.height='100%';
    const ctx=overlay.getContext('2d');ctx.clearRect(0,0,width,height);
    // Keep both views in the full workpiece frame. The depth pixels are
    // clipped to the active area, not used to redefine the XY stock bounds.
    const crop={x:0,y:0,width,height,sourceWidth:width,sourceHeight:height};
    const fullW=Math.max(.001,num('vWidth')),fullH=Math.max(.001,num('vHeight'));
    const fx=state.vOrigin[0],fy=state.vOrigin[1],step=10;
    if($('vGrid').checked){
      const cssScale=width/Math.max(1,drawW);
      ctx.lineWidth=Math.max(.5,cssScale);ctx.strokeStyle='rgba(16,190,196,.38)';ctx.beginPath();
      const pxPerMm=crop.sourceWidth/fullW,pyPerMm=crop.sourceHeight/fullH;
      const originX=fx*crop.sourceWidth-crop.x,originY=(1-fy)*crop.sourceHeight-crop.y;
      const sx=step*pxPerMm,sy=step*pyPerMm;
      if(sx>2)for(let x=originX-Math.ceil(originX/sx)*sx;x<=width;x+=sx){if(x>=0){ctx.moveTo(x,0);ctx.lineTo(x,height);}}
      if(sy>2)for(let y=originY-Math.ceil(originY/sy)*sy;y<=height;y+=sy){if(y>=0){ctx.moveTo(0,y);ctx.lineTo(width,y);}}
      ctx.stroke();
      ctx.strokeStyle='rgba(16,190,196,.72)';ctx.lineWidth=Math.max(.75,cssScale*1.35);ctx.beginPath();
      const majorStep=50,majorX=majorStep*pxPerMm,majorY=majorStep*pyPerMm;
      if(majorX>2)for(let x=originX-Math.ceil(originX/majorX)*majorX;x<=width;x+=majorX){if(x>=0){ctx.moveTo(x,0);ctx.lineTo(x,height);}}
      if(majorY>2)for(let y=originY-Math.ceil(originY/majorY)*majorY;y<=height;y+=majorY){if(y>=0){ctx.moveTo(0,y);ctx.lineTo(width,y);}}
      ctx.stroke();

      // Coordinate labels every 50 mm, measured from the selected XY origin.
      const fontCss=window.matchMedia('(max-width:720px)').matches?10:11;
      const fontSize=fontCss*cssScale,pad=4*cssScale,bh=fontSize+5*cssScale;
      ctx.save();ctx.font='600 '+fontSize+'px sans-serif';ctx.textBaseline='top';
      const label=(value)=>Math.abs(value)<.01?'0':(value>0?'+':'')+String(Math.round(value));
      const badge=(text,x,y)=>{
        const tw=ctx.measureText(text).width;
        const bx=Math.max(1,Math.min(width-tw-pad*2-1,x));
        const by=Math.max(1,Math.min(height-bh-1,y));
        ctx.fillStyle='rgba(5,17,28,.78)';ctx.fillRect(bx,by,tw+pad*2,bh);
        ctx.fillStyle='rgba(181,239,239,.96)';ctx.fillText(text,bx+pad,by+2);
      };
      if(majorX>2){
        const first=Math.ceil(-originX/majorX),last=Math.floor((width-originX)/majorX);
        for(let n=first;n<=last;n++){const x=originX+n*majorX;badge(label(n*majorStep),x+3,3);}
      }
      if(majorY>2){
        const first=Math.ceil((originY-height)/majorY),last=Math.floor(originY/majorY);
        for(let n=first;n<=last;n++){const y=originY-n*majorY;badge(label(n*majorStep),3,y+3);}
      }
      ctx.restore();
    }
    drawVResidualPreview(ctx,width,height);
    drawVToolpath(ctx,width,height,crop);
    // A single marker follows the selected XY origin. No permanent centre
    // point is drawn, so the preview cannot show two competing references.
    let markerLayer=wrap.querySelector('.v-origin-marker-layer');
    if(!markerLayer){
      markerLayer=document.createElement('div');
      markerLayer.className='v-origin-marker-layer';
      markerLayer.setAttribute('aria-hidden','true');
      markerLayer.style.cssText='position:absolute;inset:0;width:100%;height:100%;overflow:visible;pointer-events:none;z-index:20;';
      wrap.appendChild(markerLayer);
    }
    markerLayer.replaceChildren();
    const ox=fx*width,oy=(1-fy)*height;
    const marker=document.createElement('span');
    marker.style.cssText='position:absolute;left:'+(ox*drawW/width)+'px;top:'+(oy*drawH/height)+'px;transform:translate(-50%,-50%);display:block;width:10px;height:10px;border-radius:50%;box-sizing:border-box;background:#ff941f;border:2px solid #fff;box-shadow:0 0 0 1.5px rgba(7,15,25,.96),0 0 5px 1px rgba(255,132,24,.55);';
    const tag=document.createElement('span');tag.textContent='X0 Y0';
    tag.style.cssText='position:absolute;left:9px;top:-10px;padding:2px 4px;border:1px solid rgba(255,190,112,.8);border-radius:4px;background:rgba(5,14,24,.94);color:#fff3df;font:700 10px/1.2 sans-serif;white-space:nowrap;box-shadow:0 1px 5px rgba(0,0,0,.5);';
    marker.appendChild(tag);markerLayer.appendChild(marker);
    wrap.style.transform='translate('+state.vCamera.panX+'px,'+state.vCamera.panY+'px) scale('+state.vCamera.zoom+')';
    updateVZoomLabel();
  }
  function drawVToolpath(ctx,width,height,crop){
    if(!$('vShowToolpath')?.checked||!state.vToolpathMoves.length)return;
    const fullW=Math.max(.001,num('vWidth')),fullH=Math.max(.001,num('vHeight'));
    const fx=state.vOrigin[0],fy=state.vOrigin[1];
    const px=x=>((x+fx*fullW)/fullW)*crop.sourceWidth-crop.x;
    const py=y=>((1-(y+fy*fullH)/fullH)*crop.sourceHeight)-crop.y;
    ctx.save();ctx.beginPath();ctx.rect(0,0,width,height);ctx.clip();
    ctx.lineCap='round';ctx.lineJoin='round';ctx.lineWidth=Math.max(2.5,width/360);
    for(const move of state.vToolpathMoves){
      if(!move?.start||!move?.end)continue;
      const x1=px(Number(move.start[0])),y1=py(Number(move.start[1]));
      const x2=px(Number(move.end[0])),y2=py(Number(move.end[1]));
      if(![x1,y1,x2,y2].every(Number.isFinite)||Math.hypot(x2-x1,y2-y1)<.25)continue;
      const rapid=move.code===0||!move.cutting;
      ctx.strokeStyle=rapid?'rgba(255,190,92,.94)':'rgba(34,221,209,.96)';
      ctx.setLineDash(rapid?[Math.max(5,width/90),Math.max(3,width/160)]:[]);
      ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke();
    }
    ctx.restore();
  }
  function clearVResidualPreview(){
    state.vResidualToken++;
    state.vResidualPending=false;
    state.vResidualImage=null;
    const toggle=$('vResidualToggle'),checkbox=$('vShowResidual');
    if(toggle)toggle.hidden=true;
    if(checkbox)checkbox.checked=false;
  }
  function setVResidualPreview(encoded,planner){
    clearVResidualPreview();
    if(planner!=='centerline'||!encoded)return;
    const token=++state.vResidualToken;
    state.vResidualPending=true;
    const image=new Image();
    image.onload=()=>{
      if(token!==state.vResidualToken)return;
      state.vResidualPending=false;
      state.vResidualImage=image;
      $('vResidualToggle').hidden=false;
      $('vShowResidual').checked=true;
      renderVWorkpiece();
    };
    image.onerror=()=>{
      if(token!==state.vResidualToken)return;
      clearVResidualPreview();
      toast('No se pudo cargar el mapa de restos estimados.',true);
    };
    image.src='data:image/png;base64,'+encoded;
  }
  function drawVResidualPreview(ctx,width,height){
    if(!$('vShowResidual')?.checked||!state.vResidualImage)return;
    ctx.save();
    ctx.imageSmoothingEnabled=false;
    ctx.drawImage(state.vResidualImage,0,0,width,height);
    ctx.restore();
  }

  function getVToolpathSignature(){
    return JSON.stringify({
      imageName:state.vImage?.name||'',imageSize:state.vImage?.size||0,imageModified:state.vImage?.lastModified||0,
      width:num('vWidth'),height:num('vHeight'),keepRatio:$('vKeepRatio').checked,threshold:num('vThreshold'),invert:$('vInvert').checked,crop:$('vCrop').checked,
      depth:num('vDepth'),step:num('vStep'),planner:$('vPlanner').value,angle:num('vAngle'),diameter:num('vDiameter'),tip:num('vTip'),
      cutLength:num('vCutLength'),feed:num('vFeed'),plunge:num('vPlunge'),rapid:num('vRapid'),spindle:num('vSpindle'),
      origin:state.vOrigin.slice()
    });
  }
  function invalidateVToolpath(){
    if(!state.vToolpathMoves.length&&!state.vResidualImage&&!state.vResidualPending)return;
    restoreVOriginalPreview();
    state.vToolpathMoves=[];
    $('vToolpathToggle').hidden=true;$('vShowToolpath').checked=false;
    clearVResidualPreview();
    renderVWorkpiece();
    toast('Trayectoria y restos estimados ocultos: han cambiado los parámetros CAM. Vuelve a generar el NC para actualizarlos.');
  }
  function updateVZoomLabel(){const label=$('vZoomLabel');if(label)label.textContent=Math.round(state.vCamera.zoom*100)+' %';}
  function zoomVAt(nextZoom,clientX=null,clientY=null){
    const stage=$('vStage'),old=state.vCamera.zoom,next=Math.max(.25,Math.min(8,nextZoom)),rect=stage.getBoundingClientRect();
    if(Math.abs(next-old)<1e-5)return;
    const cx=clientX===null?rect.left+stage.clientWidth/2:clientX,cy=clientY===null?rect.top+stage.clientHeight/2:clientY;
    const px=cx-rect.left-stage.clientWidth/2,py=cy-rect.top-stage.clientHeight/2;
    state.vCamera.panX=px-(px-state.vCamera.panX)*next/old;
    state.vCamera.panY=py-(py-state.vCamera.panY)*next/old;
    state.vCamera.zoom=next;renderVWorkpiece();
  }
  function resetVView(){state.vCamera.zoom=1;state.vCamera.panX=0;state.vCamera.panY=0;renderVWorkpiece();updateVZoomLabel();}
  function updateVDepthHover(event){
    const readout=$('vDepthReadout'),wrap=$('vWorkpieceViewport'),crop=state.vDepthCrop;
    if(state.vPreviewMode!=='depth'||!state.vDepthReady||!state.vDepthGray||!crop||!wrap||wrap.hidden){
      readout.hidden=true;return;
    }
    const rect=wrap.getBoundingClientRect();
    if(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom){
      readout.hidden=true;return;
    }
    const sourceX=Math.floor((event.clientX-rect.left)/Math.max(1,rect.width)*crop.sourceWidth);
    const sourceY=Math.floor((event.clientY-rect.top)/Math.max(1,rect.height)*crop.sourceHeight);
    if(sourceX<crop.x||sourceY<crop.y||sourceX>=crop.x+crop.width||sourceY>=crop.y+crop.height){
      readout.hidden=true;return;
    }
    const px=sourceX-crop.x,py=sourceY-crop.y;
    const sampleX=sourceX+.5,sampleY=sourceY+.5;
    const width=Math.max(0.001,num('vWidth')),height=Math.max(0.001,num('vHeight'));
    const x=-state.vOrigin[0]*width+(sampleX/crop.sourceWidth)*width;
    const y=-state.vOrigin[1]*height+(1-sampleY/crop.sourceHeight)*height;
    const gray=state.vDepthGray[py*crop.width+px];
    const z=-state.vDepthMax*(1-gray/255);
    $('vDepthReadout').textContent='X '+fmt(x,2)+' mm   Y '+fmt(y,2)+' mm   Z '+fmt(z,3)+' mm';
    const stageRect=$('vStage').getBoundingClientRect();
    readout.style.left=Math.max(8,Math.min($('vStage').clientWidth-250,event.clientX-stageRect.left+14))+'px';
    readout.style.top=Math.max(52,Math.min($('vStage').clientHeight-42,event.clientY-stageRect.top+14))+'px';
    readout.hidden=false;
  }
  (function initVNavigation(){
    const stage=$('vStage'),pointers=state.vCamera.pointers;
    stage.addEventListener('pointerdown',e=>{
      if(!state.vImage||e.target.closest('.v-preview-switch,.v-zoom-controls'))return;
      e.preventDefault();$('vDepthReadout').hidden=true;stage.setPointerCapture(e.pointerId);
      pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
      if(pointers.size===2){const [a,b]=[...pointers.values()];state.vCamera.pinch={distance:Math.max(1,pointerDistance(a,b)),midpoint:pointerMidpoint(a,b)};}
      stage.classList.add('is-panning');
    });
    stage.addEventListener('pointermove',e=>{
      if(!pointers.has(e.pointerId)){updateVDepthHover(e);return;}
      $('vDepthReadout').hidden=true;pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
      if(pointers.size>=2){
        const [a,b]=[...pointers.values()],distance=Math.max(1,pointerDistance(a,b)),mid=pointerMidpoint(a,b),pinch=state.vCamera.pinch;
        if(pinch){state.vCamera.panX+=mid.x-pinch.midpoint.x;state.vCamera.panY+=mid.y-pinch.midpoint.y;zoomVAt(state.vCamera.zoom*distance/pinch.distance,mid.x,mid.y);}
        state.vCamera.pinch={distance,midpoint:mid};return;
      }
      const point=pointers.get(e.pointerId);
      const old={x:Number(stage.dataset.pointerX||point.x),y:Number(stage.dataset.pointerY||point.y)};
      state.vCamera.panX+=point.x-old.x;state.vCamera.panY+=point.y-old.y;
      stage.dataset.pointerId=String(e.pointerId);stage.dataset.pointerX=String(point.x);stage.dataset.pointerY=String(point.y);
      renderVWorkpiece();
    });
    const stop=e=>{
      pointers.delete(e.pointerId);if(pointers.size<2)state.vCamera.pinch=null;
      if(pointers.size===1){const [id,p]=[...pointers.entries()][0];stage.dataset.pointerId=String(id);stage.dataset.pointerX=String(p.x);stage.dataset.pointerY=String(p.y);}
      else if(!pointers.size){stage.dataset.pointerId='';stage.dataset.pointerX='';stage.dataset.pointerY='';stage.classList.remove('is-panning');}
    };
    stage.addEventListener('pointerup',stop);stage.addEventListener('pointercancel',stop);stage.addEventListener('lostpointercapture',stop);
    stage.addEventListener('pointerleave',()=>{if(!pointers.size)$('vDepthReadout').hidden=true;});
    stage.addEventListener('wheel',e=>{if(!state.vImage||e.target.closest('.v-preview-switch,.v-zoom-controls'))return;e.preventDefault();zoomVAt(state.vCamera.zoom*Math.exp(-e.deltaY*.001),e.clientX,e.clientY);},{passive:false});
    stage.addEventListener('dblclick',e=>{if(!e.target.closest('.v-preview-switch,.v-zoom-controls'))resetVView();});
    $('vZoomIn').addEventListener('click',()=>zoomVAt(state.vCamera.zoom*1.25));
    $('vZoomOut').addEventListener('click',()=>zoomVAt(state.vCamera.zoom/1.25));
    $('vZoomFit').addEventListener('click',resetVView);
    if(window.ResizeObserver)new ResizeObserver(()=>renderVWorkpiece()).observe(stage);
  })();
  async function refreshVGeometry(){
    if(!state.vImage)return;
    const sourceFile=state.vImage,token=++state.vGeometryToken,fd=new FormData();
    fd.append('file',sourceFile);
    fd.append('threshold',String(num('vThreshold')));
    fd.append('invert',String($('vInvert').checked));
    fd.append('crop',String($('vCrop').checked));
    try{
      const result=await api('/api/vcarve/geometry',{method:'POST',body:fd});
      if(token!==state.vGeometryToken||state.vImage!==sourceFile)return;
      const aspect=Number(result.aspect);
      if(!Number.isFinite(aspect)||aspect<=0)throw new Error('La proporción efectiva de la imagen no es válida.');
      state.vAspect=aspect;updateVAspect();
      if($('vKeepRatio').checked)$('vHeight').value=(num('vWidth')/aspect).toFixed(2);
      $('vImageDimensions').textContent=`${fmt(result.width_px,0)} × ${fmt(result.height_px,0)} px efectivos`;
      const binary=atob(result.preview_png),bytes=new Uint8Array(binary.length);
      for(let i=0;i<binary.length;i++)bytes[i]=binary.charCodeAt(i);
      const previewUrl=URL.createObjectURL(new Blob([bytes],{type:'image/png'}));
      const preview=new Image();
      preview.onload=()=>{
        if(token!==state.vGeometryToken||state.vImage!==sourceFile){URL.revokeObjectURL(previewUrl);return;}
        const img=$('vPreviewImage'),previous=img.dataset.effectiveUrl;
        img.dataset.effectiveUrl=previewUrl;
        img.dataset.sourceUrl=previewUrl;
        if(!img.dataset.alignedUrl)img.src=previewUrl;
        if(previous&&previous!==previewUrl)URL.revokeObjectURL(previous);
        updateFrameReadout('v');renderVWorkpiece();
      };
      preview.onerror=()=>{URL.revokeObjectURL(previewUrl);if(token===state.vGeometryToken)toast('No se pudo mostrar el recorte efectivo de V-Carve.',true);};
      preview.src=previewUrl;
    }catch(err){
      if(token===state.vGeometryToken)toast(`No se pudo actualizar la geometría: ${err.message}`,true);
    }
  }
  function scheduleVGeometryRefresh(delay=180){
    if(state.vGeometryTimer)clearTimeout(state.vGeometryTimer);
    state.vGeometryToken++;
    state.vGeometryTimer=setTimeout(()=>{state.vGeometryTimer=null;refreshVGeometry();},delay);
  }
  function loadImage(prefix,file) {
    if(!file)return Promise.resolve(false);
    return new Promise(resolve=>{
      const url=URL.createObjectURL(file), img=$(prefix==='v'?'vPreviewImage':'zPreviewImage');
      const previousUrl=img.dataset.objectUrl;
      const previousAlignedUrl=img.dataset.alignedUrl;
      const previousEffectiveUrl=img.dataset.effectiveUrl;
      img.onload=()=>{
        if(prefix==='v') {
          state.vImage=file;state.vToolpathMoves=[];clearVResidualPreview();
          if(state.lastMode==='v'){state.lastOutput=null;state.lastNcResult=null;$('vDownload').disabled=true;$('vOpenNC').disabled=true;}
          $('vCanvasInfo').textContent='Imagen cargada · vista previa lista';
          $('vToolpathToggle').hidden=true;$('vShowToolpath').checked=false;buildVHistogram(img);
          $('vZoomControls').hidden=false;state.vFabricability=null;$('vFabricability').hidden=true;$('vFabricability').open=false;
          state.vDepthCrop=null;resetVView();state.vAspect=img.naturalWidth/img.naturalHeight;updateVAspect();
          $('vHeight').value='180';$('vWidth').value=(180*state.vAspect).toFixed(2);$('vAngle').value='90';
          document.querySelectorAll('#vAngles button').forEach(button=>button.classList.toggle('selected',Number(button.dataset.angle)===90));
          $('vFilename').textContent=file.name;$('vImageDimensions').textContent=`${img.naturalWidth} × ${img.naturalHeight} px`;
          $('vEmpty').hidden=true;$('vStageOverlay').hidden=false;$('vPreviewSwitch').hidden=false;state.vDepthReady=false;
          setVPreviewMode('image');updateFrameReadout('v');updateWorkflowSteps();scheduleVDepthPreview(120);
        }else{
          state.zImage=file;
          if(state.lastMode==='z'){state.lastOutput=null;state.lastNcResult=null;$('zDownload').disabled=true;$('zOpenNC').disabled=true;}
          $('zCanvasInfo').textContent='Imagen cargada · vista previa lista';
          state.zAspect=img.naturalWidth/img.naturalHeight;updateZAspect();
          $('zHeight').value='180';$('zWidth').value=(180*state.zAspect).toFixed(2);$('zAngle').value='90';
          $('zFilename').textContent=file.name;$('zImageDimensions').textContent=`${img.naturalWidth} × ${img.naturalHeight} px`;
          $('zEmpty').hidden=true;updateFrameReadout('z');updateWorkflowSteps();
        }
        img.hidden=false; img.dataset.objectUrl=url;img.dataset.sourceUrl=url;img.dataset.alignedUrl='';img.dataset.effectiveUrl='';img.onload=null;
        if(previousUrl)URL.revokeObjectURL(previousUrl);
        if(previousAlignedUrl)URL.revokeObjectURL(previousAlignedUrl);
        if(previousEffectiveUrl)URL.revokeObjectURL(previousEffectiveUrl);
        if(prefix==='v')scheduleVGeometryRefresh(0);
        state.camNeedsGeneration=true;
        setDirty(true);
        resolve(true);
      };
      img.onerror=()=>{URL.revokeObjectURL(url);img.onload=null;img.onerror=null;toast('No se pudo abrir la imagen.',true);resolve(false);};
      img.src=url;
    });
  }
  function useVAlignedPreview(encoded){
    if(!encoded)return Promise.resolve(false);
    const binary=atob(encoded),bytes=new Uint8Array(binary.length);
    for(let i=0;i<binary.length;i++)bytes[i]=binary.charCodeAt(i);
    const url=URL.createObjectURL(new Blob([bytes],{type:'image/png'}));
    const img=$('vPreviewImage'),oldAligned=img.dataset.alignedUrl;
    return new Promise(resolve=>{
      img.onload=()=>{
        img.onload=null;
        if(oldAligned)URL.revokeObjectURL(oldAligned);
        renderVWorkpiece();resolve(true);
      };
      img.onerror=()=>{img.onload=null;URL.revokeObjectURL(url);toast('No se pudo alinear la imagen con el recorrido NC.',true);resolve(false);};
      img.dataset.alignedUrl=url;img.src=url;
    });
  }
  function restoreVOriginalPreview(){
    const img=$('vPreviewImage'),original=img.dataset.sourceUrl,aligned=img.dataset.alignedUrl;
    if(!original||!aligned||img.src===original)return;
    img.onload=()=>{img.onload=null;if(aligned)URL.revokeObjectURL(aligned);renderVWorkpiece();};
    img.src=original;img.dataset.alignedUrl='';
  }
  function setVPreviewMode(mode){
    state.vPreviewMode=mode==='depth'?'depth':'image';
    $('vPreviewImageBtn').classList.toggle('active',state.vPreviewMode==='image');
    $('vPreviewDepthBtn').classList.toggle('active',state.vPreviewMode==='depth');
    $('vPreviewImage').hidden=state.vPreviewMode!=='image';
    $('vDepthCanvas').hidden=state.vPreviewMode!=='depth'||!state.vDepthReady;
    $('vPreviewImage').hidden=state.vPreviewMode!=='image';
    renderVWorkpiece();
    if(state.vPreviewMode==='depth'&&!state.vDepthReady){
      $('vDepthStatus').textContent='Calculando la geometría real de la fresa V…';
      if(state.vImage)scheduleVDepthPreview(80);
    }
  }
  function drawVDepthPreview(encoded,info={},token=null){
    const image=new Image();
    image.onload=()=>{
      if(token!==null&&token!==state.vPreviewToken)return;
      const source=document.createElement('canvas');source.width=image.naturalWidth;source.height=image.naturalHeight;
      const sourceCtx=source.getContext('2d',{willReadFrequently:true});sourceCtx.drawImage(image,0,0);
      const imageData=sourceCtx.getImageData(0,0,source.width,source.height),pixels=imageData.data;
      let minX=source.width,minY=source.height,maxX=-1,maxY=-1,minGray=255;
      for(let y=0;y<source.height;y++)for(let x=0;x<source.width;x++){
        const k=(y*source.width+x)*4;
        const gray=Math.round((pixels[k]+pixels[k+1]+pixels[k+2])/3);
        if(gray<255){
          if(x<minX)minX=x;if(x>maxX)maxX=x;if(y<minY)minY=y;if(y>maxY)maxY=y;
          if(gray<minGray)minGray=gray;
        }
      }
      if(maxX<minX||maxY<minY){minX=0;minY=0;maxX=source.width-1;maxY=source.height-1;}
      // Normaliza el rango REAL mecanizado: Z máxima/superficie = blanco y
      // Z mínima (punto más profundo del mapa) = negro, con escala lineal.
      if(minGray<255){
        const range=255-minGray;
        for(let i=0;i<pixels.length;i+=4){
          const gray=Math.round((pixels[i]+pixels[i+1]+pixels[i+2])/3);
          const normalized=gray>=255?255:Math.round(255*(gray-minGray)/range);
          pixels[i]=pixels[i+1]=pixels[i+2]=normalized;
        }
        sourceCtx.putImageData(imageData,0,0);
      }
      const crop={x:minX,y:minY,width:maxX-minX+1,height:maxY-minY+1,sourceWidth:source.width,sourceHeight:source.height};
      state.vDepthCrop=crop;
      const canvas=$('vDepthCanvas'),ctx=canvas.getContext('2d',{willReadFrequently:true});
      // Show only the machined patch, but retain the full stock-sized canvas
      // so origin, dimensions and grid do not jump when the preview is cropped.
      canvas.width=source.width;canvas.height=source.height;
      ctx.clearRect(0,0,canvas.width,canvas.height);
      ctx.drawImage(source,minX,minY,crop.width,crop.height,minX,minY,crop.width,crop.height);
      const croppedPixels=sourceCtx.getImageData(minX,minY,crop.width,crop.height).data;
      state.vDepthGray=new Uint8Array(crop.width*crop.height);
      for(let i=0,j=0;i<croppedPixels.length;i+=4,j++)state.vDepthGray[j]=croppedPixels[i];
      const effective=Number(info.effective_max_depth)||0;
      state.vDepthMax=Number(info.deepest_depth)>0?Number(info.deepest_depth):effective*(1-minGray/255);
      state.vDepthReady=true;
      $('vDepthCanvas').hidden=state.vPreviewMode!=='depth';
      $('vDepthReadout').hidden=true;
      renderVWorkpiece();
      if(info.tool){
        const t=info.tool;
        const resolution=info.resolution?(' · '+info.resolution[0]+'×'+info.resolution[1]):'';
        $('vDepthStatus').textContent='V '+fmt(t.angle,0)+'° · punta Ø'+fmt(t.tip_diameter,2)+' · Z mín. '+fmt(-state.vDepthMax,3)+' mm'+resolution;
      }else{
        $('vDepthStatus').textContent='Mapa geométrico: blanco = Z máxima · negro = Z mínima.';
      }
    };
    image.onerror=()=>{
      if(token!==null&&token!==state.vPreviewToken)return;
      $('vDepthStatus').textContent='No se pudo mostrar el mapa de profundidad.';
    };
    image.src='data:image/png;base64,'+encoded;
  }
  function renderVFabricability(report){
    const panel=$('vFabricability');
    if(!report){panel.hidden=true;state.vFabricability=null;return;}
    state.vFabricability=report;
    panel.hidden=false;
    const status=report.status||'REVISAR';
    panel.dataset.status=status==='APTO'?'ok':status==='NO RECOMENDADO'?'danger':'warning';
    $('vFabricabilityStatus').textContent=status;
    $('vFabArea').textContent=fmt(report.area_cm2,2)+' cm²';
    $('vFabDepth').textContent=fmt(-Math.abs(report.max_depth||0),3)+' mm';
    $('vFabWidth').textContent=fmt(report.max_width,2)+' mm';
    $('vFabDetail').textContent=report.min_detail>0?fmt(report.min_detail,2)+' mm':'—';
    $('vFabRisk').textContent=fmt(report.lost_pct,2)+' %';
    $('vFabLevel').textContent=report.level||'—';
    const alerts=Array.isArray(report.geometry_alerts)?report.geometry_alerts:[];
    $('vFabricabilityMessage').textContent=alerts.length
      ?alerts.join(' · ')
      :'No se detectan limitaciones geométricas relevantes con esta herramienta y estos parámetros.';
  }
  async function updateVDepthPreview(token){
    if(!state.vImage||token!==state.vPreviewToken)return;
    $('vDepthStatus').textContent='Calculando profundidad según el ángulo, punta y distancia a los contornos…';
    try{
      const result=await api('/api/vcarve/preview',{method:'POST',body:vForm()});
      if(token!==state.vPreviewToken)return;
      renderVFabricability(result.fabricability||null);
      drawVDepthPreview(result.depth_preview_png,result,token);
    }catch(error){
      if(token!==state.vPreviewToken)return;
      $('vDepthStatus').textContent='Error al calcular el mapa: '+error.message;
    }
  }
  function scheduleVDepthPreview(delay=450){
    if(state.vPreviewTimer)clearTimeout(state.vPreviewTimer);
    const token=++state.vPreviewToken;
    if(!state.vImage)return;
    $('vDepthStatus').textContent='Actualizando el mapa geométrico…';
    state.vPreviewTimer=setTimeout(()=>updateVDepthPreview(token),delay);
  }
  $('vPreviewImageBtn').addEventListener('click',()=>setVPreviewMode('image'));
  $('vPreviewDepthBtn').addEventListener('click',()=>setVPreviewMode('depth'));
  function buildVHistogram(image){
    const width=Math.max(1,image.naturalWidth||1),height=Math.max(1,image.naturalHeight||1),scale=Math.min(1,256/Math.max(width,height));
    const sampleW=Math.max(1,Math.round(width*scale)),sampleH=Math.max(1,Math.round(height*scale));
    const sample=document.createElement('canvas');sample.width=sampleW;sample.height=sampleH;
    const ctx=sample.getContext('2d',{willReadFrequently:true});ctx.fillStyle='#fff';ctx.fillRect(0,0,sampleW,sampleH);ctx.drawImage(image,0,0,sampleW,sampleH);
    const pixels=ctx.getImageData(0,0,sampleW,sampleH).data,bins=new Uint32Array(256);
    for(let i=0;i<pixels.length;i+=4){
      const alpha=pixels[i+3]/255;
      const red=pixels[i]*alpha+255*(1-alpha),green=pixels[i+1]*alpha+255*(1-alpha),blue=pixels[i+2]*alpha+255*(1-alpha);
      const gray=Math.max(0,Math.min(255,Math.round(.299*red+.587*green+.114*blue)));
      bins[gray]++;
    }
    state.vHistogramBins=bins;drawVHistogram();
  }
  function drawVHistogram(){
    const canvas=$('vHistogram');if(!canvas)return;
    const ctx=canvas.getContext('2d'),w=canvas.width,h=canvas.height;ctx.clearRect(0,0,w,h);
    const bins=state.vHistogramBins;
    if(bins){
      let max=0;for(const value of bins)if(value>max)max=value;
      if(max>0){
        ctx.fillStyle='rgba(113,196,205,.88)';
        const binWidth=w/256;
        for(let x=0;x<256;x++){
          if(!bins[x])continue;
          const relative=Math.sqrt(bins[x]/max);
          const bar=Math.max(1,Math.round(relative*(h-9)));
          ctx.fillRect(x*binWidth,h-bar,Math.max(1,Math.ceil(binWidth)),bar);
        }
      }
    }
    const threshold=Math.max(0,Math.min(255,num('vThreshold')));
    const thresholdX=(threshold/255)*w;
    ctx.strokeStyle='#35e2dc';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(thresholdX+.5,0);ctx.lineTo(thresholdX+.5,h);ctx.stroke();
  }
  $('vThreshold').addEventListener('input',()=>{
    $('vThresholdValue').textContent=$('vThreshold').value;
    drawVHistogram();
    scheduleVDepthPreview(180);scheduleVGeometryRefresh(180);
  });
  $('vInvert').addEventListener('change',()=>{scheduleVDepthPreview();scheduleVGeometryRefresh();});
  $('vKeepRatio').addEventListener('change',()=>scheduleVDepthPreview(180));
  $('vCrop').addEventListener('change',()=>{scheduleVDepthPreview(180);scheduleVGeometryRefresh(180);});
  ['vWidth','vHeight','vDepth','vStep','vAngle','vDiameter','vTip','vCutLength'].forEach(id=>{
    $(id).addEventListener('input',()=>scheduleVDepthPreview());
    $(id).addEventListener('change',()=>scheduleVDepthPreview(150));
  });
  $('vImage').addEventListener('change',e=>loadImage('v',e.target.files[0]));
  $('vImageAlt').addEventListener('change',e=>loadImage('v',e.target.files[0]));
  $('zImage').addEventListener('change',e=>loadImage('z',e.target.files[0]));
  $('zImageAlt').addEventListener('change',e=>loadImage('z',e.target.files[0]));
  $('vGrid').addEventListener('change',()=>{$('vStage').classList.toggle('no-grid',!$('vGrid').checked);renderVWorkpiece();});
  document.querySelectorAll('#vAngles button').forEach(b=>b.addEventListener('click',()=>{
    document.querySelectorAll('#vAngles button').forEach(x=>x.classList.toggle('selected',x===b));$('vAngle').value=b.dataset.angle;scheduleVDepthPreview(120);
  }));
  function updateZToolFields(){
    const isV=$('zToolType').value==='V-bit';
    $('zAngleField').hidden=!isV;$('zTipField').hidden=!isV;
    $('zToolNote').textContent=isV
      ? 'La V-bit aplica compensación de cono, diámetro de punta y profundidad geométrica disponible.'
      : 'La compensación geométrica utiliza el perfil real de la herramienta plana o esférica y su diámetro y longitud de corte.';
  }
  $('zToolType').addEventListener('change',updateZToolFields);
  updateZToolFields();

  function updateNcSpeedReadout(){
    const speed=Number($('ncSpeed').value)||1;
    $('ncSpeedValue').textContent=speed.toFixed(2)+'×';
  }
  $('ncSpeed').addEventListener('input',updateNcSpeedReadout);
  updateNcSpeedReadout();

  function blobDownload(name,text,mime='text/plain;charset=utf-8') {
    const blob=new Blob([text],{type:mime}),url=URL.createObjectURL(blob),a=document.createElement('a');
    a.href=url;a.download=name||'programa.nc';document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1200);
  }
  function appendForm(fd,key,val){fd.append(key,String(val));}
  function vForm() {
    const fd=new FormData();fd.append('file',state.vImage);
    const fields={size_x_mm:num('vWidth'),size_y_mm:num('vHeight'),keep_ratio:$('vKeepRatio').checked,threshold:num('vThreshold'),invert:$('vInvert').checked,crop:$('vCrop').checked,depth_mm:num('vDepth'),step_mm:num('vStep'),tool_angle:num('vAngle'),tool_diameter:num('vDiameter'),tool_tip_diameter:num('vTip'),tool_cut_length:num('vCutLength'),feed_cut:num('vFeed'),feed_plunge:num('vPlunge'),rapid:num('vRapid'),z_safe:10,z_travel:1,spindle:num('vSpindle'),fx:state.vOrigin[0],fy:state.vOrigin[1],planner:$('vPlanner').value};
    Object.entries(fields).forEach(([k,v])=>appendForm(fd,k,v));return fd;
  }
  function zForm() {
    const fd=new FormData();fd.append('file',state.zImage);
    const fields={size_x_mm:num('zWidth'),size_y_mm:num('zHeight'),resolution:num('zResolution'),max_depth:num('zDepth'),white_offset:num('zOffset'),gamma:num('zGamma'),contrast:num('zContrast'),brightness:0,invert:$('zInvert').checked,keep_ratio:$('zKeepRatio').checked,crop_black:$('zCrop').checked,black_threshold:0,exclude_black:$('zExcludeBlack').checked,black_mask_threshold:num('zBlackThreshold'),step_mm:num('zStep'),feed_cut:num('zFeed'),feed_plunge:num('zPlunge'),rapid:5000,z_safe:10,z_travel:1,spindle:10000,tool_type:$('zToolType').value,tool_diameter:num('zDiameter'),tool_angle:num('zAngle'),tool_tip_diameter:num('zTip'),tool_cut_length:num('zCutLength'),fx:state.zOrigin[0],fy:state.zOrigin[1]};
    Object.entries(fields).forEach(([k,v])=>appendForm(fd,k,v));return fd;
  }
  function updateZBlackMaskControls() {
    const enabled=$('zExcludeBlack').checked;
    $('zBlackMaskOptions').hidden=!enabled;
    $('zBlackThresholdValue').textContent=$('zBlackThreshold').value;
  }
  $('zExcludeBlack').addEventListener('change',updateZBlackMaskControls);
  $('zBlackThreshold').addEventListener('input',updateZBlackMaskControls);
  updateZBlackMaskControls();
  ['vWidth','vHeight','vKeepRatio','vThreshold','vInvert','vCrop','vDepth','vStep','vAngle','vDiameter','vTip','vCutLength','vFeed','vPlunge','vRapid','vSpindle','vPlanner'].forEach(id=>{
    const el=$(id);if(!el)return;
    el.addEventListener('input',invalidateVToolpath);
    el.addEventListener('change',invalidateVToolpath);
  });
  $('vShowToolpath').addEventListener('change',renderVWorkpiece);
  $('vShowResidual').addEventListener('change',renderVWorkpiece);

  function setMetrics(prefix,metrics) {
    const timeTarget=$(prefix==='v'?'vTime':'zTime');
    if(timeTarget)timeTarget.dataset.timeBreakdown=JSON.stringify(metrics.time_breakdown||{});
    if(prefix==='v'){
      $('vTime').textContent=metrics.time_text;
      const passes=metrics.residual_cleanup_passes||0;
      const maxRounds=metrics.residual_cleanup_max_rounds||0;
      const paths=metrics.residual_cleanup_paths||0;
      const remaining=Math.max(0,Number(metrics.residual_cleanup_remaining_pixels)||0);
      const safeResidual=Math.max(0,Number(metrics.residual_cleanup_machinable_pixels)||0);
      const narrowResidual=Math.max(0,Number(metrics.residual_cleanup_too_narrow_pixels)||0);
      const sweepPaths=Math.max(0,Number(metrics.residual_cleanup_sweep_paths)||0);
      const sweepPasses=Math.max(0,Number(metrics.residual_cleanup_sweep_passes)||0);
      const sweepTruncated=Boolean(metrics.residual_cleanup_sweep_truncated);
      const sweepNote=(sweepPaths>0?' · Barrido local: '+sweepPasses+' pasadas / '+sweepPaths+' trazados':'')+
        (sweepTruncated?' · límite de barrido alcanzado; quedan zonas por revisar':'');
      const cleanupStalled=Boolean(metrics.residual_cleanup_stalled);
      const cleanupNote=metrics.planner==='centerline'
        ? ' · Limpieza residual: '+passes+'/'+maxRounds+' rondas / '+paths+' trazados · '+
          (remaining>0?fmt(remaining,0)+' celdas: '+fmt(safeResidual,0)+' con eje / '+fmt(narrowResidual,0)+' sin eje seguro':'sin residuo detectable')+
          sweepNote+(cleanupStalled?' · detenida: sin mejora adicional':'')
        : '';
      $('vCalcStatus').textContent='Estimación calculada · NC listo para abrir'+cleanupNote;
      $('vCutDistance').textContent=fmt(metrics.cut_distance,1)+' mm';
      $('vRapidDistance').textContent=fmt(metrics.rapid_axis_distance,1)+' mm';
    } else {
      $('zTime').textContent=metrics.time_text;
      const routeLabel=metrics.linear_bottom_up?'Recorrido lineal inferior → superior':'Recorrido optimizado';
      const firstFeed=Number(metrics.first_line_feed_mm_min)||150;
      const excludedCount=Number(metrics.excluded_pixels)||0;
      const excludedLabel=metrics.exclude_black?' · Zonas negras excluidas: '+fmt(excludedCount,0)+' ('+fmt(metrics.excluded_percent||0,1)+'%)':'';
      $('zCalcStatus').textContent=routeLabel+' · Primera fila F'+fmt(firstFeed,0)+' · Enlaces: '+fmt(metrics.surface_link_length_mm||0,1)+' mm · Retracciones: '+(metrics.retract_count||0)+excludedLabel+' · NC listo';
      $('zSegments').textContent=metrics.segments;
      $('zResidual').textContent=fmt(metrics.residual_pixels,0)+' celdas';
    }
  }
  async function generate(prefix) {
    const image=prefix==='v'?state.vImage:state.zImage;
    if(!image){toast('Primero importa una imagen.',true);return;}
    const generationSignature=prefix==='v'?getVToolpathSignature():null;
    const generationImage=prefix==='v'?state.vImage:null;
    const button=$(prefix==='v'?'vGenerate':'zGenerate'),status=$(prefix+'CalcStatus');button.disabled=true;const original=button.textContent;button.textContent='Calculando…';status.textContent='Calculando trayectorias y estimación de tiempo…';
    $('calcTitle').textContent=prefix==='v'?'Calculando V-Carve…':'Calculando Z-Depth…';$('calcMessage').textContent='Analizando imagen, compensación de herramienta y optimización de trayectorias. Los cálculos pueden tardar según el detalle.';$('calcOverlay').hidden=false;await new Promise(requestAnimationFrame);
    try{
      const result=await api(prefix==='v'?'/api/vcarve':'/api/zdepth',{method:'POST',body:prefix==='v'?vForm():zForm()});
      state.lastNcResult=result;state.lastOutput=result.nc;state.lastName=result.filename;state.lastMode=prefix;state.camNeedsGeneration=false;
      setMetrics(prefix,result.metrics);updateWorkflowSteps();
      if(prefix==='v'){
        $('vCanvasInfo').textContent='Trayectoria calculada · NC disponible';
        $('vDownload').disabled=false;$('vOpenNC').disabled=false;
        await useVAlignedPreview(result.aligned_preview_png);
        const previewInputsMatch=state.vImage===generationImage&&getVToolpathSignature()===generationSignature;
        if(previewInputsMatch)setVResidualPreview(result.residual_preview_png,result.metrics?.planner);
        else{restoreVOriginalPreview();clearVResidualPreview();}
        state.vPreviewToken++;state.vDepthReady=false;
        $('vPreviewSwitch').hidden=false;
        drawVDepthPreview(result.depth_preview_png,{
          tool:{angle:num('vAngle'),tip_diameter:num('vTip')},
          effective_max_depth:result.metrics.effective_max_depth,
        });
        if(state.vPreviewMode==='depth')setVPreviewMode('depth');
      } else {
        $('zDownload').disabled=false;$('zOpenNC').disabled=false;
        $('zPreviewImage').src=`data:image/png;base64,${result.preview_png}`;
        const maskEnabled=!!result.metrics?.exclude_black;
        const excluded=Number(result.metrics?.excluded_pixels||0);
        const percent=Number(result.metrics?.excluded_percent||0);
        const maskLegend=$('zBlackMaskLegend');
        if(maskLegend){
          maskLegend.hidden=!maskEnabled;
          maskLegend.textContent=maskEnabled
            ? (excluded>0
                ? 'Naranja: material conservado. Excluidas '+fmt(excluded,0)+' celdas ('+fmt(percent,1)+' %) con luminosidad efectiva ≤ '+fmt(result.metrics.black_mask_threshold,0)+'.'
                : 'No se han encontrado píxeles por debajo del umbral; no se ha excluido ninguna zona.')
            : '';
        }
        $('zCanvasInfo').textContent='Trayectoria calculada · NC disponible'+(excluded>0?' · zonas negras excluidas':'');
      }
      if(result.warnings?.length)toast(result.warnings[0]);
      else toast('G-code generado correctamente.');
      let parsedOutput=null;
      if(prefix==='v'){
        try{
          parsedOutput=await api('/api/nc/parse',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:result.nc})});
          const inputsStillMatch=state.vImage===generationImage&&getVToolpathSignature()===generationSignature;
          state.vToolpathMoves=inputsStillMatch&&Array.isArray(parsedOutput.moves)?parsedOutput.moves:[];
          $('vToolpathToggle').hidden=!state.vToolpathMoves.length;
          $('vShowToolpath').checked=state.vToolpathMoves.length>0;
          if(!inputsStillMatch)toast('El NC se ha generado, pero han cambiado los parámetros CAM durante el cálculo. Regenera para ver la trayectoria sobre la imagen actual.');
          renderVWorkpiece();
        }catch(parseError){
          state.vToolpathMoves=[];$('vToolpathToggle').hidden=true;
          toast('El NC se ha generado, pero no se pudo dibujar la trayectoria: '+parseError.message,true);
        }
      }
      openNcText(result.nc,result.filename,parsedOutput||result,false,true);
      state.lastMode=prefix;setDirty(true);
      status.textContent='G-code generado · abre NC Studio cuando quieras simularlo';
      toast(`Programa generado: ${fmt(result.stats.moves,0)} movimientos. La estimación queda visible en CAM.`);
    }catch(err){status.textContent='No se pudo calcular: '+err.message;toast(err.message,true);}finally{$('calcOverlay').hidden=true;button.disabled=false;button.textContent=original;}
  }
  $('vGenerate').onclick=()=>generate('v');$('zGenerate').onclick=()=>generate('z');
  $('vDownload').onclick=()=>{if(state.lastOutput)blobDownload(state.lastName,state.lastOutput);};
  $('zDownload').onclick=()=>{if(state.lastOutput)blobDownload(state.lastName,state.lastOutput);};
  $('vOpenNC').onclick=$('zOpenNC').onclick=()=>{if(state.lastOutput){openNcText(state.lastOutput,state.lastName,state.lastNcResult,false);setMode('nc');}};

  // NC Studio editor and trajectory state
  function escapeHtml(s){return s.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
  ['keyup','click','select','mouseup'].forEach(eventName=>$('ncCode').addEventListener(eventName,updateCursorReadout));
  function highlightLine(line){
    const commentStart=line.indexOf('(');let code=line,comment='';
    if(commentStart>=0){code=line.slice(0,commentStart);comment=line.slice(commentStart);}
    let html=escapeHtml(code);
    html=html.replace(/\b(G\s*\d+(?:\.\d+)?)/gi,'<span class="g">$1</span>');
    html=html.replace(/\b(M\s*\d+(?:\.\d+)?)/gi,'<span class="m">$1</span>');
    html=html.replace(/\b([XYZIJKRFS])\s*([-+]?\d*\.?\d+)/gi,'<span class="axis">$1</span><span class="number">$2</span>');
    if(comment)html+=`<span class="comment">${escapeHtml(comment)}</span>`;
    return html||' ';
  }
  function editorLineFromCursor(){const t=$('ncCode'),p=t.selectionStart;return t.value.slice(0,p).split('\n').length;}
  function updateEditorSelectionMarkers(){
    const t=$('ncCode');
    if(!t)return;
    const start=t.selectionStart,end=t.selectionEnd;
    const cursorLine=editorLineFromCursor();
    const hasRange=end>start;
    const firstLine=hasRange?t.value.slice(0,start).split('\n').length:0;
    const lastLine=hasRange?t.value.slice(0,end).split('\n').length:0;
    ['ncHighlight','ncGutterNumbers'].forEach(id=>{
      const root=$(id);
      if(!root)return;
      root.querySelectorAll('[data-line]').forEach(element=>{
        const line=Number(element.dataset.line)||0;
        element.classList.toggle('cursor-line',line===cursorLine);
        element.classList.toggle('selected-line',hasRange&&line>=firstLine&&line<=lastLine);
      });
    });
  }
  function updateCursorReadout(){
    const t=$('ncCode'),line=editorLineFromCursor();state.selectedLine=line;
    $('ncCursor').textContent=`LÍN ${line} · COL ${pColumn(t.value,t.selectionStart)}`;
    updateEditorSelectionMarkers();
  }
  function renderVirtualEditor(force=false){
    const t=$('ncCode'),lines=state.editorLines,total=lines.length;
    if(!state.editorFastMode||!total)return;
    const first=Math.max(0,Math.floor(t.scrollTop/19)-12);
    const count=Math.ceil(Math.max(100,t.clientHeight)/19)+24;
    const end=Math.min(total,first+count);
    if(!force&&first===state.virtualStart&&end===state.virtualEnd)return;
    state.virtualStart=first;state.virtualEnd=end;
    const top=`<span class="editor-virtual-spacer" style="height:${first*19}px"></span>`;
    const bottom=`<span class="editor-virtual-spacer" style="height:${(total-end)*19}px"></span>`;
    $('ncGutterNumbers').innerHTML=top+lines.slice(first,end).map((_,i)=>`<span class="editor-virtual-line" data-line="${first+i+1}">${first+i+1}</span>`).join('')+bottom;
    $('ncHighlight').innerHTML=top+lines.slice(first,end).map((ln,i)=>`<span class="editor-virtual-line" data-line="${first+i+1}">${highlightLine(ln)}</span>`).join('')+bottom;
  }
  function refreshEditorDecorations(){
    const t=$('ncCode'),lines=t.value.split('\n'),editor=$('ncCode').closest('.code-editor');
    state.editorLines=lines;
    $('ncLineCount').textContent=`${lines.length.toLocaleString('es-ES')} líneas`;
    // Virtual syntax highlighting for long programs: only the visible lines
    // plus a buffer exist in the DOM. This keeps colours without thousands
    // of spans and gutter elements being laid out at once.
    state.editorFastMode=lines.length>2500;
    editor.classList.toggle('fast-mode',state.editorFastMode);
    if(state.editorFastMode){state.virtualStart=-1;state.virtualEnd=-1;renderVirtualEditor(true);}
    else{
      state.virtualStart=-1;state.virtualEnd=-1;
      $('ncGutterNumbers').innerHTML=lines.map((_,i)=>`<span data-line="${i+1}">${i+1}</span>`).join('\n');
      $('ncHighlight').innerHTML=lines.map((ln,i)=>`<span data-line="${i+1}">${highlightLine(ln)}</span>`).join('\n')+'\n';
    }
    updateCursorReadout();updateExecutionMarker();syncEditorScroll();
  }
  function updateExecutionMarker(){
    const line=Number(state.currentSourceLine||0);
    if(state.execGutterEl)state.execGutterEl.classList.remove('active-line');
    if(state.execHighlightEl)state.execHighlightEl.classList.remove('exec-line');
    state.execGutterEl=$('ncGutterNumbers').querySelector(`[data-line="${line}"]`);
    state.execHighlightEl=$('ncHighlight').querySelector(`[data-line="${line}"]`);
    state.execGutterEl?.classList.add('active-line');state.execHighlightEl?.classList.add('exec-line');
    $('ncGutterMarker').style.display='none';$('ncEditorLineMarker').style.display='none';
  }
  function pColumn(text,pos){return pos-text.lastIndexOf('\n',pos-1);}
  function syncEditorScroll(){const t=$('ncCode'),p=$('ncHighlight'),g=$('ncGutter');p.scrollTop=t.scrollTop;p.scrollLeft=t.scrollLeft;g.scrollTop=t.scrollTop;if(state.editorFastMode)renderVirtualEditor(false);updateCursorReadout();updateExecutionMarker();}
  function setDirty(dirty){
    state.dirty=dirty;
    if(dirty){
      state.projectEditToken++;
      $('ncDirty').textContent=state.camNeedsGeneration?'⚠ NC pendiente de regenerar':(state.currentProjectId?'● Pendiente de guardar':'● Sin guardar');
      $('ncDirty').style.color=state.camNeedsGeneration?'#c47a28':'#e7bb72';
      $('ncDirty').title=state.camNeedsGeneration?'Los parámetros u origen CAM han cambiado. Genera de nuevo el NC antes de mecanizar.':'';
      scheduleLocalRecovery();scheduleProjectAutosave();
    }else{
      clearTimeout(state.autosaveTimer);clearTimeout(state.recoveryTimer);state.autosaveConflict=false;
      $('ncDirty').textContent='Guardado';$('ncDirty').style.color='#6e879c';$('ncDirty').title='';
    }
  }
  window.addEventListener('online',()=>{
    if(state.dirty&&!state.autosaveConflict)scheduleProjectAutosave(300);
  });
  function openNcText(text,name,parsedResult=null,dirty=false,preserveProject=false){
    invalidateStockCalculation();
    stopPlayback();if(!preserveProject){state.currentProjectId=null;state.currentProjectTitle='';state.currentProjectRevision=null;state.camNeedsGeneration=false;}
    state.ncText=text;state.ncName=name||'programa.nc';state.lastMode='nc';state.currentMove=0;state.currentSourceLine=0;state.analysis=null;state.moveElapsed=0;state.hasPlaybackTime=false;
    $('ncCode').value=text;$('ncCode').setSelectionRange(0,0);$('ncCode').scrollTop=0;
    $('ncGutter').scrollTop=0;$('ncHighlight').scrollTop=0;
    $('ncFilename').textContent=state.ncName;$('ncSimName').textContent=state.ncName;
    $('ncValidate').disabled=false;$('ncDownload').disabled=false;
    setDirty(dirty);refreshEditorDecorations();
    if(parsedResult&&parsedResult.moves){applyParsed(parsedResult,true);}else parseCurrentText(true);
    $('ncTimeline').value=0;$('ncTimeline').max=Math.max(0,state.moves.length-1);updatePlaybackUI();
  }
  function formatNcDuration(value){
    const total=Math.max(0,Math.round(Number(value)||0));
    const hours=Math.floor(total/3600),minutes=Math.floor((total%3600)/60),seconds=total%60;
    if(hours)return `${hours} h ${String(minutes).padStart(2,'0')} min`;
    if(minutes)return `${minutes} min ${String(seconds).padStart(2,'0')} s`;
    return `${seconds} s`;
  }
  function renderNCTimeBreakdown(summary){
    const data=summary||{};
    const set=(id,value)=>{const target=$(id);if(target)target.textContent=String(value??'—');};
    set('ncTotalTime',data.total_text||(Number(data.total_seconds)>0?formatNcDuration(data.total_seconds):'—'));
    set('ncTimeCut',data.cut_text||formatNcDuration(data.cut_seconds));
    set('ncTimeEntry',data.entry_text||formatNcDuration(data.entry_seconds));
    set('ncTimeRapid',data.rapid_text||formatNcDuration(data.rapid_seconds));
    set('ncTimeDwell',data.dwell_text||formatNcDuration(data.dwell_seconds));
    set('ncTimeOther',data.other_text||formatNcDuration(data.other_seconds));
    set('ncTimeBasis',data.basis||'Abre o genera un programa NC para calcular su duración estimada.');
  }
  function moveKind(m){
    const dx=Math.abs(m.end[0]-m.start[0]),dy=Math.abs(m.end[1]-m.start[1]),dz=Math.abs(m.end[2]-m.start[2]);
    if(m.code===0)return 'RÁPIDO';
    if(m.code===4)return 'PAUSA G4';
    if(m.source_motion===2)return 'ARCO G2';
    if(m.source_motion===3)return 'ARCO G3';
    if(m.code===1 && m.cutting && dz>0.015 && dx+dy<0.03)return 'BAJADA / Z';
    if(m.code===1 && m.cutting)return 'CORTE XY';
    if(m.code===1 && dz>0.015)return 'AVANCE Z';
    return 'AVANCE';
  }
  function buildOperations(moves){
    const groups=[];let current=null;
    for(let i=0;i<moves.length;i++){
      const m=moves[i],kind=moveKind(m),feed=Number(m.feed)|| (m.code===0?5000:3000);
      const feedMode=String(m.feed_mode||'G94').toUpperCase();
      const dx=m.end[0]-m.start[0],dy=m.end[1]-m.start[1],dz=m.end[2]-m.start[2],dist=Math.hypot(dx,dy,dz);
      // The parser supplies duration_seconds from the same timing engine used
      // by the playback clock. Never derive operation time again from chord
      // length/F: that breaks G0 diagonals and G93 arcs.
      const seconds=PlaybackCore.moveDuration(m);
      const contiguous=current && current.kind===kind && current.code===m.code &&
        current.feedMode===feedMode && Math.abs(current.feed-feed)<0.01 &&
        Math.hypot(current.end[0]-m.start[0],current.end[1]-m.start[1],current.end[2]-m.start[2])<0.015 &&
        i-current.lastMove<=1;
      if(!contiguous){
        current={kind,code:m.code,feed,feedMode,startMove:i,endMove:i,lineStart:m.line,lineEnd:m.line,count:0,distance:0,seconds:0,start:m.start.slice(),end:m.end.slice(),lastMove:i};
        groups.push(current);
      }
      current.endMove=i;current.lastMove=i;current.lineEnd=m.line;current.end=m.end.slice();current.count++;current.distance+=dist;
      current.seconds+=seconds;
    }
    return groups;
  }
  function renderOperations(filter=''){
    const list=$('operationList');if(!list)return;
    const q=String(filter||'').trim().toLowerCase();
    const visible=state.operations.filter(op=>!q||`${op.kind} ${op.lineStart} ${op.lineEnd} ${op.feed} ${op.feedMode}`.toLowerCase().includes(q)).slice(0,600);
    list.innerHTML=visible.map(op=>{
      const feedLabel=op.code===0?'G0 · rápido':op.code===4?'G4 · pausa':(op.feedMode==='G93'?`F${fmt(op.feed,2)} · G93`:`F${fmt(op.feed,0)} · G94`);
      return `<button class="operation-row" data-move="${op.startMove}"><span class="op-kind">${op.kind}</span><span class="op-detail">L${op.lineStart}–${op.lineEnd} · ${op.count} bloques · ${feedLabel}</span><span class="op-metric"><b>${fmt(op.distance,1)} mm</b><small>${formatNcDuration(op.seconds)}</small></span></button>`;
    }).join('') || '<div class="muted">No hay operaciones que coincidan con el filtro.</div>';
    const totalDistance=state.operations.reduce((sum,op)=>sum+op.distance,0);
    const totalSeconds=state.operations.reduce((sum,op)=>sum+op.seconds,0);
    $('operationSummary').textContent=`${state.operations.length.toLocaleString('es-ES')} operaciones · ${state.moves.length.toLocaleString('es-ES')} movimientos · ${fmt(totalDistance,1)} mm · ${formatNcDuration(totalSeconds)} estimados`;
    list.querySelectorAll('[data-move]').forEach(btn=>btn.addEventListener('click',()=>{stopPlayback();const idx=Number(btn.dataset.move),m=state.moves[idx];setMove(idx);if(m){state.selectedLine=m.line;scrollToLine(m.line);const t=$('ncCode'),start=t.value.split('\\n').slice(0,m.line-1).join('\\n').length+(m.line>1?1:0);t.focus();t.setSelectionRange(start,start+(t.value.split('\\n')[m.line-1]||'').length);updateCursorReadout();}switchInspectorTab('line');$('inspectorBody').hidden=false;}));
  }
  function switchInspectorTab(tab){
    document.querySelectorAll('.inspector-tab').forEach(b=>b.classList.toggle('active',b.dataset.inspectorTab===tab));
    const panes={line:'inspectorLinePane',operations:'inspectorOperationsPane',states:'inspectorStatesPane',warnings:'inspectorWarningsPane'};
    Object.entries(panes).forEach(([key,id])=>$(id).hidden=key!==tab);
    if(tab==='operations')renderOperations($('operationFilter').value);
  }
  document.querySelectorAll('.inspector-tab').forEach(b=>b.addEventListener('click',()=>switchInspectorTab(b.dataset.inspectorTab)));
  $('operationFilter').addEventListener('input',()=>renderOperations($('operationFilter').value));

  function applyParsed(result,populateConfig=false){
    if(state.playing)stopPlayback();state.moveElapsed=0;state.hasPlaybackTime=false;
    state.moves=result.moves||[];state.bounds=result.bounds||null;state.ncMetadata=result.metadata||{};state.operations=buildOperations(state.moves);
    if(populateConfig){const meta=state.ncMetadata||{},tool=result.tool||{};
      const set=(id,value)=>{if($(id))$(id).value=(value===undefined||value===null)?'':value;};
      set('ncStockX',meta.STOCK_X);set('ncStockY',meta.STOCK_Y);set('ncStockCX',meta.STOCK_CENTER_X);set('ncStockCY',meta.STOCK_CENTER_Y);set('ncStockZ',meta.STOCK_THICKNESS);
      set('ncToolD',tool.diameter);set('ncToolA',tool.angle);set('ncToolTip',tool.tip_diameter);set('ncToolCut',tool.cut_length);
    }
    syncStockDimensionInputs();
    const movesTruncated=!!result.moves_truncated;
    const totalMoveCount=Number(result.total_move_count??result.stats?.moves??state.moves.length);
    $('ncMoveCount').textContent=movesTruncated?fmt(totalMoveCount,0)+' NC':fmt(state.moves.length,0)+' MOV.';
    $('ncParseState').textContent=movesTruncated?'NC completo · trayectoria no cargada':fmt(state.moves.length,0)+' movimientos · interpretado';
    $('ncParseState').dataset.timeBreakdown=JSON.stringify(result.time_breakdown||{});
    renderNCTimeBreakdown(result.time_breakdown||{});
    $('ncParseState').dataset.warnings=JSON.stringify(result.warnings||[]);
    const warningCount=(result.warnings||[]).length;
    $('ncWarnings').textContent=warningCount?(warningCount===1?'1 aviso':`${warningCount} avisos`):'';
    $('ncTimeline').max=Math.max(0,state.moves.length-1);state.currentMove=Math.min(state.currentMove,Math.max(0,state.moves.length-1));
    if(movesTruncated){
      $('ncStageHelp').textContent='El programa NC completo está cargado en el editor ('+fmt(totalMoveCount,0)+' bloques G0/G1). Para proteger la memoria, la vista de trayectoria web se omite en programas de más de 250.000 movimientos. Descarga el NC para simularlo externamente.';
      $('ncStageHelp').hidden=false;
    }else{
      $('ncStageHelp').textContent='Abre un programa NC para visualizar los movimientos G0 y G1.';
      $('ncStageHelp').hidden=state.moves.length>0;
    }
    if(state.trajectoryView==='3d')buildTrajectory3DCache();else buildTrajectoryCache();updatePlaybackUI();
  }
  const NC_MACHINE_PROFILE_KEY='logoraster.nc.machine-profile.v1';
  const NC_MACHINE_AXES=[
    {axis:'X',setting:110,id:'ncAxisMaxX'},
    {axis:'Y',setting:111,id:'ncAxisMaxY'},
    {axis:'Z',setting:112,id:'ncAxisMaxZ'},
  ];
  function validMachineAxisRate(value){
    const number=Number(value);
    return Number.isFinite(number)&&number>=0.1&&number<=1000000?number:null;
  }
  function getNcMachineProfilePayload(){
    const axisMaxRates={};
    for(const entry of NC_MACHINE_AXES){
      const value=state.machineProfile?.[entry.axis];
      const rate=validMachineAxisRate(value);
      if(rate!==null)axisMaxRates[entry.axis]=rate;
    }
    return Object.keys(axisMaxRates).length
      ? {controller:'GRBL',axis_max_rates:axisMaxRates}
      : null;
  }
  function updateNcMachineProfileStatus(message=null,warning=false){
    const status=$('ncMachineProfileStatus');
    if(!status)return;
    const profile=getNcMachineProfilePayload();
    status.dataset.state=warning?'warning':'ready';
    if(message){status.textContent=message;return;}
    if(!profile){
      status.textContent='Sin perfil por ejes: se conserva la estimación general de 5.000 mm/min para G0.';
      return;
    }
    const label=NC_MACHINE_AXES
      .filter(item=>profile.axis_max_rates[item.axis]!==undefined)
      .map(item=>item.axis+' '+fmt(profile.axis_max_rates[item.axis],0))
      .join(' · ');
    const missing=NC_MACHINE_AXES.filter(item=>profile.axis_max_rates[item.axis]===undefined).map(item=>item.axis);
    status.textContent='Perfil GRBL activo: '+label+' mm/min.'+
      (missing.length?' Ejes sin límite: '+missing.join(', ')+' (respaldo general).':'');
  }
  function loadNcMachineProfile(){
    let stored=null;
    try{stored=JSON.parse(localStorage.getItem(NC_MACHINE_PROFILE_KEY)||'null');}
    catch(_){stored=null;}
    const source=stored?.axis_max_rates||stored||{};
    state.machineProfile={};
    for(const entry of NC_MACHINE_AXES){
      const rate=validMachineAxisRate(source[entry.axis]??source[entry.axis.toLowerCase()]);
      if(rate!==null){
        state.machineProfile[entry.axis]=rate;
        $(entry.id).value=String(rate);
      }
    }
    updateNcMachineProfileStatus();
  }
  function applyNcMachineProfile(){
    const next={};
    let invalid=null;
    for(const entry of NC_MACHINE_AXES){
      const input=$(entry.id),raw=input.value.trim();
      input.setCustomValidity('');
      if(!raw)continue;
      const rate=validMachineAxisRate(raw);
      if(rate===null){
        input.setCustomValidity('Introduce un límite entre 0,1 y 1.000.000 mm/min.');
        invalid=input;break;
      }
      next[entry.axis]=rate;
    }
    if(invalid){
      updateNcMachineProfileStatus('Hay una velocidad no válida. Corrige el campo resaltado antes de aplicar.',true);
      invalid.reportValidity();
      return false;
    }
    state.machineProfile=next;
    state.analysis=null;
    try{
      if(Object.keys(next).length){
        localStorage.setItem(NC_MACHINE_PROFILE_KEY,JSON.stringify({controller:'GRBL',axis_max_rates:next}));
      }else{
        localStorage.removeItem(NC_MACHINE_PROFILE_KEY);
      }
    }catch(_){
      updateNcMachineProfileStatus('No se pudo guardar el perfil en el almacenamiento local del navegador.',true);
      return false;
    }
    updateNcMachineProfileStatus();
    invalidateStockCalculation();
    if($('ncCode').value.trim())parseCurrentText(false);
    toast(Object.keys(next).length?'Perfil GRBL aplicado al cálculo temporal NC.':'Perfil GRBL eliminado; se usa la estimación general.');
    return true;
  }
  function importGrblSettingsDump(){
    const dump=$('ncGrblDump').value||'';
    const settingToField={'110':'ncAxisMaxX','111':'ncAxisMaxY','112':'ncAxisMaxZ'};
    const found={};
    const pattern=/^\s*\$(110|111|112)\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*$/gm;
    let match;
    while((match=pattern.exec(dump))!==null){
      const rate=validMachineAxisRate(match[2]);
      if(rate!==null)found[settingToField[match[1]]]=String(rate);
    }
    const count=Object.keys(found).length;
    if(!count){
      updateNcMachineProfileStatus('No se han encontrado $110, $111 o $112 válidos. Pega el volcado completo de ajustes de GRBL.',true);
      toast('No se han encontrado velocidades $110–$112 válidas.',true);
      return;
    }
    for(const [id,value] of Object.entries(found))$(id).value=value;
    applyNcMachineProfile();
  }
  loadNcMachineProfile();
  $('ncGrblImport').addEventListener('click',importGrblSettingsDump);
  $('ncMachineProfileApply').addEventListener('click',applyNcMachineProfile);
  $('ncMachineProfileClear').addEventListener('click',()=>{
    for(const entry of NC_MACHINE_AXES)$(entry.id).value='';
    state.machineProfile={};
    try{localStorage.removeItem(NC_MACHINE_PROFILE_KEY);}catch(_){}
    updateNcMachineProfileStatus();
    invalidateStockCalculation();
    if($('ncCode').value.trim())parseCurrentText(false);
    toast('Perfil GRBL limpiado. Se restaura la estimación general.');
  });
    async function parseCurrentText(opening=false){
    const token=++state.parseToken;const text=$('ncCode').value;
    $('ncParseState').textContent='Interpretando…';
    try{const result=await api('/api/nc/parse',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text,machine_profile:getNcMachineProfilePayload()})});if(token!==state.parseToken)return;applyParsed(result,opening);}
    catch(e){if(token===state.parseToken){$('ncParseState').textContent='Error de interpretación';if(opening)toast(e.message,true);}}
  }
  function scheduleParse(){clearTimeout(state.parseTimer);const lines=$('ncCode').value.split('\n').length;const delay=lines>5000?1400:(lines>2500?1000:650);state.parseTimer=setTimeout(()=>parseCurrentText(false),delay);}
  $('ncCode').addEventListener('input',()=>{
    if(state.skipInput)return;
    if(state.ncText===$('ncCode').value)return;
    invalidateStockCalculation();
    state.ncText=$('ncCode').value;state.currentSourceLine=0;state.analysis=null;setDirty(true);refreshNcSearchAfterEdit();updateCursorReadout();updateExecutionMarker();clearTimeout(state.decorTimer);state.decorTimer=setTimeout(refreshEditorDecorations,160);scheduleParse();
  });
  $('ncCode').addEventListener('keyup',updateCursorReadout);$('ncCode').addEventListener('click',updateCursorReadout);$('ncCode').addEventListener('select',updateCursorReadout);
  $('ncCode').addEventListener('scroll',syncEditorScroll);
  $('ncCode').addEventListener('keydown',e=>{
    if(e.key==='Tab'){e.preventDefault();const t=e.target,s=t.selectionStart,end=t.selectionEnd;t.setRangeText('    ',s,end,'end');t.dispatchEvent(new Event('input'));}
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();saveNc();}
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='f'){e.preventDefault();$('ncFind').click();}
  });
  $('ncFile').addEventListener('change',async e=>{const file=e.target.files[0];if(!file)return;if(file.size>15*1024*1024){toast('El NC supera el límite de 15 MB.',true);return;}const text=await file.text();openNcText(text,file.name,null,false);setMode('nc');toast('Programa abierto. Interpretación en segundo plano.');});
  function saveNc(){if(!state.ncText)return;blobDownload(state.ncName||'programa.nc',$('ncCode').value);state.ncText=$('ncCode').value;setDirty(false);}
  $('ncSave').onclick=saveNc;
  $('ncDownload').onclick=()=>{const name=prompt('Nombre del archivo NC',state.ncName||'programa.nc');if(name){state.ncName=name.toLowerCase().endsWith('.nc')?name:name+'.nc';saveNc();$('ncFilename').textContent=state.ncName;}};
  function jumpToNcLine(lineNumber){
    const t=$('ncCode'),line=Math.max(1,Math.min(t.value.split('\n').length,Number(lineNumber)||1));
    const start=t.value.split('\n').slice(0,line-1).join('\n').length+(line>1?1:0);
    const end=start+(t.value.slice(start).split('\n',1)[0]||'').length;
    t.focus();t.setSelectionRange(start,end);
    t.scrollTop=Math.max(0,(line-4)*19);
    updateCursorReadout();syncEditorScroll();refreshEditorDecorations();
  }
  $('ncValidate').onclick=async()=>{
    try{
      const result=await api('/api/nc/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:$('ncCode').value,machine_profile:getNcMachineProfilePayload()})});
      state.analysis=result;
      const diagnostics=result.diagnostics||[],stats=result.stats||{};
      const dangers=diagnostics.filter(d=>d[1]==='peligro').length;
      const warnings=diagnostics.filter(d=>d[1]==='aviso').length;
      const time=result.time_breakdown||{};
      const estimateText=time.total_text||(Number(time.total_seconds)>0?formatNcDuration(time.total_seconds):'No disponible');
      const bounds='X '+fmt(stats.min_x,1)+'–'+fmt(stats.max_x,1)+' · Y '+fmt(stats.min_y,1)+'–'+fmt(stats.max_y,1)+' mm';
      const rows=diagnostics.slice(0,250).map(d=>{
        const line=Math.max(1,Number(d[0])||1),severity=d[1]==='peligro'?'danger':d[1]==='aviso'?'warning':'info';
        return '<button type="button" class="nc-preflight-issue issue-'+severity+'" data-nc-line="'+line+'"><b>L'+line+'</b><span>'+escapeHtml(d[1]||'aviso')+'</span><span>'+escapeHtml(d[2]||'Revisar')+'</span><small>Ir a línea →</small></button>';
      }).join('');
      $('inspectorBody').hidden=false;$('inspectorToggle').textContent='− Inspector CNC · abierto';
      $('ncDiagnostics').innerHTML=
        '<section class="nc-preflight">'+
          '<div class="nc-preflight-heading"><div><span class="panel-kicker">NC STUDIO · PRECHECK</span><b>Resumen del programa</b></div><span class="nc-preflight-total">'+diagnostics.length+' diagnósticos</span></div>'+
          '<div class="nc-preflight-counts">'+
            '<div class="nc-preflight-count count-danger"><b>'+dangers+'</b><span>Peligros</span></div>'+
            '<div class="nc-preflight-count count-warning"><b>'+warnings+'</b><span>Avisos</span></div>'+
            '<div class="nc-preflight-count"><b>'+fmt(stats.g0_count,0)+'</b><span>Rápidos G0</span></div>'+
            '<div class="nc-preflight-count"><b>'+fmt(stats.g1_count,0)+'</b><span>Avances G1</span></div>'+
            '<div class="nc-preflight-count"><b>'+fmt(stats.g2_g3_count,0)+'</b><span>Bloques G2/G3</span></div>'+
          '</div>'+
          '<div class="nc-preflight-data">'+
            '<span><b>Tiempo NC estimado:</b> '+escapeHtml(estimateText)+'</span>'+
            '<span><b>Corte y avance:</b> '+escapeHtml(time.cut_text||formatNcDuration(time.cut_seconds))+'</span>'+
            '<span><b>Entradas Z:</b> '+escapeHtml(time.entry_text||formatNcDuration(time.entry_seconds))+'</span>'+
            '<span><b>Rápidos G0:</b> '+escapeHtml(time.rapid_text||formatNcDuration(time.rapid_seconds))+'</span>'+
            '<span><b>Pausas G4:</b> '+escapeHtml(time.dwell_text||formatNcDuration(time.dwell_seconds))+'</span>'+
            '<span><b>Otros movimientos:</b> '+escapeHtml(time.other_text||formatNcDuration(time.other_seconds))+'</span>'+
            '<span><b>Distancia rápida:</b> '+fmt(stats.rapid_distance_mm,1)+' mm</span>'+
            '<span><b>Distancia G1:</b> '+fmt(stats.cut_distance_mm,1)+' mm</span>'+
            '<span><b>Profundidad Z máx.:</b> '+fmt(stats.max_depth_mm,2)+' mm</span>'+
            '<span><b>Extensión XY:</b> '+bounds+'</span>'+
          '</div>'+
          '<p class="nc-preflight-time-basis">'+escapeHtml(time.basis||'Estimación basada en el avance programado; no incluye la dinámica del controlador.')+'</p>'+
          '<p class="nc-preflight-caution">Este precheck analiza un subconjunto de G-code y no certifica seguridad física. No conoce necesariamente offsets reales, sujeciones, útiles, colisiones ni límites configurados en el control. Comprueba el programa en tu máquina antes de ejecutarlo.</p>'+
        '</section>'+
        '<div class="nc-preflight-list-head"><b>Incidencias por línea</b><span>Pulsa una incidencia para localizarla en el editor.</span></div>'+
        '<div class="nc-preflight-issues">'+(rows||'<p class="nc-preflight-clear">No se han detectado avisos en el subconjunto analizado. Esto no equivale a certificar el programa.</p>')+'</div>'+
        (diagnostics.length>250?'<p class="nc-preflight-more">Se muestran las primeras 250 de '+diagnostics.length+' incidencias.</p>':'');
      $('ncDiagnostics').querySelectorAll('[data-nc-line]').forEach(button=>button.addEventListener('click',()=>jumpToNcLine(button.dataset.ncLine)));
      switchInspectorTab('warnings');toast('Precheck terminado: '+dangers+' peligros y '+warnings+' avisos.');
    }catch(e){toast(e.message,true);}
  };
  $('ncExplain').onclick=async()=>{const line=state.selectedLine||1;try{if(!state.analysis)state.analysis=await api('/api/nc/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:$('ncCode').value,machine_profile:getNcMachineProfilePayload()})});const item=state.analysis.lines.find(x=>x.line_number===line);if(!item){toast('No hay información para esa línea.',true);return;}const st=item.state||{};$('inspectorBody').hidden=false;$('inspectorToggle').textContent='− Inspector CNC · abierto';$('ncInsight').innerHTML=`<b>LÍNEA ${line} · ${escapeHtml(item.move_kind||'INSTRUCCIÓN')}</b><br>${escapeHtml(item.explanation||'Sin explicación disponible.')}<br><br><span class="muted">XYZ: ${item.position?.map(v=>fmt(v,3)).join(' · ')||'—'} mm · Distancia: ${fmt(item.distance_mm,3)} mm</span>`;$('ncStates').innerHTML=Object.entries(st).map(([k,v])=>`<div><b>${escapeHtml(k)}</b>: ${escapeHtml(String(v))}</div>`).join('')||'Sin estados modales disponibles.';switchInspectorTab('line');}catch(e){toast(e.message,true);}};
  $('inspectorToggle').onclick=()=>{const body=$('inspectorBody');body.hidden=!body.hidden;$('inspectorToggle').textContent=body.hidden?'＋ Inspector CNC · bajo demanda':'− Inspector CNC · abierto';};
  let ncSearchMatches=[],ncSearchIndex=-1,ncLastSearch='';
  function updateNcSearch(){
    const query=$('ncSearchInput').value;
    ncLastSearch=query;
    ncSearchMatches=[];ncSearchIndex=-1;
    if(query){
      const source=$('ncCode').value,needle=query.toLocaleLowerCase(),haystack=source.toLocaleLowerCase();
      let from=0,index;
      while((index=haystack.indexOf(needle,from))!==-1){
        ncSearchMatches.push(index);from=index+Math.max(1,needle.length);
      }
    }
    const count=$('ncSearchCount');
    if(!query)count.textContent='Escribe para buscar';
    else if(!ncSearchMatches.length)count.textContent='0 coincidencias';
    else count.textContent=ncSearchMatches.length+' coincidencias';
    return ncSearchMatches.length;
  }
  function selectNcSearchMatch(direction=1){
    if(!ncSearchMatches.length){$('ncSearchInput').focus();return;}
    if(ncSearchIndex<0){
      const cursor=$('ncCode').selectionStart;
      const next=ncSearchMatches.findIndex(index=>direction>0?index>=cursor:index<cursor);
      ncSearchIndex=next<0?(direction>0?0:ncSearchMatches.length-1):next;
    }else{
      ncSearchIndex=(ncSearchIndex+direction+ncSearchMatches.length)%ncSearchMatches.length;
    }
    const t=$('ncCode'),start=ncSearchMatches[ncSearchIndex],end=start+ncLastSearch.length;
    t.focus();t.setSelectionRange(start,end);
    const line=t.value.slice(0,start).split('\n').length;
    t.scrollTop=Math.max(0,(line-4)*19);
    $('ncSearchCount').textContent=(ncSearchIndex+1)+' / '+ncSearchMatches.length+' coincidencias';
    updateCursorReadout();syncEditorScroll();refreshEditorDecorations();
  }
  function refreshNcSearchAfterEdit(){
    if($('ncInlineSearch').hidden||!$('ncSearchInput').value)return;
    const oldIndex=ncSearchIndex;
    updateNcSearch();
    if(oldIndex>=0&&ncSearchMatches.length)ncSearchIndex=Math.min(oldIndex,ncSearchMatches.length-1);
  }
  $('ncFind').onclick=()=>{
    const bar=$('ncInlineSearch'),open=bar.hidden;
    bar.hidden=!open;$('ncFind').setAttribute('aria-expanded',String(open));
    if(open){updateNcSearch();$('ncSearchInput').focus();}
    else{$('ncSearchInput').value='';ncSearchMatches=[];ncSearchIndex=-1;$('ncSearchCount').textContent='Escribe para buscar';$('ncCode').focus();}
  };
  $('ncSearchInput').addEventListener('input',updateNcSearch);
  $('ncSearchNext').addEventListener('click',()=>selectNcSearchMatch(1));
  $('ncSearchPrev').addEventListener('click',()=>selectNcSearchMatch(-1));
  $('ncSearchClose').addEventListener('click',()=>$('ncFind').click());
  $('ncSearchInput').addEventListener('keydown',e=>{
    if(e.key==='Enter'){e.preventDefault();selectNcSearchMatch(e.shiftKey?-1:1);}
    if(e.key==='Escape'){e.preventDefault();$('ncFind').click();}
  });
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&!$('ncInlineSearch').hidden&&document.activeElement!==$('ncSearchInput'))$('ncFind').click();
  });
  $('ncUndo').onclick=()=>{document.execCommand('undo');};$('ncRedo').onclick=()=>{document.execCommand('redo');};

  function buildTrajectoryCache(){
    const canvas=$('trajectoryCanvas');if(!canvas)return;
    const rect=canvas.getBoundingClientRect();const dpr=Math.min(2,window.devicePixelRatio||1);const w=Math.max(320,Math.round(rect.width*dpr)),h=Math.max(240,Math.round(rect.height*dpr));
    canvas.width=w;canvas.height=h;const c=document.createElement('canvas');c.width=w;c.height=h;const ctx=c.getContext('2d');
    ctx.clearRect(0,0,w,h);const moves=state.moves;if(!moves.length){state.cachedCanvas=c;return;}
    let b=state.bounds;if(!b){let xmin=Infinity,xmax=-Infinity,ymin=Infinity,ymax=-Infinity;for(const m of moves){for(const p of [m.start,m.end]){xmin=Math.min(xmin,p[0]);xmax=Math.max(xmax,p[0]);ymin=Math.min(ymin,p[1]);ymax=Math.max(ymax,p[1]);}}b={xmin,xmax,ymin,ymax};}
    const spanX=Math.max(1e-4,b.xmax-b.xmin),spanY=Math.max(1e-4,b.ymax-b.ymin);const pad=38*dpr;const scale=Math.min((w-2*pad)/spanX,(h-2*pad)/spanY);const ox=(w-spanX*scale)/2,oy=(h-spanY*scale)/2;
    state.plotTransform={scale,ox,oy,b,w,h};
    const project=p=>[ox+(p[0]-b.xmin)*scale,h-(oy+(p[1]-b.ymin)*scale)];
    // Group only contiguous blocks of the same movement class: never invent
    // a connecting segment between distant G0/G1 moves while colouring layers.
    const classes=[
      {name:'rapid',test:m=>m.code===0,color:'rgba(75,190,228,.58)',width:1.0,dash:[4*dpr,4*dpr]},
      {name:'cut',test:m=>m.code===1&&m.cutting,color:'rgba(246,184,76,.92)',width:1.75,dash:[]},
      {name:'feed-noncut',test:m=>m.code===1&&!m.cutting,color:'rgba(229,105,177,.75)',width:1.1,dash:[]},
    ];
    for(const cls of classes){
      ctx.lineWidth=cls.width*dpr;ctx.strokeStyle=cls.color;ctx.setLineDash(cls.dash);ctx.beginPath();let prev=-2;
      for(const m of moves){if(!cls.test(m)){prev=-2;continue;}const a=project(m.start),z=project(m.end);if(m.index!==prev+1)ctx.moveTo(a[0],a[1]);else ctx.lineTo(a[0],a[1]);ctx.lineTo(z[0],z[1]);prev=m.index;}
      ctx.stroke();
    }
    ctx.setLineDash([]);
    // Material-area rectangle from stock metadata, when available.
    const m=state.ncMetadata||{};const sx=Number(m.STOCK_X),sy=Number(m.STOCK_Y),cx=Number(m.STOCK_CENTER_X||0),cy=Number(m.STOCK_CENTER_Y||0);
    if(sx>0&&sy>0){const p1=project([cx-sx/2,cy-sy/2]),p2=project([cx+sx/2,cy+sy/2]);ctx.strokeStyle='rgba(78,215,205,.38)';ctx.setLineDash([6*dpr,5*dpr]);ctx.lineWidth=1*dpr;ctx.strokeRect(p1[0],p2[1],p2[0]-p1[0],p1[1]-p2[1]);ctx.setLineDash([]);}
    // Origin crosshair
    const o=project([0,0]);ctx.strokeStyle='rgba(69,201,197,.45)';ctx.lineWidth=1*dpr;ctx.beginPath();ctx.moveTo(o[0],0);ctx.lineTo(o[0],h);ctx.moveTo(0,o[1]);ctx.lineTo(w,o[1]);ctx.stroke();
    state.cachedCanvas=c;
  }
  function getPlaybackFrame(){
    const move=state.moves[Math.min(state.currentMove,state.moves.length-1)];
    if(!move)return null;
    const duration=PlaybackCore.moveDuration(move);
    const elapsed=state.hasPlaybackTime?state.moveElapsed:duration;
    const sample=PlaybackCore.positionAt(move,elapsed);
    return {move,duration,progress:sample.progress,position:sample.position};
  }
  // Resalta en cian los tramos que la herramienta ya ha recorrido. La ruta
  // pendiente conserva sus colores originales (G0, corte y movimientos Z).
  function drawPlayedTrajectory(ctx,project,frame,dpr){
    const completed=Math.min(state.currentMove,state.moves.length);
    if(!completed&&!(state.hasPlaybackTime&&frame&&frame.progress>0.0001))return;
    ctx.save();
    ctx.strokeStyle='#26d9f3';ctx.lineWidth=3.1*dpr;ctx.lineCap='round';ctx.lineJoin='round';ctx.setLineDash([]);
    for(let i=0;i<completed;i++){
      const move=state.moves[i],a=project(move.start),b=project(move.end);
      ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.stroke();
    }
    if(state.hasPlaybackTime&&frame&&frame.progress>0.0001){
      const a=project(frame.move.start),b=project(frame.position);
      ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.stroke();
    }
    ctx.restore();
  }
  function drawTrajectory(frame=getPlaybackFrame()){
    const canvas=$('trajectoryCanvas');if(!canvas)return;const ctx=canvas.getContext('2d');const w=canvas.width,h=canvas.height;ctx.clearRect(0,0,w,h);
    const camera=state.trajectory2d,dpr=Math.min(2,window.devicePixelRatio||1);
    ctx.save();ctx.translate(w*.5+camera.panX,h*.5+camera.panY);ctx.scale(camera.zoom,camera.zoom);ctx.translate(-w*.5,-h*.5);
    if(state.cachedCanvas)ctx.drawImage(state.cachedCanvas,0,0);
    if(!state.moves.length){$('ncStageHelp').hidden=false;ctx.restore();return;}
    $('ncStageHelp').hidden=true;
    const tr=state.plotTransform,active=frame;if(!tr||!active){ctx.restore();return;}
    const m=active.move,p=active.position;
    const px=x=>tr.ox+(x-tr.b.xmin)*tr.scale,py=y=>tr.h-(tr.oy+(y-tr.b.ymin)*tr.scale);
    const a=[px(m.start[0]),py(m.start[1])],b=[px(p[0]),py(p[1])];
    if(active.progress>0.0001){ctx.strokeStyle='#fff4c9';ctx.lineWidth=3*dpr;ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.stroke();}
    drawPlayedTrajectory(ctx,point=>[px(point[0]),py(point[1])],active,dpr);
    ctx.fillStyle='#20d7cf';ctx.beginPath();ctx.arc(b[0],b[1],5*dpr,0,Math.PI*2);ctx.fill();ctx.strokeStyle='#e8ffff';ctx.lineWidth=1.5*dpr;ctx.stroke();
    ctx.restore();
    $('ncPosition').textContent=`X ${fmt(p[0],3)} · Y ${fmt(p[1],3)} · Z ${fmt(p[2],3)} mm`;
  }
  function resizeTrajectory(){buildTrajectoryCache();drawTrajectory();}
  function zoomTrajectory2D(nextZoom,clientX=null,clientY=null){
    const canvas=$('trajectoryCanvas'),rect=canvas.getBoundingClientRect(),dpr=Math.min(2,window.devicePixelRatio||1);
    const camera=state.trajectory2d,oldZoom=camera.zoom,zoom=Math.max(1,Math.min(18,nextZoom));
    const qx=clientX===null?canvas.width*.5:(clientX-rect.left)*dpr;
    const qy=clientY===null?canvas.height*.5:(clientY-rect.top)*dpr;
    camera.panX=qx-canvas.width*.5-((qx-canvas.width*.5-camera.panX)/oldZoom)*zoom;
    camera.panY=qy-canvas.height*.5-((qy-canvas.height*.5-camera.panY)/oldZoom)*zoom;
    camera.zoom=zoom;
    $('trajectory2dZoomLabel').textContent=Math.round(zoom*100)+' %';
    drawTrajectory();
  }
  function resetTrajectory2D(){
    state.trajectory2d={zoom:1,panX:0,panY:0};
    $('trajectory2dZoomLabel').textContent='100 %';drawTrajectory();
  }
  $('trajectory2dZoomIn').addEventListener('click',()=>zoomTrajectory2D(state.trajectory2d.zoom*1.25));
  $('trajectory2dZoomOut').addEventListener('click',()=>zoomTrajectory2D(state.trajectory2d.zoom/1.25));
  $('trajectory2dFit').addEventListener('click',resetTrajectory2D);
  const trajectory2dCanvas=$('trajectoryCanvas');
  const trajectory2dPointers=new Map();let trajectory2dPinch=null;
  const pointerDistance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
  const pointerMidpoint=(a,b)=>({x:(a.x+b.x)/2,y:(a.y+b.y)/2});
  trajectory2dCanvas.addEventListener('pointerdown',e=>{
    trajectory2dCanvas.setPointerCapture(e.pointerId);
    trajectory2dPointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
    if(trajectory2dPointers.size===2){
      const [a,b]=[...trajectory2dPointers.values()];
      trajectory2dPinch={distance:Math.max(1,pointerDistance(a,b)),midpoint:pointerMidpoint(a,b)};
    }else{
      trajectory2dCanvas.dataset.panX=String(e.clientX);trajectory2dCanvas.dataset.panY=String(e.clientY);
    }
  });
  trajectory2dCanvas.addEventListener('pointermove',e=>{
    if(!trajectory2dCanvas.hasPointerCapture(e.pointerId)||!trajectory2dPointers.has(e.pointerId))return;
    trajectory2dPointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
    if(trajectory2dPointers.size>=2){
      const [a,b]=[...trajectory2dPointers.values()],distance=Math.max(1,pointerDistance(a,b)),mid=pointerMidpoint(a,b);
      if(trajectory2dPinch){
        const dpr=Math.min(2,window.devicePixelRatio||1);
        state.trajectory2d.panX+=(mid.x-trajectory2dPinch.midpoint.x)*dpr;
        state.trajectory2d.panY+=(mid.y-trajectory2dPinch.midpoint.y)*dpr;
        zoomTrajectory2D(state.trajectory2d.zoom*distance/trajectory2dPinch.distance,mid.x,mid.y);
      }
      trajectory2dPinch={distance,midpoint:mid};
      return;
    }
    const dx=e.clientX-Number(trajectory2dCanvas.dataset.panX||e.clientX);
    const dy=e.clientY-Number(trajectory2dCanvas.dataset.panY||e.clientY);
    trajectory2dCanvas.dataset.panX=String(e.clientX);trajectory2dCanvas.dataset.panY=String(e.clientY);
    const dpr=Math.min(2,window.devicePixelRatio||1);
    state.trajectory2d.panX+=dx*dpr;state.trajectory2d.panY+=dy*dpr;drawTrajectory();
  });
  const endTrajectory2DPointer=e=>{
    trajectory2dPointers.delete(e.pointerId);
    if(trajectory2dPointers.size<2)trajectory2dPinch=null;
    if(trajectory2dPointers.size===1){
      const [id,p]=[...trajectory2dPointers.entries()][0];
      trajectory2dCanvas.dataset.panX=String(p.x);trajectory2dCanvas.dataset.panY=String(p.y);
    }
  };
  trajectory2dCanvas.addEventListener('pointerup',endTrajectory2DPointer);
  trajectory2dCanvas.addEventListener('pointercancel',endTrajectory2DPointer);
  trajectory2dCanvas.addEventListener('lostpointercapture',endTrajectory2DPointer);
  trajectory2dCanvas.addEventListener('wheel',e=>{
    e.preventDefault();zoomTrajectory2D(state.trajectory2d.zoom*(e.deltaY<0?1.18:1/1.18),e.clientX,e.clientY);
  },{passive:false});


  function trajectory3DProjector(w,h,bounds,scale,center,yaw,pitch,zBoost,panX=0,panY=0){
    const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
    return p=>{
      const x=p[0]-center[0],y=p[1]-center[1],z=(p[2]-center[2])*zBoost;
      const rx=x*cy-y*sy, ry=x*sy+y*cy;
      const vertical=ry*cp+z*sp, depth=ry*sp-z*cp;
      return [w*.5+panX+rx*scale,h*.52+panY-vertical*scale,depth];
    };
  }
  function buildTrajectory3DCache(){
    const canvas=$('trajectory3dCanvas');if(!canvas)return;
    const rect=canvas.getBoundingClientRect(),dpr=Math.min(2,window.devicePixelRatio||1);
    const w=Math.max(320,Math.round(rect.width*dpr)),h=Math.max(240,Math.round(rect.height*dpr));
    canvas.width=w;canvas.height=h;
    const cache=document.createElement('canvas');cache.width=w;cache.height=h;
    const ctx=cache.getContext('2d');ctx.clearRect(0,0,w,h);
    const moves=state.moves;
    if(!moves.length){state.trajectory3dCache=cache;state.trajectory3dProject=null;return;}
    let xmin=Infinity,xmax=-Infinity,ymin=Infinity,ymax=-Infinity,zmin=Infinity,zmax=-Infinity;
    for(const m of moves)for(const p of [m.start,m.end]){
      xmin=Math.min(xmin,p[0]);xmax=Math.max(xmax,p[0]);ymin=Math.min(ymin,p[1]);ymax=Math.max(ymax,p[1]);
      zmin=Math.min(zmin,p[2]);zmax=Math.max(zmax,p[2]);
    }
    const spanX=Math.max(.001,xmax-xmin),spanY=Math.max(.001,ymax-ymin),spanZ=Math.max(.2,zmax-zmin);
    const zBoost=Math.max(1,Math.min(15,Math.max(spanX,spanY)*.07/spanZ));
    const yaw=state.trajectory3d.yaw,pitch=state.trajectory3d.pitch,zoom=state.trajectory3d.zoom;
    const center=[(xmin+xmax)/2,(ymin+ymax)/2,(zmin+zmax)/2];
    const pad=52*dpr;
    const fit=Math.min((w-2*pad)/(spanX+spanY),(h-2*pad)/(spanX+spanY+spanZ*zBoost));
    const scale=Math.max(.05,fit*1.35*zoom);
    const project=trajectory3DProjector(w,h,null,scale,center,yaw,pitch,zBoost,(state.trajectory3d.panX||0)*dpr,(state.trajectory3d.panY||0)*dpr);
    state.trajectory3dProject=project;
    const p=(x,y,z=0)=>project([x,y,z]);
    // Subtle reference plane at Z0 with a grounded XY grid.
    const planeZ=0;
    ctx.lineWidth=1*dpr;ctx.strokeStyle='rgba(74,108,137,.24)';
    ctx.beginPath();
    const divisions=10;
    for(let i=0;i<=divisions;i++){
      const x=xmin+spanX*i/divisions,y=ymin+spanY*i/divisions;
      let a=p(x,ymin,planeZ),b=p(x,ymax,planeZ);ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);
      a=p(xmin,y,planeZ);b=p(xmax,y,planeZ);ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);
    }
    ctx.stroke();
    // Stock boundary from LR metadata when available, otherwise the XY program bounds.
    const meta=state.ncMetadata||{},sx=Number(meta.STOCK_X),sy=Number(meta.STOCK_Y);
    const cx=Number(meta.STOCK_CENTER_X||0),cy=Number(meta.STOCK_CENTER_Y||0);
    const x0=sx>0?cx-sx/2:xmin,x1=sx>0?cx+sx/2:xmax;
    const y0=sy>0?cy-sy/2:ymin,y1=sy>0?cy+sy/2:ymax;
    const corners=[[x0,y0,0],[x1,y0,0],[x1,y1,0],[x0,y1,0],[x0,y0,0]].map(p=>project(p));
    ctx.strokeStyle='rgba(68,214,204,.68)';ctx.lineWidth=1.35*dpr;ctx.beginPath();
    corners.forEach((v,i)=>{if(i===0)ctx.moveTo(v[0],v[1]);else ctx.lineTo(v[0],v[1]);});ctx.stroke();
    // Draw axes from the origin to make machine coordinates easy to read.
    const origin=project([0,0,0]),axisX=project([Math.max(spanX*.24,1),0,0]),axisY=project([0,Math.max(spanY*.24,1),0]),axisZ=project([0,0,Math.max(spanZ*.35,1)]);
    ctx.lineWidth=2*dpr;ctx.font=`bold ${10*dpr}px sans-serif`;
    for(const [end,label,color] of [[axisX,'X','#62b9f1'],[axisY,'Y','#66d8b4'],[axisZ,'Z','#e7a1d1']]){
      ctx.strokeStyle=color;ctx.fillStyle=color;ctx.beginPath();ctx.moveTo(origin[0],origin[1]);ctx.lineTo(end[0],end[1]);ctx.stroke();
      ctx.fillText(label,end[0]+4*dpr,end[1]-4*dpr);
    }
    const classes=[
      {test:m=>m.code===0,color:'rgba(75,190,228,.72)',width:1.05,dash:[4*dpr,4*dpr]},
      {test:m=>m.code===1&&m.cutting,color:'rgba(246,184,76,.96)',width:1.7,dash:[]},
      {test:m=>m.code===1&&!m.cutting,color:'rgba(229,105,177,.82)',width:1.15,dash:[]},
    ];
    for(const cls of classes){
      ctx.strokeStyle=cls.color;ctx.lineWidth=cls.width*dpr;ctx.setLineDash(cls.dash);ctx.beginPath();let previous=-2;
      for(const m of moves){
        if(!cls.test(m)){previous=-2;continue;}
        const a=project(m.start),b=project(m.end);
        if(m.index!==previous+1)ctx.moveTo(a[0],a[1]);else ctx.lineTo(a[0],a[1]);
        ctx.lineTo(b[0],b[1]);previous=m.index;
      }
      ctx.stroke();
    }
    ctx.setLineDash([]);
    state.trajectory3dCache=cache;
  }
  function drawTrajectory3D(frame=getPlaybackFrame()){
    const canvas=$('trajectory3dCanvas');if(!canvas)return;
    const ctx=canvas.getContext('2d'),w=canvas.width,h=canvas.height;ctx.clearRect(0,0,w,h);
    if(state.trajectory3dCache)ctx.drawImage(state.trajectory3dCache,0,0);
    const moves=state.moves;
    if(!moves.length){$('nc3dHelp').hidden=false;return;}
    $('nc3dHelp').hidden=true;
    const active=frame,project=state.trajectory3dProject;if(!active||!project)return;
    const m=active.move,p=active.position,a=project(m.start),b=project(p),dpr=Math.min(2,window.devicePixelRatio||1);
    if(active.progress>0.0001){ctx.strokeStyle='rgba(255,244,201,.98)';ctx.lineWidth=3*dpr;ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.stroke();}
    drawPlayedTrajectory(ctx,project,active,dpr);
    ctx.fillStyle='#20d7cf';ctx.beginPath();ctx.arc(b[0],b[1],5*dpr,0,Math.PI*2);ctx.fill();
    ctx.strokeStyle='#e8ffff';ctx.lineWidth=1.5*dpr;ctx.stroke();
    // Cutter-axis indicator follows the interpolated tool position, including Z.
    const tip=project(p),top=project([p[0],p[1],p[2]+Math.max(.5,Math.abs(p[2])*.35)]);
    ctx.strokeStyle='rgba(32,215,207,.72)';ctx.lineWidth=1.4*dpr;ctx.beginPath();ctx.moveTo(tip[0],tip[1]);ctx.lineTo(top[0],top[1]);ctx.stroke();
    $('nc3dPosition').textContent=`X ${fmt(p[0],3)} · Y ${fmt(p[1],3)} · Z ${fmt(p[2],3)} mm`;
  }
  function resizeTrajectory3D(){buildTrajectory3DCache();drawTrajectory3D();}
  function setTrajectoryView(view){
    state.trajectoryView=view==='3d'?'3d':'2d';
    $('trajectory2dBtn').classList.toggle('active',state.trajectoryView==='2d');
    $('trajectory3dBtn').classList.toggle('active',state.trajectoryView==='3d');
    $('trajectory2dTools').hidden=state.trajectoryView!=='2d';
    $('trajectory3dTools').hidden=state.trajectoryView!=='3d';
    $('trajectoryStage').hidden=state.trajectoryView!=='2d';
    $('trajectory3dStage').hidden=state.trajectoryView!=='3d';
    requestAnimationFrame(()=>state.trajectoryView==='3d'?resizeTrajectory3D():resizeTrajectory());
  }
  $('trajectory2dBtn').addEventListener('click',()=>setTrajectoryView('2d'));
  $('trajectory3dBtn').addEventListener('click',()=>setTrajectoryView('3d'));
  function setTrajectory3DZoom(nextZoom){
    state.trajectory3d.zoom=Math.max(.35,Math.min(12,nextZoom));
    $('trajectory3dZoomLabel').textContent=Math.round(state.trajectory3d.zoom*100)+' %';
    resizeTrajectory3D();
  }
  $('trajectory3dZoomIn').addEventListener('click',()=>setTrajectory3DZoom(state.trajectory3d.zoom*1.25));
  $('trajectory3dZoomOut').addEventListener('click',()=>setTrajectory3DZoom(state.trajectory3d.zoom/1.25));
  $('trajectory3dReset').addEventListener('click',()=>{
    state.trajectory3d={yaw:.72,pitch:.78,zoom:1,panX:0,panY:0};
    $('trajectory3dZoomLabel').textContent='100 %';resizeTrajectory3D();
  });
  const trajectory3dCanvas=$('trajectory3dCanvas');
  const trajectory3dPointers=new Map();let trajectory3dPinch=null;
  trajectory3dCanvas.addEventListener('contextmenu',e=>e.preventDefault());
  trajectory3dCanvas.addEventListener('pointerdown',e=>{
    if(e.pointerType==='mouse'&&e.button===2)e.preventDefault();
    else e.preventDefault();
    try{trajectory3dCanvas.setPointerCapture(e.pointerId);}catch(_){return;}
    const mode=e.pointerType==='mouse'&&(e.button===1||e.button===2||e.shiftKey)?'pan':'orbit';
    trajectory3dPointers.set(e.pointerId,{x:e.clientX,y:e.clientY,mode});
    if(trajectory3dPointers.size===2){const [a,b]=[...trajectory3dPointers.values()];trajectory3dPinch={distance:Math.max(1,pointerDistance(a,b)),midpoint:pointerMidpoint(a,b)};}
  });
  trajectory3dCanvas.addEventListener('pointermove',e=>{
    const point=trajectory3dPointers.get(e.pointerId);
    if(!trajectory3dCanvas.hasPointerCapture(e.pointerId)||!point)return;
    const dx=e.clientX-point.x,dy=e.clientY-point.y;point.x=e.clientX;point.y=e.clientY;
    if(trajectory3dPointers.size>=2){
      const [a,b]=[...trajectory3dPointers.values()],distance=Math.max(1,pointerDistance(a,b)),mid=pointerMidpoint(a,b),pinch=trajectory3dPinch;
      if(pinch){state.trajectory3d.panX+=mid.x-pinch.midpoint.x;state.trajectory3d.panY+=mid.y-pinch.midpoint.y;setTrajectory3DZoom(state.trajectory3d.zoom*distance/pinch.distance);}
      trajectory3dPinch={distance,midpoint:mid};return;
    }
    if(point.mode==='pan'){state.trajectory3d.panX+=dx;state.trajectory3d.panY+=dy;}
    else{const orbit=window.LogoRasterOrbit?window.LogoRasterOrbit(state.trajectory3d.yaw,state.trajectory3d.pitch,dx,dy):{yaw:state.trajectory3d.yaw+dx*.009,pitch:Math.max(.18,Math.min(1.42,state.trajectory3d.pitch+dy*.008))};state.trajectory3d.yaw=orbit.yaw;state.trajectory3d.pitch=orbit.pitch;}
    resizeTrajectory3D();
  });
  const endTrajectory3DPointer=e=>{trajectory3dPointers.delete(e.pointerId);if(trajectory3dPointers.size<2)trajectory3dPinch=null;};
  trajectory3dCanvas.addEventListener('pointerup',endTrajectory3DPointer);
  trajectory3dCanvas.addEventListener('contextmenu',e=>e.preventDefault());
  trajectory3dCanvas.addEventListener('pointercancel',endTrajectory3DPointer);
  trajectory3dCanvas.addEventListener('lostpointercapture',endTrajectory3DPointer);
  trajectory3dCanvas.addEventListener('wheel',e=>{e.preventDefault();setTrajectory3DZoom(state.trajectory3d.zoom*(e.deltaY<0?1.18:1/1.18));},{passive:false});
  trajectory3dCanvas.addEventListener('dblclick',()=>{
    state.trajectory3d={yaw:.72,pitch:.78,zoom:1,panX:0,panY:0};$('trajectory3dZoomLabel').textContent='100 %';resizeTrajectory3D();
  });
  window.addEventListener('resize',()=>{if(state.mode==='nc'){if(state.simTab==='trajectory'&&state.trajectoryView==='3d')resizeTrajectory3D();else if(state.simTab==='trajectory')resizeTrajectory();}});
  function updatePlaybackUI(){
    const max=Math.max(0,state.moves.length-1);state.currentMove=Math.max(0,Math.min(max,state.currentMove));$('ncTimeline').max=max;$('ncTimeline').value=state.currentMove;
    $('ncBlockLabel').textContent=`Bloque ${fmt(state.currentMove+1,0)} / ${fmt(state.moves.length,0)}`;
    const m=state.moves[state.currentMove];
    const motionLabel=m?.code===4?'Pausa G4':m?.source_motion===2?'Arco G2':m?.source_motion===3?'Arco G3':m?.code===0?'Rápido':'Corte';
    $('ncLineLabel').textContent=m?`Línea ${m.line} · ${motionLabel}`:'Línea —';
    if(m){state.currentSourceLine=m.line;updateExecutionMarker();if(state.playing&&$('ncFollow').checked)followLineIfNeeded(m.line);}
    renderPlaybackFrame();
  }
  function getStockPlaybackElapsed(){
    if(state.stockTimelineMoves!==state.moves){const timeline=new Float64Array(state.moves.length+1);for(let i=0;i<state.moves.length;i++)timeline[i+1]=timeline[i]+PlaybackCore.moveDuration(state.moves[i]);state.stockTimeline=timeline;state.stockTimelineMoves=state.moves;}
    const index=Math.max(0,Math.min(state.currentMove,state.moves.length-1)),move=state.moves[index];return (state.stockTimeline?.[index]||0)+(state.hasPlaybackTime?state.moveElapsed:(move?PlaybackCore.moveDuration(move):0));
  }
  function renderPlaybackFrame(){
    const frame=getPlaybackFrame();
    if(!frame){if(state.trajectoryView==='3d')drawTrajectory3D(null);else drawTrajectory(null);return;}
    if(state.trajectoryView==='3d')drawTrajectory3D(frame);else drawTrajectory(frame);
    if(window.Stock3D&&state.simTab==='stock'){window.Stock3D.updateTool(frame.position,frame.move.code===1&&!!frame.move.cutting);window.Stock3D.updatePlayback(getStockPlaybackElapsed());}
  }
  function cancelEditorFollowScroll(){
    if(state.followScrollFrame!==null){cancelAnimationFrame(state.followScrollFrame);state.followScrollFrame=null;}
    state.followScrollTarget=null;
  }
  function scrollToLine(line){
    cancelEditorFollowScroll();
    const t=$('ncCode'),top=10+(Math.max(1,line)-1)*19,target=Math.max(0,top-t.clientHeight*.42);
    t.scrollTop=target;syncEditorScroll();
  }
  function followLineIfNeeded(line){
    if(!state.playing||!$('ncFollow').checked)return;
    const t=$('ncCode'),top=10+(Math.max(1,line)-1)*19;
    const visibleTop=t.scrollTop+42,visibleBottom=t.scrollTop+t.clientHeight-42;
    if(top>=visibleTop&&top+19<=visibleBottom)return;
    const target=Math.max(0,top-t.clientHeight*.42);
    if(state.followScrollFrame!==null&&state.followScrollTarget!==null){
      const targetVisibleTop=state.followScrollTarget+42,targetVisibleBottom=state.followScrollTarget+t.clientHeight-42;
      if(top>=targetVisibleTop&&top+19<=targetVisibleBottom)return;
    }
    cancelEditorFollowScroll();
    const from=t.scrollTop,distance=target-from;
    if(Math.abs(distance)<1)return;
    state.followScrollTarget=target;
    const started=performance.now(),duration=Math.min(520,Math.max(180,Math.abs(distance)*.38));
    const animate=now=>{
      if(!state.playing||!$('ncFollow').checked){state.followScrollFrame=null;state.followScrollTarget=null;return;}
      const progress=Math.min(1,(now-started)/duration),eased=1-Math.pow(1-progress,3);
      t.scrollTop=from+distance*eased;
      if(progress<1)state.followScrollFrame=requestAnimationFrame(animate);
      else{state.followScrollFrame=null;state.followScrollTarget=null;}
    };
    state.followScrollFrame=requestAnimationFrame(animate);
  }
  function setMove(index,autoFollow=false){
    state.currentMove=Math.max(0,Math.min(state.moves.length-1,index));state.moveElapsed=0;state.hasPlaybackTime=false;
    const m=state.moves[state.currentMove];if(m){state.currentSourceLine=m.line;if(autoFollow&&$('ncFollow').checked)scrollToLine(m.line);}
    updatePlaybackUI();
  }
  function syncPlaybackButton(){
    const button=$('playBtn');
    button.innerHTML=state.playing
      ? '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"><path d="M8 5h3v14H8zM15 5h3v14h-3z" fill="currentColor"/></svg>'
      : '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"><path d="m7 4 13 8-13 8z" fill="currentColor"/></svg>';
    button.dataset.playing=String(state.playing);
    button.setAttribute('aria-label',state.playing?'Pausar simulación':'Reproducir simulación');
    button.title=state.playing?'Pausar simulación':'Reproducir simulación';
  }
  function stopPlayback(){
    state.playing=false;
    if(state.timer){cancelAnimationFrame(state.timer);state.timer=null;}
    cancelEditorFollowScroll();syncPlaybackButton();
  }
  function tick(timestamp){
    if(!state.playing)return;
    if(!state.lastTick)state.lastTick=timestamp;
    const delta=Math.min(100,Math.max(0,timestamp-state.lastTick))/1000;state.lastTick=timestamp;
    const speed=Number($('ncSpeed').value)||1;state.moveElapsed+=delta*speed;
    let advanced=0;
    while(state.currentMove<state.moves.length&&advanced<200){
      const move=state.moves[state.currentMove],duration=PlaybackCore.moveDuration(move);
      if(state.moveElapsed+1e-9<duration)break;
      state.moveElapsed=Math.max(0,state.moveElapsed-duration);state.currentMove++;advanced++;
      if(state.currentMove>=state.moves.length){
        state.currentMove=Math.max(0,state.moves.length-1);
        const last=state.moves[state.currentMove];state.moveElapsed=last?PlaybackCore.moveDuration(last):0;
        stopPlayback();break;
      }
    }
    if(advanced)updatePlaybackUI();
    renderPlaybackFrame();
    if(state.playing)state.timer=requestAnimationFrame(tick);
  }
  $('playBtn').onclick=()=>{
    if(!state.moves.length){toast('Abre o genera un programa NC primero.',true);return;}
    if(state.playing){stopPlayback();return;}
    const lastIndex=state.moves.length-1,lastMove=state.moves[lastIndex];
    const atEnd=state.currentMove>=lastIndex&&(!state.hasPlaybackTime||state.moveElapsed>=PlaybackCore.moveDuration(lastMove)-1e-6);
    if(atEnd)setMove(0);
    state.playing=true;state.hasPlaybackTime=true;state.lastTick=0;
    renderPlaybackFrame(); // Rewind the completed stock to the untouched blank at the start of playback.
    const current=state.moves[state.currentMove];if(current&&$('ncFollow').checked)followLineIfNeeded(current.line);
    syncPlaybackButton();state.timer=requestAnimationFrame(tick);
  };
  $('prevBtn').onclick=()=>{stopPlayback();setMove(state.currentMove-1);};$('nextBtn').onclick=()=>{stopPlayback();setMove(state.currentMove+1);};$('resetBtn').onclick=()=>{stopPlayback();setMove(0);};
  $('ncTimeline').addEventListener('input',e=>{stopPlayback();setMove(Number(e.target.value));});
  $('ncFollow').addEventListener('change',e=>{
    if(e.target.checked){const current=state.moves[state.currentMove];if(current){if(state.playing)followLineIfNeeded(current.line);else scrollToLine(current.line);}}
    else cancelEditorFollowScroll();
  });
  function switchSimTab(tab){
    state.simTab=tab;
    document.querySelectorAll('.sim-tab').forEach(b=>b.classList.toggle('active',b.dataset.simtab===tab));
    $('trajectoryViewControls').hidden=false;
    const viewTabs=document.querySelector('.trajectory-view-tabs');
    if(viewTabs)viewTabs.hidden=tab!=='trajectory';
    $('trajectory2dTools').hidden=tab!=='trajectory'||state.trajectoryView!=='2d';
    $('trajectory3dTools').hidden=tab!=='trajectory'||state.trajectoryView!=='3d';
    $('trajectoryStage').hidden=tab!=='trajectory'||state.trajectoryView!=='2d';
    $('trajectory3dStage').hidden=tab!=='trajectory'||state.trajectoryView!=='3d';
    $('stockStage').hidden=tab!=='stock';
    if(tab==='trajectory'){if(state.trajectoryView==='3d')resizeTrajectory3D();else resizeTrajectory();}
    else if(window.Stock3D)requestAnimationFrame(()=>{window.Stock3D.resize();renderPlaybackFrame();});
  }
  document.querySelectorAll('.sim-tab').forEach(b=>b.addEventListener('click',()=>switchSimTab(b.dataset.simtab)));
  function updateNCToolFields(){
    const automatic=$('ncToolType').value==='auto',isV=automatic||$('ncToolType').value==='V-bit';
    $('ncToolAngleField').hidden=!isV;$('ncToolTipField').hidden=!isV;
  }
  $('ncToolType').addEventListener('change',()=>{updateNCToolFields();invalidateStockCalculation();});
  updateNCToolFields();
  const gridPresets={'1.2':1.2,'0.8':.8,'0.4':.4};
  const stockDimensionIds=['ncStockX','ncStockY','ncStockZ'];
  function syncStockDimensionInputs(){
    // The visible X/Y/Z fields are the canonical simulation inputs. Keep their
    // values in sync with project metadata and preserve blanks as auto mode.
    stockDimensionIds.forEach(id=>{const el=$(id);if(el&&el.value!==''&&(!Number.isFinite(Number(el.value))||Number(el.value)<=0))el.setCustomValidity('Introduce una dimensión mayor que cero.');else if(el)el.setCustomValidity('');});
  }
  $('ncGridPreset').addEventListener('change',()=>{
    const value=$('ncGridPreset').value;
    if(gridPresets[value]!==undefined)$('ncGridStep').value=String(gridPresets[value]);
    else $('ncGridStep').focus();
    invalidateStockCalculation();
  });
  $('ncGridStep').addEventListener('input',()=>{
    const value=Number($('ncGridStep').value);
    const preset=Object.entries(gridPresets).find(([,step])=>Math.abs(step-value)<1e-8);
    $('ncGridPreset').value=preset?preset[0]:'custom';
    invalidateStockCalculation();
  });
  function invalidateStockCalculation(){
    state.stockRequestToken++;
    const loadStatus=$('stockLoadStatus');
    if(loadStatus)loadStatus.hidden=true;
    $('stock3dCanvas').hidden=true;
    $('stockViewTools').hidden=true;
    $('stockWebglFallback').hidden=true;
    $('stockImage').hidden=true;
    $('stockEmpty').hidden=false;
    window.Stock3D?.clear?.();
    $('stockStats').textContent='';
    if(state.stockRequests>0){
      const btn=$('stockCalcAgain'),applyBtn=$('stockBlockApply');
      btn.disabled=false;btn.textContent='Calcular material 3D';
      if(applyBtn){applyBtn.disabled=false;applyBtn.textContent='Aplicar y recalcular 3D';}
    }
  }
  ['ncToolD','ncToolA','ncToolTip','ncToolCut','ncStockX','ncStockY',
   'ncStockCX','ncStockCY','ncStockZ'].forEach(id=>{
    $(id).addEventListener('input',invalidateStockCalculation);
  });
  async function calculateStock(){
    const sourceText=$('ncCode').value;
    if(!sourceText.trim()){toast('No hay un programa NC cargado.',true);return;}
    const requestId=++state.stockRequestToken;
    const isLatest=()=>requestId===state.stockRequestToken&&$('ncCode').value===sourceText;
    const btn=$('stockCalcAgain'),applyBtn=$('stockBlockApply'),loadStatus=$('stockLoadStatus');
    state.stockRequests++;
    switchSimTab('stock');
    const setLoadPhase=(label)=>{if(loadStatus){loadStatus.hidden=false;const text=loadStatus.querySelector('[data-load-label]');if(text)text.textContent=label;}};
    setLoadPhase('Calculando el bloque y simulando la retirada de material…');
    btn.disabled=true;btn.textContent='Calculando…';
    if(applyBtn){applyBtn.disabled=true;applyBtn.textContent='Calculando…';}
    try{
      // Give the browser two paint opportunities so the waiting state is visible before the synchronous server-side CAM calculation begins.
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      if(!isLatest())return;
      const readOptional=id=>$(id).value.trim()===''?null:Number($(id).value);
      const selectedTool=$('ncToolType').value,toolType=selectedTool==='auto'?null:selectedTool;
      const requestBody={
        text:sourceText,grid_step:readOptional('ncGridStep')||.8,tool_type:toolType,
        machine_profile:getNcMachineProfilePayload(),
        stock_x:readOptional('ncStockX'),stock_y:readOptional('ncStockY'),
        stock_center_x:readOptional('ncStockCX'),stock_center_y:readOptional('ncStockCY'),
        stock_thickness:readOptional('ncStockZ'),diameter:readOptional('ncToolD'),
        angle:readOptional('ncToolA'),tip_diameter:readOptional('ncToolTip'),
        cut_length:readOptional('ncToolCut'),
        include_preview:!(window.Stock3D&&window.Stock3D.supported())
      };
      const result=await api('/api/nc/stock',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(requestBody)});
      if(!isLatest())return;
      setLoadPhase('Cálculo terminado. Construyendo el modelo 3D final…');
      $('stockEmpty').hidden=true;
      const stockViewReady=!!(window.Stock3D&&window.Stock3D.load(result));
      if(stockViewReady&&window.Stock3D.loadPlaybackFrames){
        setLoadPhase('Preparando la simulación progresiva de la herramienta…');
        await window.Stock3D.loadPlaybackFrames(result);
        if(!isLatest())return;
      }
      if(!stockViewReady&&!result.image_png){
        const fallback=await api('/api/nc/stock',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...requestBody,include_preview:true})});
        if(!isLatest())return;
        result.image_png=fallback.image_png;
      }
      if(!isLatest())return;
      $('stock3dCanvas').hidden=!stockViewReady;
      $('stockViewTools').hidden=!stockViewReady;
      $('stockWebglFallback').hidden=!!stockViewReady;
      if(!stockViewReady){
        if(result.image_png){$('stockImage').src=`data:image/png;base64,${result.image_png}`;$('stockImage').hidden=false;}
        const fallbackText=$('stockWebglFallback').querySelector('span');
        const diagnostic=window.Stock3D&&window.Stock3D.diagnostics?window.Stock3D.diagnostics():'';
        if(fallbackText)fallbackText.textContent=diagnostic
          ? 'No se pudo iniciar la vista 3D interactiva: '+diagnostic+' Se muestra una imagen estática.'
          : 'El motor 3D interactivo no está disponible. Se muestra una imagen estática.';
        if(!result.image_png)toast('No se pudo crear el modelo 3D ni la vista de respaldo.',true);
      }else{
        $('stockImage').hidden=true;
        const renderer=window.Stock3D.rendererName?window.Stock3D.rendererName():'3D interactivo';
        const gesture=$('stockViewTools').querySelector('.stock-gesture-help');
        if(gesture)gesture.textContent=renderer+' · Arrastrar: orbitar · botón derecho/Mayús: paneo · rueda o 2 dedos: zoom';
        updateStockZoomControls();
      }
      const s=result.stats,requestedStep=readOptional('ncGridStep')||.8;
      const effectiveStep=Number(s.grid_step||result.heightfield_frame?.step||requestedStep);
      const gridLabel=fmt(s.grid[0],0)+' × '+fmt(s.grid[1],0);
      const resolutionNote=Math.abs(effectiveStep-requestedStep)>.005
        ? 'El límite de 150.000 celdas aumentó el paso solicitado de '+fmt(requestedStep,2)+' a '+fmt(effectiveStep,2)+' mm.'
        : 'Paso aplicado: '+fmt(effectiveStep,2)+' mm.';
      $('stockStats').textContent=`Retirada estimada: ${fmt(s.removed_volume_mm3,1)} mm³ · Z mínima: ${fmt(s.minimum_z,3)} mm · Malla: ${gridLabel} · Paso: ${fmt(effectiveStep,2)} mm`;
      $('ncGridResolutionNote').textContent=resolutionNote;
      if(loadStatus)loadStatus.hidden=true;
      if(result.warnings?.length)toast(result.warnings[0]);
      else toast(stockViewReady?'Modelo 3D interactivo preparado.':'WebGL/Canvas 2D no disponibles; se muestra la vista estática.');
      switchSimTab('stock');
    }catch(e){
      if(isLatest()){if(loadStatus)loadStatus.hidden=true;toast(e.message,true);}
    }finally{
      state.stockRequests=Math.max(0,state.stockRequests-1);
      if(state.stockRequests===0){
        btn.disabled=false;btn.textContent='Calcular material 3D';
        if(applyBtn){applyBtn.disabled=false;applyBtn.textContent='Aplicar y recalcular 3D';}
      }
    }
  }
  function updateStockZoomControls(){
    if(!window.Stock3D||!window.Stock3D.getZoomPercent)return;
    const percent=window.Stock3D.getZoomPercent();
    if($('stockZoomRange'))$('stockZoomRange').value=String(Math.max(50,Math.min(300,percent)));
    if($('stockZoomLabel'))$('stockZoomLabel').textContent=percent+' %';
  }
  $('stockCalcAgain').onclick=calculateStock;
  $('stockBlockApply').onclick=calculateStock;
  $('stockZoomIn').onclick=()=>{window.Stock3D?.zoomBy(.82);updateStockZoomControls();};
  $('stockZoomOut').onclick=()=>{window.Stock3D?.zoomBy(1.22);updateStockZoomControls();};
  $('stockZoomRange').addEventListener('input',e=>{window.Stock3D?.setZoomPercent(Number(e.target.value));updateStockZoomControls();});
  $('stockCameraReset').onclick=()=>{window.Stock3D?.resetCamera();updateStockZoomControls();};
  $('stockShowTool').addEventListener('change',e=>window.Stock3D?.setShowTool(e.target.checked));
  $('ncBlockToggle').onclick=()=>{$('ncConfig').open=true;$('ncStockX').focus();};
  $('stockCameraReset').onclick=()=>window.Stock3D?.resetCamera();
  $('stockShowTool').addEventListener('change',e=>window.Stock3D?.setShowTool(e.target.checked));

  // Initial editor defaults and quick start sample.
  openNcText('', 'sin-programa.nc', {moves:[],metadata:{},warnings:[],line_count:0,stats:{moves:0}}, false);
  updateFrameReadout('v');updateFrameReadout('z');updateWorkflowSteps();
  const PROJECT_PARAM_IDS = [
    'vWidth','vHeight','vKeepRatio','vThreshold','vInvert','vCrop','vGrid','vStep','vAngle','vDiameter','vTip','vCutLength','vDepth','vFeed','vPlunge','vRapid','vSpindle','vPlanner',
    'zWidth','zHeight','zKeepRatio','zCrop','zInvert','zResolution','zStep','zDepth','zOffset','zGamma','zContrast','zExcludeBlack','zBlackThreshold','zToolType','zAngle','zDiameter','zTip','zCutLength','zFeed','zPlunge',
    'ncGridPreset','ncGridStep','ncToolType','ncStockX','ncStockY','ncStockCX','ncStockCY','ncStockZ','ncToolD','ncToolA','ncToolTip','ncToolCut'
  ];
  PROJECT_PARAM_IDS.forEach(id=>{
    const element=$(id);if(!element)return;
    const mark=()=>{if(!state.skipInput){if(id.startsWith('v')||id.startsWith('z'))state.camNeedsGeneration=true;setDirty(true);}};
    element.addEventListener('input',mark);
    element.addEventListener('change',mark);
  });
  function readProjectParams(){
    const values={};
    for(const id of PROJECT_PARAM_IDS){const el=$(id);if(!el)continue;values[id]=el.type==='checkbox'?el.checked:el.value;}
    return values;
  }
  async function fileToBase64(file){
    if(!file)return null;
    if(file.size>12*1024*1024)throw new Error('La imagen original supera 12 MB. Reduce su tamaño antes de guardar el proyecto en la nube.');
    const bytes=new Uint8Array(await file.arrayBuffer());let binary='';
    for(let i=0;i<bytes.length;i+=0x8000)binary+=String.fromCharCode(...bytes.subarray(i,Math.min(i+0x8000,bytes.length)));
    return btoa(binary);
  }
  function scheduleLocalRecovery(delay=850){
    clearTimeout(state.recoveryTimer);
    if(!window.LogoRasterRecovery||(!$('ncCode').value.trim()&&!state.vImage&&!state.zImage))return;
    const token=state.projectEditToken;
    state.recoveryTimer=setTimeout(async()=>{
      try{
        const payload=await exportProject({allowEmpty:true});
        if(token===state.projectEditToken&&state.dirty)await window.LogoRasterRecovery.save(payload,window.LogoRasterAccount?.user?.id);
      }catch(error){console.warn('No se pudo guardar el borrador local de LogoRaster:',error);}
    },delay);
  }
  async function clearLocalRecovery(projectId){
    if(!window.LogoRasterRecovery)return;
    try{await window.LogoRasterRecovery.remove(projectId||'workspace',window.LogoRasterAccount?.user?.id);}
    catch(error){console.warn('No se pudo limpiar el borrador local de LogoRaster:',error);}
  }
  async function performProjectAutosave(){
    if(!state.currentProjectId||!state.dirty||state.autosaveConflict||state.autosaveRunning||state.camNeedsGeneration||!$('ncCode').value.trim())return;
    const token=state.projectEditToken;
    state.autosaveRunning=true;
    $('ncDirty').textContent='Guardando…';
    try{
      const payload=await exportProject();
      const result=await api('/api/projects',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      state.currentProjectId=result.project.id;
      state.currentProjectTitle=result.project.title||state.currentProjectTitle;
      state.currentProjectRevision=Number(result.project.revision)||null;
      await clearLocalRecovery(state.currentProjectId);await clearLocalRecovery('workspace');
      if(token===state.projectEditToken){
        state.dirty=false;$('ncDirty').textContent='Guardado automáticamente';$('ncDirty').style.color='#6e879c';
      }else{
        state.dirty=true;$('ncDirty').textContent='● Cambios pendientes';$('ncDirty').style.color='#e7bb72';
      }
    }catch(error){
      if(error.status===409||/cambiado en otro dispositivo/i.test(error.message)){
        state.autosaveConflict=true;
        $('ncDirty').textContent='Conflicto de versión';$('ncDirty').style.color='#d46a62';
        toast('Este proyecto se ha modificado en otro dispositivo. Tus cambios no se han sobrescrito: abre la última versión desde Aula antes de continuar.',true);
      }else{
        $('ncDirty').textContent='Sin conexión · pendiente';$('ncDirty').style.color='#d7a45e';
      }
    }finally{
      state.autosaveRunning=false;
      if(state.dirty&&!state.autosaveConflict&&token!==state.projectEditToken)scheduleProjectAutosave(500);
    }
  }
  function scheduleProjectAutosave(delay=1600){
    clearTimeout(state.autosaveTimer);
    if(!state.currentProjectId||!state.dirty||state.autosaveConflict||state.camNeedsGeneration||!$('ncCode').value.trim())return;
    state.autosaveTimer=setTimeout(performProjectAutosave,delay);
  }
  async function flushAutosave(){
    if(!state.currentProjectId||state.camNeedsGeneration)return true;
    clearTimeout(state.autosaveTimer);
    if(state.autosaveRunning){
      while(state.autosaveRunning)await new Promise(resolve=>setTimeout(resolve,40));
    }
    if(state.dirty&&!state.autosaveConflict&&state.currentProjectId)await performProjectAutosave();
    return !state.dirty;
  }
  async function exportProject({allowEmpty=false}={}){
    let content=$('ncCode').value;
    if(!content.trim()&&!allowEmpty)throw new Error('Genera o abre un programa NC antes de guardar el proyecto.');
    if(allowEmpty&&!state.lastOutput&&state.mode!=='nc')content='';
    const mode=allowEmpty&&state.mode!=='nc'?state.mode:(state.lastMode||'nc');
    const image=mode==='zdepth'?state.zImage:mode==='vcarve'?state.vImage:null;
    const imageBase64=await fileToBase64(image);
    const snapshot={
      schema_version:1,mode,params:readProjectParams(),
      origins:{v:state.vOrigin.slice(),z:state.zOrigin.slice()},
      image_role:mode==='zdepth'?'heightmap':mode==='vcarve'?'design':'none',
      requires_regeneration:!!state.camNeedsGeneration,
      metrics:state.lastNcResult?.metrics||null,
      saved_at:new Date().toISOString()
    };
    return {project_id:state.currentProjectId||null,revision:state.currentProjectRevision||null,mode,filename:state.ncName||'programa.nc',
      title:state.currentProjectTitle||((state.ncName||'programa.nc').replace(/\\.nc$/i,'')),
      content,snapshot,source_image_base64:imageBase64,source_image_mime_type:image?.type||null,
      source_image_name:image?.name||null};
  }
  async function loadProject(project){
    if(!project||(!project.content&&!project.source_image_base64&&!project.snapshot))throw new Error('El borrador no contiene datos recuperables.');
    const snapshot=project.snapshot||{};
    const params=snapshot.params||{};
    for(const [id,value] of Object.entries(params)){
      const el=$(id);if(!el)continue;
      if(el.type==='checkbox')el.checked=!!value;else if(value!==undefined&&value!==null)el.value=String(value);
    }
    updateZBlackMaskControls();
    $('vThresholdValue').textContent=$('vThreshold').value;drawVHistogram();
    const origins=snapshot.origins||{};
    for(const [prefix,key] of [['v','v'],['z','z']]){
      const point=Array.isArray(origins[key])?origins[key]:[0.5,0.5];
      const grid=$(prefix==='v'?'vOriginGrid':'zOriginGrid');
      const index=originPoints.findIndex(p=>Math.abs(p[0]-Number(point[0]))<1e-6&&Math.abs(p[1]-Number(point[1]))<1e-6);
      if(index>=0&&grid.children[index])grid.children[index].click();
    }
    updateZToolFields();updateNCToolFields();updateFrameReadout('v');updateFrameReadout('z');
    if(project.source_image_base64){
      const binary=atob(project.source_image_base64),bytes=new Uint8Array(binary.length);
      for(let i=0;i<binary.length;i++)bytes[i]=binary.charCodeAt(i);
      const mode=project.mode==='zdepth'?'z':'v';
      const name=project.source_image_name||project.filename||'source-image';
      const mime=project.source_image_mime_type||'application/octet-stream';
      const restoredFile=new File([bytes],name,{type:mime});
      const opened=await loadImage(mode,restoredFile);
      if(!opened)throw new Error('No se pudo restaurar la imagen original del proyecto.');
    }else if(project.mode==='vcarve'||project.mode==='zdepth'){
      toast('Este proyecto no contiene una imagen original; se abrirá el NC y los parámetros guardados.');
    }
    if(snapshot.params?.vAngle){
      document.querySelectorAll('#vAngles button').forEach(button=>button.classList.toggle('selected',Number(button.dataset.angle)===Number(snapshot.params.vAngle)));
    }
    openNcText(project.content||'',project.filename||'programa.nc',project.content?null:{moves:[],bounds:null,metadata:{}},false);
    state.lastOutput=project.content||null;state.lastMode=project.mode||'nc';
    state.camNeedsGeneration=!!snapshot.requires_regeneration||(!project.content&&project.mode!=='nc');
    state.currentProjectId=project.id||null;state.currentProjectTitle=project.title||'';state.currentProjectRevision=Number(project.revision)||null;
    setMode(state.lastMode);
    state.currentProjectTitle=project.title||'';
    toast(state.camNeedsGeneration?'Imagen y parámetros recuperados. Genera de nuevo el NC antes de mecanizar.':'Proyecto CAM restaurado. Revisa herramienta, material y origen antes de mecanizar.');
    return true;
  }
  function applyCutProfileToCam(payload){
    const tool=payload?.tool||{},profile=payload?.profile||{};
    const supportedTypes=['V-bit','flat','ball'];
    if(!supportedTypes.includes(tool.type))return {ok:false,message:'Tipo de herramienta no compatible con CAM.'};
    const diameter=Number(tool.diameter),cutLength=Number(tool.cutLength),angle=Number(tool.angle),tip=Number(tool.tip);
    if(!Number.isFinite(diameter)||diameter<=0||!Number.isFinite(cutLength)||cutLength<=0
      ||!Number.isFinite(tip)||tip<0
      ||(tool.type==='V-bit'&&(!Number.isFinite(angle)||angle<=0||angle>=180))){
      return {ok:false,message:'La geometría guardada de la herramienta no es válida. Revisa diámetro, ángulo, punta y longitud de corte.'};
    }
    const currentCamMode=state.mode==='vcarve'?'v':state.mode==='zdepth'?'z':null;
    // In NC Studio, non-V cutters belong to Z-Depth even if the last generated
    // CAM program was V-Carve. An explicitly open CAM workspace always wins.
    const mode=currentCamMode||(tool.type==='V-bit'
      ? ((state.lastMode==='v'||state.lastMode==='z')?state.lastMode:'v')
      : 'z');
    if(mode==='v'&&tool.type!=='V-bit')return {ok:false,message:'V-Carve requiere una fresa en V. Cambia a Z-Depth para aplicar una fresa plana o esférica.'};
    const applied=[],skipped=[];
    const setField=(id,value,kind='number')=>{
      const element=$(id);
      if(!element||value===undefined||value===null||value==='')return false;
      // Categorical selects (V-bit / flat / ball) are strings, unlike numeric
      // selects such as the V-bit angle. Handle them without Number() coercion.
      if(element.tagName==='SELECT'&&kind==='select'&&!Number.isFinite(Number(value))){
        const exactOption=Array.from(element.options).some(option=>option.value===String(value));
        if(!exactOption)return false;
        element.value=String(value);
        element.dispatchEvent(new Event('change',{bubbles:true}));
        applied.push(id);return true;
      }
      const numeric=Number(value);
      if(!Number.isFinite(numeric))return false;
      if(element.tagName==='SELECT'&&!Array.from(element.options).some(option=>Number(option.value||option.textContent)===numeric)){
        const option=document.createElement('option');option.value=String(value);option.textContent=String(value)+'° (perfil)';element.appendChild(option);
      }
      element.value=String(value);
      if(element.tagName==='SELECT')element.dispatchEvent(new Event('change',{bubbles:true}));
      else{element.dispatchEvent(new Event('input',{bubbles:true}));element.dispatchEvent(new Event('change',{bubbles:true}));}
      applied.push(id);return true;
    };
    const applyProfileField=(id,key,label)=>{
      const value=profile[key];
      if(value===undefined||value===null||value==='')return;
      if(!Number.isFinite(Number(value))||Number(value)<=0||!setField(id,value))skipped.push(label);
    };
    const profileKeys=['spindleRpm','feedXY','plunge','stepDown','stepOver'];
    const hasProfile=profileKeys.some(key=>{
      const value=profile[key];
      return value!==undefined&&value!==null&&value!==''&&Number.isFinite(Number(value))&&Number(value)>0;
    });
    if(mode==='v'){
      setField('vAngle',tool.angle);setField('vDiameter',tool.diameter);setField('vTip',tool.tip);setField('vCutLength',tool.cutLength);
      applyProfileField('vFeed','feedXY','avance XY');
      applyProfileField('vPlunge','plunge','penetración Z');
      applyProfileField('vStep','stepOver','paso lateral');
      applyProfileField('vSpindle','spindleRpm','rpm de husillo');
      if(profile.stepDown!==undefined&&profile.stepDown!==null&&profile.stepDown!=='')skipped.push('profundidad de pasada (sin campo equivalente en V-Carve)');
    }else{
      if(!setField('zToolType',tool.type,'select'))return {ok:false,message:'No se pudo seleccionar el tipo de herramienta en Z-Depth.'};
      setField('zDiameter',tool.diameter);setField('zAngle',tool.angle,'select');
      setField('zTip',tool.tip);setField('zCutLength',tool.cutLength);
      applyProfileField('zFeed','feedXY','avance XY');
      applyProfileField('zPlunge','plunge','penetración Z');
      applyProfileField('zStep','stepOver','paso lateral');
      if(profile.spindleRpm!==undefined&&profile.spindleRpm!==null&&profile.spindleRpm!=='')skipped.push('rpm de husillo (sin campo en Z-Depth)');
      if(profile.stepDown!==undefined&&profile.stepDown!==null&&profile.stepDown!=='')skipped.push('profundidad de pasada (sin campo equivalente en Z-Depth)');
    }
    setMode(mode==='v'?'vcarve':'zdepth');
    const missing=skipped.length?' No aplicados: '+skipped.join(', ')+'.':'';
    const destination=mode==='v'?'V-Carve':'Z-Depth';
    const toolName=String(payload.toolName||tool.name||'Herramienta');
    const material=String(payload.materialLabel||payload.material||'material seleccionado');
    const profileFieldsApplied=(mode==='v'?['vFeed','vPlunge','vStep','vSpindle']:['zFeed','zPlunge','zStep']).some(id=>applied.includes(id));
    const profileMessage=profileFieldsApplied
      ? ' Geometría y parámetros de corte configurados para '+material+' aplicados.'
      : hasProfile
        ? ' La geometría se ha aplicado, pero el perfil de '+material+' solo contiene parámetros sin campo equivalente en este modo.'
        : ' No hay perfil de corte guardado para '+material+'; solo se ha actualizado la geometría.';
    toast(toolName+' aplicada a '+destination+'.'+profileMessage+' Revisa los valores y pulsa Generar para crear el NC.'+missing);
    return {ok:true,mode,applied,skipped,toolApplied:true,profileApplied:profileFieldsApplied};
  }
  window.addEventListener('logoraster:trajectory-view',event=>{
    const preset=event.detail&&event.detail.preset;
    if(preset==='top'){state.trajectory3d.yaw=0;state.trajectory3d.pitch=1.42;}
    else if(preset==='front'){state.trajectory3d.yaw=0;state.trajectory3d.pitch=0.08;}
    else if(preset==='side'){state.trajectory3d.yaw=1.57;state.trajectory3d.pitch=0.12;}
    else {state.trajectory3d.yaw=0.72;state.trajectory3d.pitch=0.78;}
    resizeTrajectory3D();
  });
  window.LogoRasterApp={
    getSimulationSnapshot:()=>({moves:state.moves,currentMove:state.currentMove,playing:state.playing,moveElapsed:state.moveElapsed}),    getPreflightSnapshot:()=>({bounds:state.bounds,metadata:state.ncMetadata,analysis:state.analysis}),

    applyCutProfile:applyCutProfileToCam,
    insertSnippet:(snippet)=>{const t=$('ncCode'),start=t.selectionStart,end=t.selectionEnd,before=t.value.slice(0,start),after=t.value.slice(end);const prefix=before&&!before.endsWith('\n')?'\n':'';const suffix=after&&!after.startsWith('\n')?'\n':'';const value=String(snippet||'').trim();if(!value)return false;t.value=before+prefix+value+suffix+after;const cursor=before.length+prefix.length+value.length;t.focus();t.setSelectionRange(cursor,cursor);t.dispatchEvent(new Event('input',{bubbles:true}));updateCursorReadout();refreshEditorDecorations();toast('Ejemplo insertado. Revisa unidades, origen, herramienta y seguridad antes de simular.');return true;},
    loadProgram:(program,name='tutorial.nc')=>{const value=String(program||'').trim();if(!value)return false;openNcText(value,name,null,false);setMode('nc');updateCursorReadout();toast('Programa de tutorial cargado en NC Studio. Comprueba avisos, origen, herramienta y alturas antes de simular.');return true;},
    getCurrentNc:()=>$('ncCode').value,
    getCurrentFilename:()=>state.ncName||'programa.nc',
    getCurrentMode:()=>state.lastMode||'nc',
    getActiveMode:()=>state.mode||'vcarve',
    getCurrentProjectId:()=>state.currentProjectId,
    getCurrentProjectTitle:()=>state.currentProjectTitle,
    flushAutosave,
    markProjectDirty:()=>setDirty(true),
    exportProject,
    loadProject,
    projectSaved:(project)=>{state.currentProjectId=project.id;state.currentProjectTitle=project.title||state.currentProjectTitle;state.currentProjectRevision=Number(project.revision)||null;setDirty(false);clearLocalRecovery('workspace');clearLocalRecovery(project.id);},
    loadNc:(text,name='programa.nc')=>{openNcText(text,name,null,false);state.currentProjectId=null;state.currentProjectTitle='';setMode('nc');},
    setMode:(mode)=>setMode(mode),
  };
  api('/api/health').then(()=>document.querySelector('.server-state').innerHTML='<i></i> SERVIDOR CONECTADO').catch(()=>document.querySelector('.server-state').innerHTML='<i style="background:#ff7c84"></i> MOTOR SIN CONEXIÓN');
  if(window.LogoRasterAccount)window.LogoRasterAccount.start();
})();
