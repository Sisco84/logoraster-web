/* Lightweight local WebGL2 height-field viewer for LogoRaster Web.
 * No external CDN or package is required. Geometry is built from the same
 * 2.5D stock surface returned by the V8.6 engine. */
(() => {
  'use strict';
  const Stock3D = (() => {
    let canvas = null, gl = null, ctx = null, program = null, meshes = null, renderer = 'none';
    let width = 1, height = 1, dpr = 1, raf = 0, controlsBound = false, resizeObserver = null;
    let yaw = 0.78, pitch = 0.58, distance = 2.05, baseDistance = 2.05;
    let target = [0, -0.05, 0], verticalScale = 4.0, modelScale = 1;
    let toolOffset = [0, 0, 0], showTool = true, pointers = new Map(), pinch = null;
    let uniforms = null, lastInitError = '';
    let softwareProjectionCache = null;
    const MAX_RENDER_BUFFER_PIXELS = 2_800_000;
    const MAX_RENDER_PIXEL_RATIO = 1.5;
    function effectivePixelRatio(cssWidth, cssHeight, devicePixelRatio) {
      const w = Math.max(1, Number(cssWidth) || 1);
      const h = Math.max(1, Number(cssHeight) || 1);
      const deviceRatio = clamp(Number(devicePixelRatio) || 1, .5, MAX_RENDER_PIXEL_RATIO);
      const budgetRatio = Math.sqrt(MAX_RENDER_BUFFER_PIXELS / (w * h));
      return Math.max(.5, Math.min(deviceRatio, budgetRatio));
    }
    // Tracks GPU meshes allocated while a stock scene is being built.
    let pendingMeshes = null;
    const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
    function toolContactRadiusMm(tool, depth) {
      if (!tool || !Number.isFinite(depth) || depth <= 0) return 0;
      const diameter = Math.max(.2, Number(tool.diameter) || 3.175);
      const radius = diameter * .5;
      const kind = String(tool.kind || '').toLowerCase();
      if (kind === 'flat' || kind === 'endmill' || kind === 'plana') return radius;
      if (kind === 'ball' || kind === 'ballnose' || kind === 'esferica' || kind === 'bola') {
        const d = Math.min(depth, radius);
        return Math.sqrt(Math.max(0, 2 * radius * d - d * d));
      }
      const angle = clamp(Number(tool.angle) || 120, 1, 179) * Math.PI / 180;
      const tipRadius = Math.max(0, Number(tool.tipDiameter) || 0) * .5;
      return Math.min(radius, tipRadius + depth * Math.tan(angle * .5));
    }

    function shader(type, source) {
      const s = gl.createShader(type); gl.shaderSource(s, source); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) || 'Error compilando shader');
      return s;
    }
    function makeProgram() {
      const vs = shader(gl.VERTEX_SHADER, `#version 300 es
        in vec3 aPosition; in vec3 aNormal; in vec3 aColor;
        uniform mat4 uViewProjection; uniform vec3 uOffset;
        out vec3 vNormal; out vec3 vColor;
        void main(){ vec3 p=aPosition+uOffset; gl_Position=uViewProjection*vec4(p,1.0); vNormal=normalize(aNormal); vColor=aColor; }
      `);
      const fs = shader(gl.FRAGMENT_SHADER, `#version 300 es
        precision highp float; in vec3 vNormal; in vec3 vColor; out vec4 outColor;
        uniform float uAlpha;
        void main(){ vec3 lightDir=normalize(vec3(-0.45,0.82,0.38)); float diffuse=max(0.0,dot(normalize(vNormal),lightDir)); float light=0.40+0.60*diffuse; outColor=vec4(vColor*light,uAlpha); }
      `);
      const p=gl.createProgram(); gl.attachShader(p,vs); gl.attachShader(p,fs); gl.linkProgram(p);
      if(!gl.getProgramParameter(p,gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p)||'Error enlazando shader');
      gl.deleteShader(vs);gl.deleteShader(fs);return p;
    }
    function makeMesh(positions,normals,colors,indices,mode=0){
      let vao=null,ib=null;
      const buffers=[];
      try{
        vao=gl.createVertexArray();
        if(!vao)throw new Error('No se pudo reservar el VAO de la malla.');
        gl.bindVertexArray(vao);
        function attr(name,data,size){
          const b=gl.createBuffer();
          if(!b)throw new Error('No se pudo reservar un buffer de atributos.');
          buffers.push(b);
          gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,data,gl.STATIC_DRAW);
          const loc=gl.getAttribLocation(program,name);gl.enableVertexAttribArray(loc);gl.vertexAttribPointer(loc,size,gl.FLOAT,false,0,0);
        }
        attr('aPosition',positions instanceof Float32Array?positions:new Float32Array(positions),3);
        attr('aNormal',normals instanceof Float32Array?normals:new Float32Array(normals),3);
        attr('aColor',colors instanceof Float32Array?colors:new Float32Array(colors),3);
        let count=positions.length/3;
        if(indices&&indices.length){
          ib=gl.createBuffer();
          if(!ib)throw new Error('No se pudo reservar el buffer de índices.');
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);
          const indexData=(indices instanceof Uint16Array||indices instanceof Uint32Array)
            ?indices:new Uint32Array(indices);
          gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,indexData,gl.STATIC_DRAW);
          count=indices.length;
        }
        gl.bindVertexArray(null);
        const mesh={vao,buffers,ib,count,mode:mode||gl.TRIANGLES,indexed:!!ib,
          indexType:indices instanceof Uint16Array?gl.UNSIGNED_SHORT:gl.UNSIGNED_INT};
        if(pendingMeshes)pendingMeshes.push(mesh);
        return mesh;
      }catch(error){
        try{gl.bindVertexArray(null);}catch(_){}
        try{if(vao)gl.deleteVertexArray(vao);}catch(_){}
        try{if(ib)gl.deleteBuffer(ib);}catch(_){}
        for(const buffer of buffers)try{gl.deleteBuffer(buffer);}catch(_){}
        throw error;
      }
    }

    // Release GPU allocations when a new stock replaces the previous scene.
    // Attribute buffers and the optional index buffer are owned by each mesh.
    function disposeMesh(mesh){
      if(!gl||!mesh)return;
      if(mesh.vao)gl.deleteVertexArray(mesh.vao);
      if(mesh.ib)gl.deleteBuffer(mesh.ib);
      if(Array.isArray(mesh.buffers))for(const buffer of mesh.buffers)if(buffer)gl.deleteBuffer(buffer);
    }
    function disposeMeshes(collection){
      if(!collection||renderer!=='webgl')return;
      for(const mesh of Object.values(collection))if(mesh&&mesh.vao)disposeMesh(mesh);
    }
    function pushTri(pos,norm,col,a,b,c,n,color){for(const v of [a,b,c]){pos.push(v[0],v[1],v[2]);norm.push(n[0],n[1],n[2]);col.push(color[0],color[1],color[2]);}}
    function buildStockUnsafe(data){
      const [ny,nx]=data.heightfield_shape, frame=data.heightfield_frame, stats=data.stats;
      let raw=atob(data.heightfield);const bytes=new Uint8Array(raw.length);for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);raw=null;
      const hmap=new Float32Array(bytes.buffer,bytes.byteOffset,Math.floor(bytes.byteLength/4));
      if(hmap.length!==nx*ny)throw new Error('La malla de alturas tiene dimensiones incoherentes.');
      const maxDim=Math.max(frame.width,frame.height,stats.stock_thickness,1);modelScale=maxDim;
      verticalScale=1.0;
      const cx=frame.x_min+frame.width/2,cy=frame.y_min+frame.height/2;
      const pos=new Float32Array(nx*ny*3),heights=new Float32Array(nx*ny),norm=new Float32Array(nx*ny*3),col=new Float32Array(nx*ny*3);
      // WebGL2 supports 16-bit element indices; use half the index memory for
      // common low/medium-resolution grids without changing vertex precision.
      const IndexArray=nx*ny<=65535?Uint16Array:Uint32Array;
      const idx=new IndexArray((ny-1)*(nx-1)*6);let ix=0;
      const xvals=new Float32Array(nx), zvals=new Float32Array(ny);
      for(let i=0;i<nx;i++)xvals[i]=(frame.x_min+i*frame.step-cx)/maxDim;
      for(let j=0;j<ny;j++)zvals[j]=-(frame.y_min+frame.height-j*frame.step-cy)/maxDim;
      // Keep only one CPU height value per cell for playback. The full
      // position buffer is needed to upload the initial mesh and build the
      // stock walls, but is released after scene construction.
      for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){
        const k=j*nx+i,q=k*3,depth=Math.max(0,-hmap[k]);
        const ratio=clamp(depth/Math.max(0.05,-stats.minimum_z),0,1);
        heights[k]=hmap[k]/maxDim*verticalScale;
        pos[q]=xvals[i];pos[q+1]=heights[k];pos[q+2]=zvals[j];
        if(depth<0.003){col[q]=.16;col[q+1]=.55;col[q+2]=.65;}
        else{col[q]=.91-.13*ratio;col[q+1]=.59-.20*ratio;col[q+2]=.22+.025*ratio;}
      }
      // Compute normals only after every height has been populated.
      for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){
        const k=j*nx+i,q=k*3;
        const left=heights[j*nx+Math.max(0,i-1)],right=heights[j*nx+Math.min(nx-1,i+1)];
        const down=heights[Math.max(0,j-1)*nx+i],up=heights[Math.min(ny-1,j+1)*nx+i];
        const dx=(right-left)/(Math.max(1,Math.min(nx-1,i+1)-Math.max(0,i-1))*frame.step/maxDim);
        const dz=(up-down)/(Math.max(1,Math.min(ny-1,j+1)-Math.max(0,j-1))*frame.step/maxDim);
        let nxn=-dx,nyn=1,nzn=-dz,nn=Math.hypot(nxn,nyn,nzn)||1;nxn/=nn;nyn/=nn;nzn/=nn;
        norm[q]=nxn;norm[q+1]=nyn;norm[q+2]=nzn;
      }
      for(let j=0;j<ny-1;j++)for(let i=0;i<nx-1;i++){
        const a=j*nx+i,b=a+1,c=a+nx,d=c+1;idx[ix++]=a;idx[ix++]=c;idx[ix++]=b;idx[ix++]=b;idx[ix++]=c;idx[ix++]=d;
      }
      const top=makeMesh(pos,norm,col,idx);
      // Four stock walls and the underside make the raw blank visibly solid.
      // Preallocate typed buffers: growing three JS number arrays with push()
      // creates a large transient heap spike on high-resolution heightfields.
      const sideQuadCount=2*(nx-1)+2*(ny-1)+1;
      const sideVertexCount=sideQuadCount*6;
      const sideP=new Float32Array(sideVertexCount*3);
      const sideN=new Float32Array(sideVertexCount*3);
      const sideC=new Float32Array(sideVertexCount*3);
      let sideOffset=0;
      const bottom=-stats.stock_thickness/maxDim*verticalScale;
      const sideColor=[.12,.28,.39];
      function sideTri(a,b,c,n){
        for(let vertex=0;vertex<3;vertex++){
          const point=vertex===0?a:vertex===1?b:c;
          sideP[sideOffset]=point[0];sideP[sideOffset+1]=point[1];sideP[sideOffset+2]=point[2];
          sideN[sideOffset]=n[0];sideN[sideOffset+1]=n[1];sideN[sideOffset+2]=n[2];
          sideC[sideOffset]=sideColor[0];sideC[sideOffset+1]=sideColor[1];sideC[sideOffset+2]=sideColor[2];
          sideOffset+=3;
        }
      }
      function quad(a,b,c,d,n){sideTri(a,b,c,n);sideTri(a,c,d,n);}
      for(let i=0;i<nx-1;i++){
        const x0=xvals[i],x1=xvals[i+1],z0=zvals[0],z1=zvals[ny-1];
        quad([x0,pos[i*3+1],z0],[x1,pos[(i+1)*3+1],z0],[x1,bottom,z0],[x0,bottom,z0],[0,0,-1]);
        const k0=(ny-1)*nx+i,k1=k0+1;
        quad([x0,pos[k0*3+1],z1],[x0,bottom,z1],[x1,bottom,z1],[x1,pos[k1*3+1],z1],[0,0,1]);
      }
      for(let j=0;j<ny-1;j++){
        const z0=zvals[j],z1=zvals[j+1],k0=j*nx,k1=(j+1)*nx;
        quad([xvals[0],pos[k0*3+1],z0],[xvals[0],bottom,z0],[xvals[0],bottom,z1],[xvals[0],pos[k1*3+1],z1],[-1,0,0]);
        const r0=j*nx+nx-1,r1=(j+1)*nx+nx-1;
        quad([xvals[nx-1],pos[r0*3+1],z0],[xvals[nx-1],pos[r1*3+1],z1],[xvals[nx-1],bottom,z1],[xvals[nx-1],bottom,z0],[1,0,0]);
      }
      // dark bottom plate
      quad([xvals[0],bottom,zvals[0]],[xvals[nx-1],bottom,zvals[0]],[xvals[nx-1],bottom,zvals[ny-1]],[xvals[0],bottom,zvals[ny-1]],[0,-1,0]);
      if(sideOffset!==sideP.length)throw new Error('La geometría lateral del bruto tiene un tamaño incoherente.');
      const sides=makeMesh(sideP,sideN,sideC,null);
      // Cutter geometry in local coordinates: cutting tip/contact plane at y=0,
      // cutter body extends upward. The selected family is the same one used by
      // the stock-removal kernel and is carried in the NC metadata/API response.
      const t=data.tool||{},kind=String(t.type||'V-bit').toLowerCase();
      const diameter=Number(t.diameter)||3.175,angle=(Number(t.angle)||120)*Math.PI/180;
      const tip=Number.isFinite(Number(t.tip_diameter))?Math.max(0,Number(t.tip_diameter)):.2;
      const cutLength=Math.max(.2,Number(t.cut_length)||12);
      const radius=diameter*.5/maxDim,toolP=[],toolN=[],toolC=[];
      const seg=48,toolColor=[.72,.82,.88],shaftColor=[.49,.62,.72];
      // These values are returned in the mesh descriptor for every tool family.
      // Keep them in the outer scope: the V-bit branch is not entered for flat
      // or ball cutters, but buildStock() must still return a complete object.
      let cutterHeight=cutLength,maxRadius=radius,coneH=0,radiusTop=radius;
      function ringPoint(r,y,a){return [Math.cos(a)*r,y,Math.sin(a)*r];}
      function addCylinder(r,y0,y1,color,capBottom=false,capTop=false){
        const normalColor=color;
        for(let k=0;k<seg;k++){
          const a0=k/seg*Math.PI*2,a1=(k+1)/seg*Math.PI*2;
          const p0=ringPoint(r,y0,a0),p1=ringPoint(r,y0,a1);
          const q0=ringPoint(r,y1,a0),q1=ringPoint(r,y1,a1);
          const n=[Math.cos((a0+a1)/2),0,Math.sin((a0+a1)/2)];
          pushTri(toolP,toolN,toolC,p0,q0,q1,n,normalColor);
          pushTri(toolP,toolN,toolC,p0,q1,p1,n,normalColor);
          if(capBottom)pushTri(toolP,toolN,toolC,[0,y0,0],p1,p0,[0,-1,0],normalColor);
          if(capTop)pushTri(toolP,toolN,toolC,[0,y1,0],q0,q1,[0,1,0],normalColor);
        }
      }
      if(kind==='flat'||kind==='endmill'||kind==='plana'){
        addCylinder(radius,0,cutLength/maxDim*verticalScale,toolColor,true,true);
      }else if(kind==='ball'||kind==='ballnose'||kind==='esferica'||kind==='bola'){
        const ballR=radius,ballH=ballR;
        const rings=16;
        for(let ring=0;ring<rings;ring++){
          const p0=ring/rings*(Math.PI/2),p1=(ring+1)/rings*(Math.PI/2);
          const r0=ballR*Math.sin(p0),r1=ballR*Math.sin(p1);
          const y0=ballR*(1-Math.cos(p0)),y1=ballR*(1-Math.cos(p1));
          for(let k=0;k<seg;k++){
            const a0=k/seg*Math.PI*2,a1=(k+1)/seg*Math.PI*2;
            const a=ringPoint(r0,y0,a0),b=ringPoint(r0,y0,a1),c=ringPoint(r1,y1,a1),d=ringPoint(r1,y1,a0);
            const mid=(p0+p1)*.5,ang=(a0+a1)*.5;
            const n=[Math.sin(mid)*Math.cos(ang),-Math.cos(mid),Math.sin(mid)*Math.sin(ang)];
            pushTri(toolP,toolN,toolC,a,d,c,n,toolColor);pushTri(toolP,toolN,toolC,a,c,b,n,toolColor);
          }
        }
        const totalCut=Math.max(ballH,cutLength)/maxDim*verticalScale;
        if(totalCut>ballH+1e-6)addCylinder(radius,ballH,totalCut,toolColor,false,true);
        cutterHeight=totalCut;
      }else{
        radiusTop=diameter*.5/maxDim;
        const radiusTip=tip*.5/maxDim;
        const coneMm=Math.max(.2,Math.min(cutLength,(diameter-tip)/(2*Math.tan(angle/2))));
        coneH=coneMm/maxDim*verticalScale;
        for(let k=0;k<seg;k++){
          const a0=k/seg*Math.PI*2,a1=(k+1)/seg*Math.PI*2;
          const p0=[Math.cos(a0)*radiusTip,0,Math.sin(a0)*radiusTip],p1=[Math.cos(a1)*radiusTip,0,Math.sin(a1)*radiusTip];
          const q0=[Math.cos(a0)*radiusTop,coneH,Math.sin(a0)*radiusTop],q1=[Math.cos(a1)*radiusTop,coneH,Math.sin(a1)*radiusTop];
          const n=[Math.cos((a0+a1)/2)*Math.cos(angle/2),Math.sin(angle/2),Math.sin((a0+a1)/2)*Math.cos(angle/2)];
          pushTri(toolP,toolN,toolC,p0,q0,q1,n,toolColor);pushTri(toolP,toolN,toolC,p0,q1,p1,n,toolColor);
        }
        if(cutLength>coneMm+1e-6)addCylinder(radiusTop,coneH,(cutLength/maxDim)*verticalScale,toolColor,false,true);
        cutterHeight=(cutLength/maxDim)*verticalScale;maxRadius=radiusTop;
      }
      // A separate shank is displayed only when its dimensions are explicitly declared.
      const shaftDia=Number(t.shank_diameter),totalLength=Number(t.total_length);
      if(Number.isFinite(shaftDia)&&shaftDia>0&&Number.isFinite(totalLength)&&totalLength>cutLength){
        const shaftR=shaftDia*.5/maxDim,shaftTop=(totalLength/maxDim)*verticalScale;
        addCylinder(shaftR,cutterHeight,shaftTop,shaftColor,false,true);
      }
      const toolMesh=makeMesh(toolP,toolN,toolC,null);
      // Mark the cutter's theoretical opening at the original stock surface.
      // The footprint is visible only while the current NC move is cutting.
      const contactPositions=new Float32Array(seg*2*3),contactNormals=new Float32Array(seg*2*3),contactColors=new Float32Array(seg*2*3);
      for(let i=0;i<seg*2;i++){
        contactNormals[i*3+1]=1;
        contactColors[i*3]=.10;contactColors[i*3+1]=.86;contactColors[i*3+2]=.91;
      }
      const contactMesh=makeMesh(contactPositions,contactNormals,contactColors,null,gl.LINES);
      const gridP=[],gridN=[],gridC=[],halfX=frame.width/(2*maxDim),halfZ=frame.height/(2*maxDim);
      for(let i=0;i<=10;i++){
        const u=-1+i*.2,x=u*halfX,z=u*halfZ;gridP.push(x,bottom-.002,-halfZ,x,bottom-.002,halfZ,-halfX,bottom-.002,z,halfX,bottom-.002,z);
        for(let q=0;q<4;q++){gridN.push(0,1,0);gridC.push(.16,.27,.34);}
      }
      const grid=makeMesh(gridP,gridN,gridC,null,gl.LINES);
      return {top,sides,toolMesh,grid,frame,stats,cx,cy,maxDim,verticalScale,coneH,radiusTop,contactMesh,contactPositions,contactVisible:false,contactRadius:0,toolSpec:{kind,diameter,angle:Number(t.angle)||120,tipDiameter:tip},toolPosition:data.tool_position,depthSign:frame.depth_sign||-1,surfaceShape:[ny,nx],surfaceHeights:heights,playbackPositionScratch:new Float32Array(Math.min(nx,8192)*3),playbackNormalScratch:new Float32Array(Math.min(nx,8192)*3),playbackColorScratch:new Float32Array(Math.min(nx,8192)*3)};
    }
    function buildStock(data){
      pendingMeshes=[];
      try{
        return buildStockUnsafe(data);
      }catch(error){
        // A failed scene build must not leak the meshes allocated before the
        // failure. Keep the currently displayed scene untouched in load().
        for(const mesh of pendingMeshes)disposeMesh(mesh);
        throw error;
      }finally{
        pendingMeshes=null;
      }
    }

    function matPerspective(fovy,aspect,near,far){const f=1/Math.tan(fovy/2),out=new Float32Array(16);out[0]=f/aspect;out[5]=f;out[10]=(far+near)/(near-far);out[11]=-1;out[14]=(2*far*near)/(near-far);return out;}
    function matLookAt(eye,center,up){
      let zx=eye[0]-center[0],zy=eye[1]-center[1],zz=eye[2]-center[2],n=Math.hypot(zx,zy,zz)||1;zx/=n;zy/=n;zz/=n;
      let xx=up[1]*zz-up[2]*zy,xy=up[2]*zx-up[0]*zz,xz=up[0]*zy-up[1]*zx;n=Math.hypot(xx,xy,xz)||1;xx/=n;xy/=n;xz/=n;
      const yx=zy*xz-zz*xy,yy=zz*xx-zx*xz,yz=zx*xy-zy*xx;
      return new Float32Array([xx,yx,zx,0,xy,yy,zy,0,xz,yz,zz,0,-(xx*eye[0]+xy*eye[1]+xz*eye[2]),-(yx*eye[0]+yy*eye[1]+yz*eye[2]),-(zx*eye[0]+zy*eye[1]+zz*eye[2]),1]);
    }
    function multiply(a,b){const o=new Float32Array(16);for(let c=0;c<4;c++)for(let r=0;r<4;r++)o[c*4+r]=a[r]*b[c*4]+a[4+r]*b[c*4+1]+a[8+r]*b[c*4+2]+a[12+r]*b[c*4+3];return o;}
    function cameraMatrix(){
      const cp=Math.cos(pitch),eye=[target[0]+distance*cp*Math.sin(yaw),target[1]+distance*Math.sin(pitch),target[2]+distance*cp*Math.cos(yaw)];
      return multiply(matPerspective(Math.PI/4,width/Math.max(1,height),.01,80),matLookAt(eye,target,[0,1,0]));
    }
    function drawMesh(mesh,offset=[0,0,0],alpha=1){if(!mesh)return;gl.bindVertexArray(mesh.vao);gl.uniform3fv(uniforms.offset,offset);gl.uniform1f(uniforms.alpha,alpha);if(mesh.indexed)gl.drawElements(mesh.mode,mesh.count,mesh.indexType||gl.UNSIGNED_INT,0);else gl.drawArrays(mesh.mode,0,mesh.count);}
    function sampleIndices(count, maxSamples=100) {
      if (count <= 1) return [0];
      const stride = Math.max(1, Math.ceil((count - 1) / (maxSamples - 1)));
      const indices = [];
      for (let i = 0; i < count - 1; i += stride) indices.push(i);
      if (indices[indices.length - 1] !== count - 1) indices.push(count - 1);
      return indices;
    }
    function buildSoftwareStock(data) {
      const [ny,nx]=data.heightfield_shape, frame=data.heightfield_frame, stats=data.stats;
      let raw=atob(data.heightfield);const bytes=new Uint8Array(raw.length);
      for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);
      raw=null;
      if(bytes.byteLength%4)throw new Error('El mapa de alturas no está alineado a float32.');
      const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
      const hmap=new Float32Array(bytes.byteLength/4);
      for(let i=0;i<hmap.length;i++)hmap[i]=view.getFloat32(i*4,true);
      if(hmap.length!==nx*ny)throw new Error('La malla de alturas tiene dimensiones incoherentes.');

      const maxDim=Math.max(frame.width,frame.height,stats.stock_thickness,1);
      const verticalScale=1.0;
      const cx=frame.x_min+frame.width/2,cy=frame.y_min+frame.height/2;
      const xIndices=sampleIndices(nx,80),yIndices=sampleIndices(ny,80);
      const grid=[];
      let maxDepth=Math.max(.05,Math.abs(Number(stats.minimum_z)||.05));
      const bottom=-Number(stats.stock_thickness||10)/maxDim*verticalScale;
      for(let j=0;j<yIndices.length;j++){
        const row=[];
        const sourceY=yIndices[j];
        for(let i=0;i<xIndices.length;i++){
          const sourceX=xIndices[i],rawHeight=hmap[sourceY*nx+sourceX];
          row.push({
            x:(frame.x_min+sourceX*frame.step-cx)/maxDim,
            y:rawHeight/maxDim*verticalScale,
            z:-(frame.y_min+frame.height-sourceY*frame.step-cy)/maxDim,
            depth:Math.max(0,-rawHeight)
          });
        }
        grid.push(row);
      }

      const faces=[];
      function addFace(a,b,c,kind='top',depth=0){
        const ux=b.x-a.x,uy=b.y-a.y,uz=b.z-a.z;
        const vx=c.x-a.x,vy=c.y-a.y,vz=c.z-a.z;
        let nxn=uy*vz-uz*vy,nyn=uz*vx-ux*vz,nzn=ux*vy-uy*vx;
        const length=Math.hypot(nxn,nyn,nzn)||1;
        nxn/=length;nyn/=length;nzn/=length;
        faces.push({a,b,c,normal:[nxn,nyn,nzn],kind,depth});
      }
      for(let j=0;j<grid.length-1;j++){
        for(let i=0;i<grid[j].length-1;i++){
          const a=grid[j][i],b=grid[j][i+1],cc=grid[j+1][i],d=grid[j+1][i+1];
          const depth=(a.depth+b.depth+cc.depth+d.depth)*.25;
          addFace(a,cc,b,'top',depth);
          addFace(b,cc,d,'top',depth);
        }
      }
      const bottomPoint=p=>({x:p.x,y:bottom,z:p.z,depth:0});
      const topLeft=grid[0],topRight=grid[grid.length-1];
      for(let i=0;i<topLeft.length-1;i++){
        const a=topLeft[i],b=topLeft[i+1],ab=bottomPoint(a),bb=bottomPoint(b);
        addFace(a,ab,b,'side',0);addFace(b,ab,bb,'side',0);
        const c0=topRight[i],d0=topRight[i+1],cb=bottomPoint(c0),db=bottomPoint(d0);
        addFace(c0,d0,cb,'side',0);addFace(d0,db,cb,'side',0);
      }
      for(let j=0;j<grid.length-1;j++){
        const a=grid[j][0],b=grid[j+1][0],ab=bottomPoint(a),bb=bottomPoint(b);
        addFace(a,b,ab,'side',0);addFace(b,bb,ab,'side',0);
        const c0=grid[j][grid[j].length-1],d0=grid[j+1][grid[j+1].length-1],cb=bottomPoint(c0),db=bottomPoint(d0);
        addFace(c0,cb,d0,'side',0);addFace(d0,cb,db,'side',0);
      }
      const p00=bottomPoint(grid[0][0]);
      const p10=bottomPoint(grid[0][grid[0].length-1]);
      const p11=bottomPoint(grid[grid.length-1][grid[0].length-1]);
      const p01=bottomPoint(grid[grid.length-1][0]);
      addFace(p00,p01,p10,'bottom',0);addFace(p10,p01,p11,'bottom',0);

      const tool=data.tool||{},kind=String(tool.type||'V-bit').toLowerCase();
      const diameter=Math.max(.2,Number(tool.diameter)||3.175);
      const angle=(Number(tool.angle)||120)*Math.PI/180;
      const tip=Math.max(0,Number(tool.tip_diameter)||.2);
      const cutLength=Math.max(.2,Number(tool.cut_length)||12);
      const radius=diameter*.5/maxDim,tipRadius=tip*.5/maxDim;
      const toolFaces=[],segments=32,toolHeight=cutLength/maxDim*verticalScale;
      function toolPoint(r,y,a){return {x:Math.cos(a)*r,y,z:Math.sin(a)*r};}
      function addToolFace(a,b,cc){
        const ux=b.x-a.x,uy=b.y-a.y,uz=b.z-a.z,vx=cc.x-a.x,vy=cc.y-a.y,vz=cc.z-a.z;
        let nxn=uy*vz-uz*vy,nyn=uz*vx-ux*vz,nzn=ux*vy-uy*vx;
        const length=Math.hypot(nxn,nyn,nzn)||1;nxn/=length;nyn/=length;nzn/=length;
        toolFaces.push({a,b,c:cc,normal:[nxn,nyn,nzn],kind:'tool',depth:0});
      }
      function cylinder(r,y0,y1){
        for(let k=0;k<segments;k++){
          const a0=k/segments*Math.PI*2,a1=(k+1)/segments*Math.PI*2;
          const p0=toolPoint(r,y0,a0),p1=toolPoint(r,y0,a1),q0=toolPoint(r,y1,a0),q1=toolPoint(r,y1,a1);
          addToolFace(p0,q0,q1);addToolFace(p0,q1,p1);
        }
      }
      if(kind==='flat'||kind==='endmill'||kind==='plana'){
        cylinder(radius,0,toolHeight);
      }else if(kind==='ball'||kind==='ballnose'||kind==='esferica'||kind==='bola'){
        const ballR=radius,rings=10;
        for(let ring=0;ring<rings;ring++){
          const p0=ring/rings*(Math.PI/2),p1=(ring+1)/rings*(Math.PI/2);
          const r0=ballR*Math.sin(p0),r1=ballR*Math.sin(p1);
          const y0=ballR*(1-Math.cos(p0)),y1=ballR*(1-Math.cos(p1));
          for(let k=0;k<segments;k++){
            const a0=k/segments*Math.PI*2,a1=(k+1)/segments*Math.PI*2;
            const a=toolPoint(r0,y0,a0),b=toolPoint(r0,y0,a1),cc=toolPoint(r1,y1,a1),d=toolPoint(r1,y1,a0);
            addToolFace(a,d,cc);addToolFace(a,cc,b);
          }
        }
        if(toolHeight>radius)cylinder(radius,radius,toolHeight);
      }else{
        const coneMm=Math.max(.2,Math.min(cutLength,(diameter-tip)/(2*Math.tan(angle/2))));
        const coneH=coneMm/maxDim*verticalScale;
        for(let k=0;k<segments;k++){
          const a0=k/segments*Math.PI*2,a1=(k+1)/segments*Math.PI*2;
          const p0=toolPoint(tipRadius,0,a0),p1=toolPoint(tipRadius,0,a1);
          const q0=toolPoint(radius,coneH,a0),q1=toolPoint(radius,coneH,a1);
          addToolFace(p0,q0,q1);addToolFace(p0,q1,p1);
        }
        if(toolHeight>coneH)cylinder(radius,coneH,toolHeight);
      }
      return {faces,toolFaces,surfaceGrid:grid,frame,stats,cx,cy,maxDim,verticalScale,bottom,toolPosition:data.tool_position||null,contactVisible:false,contactRadius:0,toolSpec:{kind,diameter,angle:Number(tool.angle)||120,tipDiameter:tip}};
    }
    function normaliseVector(v){
      const length=Math.hypot(v[0],v[1],v[2])||1;
      return [v[0]/length,v[1]/length,v[2]/length];
    }
    function cross3(a,b){return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];}
    function dot3(a,b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
    function renderSoftware(){
      if(!ctx||!meshes)return;
      const rect=canvas.getBoundingClientRect();
      const cssWidth=Math.max(1,rect.width),cssHeight=Math.max(1,rect.height);
      const pixelRatio=effectivePixelRatio(cssWidth,cssHeight,window.devicePixelRatio||1);
      const w=Math.max(1,Math.round(cssWidth*pixelRatio)),h=Math.max(1,Math.round(cssHeight*pixelRatio));
      if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;}
      width=cssWidth;height=cssHeight;dpr=pixelRatio;
      ctx.setTransform(pixelRatio,0,0,pixelRatio,0,0);
      ctx.clearRect(0,0,cssWidth,cssHeight);
      const lightTheme=document.body?.dataset.theme==='aula';
      const background=ctx.createLinearGradient(0,0,cssWidth,cssHeight);
      background.addColorStop(0,lightTheme?'#f8fafc':'#101d2d');background.addColorStop(1,lightTheme?'#eaf0f6':'#07111d');
      ctx.fillStyle=background;ctx.fillRect(0,0,cssWidth,cssHeight);

      const cp=Math.cos(pitch);
      const eye=[target[0]+distance*cp*Math.sin(yaw),target[1]+distance*Math.sin(pitch),target[2]+distance*cp*Math.cos(yaw)];
      const forward=normaliseVector([target[0]-eye[0],target[1]-eye[1],target[2]-eye[2]]);
      const right=normaliseVector(cross3(forward,[0,1,0]));
      const up=normaliseVector(cross3(right,forward));
      const focal=Math.min(cssWidth,cssHeight)*1.25;
      function project(point){
        const relative=[point.x-eye[0],point.y-eye[1],point.z-eye[2]];
        const cameraX=dot3(relative,right),cameraY=dot3(relative,up),depth=dot3(relative,forward);
        const safeDepth=Math.max(.22,depth),scale=focal/safeDepth;
        return {x:cssWidth*.5+cameraX*scale,y:cssHeight*.53-cameraY*scale,depth};
      }
      const light=normaliseVector([-.45,.82,.38]);
      const projectionKey=[cssWidth,cssHeight,yaw,pitch,distance,target[0],target[1],target[2]].join('|');
      if(!softwareProjectionCache||softwareProjectionCache.meshes!==meshes||softwareProjectionCache.key!==projectionKey){
        const projected=meshes.faces.map(face=>{
          const a=project(face.a),b=project(face.b),cc=project(face.c);
          return {face,a,b,c:cc,depth:(a.depth+b.depth+cc.depth)/3};
        });
        projected.sort((a,b)=>b.depth-a.depth);
        const gridRows=[],gridColumns=[];
        if(meshes.surfaceGrid&&meshes.surfaceGrid.length){
          const grid=meshes.surfaceGrid,rowStride=Math.max(1,Math.floor(grid.length/28));
          const colStride=Math.max(1,Math.floor((grid[0]?.length||1)/28));
          for(let j=0;j<grid.length;j+=rowStride)gridRows.push(grid[j].map(project));
          for(let i=0;i<(grid[0]?.length||0);i+=colStride){
            const column=[];
            for(let j=0;j<grid.length;j++)column.push(project(grid[j][i]));
            gridColumns.push(column);
          }
        }
        softwareProjectionCache={meshes,key:projectionKey,projectedFaces:projected,gridRows,gridColumns};
      }
      const projected=softwareProjectionCache.projectedFaces;
      for(const item of projected){
        const f=item.face,n=f.normal;
        const diffuse=Math.max(0,dot3(n,light));
        const shade=.42+.58*diffuse;
        let base;
        if(f.kind==='side')base=[116,78,53];
        else if(f.kind==='bottom')base=[65,49,39];
        else{
          const ratio=clamp(f.depth/Math.max(.05,Math.abs(Number(meshes.stats.minimum_z)||.05)),0,1);
          base=[204-72*ratio,166-70*ratio,121-56*ratio];
        }
        const color=base.map(v=>Math.round(clamp(v*shade,0,255)));
        ctx.fillStyle='rgb('+color.join(',')+')';
        ctx.beginPath();ctx.moveTo(item.a.x,item.a.y);ctx.lineTo(item.b.x,item.b.y);ctx.lineTo(item.c.x,item.c.y);ctx.closePath();ctx.fill();
        if(f.kind!=='top'||Math.abs(item.a.x-item.b.x)+Math.abs(item.b.y-item.c.y)>20){
          ctx.strokeStyle=f.kind==='top'?'rgba(75,58,43,.07)':'rgba(34,24,18,.28)';
          ctx.lineWidth=f.kind==='top'?.35:.7;ctx.stroke();
        }
      }

      // Reuse cached screen-space grid lines while only the tool position changes.
      if(softwareProjectionCache.gridRows.length||softwareProjectionCache.gridColumns.length){
        ctx.strokeStyle='rgba(62,48,35,.30)';ctx.lineWidth=.55;ctx.beginPath();
        for(const row of softwareProjectionCache.gridRows){
          if(!row.length)continue;
          ctx.moveTo(row[0].x,row[0].y);
          for(let i=1;i<row.length;i++)ctx.lineTo(row[i].x,row[i].y);
        }
        for(const column of softwareProjectionCache.gridColumns){
          if(!column.length)continue;
          ctx.moveTo(column[0].x,column[0].y);
          for(let j=1;j<column.length;j++)ctx.lineTo(column[j].x,column[j].y);
        }
        ctx.stroke();
      }

      if(showTool&&meshes.contactVisible&&meshes.contactRadius>0){
        const radius=meshes.contactRadius,ox=toolOffset[0],oz=toolOffset[2],segments=48;
        ctx.strokeStyle='rgba(25,224,235,.96)';ctx.lineWidth=2;ctx.beginPath();
        for(let i=0;i<=segments;i++){
          const angle=i/segments*Math.PI*2;
          const p=project({x:ox+Math.cos(angle)*radius,y:.001,z:oz+Math.sin(angle)*radius});
          if(i===0)ctx.moveTo(p.x,p.y);else ctx.lineTo(p.x,p.y);
        }
        ctx.stroke();
      }

      if(showTool&&meshes.toolFaces&&meshes.toolFaces.length){
        const ox=toolOffset[0],oy=toolOffset[1],oz=toolOffset[2];
        const toolProjected=meshes.toolFaces.map(face=>{
          const move=p=>({x:p.x+ox,y:p.y+oy,z:p.z+oz});
          const a=project(move(face.a)),b=project(move(face.b)),cc=project(move(face.c));
          return {face,a,b,c:cc,depth:(a.depth+b.depth+cc.depth)/3};
        });
        toolProjected.sort((a,b)=>b.depth-a.depth);
        for(const item of toolProjected){
          const n=item.face.normal,diffuse=Math.max(0,dot3(n,light)),shade=.48+.52*diffuse;
          const base=[155,190,211],color=base.map(v=>Math.round(v*shade));
          ctx.fillStyle='rgb('+color.join(',')+')';
          ctx.beginPath();ctx.moveTo(item.a.x,item.a.y);ctx.lineTo(item.b.x,item.b.y);ctx.lineTo(item.c.x,item.c.y);ctx.closePath();ctx.fill();
        }
      }
    }
    function render(){
      raf=0;if(!meshes)return;
      if(renderer==='canvas'){renderSoftware();return;}
      if(!gl)return;
      const rect=canvas.getBoundingClientRect();const cssWidth=Math.max(1,rect.width),cssHeight=Math.max(1,rect.height),nd=effectivePixelRatio(cssWidth,cssHeight,window.devicePixelRatio||1),w=Math.max(1,Math.round(cssWidth*nd)),h=Math.max(1,Math.round(cssHeight*nd));
      if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;width=w;height=h;gl.viewport(0,0,w,h);}else{width=w;height=h;}
      gl.enable(gl.DEPTH_TEST);gl.enable(gl.CULL_FACE);gl.cullFace(gl.BACK);
      if(document.body?.dataset.theme==='aula')gl.clearColor(.965,.978,.99,1);else gl.clearColor(.025,.055,.085,1);
      gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
      gl.useProgram(program);gl.uniformMatrix4fv(uniforms.vp,false,cameraMatrix());gl.uniform3fv(uniforms.offset,[0,0,0]);
      drawMesh(meshes.grid,[0,0,0],.55);gl.disable(gl.CULL_FACE);drawMesh(meshes.sides);gl.enable(gl.CULL_FACE);drawMesh(meshes.top);
      if(showTool&&meshes.contactVisible&&meshes.contactMesh){
        drawMesh(meshes.contactMesh,[toolOffset[0],0,toolOffset[2]],1);
      }
      if(showTool&&meshes.toolMesh){gl.disable(gl.CULL_FACE);drawMesh(meshes.toolMesh,toolOffset,.95);gl.enable(gl.CULL_FACE);}
      gl.bindVertexArray(null);
    }
    function requestDraw(){if(!raf)raf=requestAnimationFrame(render);}
    function updateTool(position, cutting=false){
      if(!meshes||!position)return;
      const d=meshes.maxDim,depth=Math.max(0,(meshes.depthSign||-1)*Number(position[2]||0));
      toolOffset=[(Number(position[0])-meshes.cx)/d,-depth/d*meshes.verticalScale,-(Number(position[1])-meshes.cy)/d];
      const contactRadiusMm=cutting&&depth>.015?toolContactRadiusMm(meshes.toolSpec,depth):0;
      meshes.contactVisible=contactRadiusMm>.025;
      meshes.contactRadius=contactRadiusMm/d;
      if(renderer==='webgl'&&meshes.contactPositions&&meshes.contactMesh){
        const points=meshes.contactPositions,segments=points.length/6,radius=meshes.contactRadius;
        for(let i=0;i<segments;i++){
          const a0=i/segments*Math.PI*2,a1=(i+1)/segments*Math.PI*2,base=i*6;
          points[base]=Math.cos(a0)*radius;points[base+1]=.001;points[base+2]=Math.sin(a0)*radius;
          points[base+3]=Math.cos(a1)*radius;points[base+4]=.001;points[base+5]=Math.sin(a1)*radius;
        }
        gl.bindBuffer(gl.ARRAY_BUFFER,meshes.contactMesh.buffers[0]);
        gl.bufferSubData(gl.ARRAY_BUFFER,0,points);
      }
      requestDraw();
    }
    let playbackSurfaceFrames=null,playbackSurfaceTimes=null,playbackSurfaceDirtyBounds=null,lastPlaybackFrame=-1;
    let playbackLoadToken=0;
    // Mirror the server-side CAM limits before inflating untrusted checkpoint data.
    // The maximum valid payload is 150k cells × 240 float16 frames (72 MB).
    const MAX_PLAYBACK_CELLS=150_000,MAX_PLAYBACK_FRAMES=240;
    const MAX_PLAYBACK_BYTES=MAX_PLAYBACK_CELLS*MAX_PLAYBACK_FRAMES*2;
    const MAX_PLAYBACK_BASE64_CHARS=Math.ceil((MAX_PLAYBACK_BYTES+1024*1024)*4/3);
    function decodeBase64Bytes(value){
      if(typeof Uint8Array.fromBase64==='function')return Uint8Array.fromBase64(value);
      // Decode bounded chunks instead of materializing a second full-size
      // binary string for large checkpoint payloads on older browsers.
      const padding=value.endsWith('==')?2:value.endsWith('=')?1:0;
      const bytes=new Uint8Array(Math.floor(value.length*3/4)-padding);
      const chunkChars=65536;
      let write=0;
      for(let start=0;start<value.length;start+=chunkChars){
        const binary=atob(value.slice(start,Math.min(value.length,start+chunkChars)));
        for(let i=0;i<binary.length;i++)bytes[write++]=binary.charCodeAt(i);
      }
      return bytes;
    }
    function halfToFloat(h){const sign=(h&0x8000)?-1:1,exp=(h>>10)&31,mant=h&1023;if(exp===0)return sign*Math.pow(2,-14)*(mant/1024);if(exp===31)return mant?NaN:sign*Infinity;return sign*Math.pow(2,exp-15)*(1+mant/1024);}
    let halfFloatLookup=null;
    function getHalfFloatLookup(){
      if(halfFloatLookup)return halfFloatLookup;
      const lookup=new Float32Array(65536);
      for(let value=0;value<lookup.length;value++)lookup[value]=halfToFloat(value);
      halfFloatLookup=lookup;
      return lookup;
    }
    async function loadPlaybackFrames(data){
      const loadToken=++playbackLoadToken;
      playbackSurfaceFrames=null;playbackSurfaceTimes=null;playbackSurfaceDirtyBounds=null;lastPlaybackFrame=-1;
      if(!data||!data.playback_frames||!Array.isArray(data.playback_times)||typeof DecompressionStream==='undefined')return false;
      try{
        // Validate dimensions and frame metadata before base64 decoding or inflation.
        // This prevents a malformed/oversized checkpoint stack from allocating
        // unbounded memory on the browser's main thread.
        const shape=data.heightfield_shape;
        if(!Array.isArray(shape)||shape.length!==2)throw new Error('Dimensiones de checkpoints de material incoherentes.');
        const [ny,nx]=shape,count=Number(data.playback_frame_count??data.playback_times.length),frameSize=nx*ny;
        if(!Number.isSafeInteger(nx)||!Number.isSafeInteger(ny)||nx<1||ny<1
          ||!Number.isSafeInteger(frameSize)||frameSize>MAX_PLAYBACK_CELLS
          ||!Number.isSafeInteger(count)||count<1||count>MAX_PLAYBACK_FRAMES
          ||frameSize>Number.MAX_SAFE_INTEGER/count)throw new Error('Dimensiones de checkpoints de material fuera de los límites admitidos.');
        const expectedBytes=frameSize*count*2;
        if(expectedBytes>MAX_PLAYBACK_BYTES)throw new Error('Los checkpoints superan el límite de memoria de la simulación.');
        if(data.playback_times.length!==count)throw new Error('Número de tiempos de checkpoints de material incoherente.');
        const playbackTimes=data.playback_times;
        for(let i=0;i<playbackTimes.length;i++)if(!Number.isFinite(playbackTimes[i])||playbackTimes[i]<0||(i>0&&playbackTimes[i]<playbackTimes[i-1]))throw new Error('Los tiempos de checkpoints de material no son válidos.');
        if(typeof data.playback_frames!=='string'||data.playback_frames.length>MAX_PLAYBACK_BASE64_CHARS)throw new Error('El archivo comprimido de checkpoints supera el límite admitido.');
        const compressed=decodeBase64Bytes(data.playback_frames);
        const stream=new Blob([compressed]).stream().pipeThrough(new DecompressionStream('deflate'));
        const reader=stream.getReader(),bytes=new Uint8Array(expectedBytes);
        let offset=0;
        while(true){
          const {done,value}=await reader.read();
          if(done)break;
          if(loadToken!==playbackLoadToken){await reader.cancel();return false;}
          if(offset+value.byteLength>expectedBytes){
            await reader.cancel();
            throw new Error('Los checkpoints descomprimidos superan el tamaño declarado.');
          }
          bytes.set(value,offset);offset+=value.byteLength;
        }
        if(offset!==expectedBytes)throw new Error('Tamaño de checkpoints de material incoherente.');
        if(loadToken!==playbackLoadToken)return false;
        playbackSurfaceFrames=new Uint16Array(bytes.buffer,bytes.byteOffset,bytes.byteLength/2);playbackSurfaceTimes=playbackTimes;
        const playbackCore=window.LogoRasterPlayback;
        const dirtyBounds=playbackCore&&playbackCore.buildFrameDirtyBounds
          ?await playbackCore.buildFrameDirtyBounds(
            playbackSurfaceFrames,frameSize,nx,count,()=>loadToken!==playbackLoadToken
          ):null;
        if(loadToken!==playbackLoadToken)return false;
        playbackSurfaceDirtyBounds=dirtyBounds;
        lastPlaybackFrame=-1;return true;
      }catch(error){
        if(loadToken===playbackLoadToken){playbackSurfaceFrames=null;playbackSurfaceTimes=null;playbackSurfaceDirtyBounds=null;}
        console.warn('No se pudieron cargar los checkpoints de material:',error);return false;
      }
    }
    function updatePlayback(elapsed){
      if(!meshes||!playbackSurfaceFrames||!playbackSurfaceTimes||renderer!=='webgl')return false;
      const t=Math.max(0,Number(elapsed)||0);let lo=0,hi=playbackSurfaceTimes.length;while(lo<hi){const mid=(lo+hi)>>1;if(playbackSurfaceTimes[mid]<=t+1e-8)lo=mid+1;else hi=mid;}
      const lower=Math.max(0,Math.min(playbackSurfaceTimes.length-1,lo-1));
      const upper=Math.max(lower,Math.min(playbackSurfaceTimes.length-1,lo));
      const t0=Number(playbackSurfaceTimes[lower])||0,t1=Number(playbackSurfaceTimes[upper])||t0;
      const blend=upper===lower||t1<=t0?0:clamp((t-t0)/(t1-t0),0,1);
      const frameKey=lower+blend;
      if(Math.abs(frameKey-lastPlaybackFrame)<.001)return true;
      const [ny,nx]=meshes.surfaceShape,frameSize=nx*ny,offset0=lower*frameSize,offset1=upper*frameSize;
      const playbackCore=window.LogoRasterPlayback;
      let scanBounds;
      if(lastPlaybackFrame<0||frameKey<lastPlaybackFrame-1e-6||!playbackSurfaceDirtyBounds||!playbackCore||!playbackCore.unionFrameDirtyBounds){
        // First render and backwards seeks must reconcile the complete surface.
        scanBounds=[0,0,nx-1,ny-1];
      }else{
        const firstChangedFrame=Math.floor(lastPlaybackFrame+1e-9)+1;
        scanBounds=playbackCore.unionFrameDirtyBounds(playbackSurfaceDirtyBounds,firstChangedFrame,upper,nx,ny);
      }
      if(!scanBounds){lastPlaybackFrame=frameKey;return true;}
      const [scanMinI,scanMinJ,scanMaxI,scanMaxJ]=scanBounds;
      const {surfaceHeights:heights,playbackPositionScratch,playbackNormalScratch,playbackColorScratch,maxDim,verticalScale,frame,stats}=meshes;
      const halfLookup=getHalfFloatLookup();
      let minI=nx,minJ=ny,maxI=-1,maxJ=-1;
      for(let j=scanMinJ;j<=scanMaxJ;j++)for(let i=scanMinI;i<=scanMaxI;i++){
        const k=j*nx+i;
        const a=halfLookup[playbackSurfaceFrames[offset0+k]],b=halfLookup[playbackSurfaceFrames[offset1+k]];
        const value=a+(b-a)*blend,nextHeight=value/maxDim*verticalScale;
        if(Math.abs(nextHeight-heights[k])<1e-9)continue;
        heights[k]=nextHeight;
        minI=Math.min(minI,i);maxI=Math.max(maxI,i);minJ=Math.min(minJ,j);maxJ=Math.max(maxJ,j);
      }
      if(maxI<0){lastPlaybackFrame=frameKey;return true;}
      // Surface normals depend on adjacent height samples, so refresh a one-cell
      // border around the changed region while leaving the rest of the mesh intact.
      const normalMinI=Math.max(0,minI-1),normalMaxI=Math.min(nx-1,maxI+1);
      const normalMinJ=Math.max(0,minJ-1),normalMaxJ=Math.min(ny-1,maxJ+1);
      const invXEdge=maxDim/frame.step,invXInner=maxDim/(2*frame.step);
      const invYEdge=invXEdge,invYInner=invXInner;
      // Keep only one CPU height value per cell. Position, color, and normal
      // rows are rebuilt into bounded scratch arrays and uploaded for dirty spans,
      // avoiding three full 3-float-per-vertex arrays for the scene lifetime.
      for(let j=minJ;j<=maxJ;j++){
        for(let chunkI=minI;chunkI<=maxI;chunkI+=8192){
          const chunkEnd=Math.min(maxI+1,chunkI+8192),count=chunkEnd-chunkI;
          for(let i=chunkI;i<chunkEnd;i++){
            const k=j*nx+i,s=(i-chunkI)*3;
            playbackPositionScratch[s]=(frame.x_min+i*frame.step-meshes.cx)/maxDim;
            playbackPositionScratch[s+1]=heights[k];
            playbackPositionScratch[s+2]=-(frame.y_min+frame.height-j*frame.step-meshes.cy)/maxDim;
            const depth=Math.max(0,-heights[k]*maxDim/verticalScale);
            const ratio=clamp(depth/Math.max(.05,-stats.minimum_z),0,1);
            if(depth<.003){playbackColorScratch[s]=.16;playbackColorScratch[s+1]=.55;playbackColorScratch[s+2]=.65;}
            else{playbackColorScratch[s]=.91-.13*ratio;playbackColorScratch[s+1]=.59-.20*ratio;playbackColorScratch[s+2]=.22+.025*ratio;}
          }
          const offset=(j*nx+chunkI)*3;
          gl.bindBuffer(gl.ARRAY_BUFFER,meshes.top.buffers[0]);
          gl.bufferSubData(gl.ARRAY_BUFFER,offset*4,playbackPositionScratch.subarray(0,count*3));
          gl.bindBuffer(gl.ARRAY_BUFFER,meshes.top.buffers[2]);
          gl.bufferSubData(gl.ARRAY_BUFFER,offset*4,playbackColorScratch.subarray(0,count*3));
        }
      }
      for(let j=normalMinJ;j<=normalMaxJ;j++){
        for(let chunkI=normalMinI;chunkI<=normalMaxI;chunkI+=8192){
          const chunkEnd=Math.min(normalMaxI+1,chunkI+8192),count=chunkEnd-chunkI;
          for(let i=chunkI;i<chunkEnd;i++){
            const k=j*nx+i,q=k*3,s=(i-chunkI)*3;
            const left=heights[j*nx+Math.max(0,i-1)],right=heights[j*nx+Math.min(nx-1,i+1)];
            const down=heights[Math.max(0,j-1)*nx+i],up=heights[Math.min(ny-1,j+1)*nx+i];
            const dx=(right-left)*(i===0||i===nx-1?invXEdge:invXInner);
            const dz=(up-down)*(j===0||j===ny-1?invYEdge:invYInner);
            let ax=-dx,ay=1,az=-dz,n=Math.hypot(ax,ay,az)||1;
            playbackNormalScratch[s]=ax/n;playbackNormalScratch[s+1]=ay/n;playbackNormalScratch[s+2]=az/n;
          }
          const offset=(j*nx+chunkI)*3;
          gl.bindBuffer(gl.ARRAY_BUFFER,meshes.top.buffers[1]);
          gl.bufferSubData(gl.ARRAY_BUFFER,offset*4,playbackNormalScratch.subarray(0,count*3));
        }
      }
      lastPlaybackFrame=frameKey;requestDraw();return true;
    }
    function activateSoftwareCanvas(){
      if(!canvas)canvas=document.getElementById('stock3dCanvas');
      if(!canvas)return false;
      let context=null;
      try{context=canvas.getContext('2d',{alpha:false});}catch(_){context=null;}
      // A canvas cannot switch from a created WebGL context to 2D. Replace the
      // element when shader creation failed, preserving its id and attributes.
      if(!context&&canvas.parentNode){
        const previous=canvas,replacement=canvas.cloneNode(false);
        replacement.width=previous.width||300;replacement.height=previous.height||150;
        previous.replaceWith(replacement);canvas=replacement;
        try{context=canvas.getContext('2d',{alpha:false});}catch(_){context=null;}
      }
      ctx=context;renderer=ctx?'canvas':'none';
      return !!ctx;
    }
    function createWebGL2Context(){
      if(gl)return true;
      if(!canvas)return false;
      // Do not request a forced high-performance adapter. Brave/ANGLE can
      // expose WebGL 2 successfully while rejecting that particular context
      // preference/attribute combination on some integrated AMD drivers.
      const attempts=[
        {alpha:false,antialias:false,depth:true,stencil:false},
        {alpha:false,antialias:true},
        {}
      ];
      for(const attributes of attempts){
        try{
          const context=canvas.getContext('webgl2',attributes);
          if(context){gl=context;lastInitError='';return true;}
        }catch(error){
          lastInitError=error&&error.message?error.message:String(error);
        }
      }
      if(!lastInitError)lastInitError='El navegador devolvió null al solicitar un contexto WebGL 2.';
      return false;
    }
    function supported(){
      if(renderer==='webgl'||renderer==='canvas')return true;
      if(!canvas)canvas=document.getElementById('stock3dCanvas');
      if(!canvas)return false;
      if(createWebGL2Context())return true;
      return activateSoftwareCanvas();
    }
    function bindCameraControls(){
      if(controlsBound||!canvas)return;
      controlsBound=true;
      canvas.addEventListener('contextmenu',e=>e.preventDefault());
      const pointerDistance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
      const pointerMidpoint=(a,b)=>({x:(a.x+b.x)*.5,y:(a.y+b.y)*.5});
      const panPixels=(dx,dy)=>{
        const k=distance*.0018;
        target[0]-=dx*k*Math.cos(yaw);target[2]+=dx*k*Math.sin(yaw);target[1]+=dy*k;
      };
      canvas.addEventListener('pointerdown',e=>{
        if(pointers.size>=2)return;
        e.preventDefault();
        try{canvas.setPointerCapture(e.pointerId);}catch(_){}
        const mode=e.pointerType==='mouse'&&(e.button===1||e.button===2||e.shiftKey)?'pan':'orbit';
        pointers.set(e.pointerId,{x:e.clientX,y:e.clientY,mode});
        if(pointers.size===2){
          const [a,b]=[...pointers.values()];
          pinch={distance:Math.max(1,pointerDistance(a,b)),midpoint:pointerMidpoint(a,b)};
        }
      });
      canvas.addEventListener('pointermove',e=>{
        const point=pointers.get(e.pointerId);if(!point)return;
        const dx=e.clientX-point.x,dy=e.clientY-point.y;point.x=e.clientX;point.y=e.clientY;
        if(pointers.size===2){
          const [a,b]=[...pointers.values()],nextDistance=Math.max(1,pointerDistance(a,b)),midpoint=pointerMidpoint(a,b);
          if(pinch){
            panPixels(midpoint.x-pinch.midpoint.x,midpoint.y-pinch.midpoint.y);
            distance=clamp(distance*pinch.distance/nextDistance,.75,12);
          }
          pinch={distance:nextDistance,midpoint};requestDraw();return;
        }
        if(point.mode==='pan')panPixels(dx,dy);
        else{const orbit=window.LogoRasterOrbit?window.LogoRasterOrbit(yaw,pitch,dx,dy):{yaw:yaw+dx*.009,pitch:clamp(pitch+dy*.008,.18,1.42)};yaw=orbit.yaw;pitch=orbit.pitch;}
        requestDraw();
      });
      const end=e=>{pointers.delete(e.pointerId);if(pointers.size<2)pinch=null;};
      canvas.addEventListener('pointerup',end);canvas.addEventListener('pointercancel',end);canvas.addEventListener('lostpointercapture',end);
      canvas.addEventListener('wheel',e=>{e.preventDefault();distance=clamp(distance*Math.exp(e.deltaY*.0012),.55,18);requestDraw();},{passive:false});
      canvas.addEventListener('dblclick',resetCamera);
      if(typeof ResizeObserver!=='undefined')resizeObserver=new ResizeObserver(requestDraw);
      if(resizeObserver)resizeObserver.observe(canvas);
    }
    function init(targetCanvas){
      canvas=targetCanvas||canvas||document.getElementById('stock3dCanvas');
      if(!canvas)return false;
      if(!gl&&!ctx)supported();
      if(gl&&!program){
        try{
          program=makeProgram();gl.useProgram(program);
          uniforms={vp:gl.getUniformLocation(program,'uViewProjection'),offset:gl.getUniformLocation(program,'uOffset'),alpha:gl.getUniformLocation(program,'uAlpha')};
          renderer='webgl';
        }catch(e){
          lastInitError='Error inicializando shaders WebGL 2: '+(e&&e.message?e.message:String(e));
          console.error('Stock3D WebGL 2; se probará Canvas 2D interactivo:',e);
          gl=null;program=null;uniforms=null;
          activateSoftwareCanvas();
        }
      }
      if(!gl&&!ctx)activateSoftwareCanvas();
      if(renderer==='none')return false;
      bindCameraControls();
      if(renderer==='webgl')gl.useProgram(program);
      return true;
    }
    function resetCamera(){
      yaw=.78;pitch=.58;distance=baseDistance;
      if(meshes)target=[0,-(meshes.stats.stock_thickness/meshes.maxDim*meshes.verticalScale)*.34,0];
      requestDraw();
    }
    function zoomBy(factor){
      distance=clamp(distance*Number(factor||1),.75,12);requestDraw();
      return getZoomPercent();
    }
    function setZoomPercent(percent){
      const value=clamp(Number(percent)||100,50,300);
      distance=clamp(baseDistance*100/value,.75,12);requestDraw();
      return getZoomPercent();
    }
    function getZoomPercent(){return Math.round(baseDistance/distance*100);}
    function rendererName(){return renderer==='webgl'?'WebGL 2':renderer==='canvas'?'Canvas 2D interactivo':'No disponible';}
    function diagnostics(){return lastInitError|| (renderer==='none'?'No se pudo crear un contexto gráfico 2D ni WebGL 2.':'');}
    function setViewPreset(preset){
      if(preset==='top'){yaw=0;pitch=1.46;}
      else if(preset==='front'){yaw=0;pitch=0.08;}
      else if(preset==='side'){yaw=1.57;pitch=0.08;}
      else{resetCamera();return;}
      requestDraw();
    }
    function load(data){
      // Invalidate any asynchronous playback decode belonging to the previous NC.
      playbackLoadToken++;
      playbackSurfaceFrames=null;playbackSurfaceTimes=null;playbackSurfaceDirtyBounds=null;lastPlaybackFrame=-1;
      if(!canvas)canvas=document.getElementById('stock3dCanvas');
      // supported() may already have selected Canvas 2D; init still needs to bind pointer controls.
      if(!controlsBound&&!init(canvas))return false;
      try{
        const nextMeshes=renderer==='webgl'?buildStock(data):buildSoftwareStock(data);
        disposeMeshes(meshes);
        meshes=nextMeshes;
        softwareProjectionCache=null;
        target=[0,-(meshes.stats.stock_thickness/meshes.maxDim*meshes.verticalScale)*.34,0];
        yaw=.78;pitch=.58;baseDistance=2.05;distance=baseDistance;
        const meta=data.tool_position||[0,0,0];updateTool(meta);requestDraw();return true;
      }catch(e){
        lastInitError='Error construyendo la malla 3D: '+(e&&e.message?e.message:String(e));
        // buildStock() already releases every partially allocated GPU mesh.
        // Keep the previous scene and its CPU/GPU handles alive: dropping the
        // reference here would leak those allocations and blank a valid view.
        console.error('Stock3D:',e);return false;
      }
    }
    function clear(){
      // Cancel pending playback-frame decoding and release both GPU and CPU stock data.
      playbackLoadToken++;
      playbackSurfaceFrames=null;playbackSurfaceTimes=null;playbackSurfaceDirtyBounds=null;lastPlaybackFrame=-1;
      disposeMeshes(meshes);
      meshes=null;
      softwareProjectionCache=null;
      if(renderer==='webgl'&&gl){
        gl.bindVertexArray(null);
        gl.clearColor(0,0,0,0);
        gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
      }else if(renderer==='canvas'&&ctx&&canvas){
        ctx.clearRect(0,0,canvas.width,canvas.height);
      }
    }
    function resize(){requestDraw();}
    function setShowTool(value){showTool=!!value;requestDraw();}
    return {init,load,clear,resize,resetCamera,setViewPreset,setShowTool,updateTool,loadPlaybackFrames,updatePlayback,supported,zoomBy,setZoomPercent,getZoomPercent,rendererName,diagnostics};
  })();
  window.Stock3D=Stock3D;
  window.LogoRasterOrbit=window.LogoRasterOrbit||((yaw,pitch,dx,dy)=>({yaw:yaw+dx*.009,pitch:Math.max(.18,Math.min(1.42,pitch+dy*.008))}));
})();
