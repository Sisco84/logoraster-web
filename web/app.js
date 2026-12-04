(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const state = {
    mode: 'vcarve', lastMode: 'nc', vImage: null, zImage: null, vAspect: 1, zAspect: 1,
    vOrigin: [0.5, 0.5], zOrigin: [0.5, 0.5], ncText: '', ncName: '', moves: [],
    currentMove: 0, selectedLine: 1, playing: false, timer: null, lastTick: 0,
    parseTimer: null, decorTimer: null, parseToken: 0, dirty: false, simTab: 'trajectory',
    cachedCanvas: null, bounds: null, analysis: null, lastNcResult: null, operations: [],
    editorFastMode: false, editorLines: [], virtualStart: -1, virtualEnd: -1, execHighlightEl: null, execGutterEl: null,
    undo: [], redo: [], skipInput: false,
    vGeometryToken: 0, vGeometryTimer: null, stockToken: 0, stockRequests: 0,
    trajectoryCamera: { yaw: 0.78, pitch: 0.58, zoom: 1, panX: 0, panY: 0 },
    trajectoryPointer: null,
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
    let body;
    try { body = await response.json(); } catch { body = {detail: await response.text()}; }
    if (!response.ok) throw new Error(body.detail || body.message || `Error HTTP ${response.status}`);
    return body;
  }
  function num(id) { return Number($(id).value); }
  function fmt(n, digits=1) { return Number(n || 0).toLocaleString('es-ES',{maximumFractionDigits:digits}); }
  function setMode(mode) {
    state.mode=mode;
    document.querySelectorAll('.nav-item').forEach(b=>b.classList.toggle('active',b.dataset.mode===mode));
    document.querySelectorAll('.mode-view').forEach(v=>v.classList.toggle('active',v.id===`mode-${mode}`));
    if(mode==='nc') { requestAnimationFrame(resizeTrajectory); }
  }
  document.querySelectorAll('.nav-item').forEach(b=>b.addEventListener('click',()=>setMode(b.dataset.mode)));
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
  createOriginGrid('vOriginGrid',()=>state.vOrigin,p=>{state.vOrigin=p;updateFrameReadout('v');},'vOriginLabel');
  createOriginGrid('zOriginGrid',()=>state.zOrigin,p=>{state.zOrigin=p;updateFrameReadout('z');},'zOriginLabel');

  function updateFrameReadout(prefix) {
    const w=num(prefix==='v'?'vWidth':'zWidth'), h=num(prefix==='v'?'vHeight':'zHeight');
    const origin=prefix==='v'?state.vOrigin:state.zOrigin;
    const x0=-origin[0]*w, y0=-origin[1]*h;
    const x1=x0+w, y1=y0+h;
    if(prefix==='v') $('vStageDimension').textContent=`${fmt(w,2)} × ${fmt(h,2)} mm`;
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

  async function refreshVGeometry() {
    if(!state.vImage)return;
    const token=++state.vGeometryToken, fd=new FormData();
    fd.append('file',state.vImage);fd.append('threshold',String(num('vThreshold')));
    fd.append('invert',String($('vInvert').checked));fd.append('crop',String($('vCrop').checked));
    try{
      const result=await api('/api/vcarve/geometry',{method:'POST',body:fd});
      if(token!==state.vGeometryToken||!state.vImage)return;
      state.vAspect=result.width_px/Math.max(1,result.height_px);updateVAspect();
      if($('vKeepRatio').checked)$('vHeight').value=(num('vWidth')/state.vAspect).toFixed(2);
      const img=$('vPreviewImage'),oldUrl=img.dataset.objectUrl;
      img.src=\`data:image/png;base64,\${result.preview_png}\`;
      if(oldUrl){URL.revokeObjectURL(oldUrl);delete img.dataset.objectUrl;}
      $('vImageDimensions').textContent=\`\${fmt(result.width_px,0)} × \${fmt(result.height_px,0)} px efectivos\`;
      updateFrameReadout('v');
    }catch(err){if(token===state.vGeometryToken)toast(\`No se pudo actualizar la geometría: \${err.message}\`,true);}
  }
  function scheduleVGeometryRefresh(){
    clearTimeout(state.vGeometryTimer);
    state.vGeometryTimer=setTimeout(refreshVGeometry,180);
  }
  function loadImage(prefix,file) {
    if(!file)return;
    if(prefix==='v'){state.vImage=file;state.vGeometryToken++;clearTimeout(state.vGeometryTimer);}
    const url=URL.createObjectURL(file),img=$(prefix==='v'?'vPreviewImage':'zPreviewImage');
    img.onload=()=>{
      if(prefix==='v'){
        state.vAspect=img.naturalWidth/img.naturalHeight;updateVAspect();
        if($('vKeepRatio').checked)$('vHeight').value=(num('vWidth')/state.vAspect).toFixed(2);
        $('vFilename').textContent=file.name;
        $('vImageDimensions').textContent=\`\${img.naturalWidth} × \${img.naturalHeight} px\`;
        $('vEmpty').hidden=true;$('vStageOverlay').hidden=false;updateFrameReadout('v');
        refreshVGeometry();
      }else{
        state.zImage=file;state.zAspect=img.naturalWidth/img.naturalHeight;updateZAspect();
        if($('zKeepRatio').checked)$('zHeight').value=(num('zWidth')/state.zAspect).toFixed(2);
        $('zFilename').textContent=file.name;
        $('zImageDimensions').textContent=\`\${img.naturalWidth} × \${img.naturalHeight} px\`;
        $('zEmpty').hidden=true;updateFrameReadout('z');
      }
      img.hidden=false;img.dataset.objectUrl=url;img.onload=null;
    };
    img.onerror=()=>toast('No se pudo abrir la imagen.',true);img.src=url;
  }
  $('vThreshold').addEventListener('input',scheduleVGeometryRefresh);
  $('vInvert').addEventListener('change',scheduleVGeometryRefresh);
  $('vCrop').addEventListener('change',scheduleVGeometryRefresh);
  $('vImage').addEventListener('change',e=>loadImage('v',e.target.files[0]));
  $('vImageAlt').addEventListener('change',e=>loadImage('v',e.target.files[0]));
  $('zImage').addEventListener('change',e=>loadImage('z',e.target.files[0]));
  $('zImageAlt').addEventListener('change',e=>loadImage('z',e.target.files[0]));
  $('vGrid').addEventListener('change',()=> $('vStage').classList.toggle('no-grid',!$('vGrid').checked));
  document.querySelectorAll('#vAngles button').forEach(b=>b.addEventListener('click',()=>{
    document.querySelectorAll('#vAngles button').forEach(x=>x.classList.toggle('selected',x===b));$('vAngle').value=b.dataset.angle;
  }));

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
    const fields={size_x_mm:num('zWidth'),size_y_mm:num('zHeight'),resolution:num('zResolution'),max_depth:num('zDepth'),white_offset:num('zOffset'),gamma:num('zGamma'),contrast:num('zContrast'),brightness:0,invert:$('zInvert').checked,keep_ratio:$('zKeepRatio').checked,crop_black:$('zCrop').checked,black_threshold:0,step_mm:num('zStep'),feed_cut:num('zFeed'),feed_plunge:num('zPlunge'),rapid:5000,z_safe:10,z_travel:1,spindle:10000,tool_diameter:num('zDiameter'),tool_angle:num('zAngle'),tool_tip_diameter:num('zTip'),tool_cut_length:num('zCutLength'),fx:state.zOrigin[0],fy:state.zOrigin[1]};
    Object.entries(fields).forEach(([k,v])=>appendForm(fd,k,v));return fd;
  }
  function setMetrics(prefix,metrics) {
    if(prefix==='v'){
      $('vTime').textContent=metrics.time_text;$('vCutDistance').textContent=`${fmt(metrics.cut_distance,1)} mm`;$('vRapidDistance').textContent=`${fmt(metrics.rapid_axis_distance,1)} mm`;
    } else {$('zTime').textContent=metrics.time_text;$('zSegments').textContent=metrics.segments;$('zResidual').textContent=`${fmt(metrics.residual_pixels,0)} celdas`;}
  }
  async function generate(prefix) {
    const image=prefix==='v'?state.vImage:state.zImage;
    if(!image){toast('Primero importa una imagen.',true);return;}
    const button=$(prefix==='v'?'vGenerate':'zGenerate');button.disabled=true;const original=button.textContent;button.textContent='Calculando…';
    try{
      const result=await api(prefix==='v'?'/api/vcarve':'/api/zdepth',{method:'POST',body:prefix==='v'?vForm():zForm()});
      state.lastNcResult=result;state.lastOutput=result.nc;state.lastName=result.filename;state.lastMode=prefix;
      setMetrics(prefix,result.metrics);
      if(prefix==='v'){
        $('vDownload').disabled=false;$('vOpenNC').disabled=false;
        $('vPreviewImage').src=`data:image/png;base64,${result.preview_png}`;
      } else {$('zDownload').disabled=false;$('zOpenNC').disabled=false;$('zPreviewImage').src=`data:image/png;base64,${result.preview_png}`;}
      if(result.warnings?.length)toast(result.warnings[0]);
      else toast('G-code generado correctamente.');
      openNcText(result.nc,result.filename,result,false);
      state.lastMode=prefix;
      setMode('nc');
      toast(`Programa generado: ${fmt(result.stats.moves,0)} movimientos. Abierto en NC Studio.`);
    }catch(err){toast(err.message,true);}finally{button.disabled=false;button.textContent=original;}
  }
  $('vGenerate').onclick=()=>generate('v');$('zGenerate').onclick=()=>generate('z');
  $('vDownload').onclick=()=>{if(state.lastOutput)blobDownload(state.lastName,state.lastOutput);};
  $('zDownload').onclick=()=>{if(state.lastOutput)blobDownload(state.lastName,state.lastOutput);};
  $('vOpenNC').onclick=$('zOpenNC').onclick=()=>{if(state.lastOutput){openNcText(state.lastOutput,state.lastName,state.lastNcResult,false);setMode('nc');}};

  // NC Studio editor and trajectory state
  function escapeHtml(s){return s.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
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
  function updateCursorReadout(){
    const t=$('ncCode'),line=editorLineFromCursor();state.selectedLine=line;
    $('ncCursor').textContent=`LÍN ${line} · COL ${pColumn(t.value,t.selectionStart)}`;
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
  function syncEditorScroll(){const t=$('ncCode'),p=$('ncHighlight'),g=$('ncGutter');p.scrollTop=t.scrollTop;p.scrollLeft=t.scrollLeft;g.scrollTop=t.scrollTop;if(state.editorFastMode)renderVirtualEditor(false);updateExecutionMarker();}
  function setDirty(dirty){state.dirty=dirty;$('ncDirty').textContent=dirty?'● Sin guardar':'Guardado';$('ncDirty').style.color=dirty?'#e7bb72':'#6e879c';}
  function openNcText(text,name,parsedResult=null,dirty=false){
    state.stockToken++;
    stopPlayback();state.ncText=text;state.ncName=name||'programa.nc';state.lastMode='nc';state.currentMove=0;state.currentSourceLine=0;state.analysis=null;
    $('ncCode').value=text;$('ncFilename').textContent=state.ncName;$('ncSimName').textContent=state.ncName;
    $('ncStock').disabled=false;$('ncValidate').disabled=false;$('ncDownload').disabled=false;
    setDirty(dirty);refreshEditorDecorations();
    if(parsedResult&&parsedResult.moves){applyParsed(parsedResult,true);}else parseCurrentText(true);
    $('ncTimeline').value=0;$('ncTimeline').max=Math.max(0,state.moves.length-1);updatePlaybackUI();
  }
  function moveKind(m){
    const dx=Math.abs(m.end[0]-m.start[0]),dy=Math.abs(m.end[1]-m.start[1]),dz=Math.abs(m.end[2]-m.start[2]);
    if(m.code===0)return 'RÁPIDO';
    if(m.code===1 && m.cutting && dz>0.015 && dx+dy<0.03)return 'BAJADA / Z';
    if(m.code===1 && m.cutting)return 'CORTE XY';
    if(m.code===1 && dz>0.015)return 'AVANCE Z';
    return 'AVANCE';
  }
  function buildOperations(moves){
    const groups=[];let current=null;
    for(let i=0;i<moves.length;i++){
      const m=moves[i],kind=moveKind(m),feed=Number(m.feed)|| (m.code===0?5000:3000);
      const dx=m.end[0]-m.start[0],dy=m.end[1]-m.start[1],dz=m.end[2]-m.start[2],dist=Math.hypot(dx,dy,dz);
      const contiguous=current && current.kind===kind && Math.abs(current.feed-feed)<0.01 &&
        Math.hypot(current.end[0]-m.start[0],current.end[1]-m.start[1],current.end[2]-m.start[2])<0.015 &&
        i-current.lastMove<=1;
      if(!contiguous){
        current={kind,feed,startMove:i,endMove:i,lineStart:m.line,lineEnd:m.line,count:0,distance:0,seconds:0,start:m.start.slice(),end:m.end.slice(),lastMove:i};
        groups.push(current);
      }
      current.endMove=i;current.lastMove=i;current.lineEnd=m.line;current.end=m.end.slice();current.count++;current.distance+=dist;
      if(feed>0)current.seconds+=dist/feed*60;
    }
    return groups;
  }
  function renderOperations(filter=''){
    const list=$('operationList');if(!list)return;
    const q=String(filter||'').trim().toLowerCase();
    const visible=state.operations.filter((op,i)=>!q||`${op.kind} ${op.lineStart} ${op.lineEnd} ${op.feed}`.toLowerCase().includes(q)).slice(0,600);
    list.innerHTML=visible.map(op=>`<button class="operation-row" data-move="${op.startMove}"><span class="op-kind">${op.kind}</span><span class="op-detail">L${op.lineStart}–${op.lineEnd} · ${op.count} bloques · F${fmt(op.feed,0)}</span><span class="op-metric">${fmt(op.distance,1)} mm</span></button>`).join('') || '<div class="muted">No hay operaciones que coincidan con el filtro.</div>';
    $('operationSummary').textContent=`${state.operations.length.toLocaleString('es-ES')} operaciones · ${state.moves.length.toLocaleString('es-ES')} movimientos · ${fmt(state.operations.reduce((a,o)=>a+o.distance,0),1)} mm totales`;
    list.querySelectorAll('[data-move]').forEach(btn=>btn.addEventListener('click',()=>{stopPlayback();const idx=Number(btn.dataset.move),m=state.moves[idx];setMove(idx);if(m){state.selectedLine=m.line;scrollToLine(m.line);const t=$('ncCode'),start=t.value.split('\n').slice(0,m.line-1).join('\n').length+(m.line>1?1:0);t.focus();t.setSelectionRange(start,start+(t.value.split('\n')[m.line-1]||'').length);updateCursorReadout();}switchInspectorTab('line');$('inspectorBody').hidden=false;}));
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
    state.moves=result.moves||[];state.bounds=result.bounds||null;state.ncMetadata=result.metadata||{};state.operations=buildOperations(state.moves);
    if(populateConfig){const meta=state.ncMetadata||{},tool=result.tool||{};
      const set=(id,value)=>{if($(id))$(id).value=(value===undefined||value===null)?'':value;};
      set('ncStockX',meta.STOCK_X);set('ncStockY',meta.STOCK_Y);set('ncStockCX',meta.STOCK_CENTER_X);set('ncStockCY',meta.STOCK_CENTER_Y);set('ncStockZ',meta.STOCK_THICKNESS);
      set('ncToolD',tool.diameter);set('ncToolA',tool.angle);set('ncToolTip',tool.tip_diameter);set('ncToolCut',tool.cut_length);
    }
    $('ncMoveCount').textContent=`${fmt(state.moves.length,0)} MOV.`;
    $('ncParseState').textContent=`${fmt(state.moves.length,0)} movimientos · interpretado`;
    $('ncWarnings').textContent=(result.warnings||[]).length?`${result.warnings.length} avisos`:'';
    $('ncTimeline').max=Math.max(0,state.moves.length-1);state.currentMove=Math.min(state.currentMove,Math.max(0,state.moves.length-1));
    $('ncStageHelp').hidden=state.moves.length>0;
    buildTrajectoryCache();updatePlaybackUI();drawTrajectory();
  }
  async function parseCurrentText(opening=false){
    const token=++state.parseToken;const text=$('ncCode').value;
    $('ncParseState').textContent='Interpretando…';
    try{const result=await api('/api/nc/parse',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text})});if(token!==state.parseToken)return;applyParsed(result,opening);}
    catch(e){if(token===state.parseToken){$('ncParseState').textContent='Error de interpretación';if(opening)toast(e.message,true);}}
  }
  function scheduleParse(){clearTimeout(state.parseTimer);const lines=$('ncCode').value.split('\n').length;const delay=lines>5000?1400:(lines>2500?1000:650);state.parseTimer=setTimeout(()=>parseCurrentText(false),delay);}
  $('ncCode').addEventListener('input',()=>{
    if(state.skipInput)return;
    if(state.ncText===$('ncCode').value)return;
    state.stockToken++;
    state.ncText=$('ncCode').value;state.currentSourceLine=0;state.analysis=null;setDirty(true);updateCursorReadout();updateExecutionMarker();clearTimeout(state.decorTimer);state.decorTimer=setTimeout(refreshEditorDecorations,160);scheduleParse();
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
  $('ncValidate').onclick=async()=>{try{const result=await api('/api/nc/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:$('ncCode').value})});state.analysis=result;const errors=result.diagnostics||[];$('inspectorBody').hidden=false;$('inspectorToggle').textContent='− Inspector CNC · abierto';$('ncDiagnostics').innerHTML=`<b>${errors.length} diagnósticos</b><br>${errors.slice(0,250).map(d=>`Línea ${d[0]} · <span class="muted">${escapeHtml(d[1]||'aviso')}</span> · ${escapeHtml(d[2]||'Revisar')}`).join('<br>')||'No se han detectado avisos en el subconjunto analizado.'}`;switchInspectorTab('warnings');toast(`Validación terminada: ${errors.length} avisos.`);}catch(e){toast(e.message,true);}};
  $('ncExplain').onclick=async()=>{const line=state.selectedLine||1;try{if(!state.analysis)state.analysis=await api('/api/nc/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:$('ncCode').value})});const item=state.analysis.lines.find(x=>x.line_number===line);if(!item){toast('No hay información para esa línea.',true);return;}const st=item.state||{};$('inspectorBody').hidden=false;$('inspectorToggle').textContent='− Inspector CNC · abierto';$('ncInsight').innerHTML=`<b>LÍNEA ${line} · ${escapeHtml(item.move_kind||'INSTRUCCIÓN')}</b><br>${escapeHtml(item.explanation||'Sin explicación disponible.')}<br><br><span class="muted">XYZ: ${item.position?.map(v=>fmt(v,3)).join(' · ')||'—'} mm · Distancia: ${fmt(item.distance_mm,3)} mm</span>`;$('ncStates').innerHTML=Object.entries(st).map(([k,v])=>`<div><b>${escapeHtml(k)}</b>: ${escapeHtml(String(v))}</div>`).join('')||'Sin estados modales disponibles.';switchInspectorTab('line');}catch(e){toast(e.message,true);}};
  $('inspectorToggle').onclick=()=>{const body=$('inspectorBody');body.hidden=!body.hidden;$('inspectorToggle').textContent=body.hidden?'＋ Inspector CNC · bajo demanda':'− Inspector CNC · abierto';};
  $('ncFind').onclick=()=>{const query=prompt('Buscar en el programa NC');if(!query)return;const t=$('ncCode'),idx=t.value.toLowerCase().indexOf(query.toLowerCase(),t.selectionStart);const found=idx>=0?idx:t.value.toLowerCase().indexOf(query.toLowerCase());if(found<0){toast('Texto no encontrado.');return;}t.focus();t.setSelectionRange(found,found+query.length);const line=t.value.slice(0,found).split('\n').length;t.scrollTop=(line-3)*19;refreshEditorDecorations();};
  $('ncUndo').onclick=()=>{document.execCommand('undo');};$('ncRedo').onclick=()=>{document.execCommand('redo');};

  function buildTrajectoryCache(){
    const canvas=$('trajectoryCanvas');if(!canvas)return;
    const rect=canvas.getBoundingClientRect(),dpr=Math.min(2,window.devicePixelRatio||1);
    const w=Math.max(320,Math.round(rect.width*dpr)),h=Math.max(240,Math.round(rect.height*dpr));
    canvas.width=w;canvas.height=h;
    const c=document.createElement('canvas');c.width=w;c.height=h;
    const ctx=c.getContext('2d'),moves=state.moves;
    ctx.clearRect(0,0,w,h);
    if(!moves.length){state.cachedCanvas=c;state.plotTransform=null;return;}
    let b=state.bounds;
    if(!b){
      let xmin=Infinity,xmax=-Infinity,ymin=Infinity,ymax=-Infinity,zmin=Infinity,zmax=-Infinity;
      for(const m of moves)for(const p of [m.start,m.end]){
        xmin=Math.min(xmin,p[0]);xmax=Math.max(xmax,p[0]);
        ymin=Math.min(ymin,p[1]);ymax=Math.max(ymax,p[1]);
        zmin=Math.min(zmin,p[2]);zmax=Math.max(zmax,p[2]);
      }
      b={xmin,xmax,ymin,ymax,zmin,zmax};
    }
    const spanX=Math.max(1e-4,b.xmax-b.xmin),spanY=Math.max(1e-4,b.ymax-b.ymin);
    const zmin=Number.isFinite(b.zmin)?b.zmin:0,zmax=Number.isFinite(b.zmax)?b.zmax:0;
    const spanZ=Math.max(.1,zmax-zmin),cx=(b.xmin+b.xmax)/2,cy=(b.ymin+b.ymax)/2,cz=(zmin+zmax)/2;
    const cam=state.trajectoryCamera,cosY=Math.cos(cam.yaw),sinY=Math.sin(cam.yaw);
    const sinP=Math.sin(cam.pitch),cosP=Math.cos(cam.pitch);
    const zExag=Math.max(1,Math.min(4,Math.max(spanX,spanY)*.18/spanZ));
    const rotate=p=>{
      const dx=p[0]-cx,dy=p[1]-cy,dz=(p[2]-cz)*zExag;
      const u=dx*cosY-dy*sinY,v=dx*sinY+dy*cosY;
      return [u,v*sinP+dz*cosP];
    };
    const corners=[];
    for(const x of [b.xmin,b.xmax])for(const y of [b.ymin,b.ymax])for(const z of [zmin,zmax])corners.push(rotate([x,y,z]));
    const minU=Math.min(...corners.map(p=>p[0])),maxU=Math.max(...corners.map(p=>p[0]));
    const minV=Math.min(...corners.map(p=>p[1])),maxV=Math.max(...corners.map(p=>p[1]));
    const pad=42*dpr,baseScale=Math.min((w-2*pad)/Math.max(1e-4,maxU-minU),(h-2*pad)/Math.max(1e-4,maxV-minV));
    const scale=baseScale*cam.zoom,ox=w/2+cam.panX*dpr,oy=h/2+cam.panY*dpr;
    const project=p=>{const q=rotate(p);return [ox+q[0]*scale,oy-q[1]*scale];};
    state.plotTransform={project,scale,b,w,h,dpr};

    // Stock footprint and floor grid at Z0.
    const meta=state.ncMetadata||{},sx=Number(meta.STOCK_X),sy=Number(meta.STOCK_Y);
    const stockCx=Number(meta.STOCK_CENTER_X||0),stockCy=Number(meta.STOCK_CENTER_Y||0);
    const x0=sx>0?stockCx-sx/2:b.xmin,x1=sx>0?stockCx+sx/2:b.xmax;
    const y0=sy>0?stockCy-sy/2:b.ymin,y1=sy>0?stockCy+sy/2:b.ymax;
    ctx.lineWidth=1*dpr;ctx.strokeStyle='rgba(78,215,205,.18)';
    ctx.beginPath();
    for(let i=0;i<=10;i++){
      const tx=x0+(x1-x0)*i/10,ty=y0+(y1-y0)*i/10;
      let a=project([tx,y0,0]),z=project([tx,y1,0]);ctx.moveTo(a[0],a[1]);ctx.lineTo(z[0],z[1]);
      a=project([x0,ty,0]);z=project([x1,ty,0]);ctx.moveTo(a[0],a[1]);ctx.lineTo(z[0],z[1]);
    }
    ctx.stroke();
    ctx.strokeStyle='rgba(78,215,205,.65)';ctx.setLineDash([6*dpr,5*dpr]);
    const p1=project([x0,y0,0]),p2=project([x1,y0,0]),p3=project([x1,y1,0]),p4=project([x0,y1,0]);
    ctx.beginPath();ctx.moveTo(...p1);ctx.lineTo(...p2);ctx.lineTo(...p3);ctx.lineTo(...p4);ctx.closePath();ctx.stroke();ctx.setLineDash([]);

    const classes={
      rapid:{test:m=>m.code===0,color:'rgba(75,190,228,.72)',width:1.05,dash:[4*dpr,4*dpr]},
      cut:{test:m=>m.code===1&&m.cutting,color:'rgba(246,184,76,.96)',width:1.8,dash:[]},
      feed:{test:m=>m.code===1&&!m.cutting,color:'rgba(229,105,177,.82)',width:1.2,dash:[]}
    };
    let activeClass=null,previous=-2;
    const flush=()=>{if(activeClass)ctx.stroke();activeClass=null;previous=-2;};
    for(let i=0;i<moves.length;i++){
      const m=moves[i],kind=classes.rapid.test(m)?'rapid':(classes.cut.test(m)?'cut':(classes.feed.test(m)?'feed':null));
      if(!kind){flush();continue;}
      if(kind!==activeClass){
        flush();activeClass=kind;ctx.strokeStyle=classes[kind].color;ctx.lineWidth=classes[kind].width*dpr;
        ctx.setLineDash(classes[kind].dash);ctx.beginPath();
      }
      const index=Number.isFinite(m.index)?m.index:i,a=project(m.start),z=project(m.end);
      if(index!==previous+1)ctx.moveTo(a[0],a[1]);else ctx.lineTo(a[0],a[1]);
      ctx.lineTo(z[0],z[1]);previous=index;
    }
    flush();ctx.setLineDash([]);

    const origin=project([0,0,0]);ctx.lineWidth=2*dpr;
    for(const [end,color] of [
      [[Math.max(10,spanX*.16),0,0],'rgba(239,105,105,.9)'],
      [[0,Math.max(10,spanY*.16),0],'rgba(91,204,143,.9)'],
      [[0,0,Math.max(5,spanZ*.38)],'rgba(100,166,255,.95)']
    ]){
      const p=project(end);ctx.strokeStyle=color;ctx.beginPath();ctx.moveTo(origin[0],origin[1]);ctx.lineTo(p[0],p[1]);ctx.stroke();
    }
    state.cachedCanvas=c;
  }
  function drawTrajectory(){
    const canvas=$('trajectoryCanvas');if(!canvas)return;
    const ctx=canvas.getContext('2d');
    ctx.clearRect(0,0,canvas.width,canvas.height);if(state.cachedCanvas)ctx.drawImage(state.cachedCanvas,0,0);
    if(!state.moves.length){$('ncStageHelp').hidden=false;return;}
    $('ncStageHelp').hidden=true;
    const tr=state.plotTransform,m=state.moves[Math.min(state.currentMove,state.moves.length-1)];
    if(!tr||!m)return;
    const a=tr.project(m.start),b=tr.project(m.end),dpr=tr.dpr||1;
    ctx.strokeStyle='#fff4c9';ctx.lineWidth=3*dpr;ctx.setLineDash([]);
    ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.stroke();
    ctx.fillStyle='#20d7cf';ctx.beginPath();ctx.arc(b[0],b[1],5*dpr,0,Math.PI*2);ctx.fill();
    ctx.strokeStyle='#e8ffff';ctx.lineWidth=1.5*dpr;ctx.stroke();
    $('ncPosition').textContent=\`X \${fmt(m.end[0],3)} · Y \${fmt(m.end[1],3)} · Z \${fmt(m.end[2],3)} mm\`;
  }
  function initTrajectoryControls(){
    const canvas=$('trajectoryCanvas');if(!canvas||canvas.dataset.controlsReady)return;
    canvas.dataset.controlsReady='1';canvas.style.touchAction='none';
    canvas.title='Arrastra para orbitar · Mayús o botón derecho para desplazar · rueda para zoom · doble clic para restablecer';
    canvas.addEventListener('contextmenu',e=>e.preventDefault());
    canvas.addEventListener('pointerdown',e=>{
      if(e.button!==0&&e.button!==1&&e.button!==2)return;
      state.trajectoryPointer={x:e.clientX,y:e.clientY,pan:e.button===1||e.button===2||e.shiftKey};
      canvas.setPointerCapture(e.pointerId);
    });
    canvas.addEventListener('pointermove',e=>{
      const p=state.trajectoryPointer;if(!p)return;
      const dx=e.clientX-p.x,dy=e.clientY-p.y;p.x=e.clientX;p.y=e.clientY;
      if(p.pan){state.trajectoryCamera.panX+=dx;state.trajectoryCamera.panY+=dy;}
      else {state.trajectoryCamera.yaw+=dx*.008;state.trajectoryCamera.pitch=Math.max(.08,Math.min(1.42,state.trajectoryCamera.pitch+dy*.006));}
      resizeTrajectory();
    });
    const end=()=>{state.trajectoryPointer=null;};
    canvas.addEventListener('pointerup',end);canvas.addEventListener('pointercancel',end);canvas.addEventListener('lostpointercapture',end);
    canvas.addEventListener('wheel',e=>{
      e.preventDefault();state.trajectoryCamera.zoom=Math.max(.25,Math.min(8,state.trajectoryCamera.zoom*Math.exp(-e.deltaY*.001)));
      resizeTrajectory();
    },{passive:false});
    canvas.addEventListener('dblclick',()=>{
      state.trajectoryCamera={yaw:.78,pitch:.58,zoom:1,panX:0,panY:0};resizeTrajectory();
    });
  }
  initTrajectoryControls();
  function resizeTrajectory(){buildTrajectoryCache();drawTrajectory();}
  window.addEventListener('resize',()=>{if(state.mode==='nc')resizeTrajectory();});
  function updatePlaybackUI(){
    const max=Math.max(0,state.moves.length-1);state.currentMove=Math.max(0,Math.min(max,state.currentMove));$('ncTimeline').max=max;$('ncTimeline').value=state.currentMove;
    $('ncBlockLabel').textContent=`Bloque ${fmt(state.currentMove+1,0)} / ${fmt(state.moves.length,0)}`;
    const m=state.moves[state.currentMove];$('ncLineLabel').textContent=m?`Línea ${m.line} · ${m.code===0?'Rápido':'Corte'}`:'Línea —';
    if(m){state.currentSourceLine=m.line;updateExecutionMarker(); if(state.playing&&$('ncFollow').checked)followLineIfNeeded(m.line);if(window.Stock3D&&state.simTab==='stock')window.Stock3D.updateTool(m.end);}
    drawTrajectory();
  }
  function scrollToLine(line){const t=$('ncCode');const top=10+(Math.max(1,line)-1)*19;const target=Math.max(0,top-t.clientHeight*.42);t.scrollTop=target;syncEditorScroll();}
  function followLineIfNeeded(line){
    const t=$('ncCode'), top=10+(Math.max(1,line)-1)*19, visibleTop=t.scrollTop+42, visibleBottom=t.scrollTop+t.clientHeight-42;
    // Avoid forcing scrollTop on every simulated block. It is changed only
    // when the active line leaves a comfortable inner viewport band.
    if(top<visibleTop || top+19>visibleBottom) scrollToLine(line);
  }
  function setMove(index,autoFollow=false){state.currentMove=Math.max(0,Math.min(state.moves.length-1,index));const m=state.moves[state.currentMove];if(m){state.currentSourceLine=m.line;if(autoFollow&&$('ncFollow').checked)scrollToLine(m.line);}updatePlaybackUI();}
  function stopPlayback(){state.playing=false;if(state.timer){cancelAnimationFrame(state.timer);state.timer=null;}$('playBtn').textContent='▶';}
  function tick(timestamp){if(!state.playing)return;if(!state.lastTick)state.lastTick=timestamp;const delta=Math.min(100,timestamp-state.lastTick)/1000;state.lastTick=timestamp;
    const speed=Number($('ncSpeed').value)||1;state.moveElapsed=(state.moveElapsed||0)+delta*speed;
    let advanced=0;while(state.currentMove<state.moves.length&&advanced<200){const m=state.moves[state.currentMove];const len=m?Math.max(.03,Math.hypot(m.end[0]-m.start[0],m.end[1]-m.start[1],m.end[2]-m.start[2])):0;const feed=m?.code===0?5000:(m?.feed||3000);const seconds=Math.max(.018,(len/feed)*60);if(state.moveElapsed<seconds)break;state.moveElapsed-=seconds;state.currentMove++;advanced++;if(state.currentMove>=state.moves.length){state.currentMove=Math.max(0,state.moves.length-1);stopPlayback();break;}}
    if(advanced){updatePlaybackUI();}
    state.timer=requestAnimationFrame(tick);
  }
  $('playBtn').onclick=()=>{if(!state.moves.length){toast('Abre o genera un programa NC primero.',true);return;}if(state.playing){stopPlayback();return;}if(state.currentMove>=state.moves.length-1)setMove(0);state.playing=true;state.lastTick=0;state.moveElapsed=0;$('playBtn').textContent='Ⅱ';state.timer=requestAnimationFrame(tick);};
  $('pauseBtn').onclick=()=>stopPlayback();$('prevBtn').onclick=()=>{stopPlayback();setMove(state.currentMove-1);};$('nextBtn').onclick=()=>{stopPlayback();setMove(state.currentMove+1);};$('resetBtn').onclick=()=>{stopPlayback();setMove(0);};
  $('ncTimeline').addEventListener('input',e=>{stopPlayback();setMove(Number(e.target.value));});
  $('ncFollow').addEventListener('change',e=>{if(e.target.checked){const m=state.moves[state.currentMove];if(m)scrollToLine(m.line);}});
  function switchSimTab(tab){state.simTab=tab;document.querySelectorAll('.sim-tab').forEach(b=>b.classList.toggle('active',b.dataset.simtab===tab));$('trajectoryStage').hidden=tab!=='trajectory';$('stockStage').hidden=tab!=='stock';if(tab==='trajectory')resizeTrajectory();else if(window.Stock3D)requestAnimationFrame(()=>window.Stock3D.resize());}
  document.querySelectorAll('.sim-tab').forEach(b=>b.addEventListener('click',()=>switchSimTab(b.dataset.simtab)));
  async function calculateStock(){
    const sourceText=$('ncCode').value;
    if(!sourceText.trim()){toast('No hay un programa NC cargado.',true);return;}
    const requestId=++state.stockToken,isLatest=()=>requestId===state.stockToken&&$('ncCode').value===sourceText;
    const btn=$('ncStock');state.stockRequests++;btn.disabled=true;btn.textContent='Calculando…';
    const readOptional=id=>$(id).value.trim()===''?null:Number($(id).value);
    const payload={
      text:sourceText,grid_step:readOptional('ncGridStep')||.8,
      stock_x:readOptional('ncStockX'),stock_y:readOptional('ncStockY'),
      stock_center_x:readOptional('ncStockCX'),stock_center_y:readOptional('ncStockCY'),
      stock_thickness:readOptional('ncStockZ'),diameter:readOptional('ncToolD'),
      angle:readOptional('ncToolA'),tip_diameter:readOptional('ncToolTip'),cut_length:readOptional('ncToolCut')
    };
    try{
      const result=await api('/api/nc/stock',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...payload,include_preview:!(window.Stock3D&&window.Stock3D.supported())})});
      if(!isLatest())return;
      $('stockEmpty').hidden=true;
      const webglReady=window.Stock3D&&window.Stock3D.load(result);
      if(!webglReady&&!result.image_png){
        const fallback=await api('/api/nc/stock',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({...payload,include_preview:true})});
        if(!isLatest())return;
        result.image_png=fallback.image_png;
      }
      if(!isLatest())return;
      $('stock3dCanvas').hidden=!webglReady;$('stockViewTools').hidden=!webglReady;$('stockWebglFallback').hidden=!!webglReady;
      if(!webglReady){
        if(result.image_png){$('stockImage').src=\`data:image/png;base64,\${result.image_png}\`;$('stockImage').hidden=false;}
        else toast('No se pudo crear el modelo 3D ni la vista de respaldo.',true);
      }
      const s=result.stats;
      $('stockStats').textContent=\`Retirada estimada: \${fmt(s.removed_volume_mm3,1)} mm³ · Z mínima: \${fmt(s.minimum_z,3)} mm · Malla: \${s.grid.join(' × ')}\`;
      if(result.warnings?.length)toast(result.warnings[0]);
      else toast(webglReady?'Modelo 3D interactivo preparado.':'WebGL no disponible; se muestra la vista estática.');
      switchSimTab('stock');
    }catch(e){if(isLatest())toast(e.message,true);}
    finally{
      state.stockRequests=Math.max(0,state.stockRequests-1);
      if(state.stockRequests===0){btn.disabled=false;btn.textContent='Calcular material 3D';}
    }
  }  $('ncStock').onclick=$('stockCalcAgain').onclick=calculateStock;
  $('ncBlockToggle').onclick=()=>{$('ncConfig').open=true;$('ncStockX').focus();};
  $('stockCameraReset').onclick=()=>window.Stock3D?.resetCamera();
  $('stockShowTool').addEventListener('change',e=>window.Stock3D?.setShowTool(e.target.checked));
  $('ncToolToggle').onclick=()=>{$('ncConfig').open=true;$('ncToolA').focus();};

  // Initial editor defaults and quick start sample.
  openNcText('', 'sin-programa.nc', {moves:[],metadata:{},warnings:[],line_count:0,stats:{moves:0}}, false);
  updateFrameReadout('v');updateFrameReadout('z');
  window.LogoRasterApp={
    getCurrentNc:()=>$('ncCode').value,
    getCurrentFilename:()=>state.ncName||'programa.nc',
    getCurrentMode:()=>state.lastMode||'nc',
    loadNc:(text,name='programa.nc')=>{openNcText(text,name,null,false);setMode('nc');},
    setMode:(mode)=>setMode(mode),
  };
  api('/api/health').then(()=>document.querySelector('.server-state').innerHTML='<i></i> SERVIDOR CONECTADO').catch(()=>document.querySelector('.server-state').innerHTML='<i style="background:#ff7c84"></i> MOTOR SIN CONEXIÓN');
  if(window.LogoRasterAccount)window.LogoRasterAccount.start();
})();
