/* Lightweight local WebGL2 height-field viewer for LogoRaster Web.
 * No external CDN or package is required. Geometry is built from the same
 * 2.5D stock surface returned by the V8.6 engine. */
(() => {
  'use strict';
  const Stock3D = (() => {
    let canvas = null, gl = null, program = null, meshes = null;
    let width = 1, height = 1, dpr = 1, raf = 0;
    let yaw = 0.78, pitch = 0.58, distance = 2.65;
    let target = [0, -0.05, 0], verticalScale = 4.0, modelScale = 1;
    let toolOffset = [0, 0, 0], showTool = true, pointers = new Map(), pinch = null;
    let uniforms = null;
    const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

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
      const vao=gl.createVertexArray();gl.bindVertexArray(vao);
      const buffers=[];
      function attr(name,data,size){const b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,data,gl.STATIC_DRAW);const loc=gl.getAttribLocation(program,name);gl.enableVertexAttribArray(loc);gl.vertexAttribPointer(loc,size,gl.FLOAT,false,0,0);buffers.push(b);}
      attr('aPosition',positions instanceof Float32Array?positions:new Float32Array(positions),3);attr('aNormal',normals instanceof Float32Array?normals:new Float32Array(normals),3);attr('aColor',colors instanceof Float32Array?colors:new Float32Array(colors),3);
      let ib=null,count=positions.length/3;
      if(indices&&indices.length){ib=gl.createBuffer();gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,indices instanceof Uint32Array?indices:new Uint32Array(indices),gl.STATIC_DRAW);count=indices.length;}
      gl.bindVertexArray(null);return {vao,buffers,ib,count,mode:mode||gl.TRIANGLES,indexed:!!ib};
    }
    function pushTri(pos,norm,col,a,b,c,n,color){for(const v of [a,b,c]){pos.push(v[0],v[1],v[2]);norm.push(n[0],n[1],n[2]);col.push(color[0],color[1],color[2]);}}
    function buildStock(data){
      const [ny,nx]=data.heightfield_shape, frame=data.heightfield_frame, stats=data.stats;
      const raw=atob(data.heightfield), bytes=new Uint8Array(raw.length);for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);
      const hmap=new Float32Array(bytes.buffer,bytes.byteOffset,Math.floor(bytes.byteLength/4));
      if(hmap.length!==nx*ny)throw new Error('La malla de alturas tiene dimensiones incoherentes.');
      const maxDim=Math.max(frame.width,frame.height,stats.stock_thickness,1);modelScale=maxDim;
      verticalScale=4.5;
      const cx=frame.x_min+frame.width/2,cy=frame.y_min+frame.height/2;
      const pos=new Float32Array(nx*ny*3),norm=new Float32Array(nx*ny*3),col=new Float32Array(nx*ny*3),idx=new Uint32Array((ny-1)*(nx-1)*6);let vtx=0,ix=0;
      const heights=new Float32Array(hmap.length), xvals=new Float32Array(nx), zvals=new Float32Array(ny);
      for(let i=0;i<nx;i++)xvals[i]=(frame.x_min+i*frame.step-cx)/maxDim;
      for(let j=0;j<ny;j++)zvals[j]=(frame.y_min+j*frame.step-cy)/maxDim;
      for(let j=0;j<ny;j++)for(let i=0;i<nx;i++)heights[j*nx+i]=hmap[j*nx+i]/maxDim*verticalScale;
      for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){
        const k=j*nx+i, left=heights[j*nx+Math.max(0,i-1)],right=heights[j*nx+Math.min(nx-1,i+1)];
        const down=heights[Math.max(0,j-1)*nx+i],up=heights[Math.min(ny-1,j+1)*nx+i];
        const dx=(right-left)/(Math.max(1,Math.min(nx-1,i+1)-Math.max(0,i-1))*frame.step/maxDim);
        const dz=(up-down)/(Math.max(1,Math.min(ny-1,j+1)-Math.max(0,j-1))*frame.step/maxDim);
        let nxn=-dx,nyn=1,nzn=-dz,nn=Math.hypot(nxn,nyn,nzn)||1;nxn/=nn;nyn/=nn;nzn/=nn;
        const depth=Math.max(0,-hmap[k]),ratio=clamp(depth/Math.max(0.05,-stats.minimum_z),0,1);
        let r,g,b;
        if(depth<0.003){r=.16;g=.55;b=.65;}
        else {r=.91-.13*ratio;g=.59-.20*ratio;b=.22+.025*ratio;}
        const q=k*3;pos[q]=xvals[i];pos[q+1]=heights[k];pos[q+2]=zvals[j];norm[q]=nxn;norm[q+1]=nyn;norm[q+2]=nzn;col[q]=r;col[q+1]=g;col[q+2]=b;vtx++;
      }
      for(let j=0;j<ny-1;j++)for(let i=0;i<nx-1;i++){
        const a=j*nx+i,b=a+1,c=a+nx,d=c+1;idx[ix++]=a;idx[ix++]=c;idx[ix++]=b;idx[ix++]=b;idx[ix++]=c;idx[ix++]=d;
      }
      const top=makeMesh(pos,norm,col,idx);
      // Four stock walls and the underside make the raw blank visibly solid.
      const sideP=[],sideN=[],sideC=[];const bottom=-stats.stock_thickness/maxDim*verticalScale;
      const sideColor=[.12,.28,.39];
      function quad(a,b,c,d,n){pushTri(sideP,sideN,sideC,a,b,c,n,sideColor);pushTri(sideP,sideN,sideC,a,c,d,n,sideColor);}
      for(let i=0;i<nx-1;i++){
        const x0=xvals[i],x1=xvals[i+1],z0=zvals[0],z1=zvals[ny-1];
        quad([x0,heights[i],z0],[x1,heights[i+1],z0],[x1,bottom,z0],[x0,bottom,z0],[0,0,-1]);
        const k0=(ny-1)*nx+i,k1=k0+1;
        quad([x0,heights[k0],z1],[x0,bottom,z1],[x1,bottom,z1],[x1,heights[k1],z1],[0,0,1]);
      }
      for(let j=0;j<ny-1;j++){
        const z0=zvals[j],z1=zvals[j+1],k0=j*nx,k1=(j+1)*nx;
        quad([xvals[0],heights[k0],z0],[xvals[0],bottom,z0],[xvals[0],bottom,z1],[xvals[0],heights[k1],z1],[-1,0,0]);
        const r0=j*nx+nx-1,r1=(j+1)*nx+nx-1;
        quad([xvals[nx-1],heights[r0],z0],[xvals[nx-1],heights[r1],z1],[xvals[nx-1],bottom,z1],[xvals[nx-1],bottom,z0],[1,0,0]);
      }
      // dark bottom plate
      quad([xvals[0],bottom,zvals[0]],[xvals[nx-1],bottom,zvals[0]],[xvals[nx-1],bottom,zvals[ny-1]],[xvals[0],bottom,zvals[ny-1]],[0,-1,0]);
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
      let cutterHeight=cutLength,maxRadius=radius;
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
        const radiusTop=diameter*.5/maxDim,radiusTip=tip*.5/maxDim;
        const coneMm=Math.max(.2,Math.min(cutLength,(diameter-tip)/(2*Math.tan(angle/2))));
        const coneH=coneMm/maxDim*verticalScale;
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
      const gridP=[],gridN=[],gridC=[],halfX=frame.width/(2*maxDim),halfZ=frame.height/(2*maxDim);
      for(let i=0;i<=10;i++){
        const u=-1+i*.2,x=u*halfX,z=u*halfZ;gridP.push(x,bottom-.002,-halfZ,x,bottom-.002,halfZ,-halfX,bottom-.002,z,halfX,bottom-.002,z);
        for(let q=0;q<4;q++){gridN.push(0,1,0);gridC.push(.16,.27,.34);}
      }
      const grid=makeMesh(gridP,gridN,gridC,null,gl.LINES);
      return {top,sides,toolMesh,grid,frame,stats,cx,cy,maxDim,verticalScale,coneH,radiusTop,toolPosition:data.tool_position,depthSign:frame.depth_sign||-1};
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
    function drawMesh(mesh,offset=[0,0,0],alpha=1){if(!mesh)return;gl.bindVertexArray(mesh.vao);gl.uniform3fv(uniforms.offset,offset);gl.uniform1f(uniforms.alpha,alpha);if(mesh.indexed)gl.drawElements(mesh.mode,mesh.count,gl.UNSIGNED_INT,0);else gl.drawArrays(mesh.mode,0,mesh.count);}
    function render(){
      raf=0;if(!gl||!meshes)return;const rect=canvas.getBoundingClientRect();const nd=Math.min(2,window.devicePixelRatio||1),w=Math.max(1,Math.round(rect.width*nd)),h=Math.max(1,Math.round(rect.height*nd));
      if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;width=w;height=h;gl.viewport(0,0,w,h);}else{width=w;height=h;}
      gl.enable(gl.DEPTH_TEST);gl.enable(gl.CULL_FACE);gl.cullFace(gl.BACK);gl.clearColor(.025,.055,.085,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
      gl.useProgram(program);gl.uniformMatrix4fv(uniforms.vp,false,cameraMatrix());gl.uniform3fv(uniforms.offset,[0,0,0]);
      drawMesh(meshes.grid,[0,0,0],.55);drawMesh(meshes.sides);drawMesh(meshes.top);
      if(showTool&&meshes.toolMesh){gl.disable(gl.CULL_FACE);drawMesh(meshes.toolMesh,toolOffset,.95);gl.enable(gl.CULL_FACE);}
      gl.bindVertexArray(null);
    }
    function requestDraw(){if(!raf)raf=requestAnimationFrame(render);}
    function updateTool(position){if(!meshes||!position)return;const f=meshes.frame,d=meshes.maxDim,depth=Math.max(0,(meshes.depthSign||-1)*Number(position[2]||0));toolOffset=[(Number(position[0])-meshes.cx)/d,-depth/d*meshes.verticalScale,(Number(position[1])-meshes.cy)/d];requestDraw();}
    function supported(){
      if(gl)return true;
      if(!canvas)canvas=document.getElementById('stock3dCanvas');
      if(!canvas)return false;
      try{gl=canvas.getContext('webgl2',{antialias:true,alpha:false,powerPreference:'high-performance'});}catch(e){gl=null;}
      return !!gl;
    }
    function init(targetCanvas){
      canvas=targetCanvas;if(!gl) supported();
      if(!gl)return false;
      try{program=makeProgram();gl.useProgram(program);uniforms={vp:gl.getUniformLocation(program,'uViewProjection'),offset:gl.getUniformLocation(program,'uOffset'),alpha:gl.getUniformLocation(program,'uAlpha')};}
      catch(e){gl=null;return false;}
      canvas.addEventListener('contextmenu',e=>e.preventDefault());
      const pointerDistance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
      const pointerMidpoint=(a,b)=>({x:(a.x+b.x)*.5,y:(a.y+b.y)*.5});
      const panPixels=(dx,dy)=>{
        const k=distance*.0018;
        target[0]-=dx*k*Math.cos(yaw);target[2]+=dx*k*Math.sin(yaw);target[1]+=dy*k;
      };
      canvas.addEventListener('pointerdown',e=>{
        if(pointers.size>=2)return;
        e.preventDefault();canvas.setPointerCapture(e.pointerId);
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
        else{yaw+=dx*.008;pitch=clamp(pitch+dy*.006,-.05,1.48);}
        requestDraw();
      });
      const end=e=>{pointers.delete(e.pointerId);if(pointers.size<2)pinch=null;};
      canvas.addEventListener('pointerup',end);canvas.addEventListener('pointercancel',end);canvas.addEventListener('lostpointercapture',end);
      canvas.addEventListener('wheel',e=>{e.preventDefault();distance=clamp(distance*Math.exp(e.deltaY*.0012),.75,12);requestDraw();},{passive:false});
      canvas.addEventListener('dblclick',resetCamera);
      if(typeof ResizeObserver!=='undefined')new ResizeObserver(requestDraw).observe(canvas);
      return true;
    }
    function resetCamera(){yaw=.78;pitch=.58;distance=2.65;if(meshes)target=[0,-(meshes.stats.stock_thickness/meshes.maxDim*meshes.verticalScale)*.34,0];requestDraw();}
    function setViewPreset(preset){
      if(preset==='top'){yaw=0;pitch=1.46;}
      else if(preset==='front'){yaw=0;pitch=0.08;}
      else if(preset==='side'){yaw=1.57;pitch=0.08;}
      else{resetCamera();return;}
      requestDraw();
    }
    function load(data){
      if(!canvas)canvas=document.getElementById('stock3dCanvas');if(!gl&&!init(canvas))return false;
      try{meshes=buildStock(data);target=[0,-(meshes.stats.stock_thickness/meshes.maxDim*meshes.verticalScale)*.34,0];yaw=.78;pitch=.58;distance=2.65;
        const meta=data.tool_position||[0,0,0];updateTool(meta);requestDraw();return true;
      }catch(e){console.error('Stock3D:',e);meshes=null;return false;}
    }
    function resize(){requestDraw();}
    function setShowTool(value){showTool=!!value;requestDraw();}
    return {init,load,resize,resetCamera,setViewPreset,setShowTool,updateTool,supported};
  })();
  window.Stock3D=Stock3D;
})();
