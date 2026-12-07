/* AAE FX. Materials are lit height fields baked in WebGL. Glaze is a live signed-distance liquid. Crumbs have depth and settle on type. No dependencies. */
(function () {
'use strict';
const VS = 'attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}';
const NOISE = `
float hash(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
vec2 hash2(vec2 p){float n=hash(p);return vec2(n,hash(p+n*37.7+17.1));}
float noise(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(hash(i),hash(i+vec2(1.,0.)),f.x),mix(hash(i+vec2(0.,1.)),hash(i+vec2(1.,1.)),f.x),f.y);}
float fbm(vec2 p){float a=.5,s=0.;for(int i=0;i<5;i++){s+=a*noise(p);p=p*2.03+vec2(17.3,9.1);a*=.5;}return s;}`;

/* ---------- baked materials ---------- */
const BAKE_FS = `precision highp float;
uniform vec2 uRes;uniform vec3 uCol;uniform float uSeed,uKind;uniform vec4 uP;
float gId,gLay,gDome,gAux;` + NOISE + `
float qn(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*f*(f*(f*6.-15.)+10.);return mix(mix(hash(i),hash(i+vec2(1.,0.)),f.x),mix(hash(i+vec2(0.,1.)),hash(i+vec2(1.,1.)),f.x),f.y);}
float sfbm(vec2 p){return qn(p)*.6+qn(p*2.1+7.3)*.28+qn(p*4.3+3.1)*.12;}
float cells(vec2 p,float sc,float seed,int shape,out float id){
  vec2 g=p*sc,ic=floor(g),f=fract(g);float best=0.;id=0.;
  for(int y=-1;y<=1;y++)for(int x=-1;x<=1;x++){
    vec2 o=vec2(float(x),float(y));vec2 hh=hash2(ic+o+seed);
    vec2 r=f-o-.5-(hh-.5)*.8;
    float a=hash(ic+o+seed+5.7)*6.2832,c=cos(a),s=sin(a);vec2 q=vec2(c*r.x+s*r.y,-s*r.x+c*r.y);
    float sz=.75+.5*hash(ic+o+seed+9.1),d;
    if(shape==0)d=length(q*vec2(1.,1.2))/(.52*sz);
    else if(shape==1){q.y*=1.+.6*q.x/(.62*sz);d=length(q/vec2(.62,.32))/sz;}
    else if(shape==2){float hl=.42*sz;q.x-=clamp(q.x,-hl,hl);d=length(q*vec2(1.,.8))/(.12+.06*hh.y);}
    else d=length(q/vec2(.62,.46))/sz;
    float dome=sqrt(max(0.,1.-d*d));
    if(dome>best){best=dome;id=hash(ic+o+seed+2.3);}
  }
  return best;
}
float hPaste(vec2 p){
  vec2 w=vec2(sfbm(p*1.1+uSeed),sfbm(p*1.1+uSeed+31.7))-.5;
  vec2 q=p-uP.zw+w*.5;
  float r=length(q),a=atan(q.y,q.x);
  float s=sin(r*uP.y-a+(sfbm(p*1.7+uSeed*1.7)-.5)*4.);
  gAux=.5+.5*s;gDome=0.;gId=0.;
  float h=s*.011+sfbm(p*1.05+uSeed*2.)*.07;
  if(uP.x>.5&&uP.x<1.5){float id;float d=cells(p,max(50.,uRes.y/11.),uSeed+3.,0,id);if(id>(uRes.y>900.?.945:.88)&&d>0.){h+=d*.0012;gDome=d;}}
  else if(uP.x>1.5){float id;float d=cells(p+(vec2(qn(p*9.),qn(p*9.+5.))-.5)*.05,12.,uSeed+7.,3,id);if(id>.62&&d>0.){h+=smoothstep(0.,.8,d)*.0025;gDome=smoothstep(0.,.6,d);gId=id;}}
  return h;
}
float hGlaze(vec2 p){
  float big=sfbm(p*vec2(.6,.95)+uSeed);
  float r=length(p-uP.zw);
  float rip=sin(r*9.-sfbm(p+uSeed)*3.)*.0035*smoothstep(1.3,.1,r);
  gAux=1.;gDome=0.;
  return big*.22+rip;
}
float hPowder(vec2 p){
  float d=fbm(p*1.45+uSeed);
  float h=d*.12;
  float id;float c=cells(p+(fbm(p*3.+uSeed)-.5)*.06,26.,uSeed+11.,3,id);
  float lump=(id>.9&&c>0.)?smoothstep(0.,.8,c)*.005*uP.y:0.;
  h+=lump;
  if(uP.x>.5){float gd=abs(length(p-uP.zw)-.62);h-=smoothstep(.07,0.,gd)*.03;h+=smoothstep(.15,.07,gd)*smoothstep(.035,.07,gd)*.009;}
  gAux=d;gDome=lump>0.?c:0.;
  return h;
}
float hSeeds(vec2 p,float sc,int shape,float th){
  float best=-1.;gDome=0.;gId=0.;gLay=0.;
  for(int L=0;L<3;L++){float fl=float(L);float id;float d=cells(p+fl*vec2(3.7,6.1)/sc,sc,uSeed+fl*13.3,shape,id);
    if(d>0.){float h=fl*th*.6+d*th;if(h>best){best=h;gDome=d;gId=id;gLay=fl;}}}
  if(best<0.)return -th*.4;
  if(shape==3){float w=abs(noise(p*sc*vec2(7.,3.)+gId*31.)-.5)*2.;best-=th*.26*(1.-w)*gDome;}
  return best;
}
float H(vec2 p){
  if(uKind<.5)return hPaste(p);
  if(uKind<1.5)return hGlaze(p);
  if(uKind<2.5)return hPowder(p);
  if(uKind<3.5)return hSeeds(p,56.,0,.42/56.);
  if(uKind<4.5)return hSeeds(p,19.,1,.2/19.);
  if(uKind<5.5)return hSeeds(p,13.,2,.07/13.);
  return hSeeds(p,6.5,3,.3/6.5);
}
void main(){
  vec2 p=gl_FragCoord.xy/uRes.y;float e=1.3/uRes.y;
  float hx=H(p+vec2(e,0.)),hy=H(p+vec2(0.,e)),h=H(p);
  vec2 g=clamp(vec2(hx-h,hy-h)/e,-4.,4.);
  vec3 Lk=normalize(vec3(-.5,.6,.62)),V=vec3(0.,0.,1.),c;
  float lumc=dot(uCol,vec3(.3,.59,.11));
  if(uKind<1.5){
    bool glz=uKind>.5;
    vec3 N=normalize(vec3(-g*(glz?1.:1.15),1.));
    vec3 R=vec3(2.*N.z*N.x,2.*N.z*N.y,2.*N.z*N.z-1.);
    float diff=max(dot(N,Lk),0.)/Lk.z;
    float spec=pow(max(dot(N,normalize(Lk+V)),0.),220.);
    float fill=smoothstep(.93,.99,dot(R,normalize(vec3(.33,-.22,.918))));
    float k=mix(1.,.6,lumc);
    if(!glz){
      vec3 alb=uCol*(.9+.16*sfbm(p*2.6+uSeed*3.))*mix(.86,1.05,gAux);
      if(uP.x>.5&&uP.x<1.5)alb=mix(alb,vec3(.76,.52,.36),smoothstep(.1,.7,gDome)*.5);
      else if(uP.x>1.5)alb=mix(alb,uCol*1.16+.05,gDome*(.2+.2*gId));
      c=alb*(.5+.5*diff);
      float d0=dot(R,normalize(vec3(-.232,.292,.927)));
      float key=smoothstep(.9815,.9955,d0);
      c+=uCol*.2*smoothstep(1.,1.5,diff);
      c+=(key*.62+fill*.2+spec*.3+smoothstep(.93,.9815,d0)*.06)*k+vec3(.1,.07,.05)*smoothstep(.88,.9815,d0)*(1.-lumc)*(1.-lumc);
    }else{
      vec3 alb=uCol*(.95+.08*sfbm(p*2.+uSeed));
      c=alb*(mix(.55,.72,lumc)+mix(.45,.28,lumc)*diff);
      float d0=dot(R,normalize(vec3(-.171,.215,.961)));
      float key=smoothstep(.9888,.9982,d0);
      c+=(key*.75+fill*.16+spec*.2)*k+vec3(.07,.05,.035)*smoothstep(.95,.9888,d0)*(1.-lumc);
      c-=lumc*.1*smoothstep(.985,.94,d0)*smoothstep(.2,.9,sfbm(p*1.3+uSeed+9.));
    }
  }else if(uKind<2.5){
    vec2 px=floor(gl_FragCoord.xy/(1.+uP.y*.5));
    vec2 jit=hash2(px+uSeed)-.5;
    vec3 N=normalize(vec3(-g+jit*.6,1.));
    vec3 L=normalize(vec3(-.62,.52,.5));
    float diff=max(dot(N,L),0.)/L.z;
    vec3 alb=uCol*(.8+.4*hash(px*1.7+3.))*mix(.84,1.08,gAux);
    float sp=hash(floor(gl_FragCoord.xy/2.3)+uSeed*3.);
    alb*=sp>.988?1.55:(sp<.02?.58:1.);
    c=alb*(.3+.74*min(diff,1.9));
  }else{
    vec3 N=normalize(vec3(-g,1.));
    float diff=max(dot(N,Lk),0.)/Lk.z;
    float spec=pow(max(dot(N,normalize(Lk+V)),0.),38.);
    float cover=smoothstep(0.,.42,gDome);
    if(uKind<3.5){c=mix(uCol*.6,uCol*1.6+vec3(.02,.03,.06),gId*gId)*(.34+.66*diff)+spec*.34;c*=(.3+.7*cover)*mix(.5,1.,gLay*.5);if(gDome<=0.)c=uCol*.28;}
    else if(uKind<4.5){c=mix(uCol*.98,vec3(.97,.9,.76),.2+.7*gId)*(.4+.6*diff)+spec*.14;c*=(.4+.6*cover)*mix(.6,1.,gLay*.5);if(gDome<=0.)c=uCol*.36;}
    else if(uKind<5.5){c=mix(uCol*.92,vec3(1.,.99,.96),.3+.7*gId)*(.62+.38*diff)+spec*.05;c*=(.7+.3*cover)*mix(.84,1.,gLay*.5);if(gDome<=0.)c=uCol*.74;}
    else{c=mix(uCol*.5,uCol*1.15+vec3(.05,.02,0.),gId)*(.36+.64*diff)+spec*.42;c*=(.34+.66*cover)*mix(.55,1.,gLay*.5);if(gDome<=0.)c=uCol*.25;}
  }
  vec2 uv=gl_FragCoord.xy/uRes-.5;
  c*=1.-.22*dot(uv,uv)*2.;
  gl_FragColor=vec4(clamp(c,0.,1.),1.);
}`;

/* ---------- live liquid ---------- */
const LIQ_FS = `precision highp float;
uniform vec2 uRes,uMouse;uniform float uDpr,uTime,uEdge,uBody;uniform int uN;
uniform vec4 uDrip[24];uniform vec3 uDrop[10];uniform vec4 uBand[3];uniform vec3 uCol[3];uniform vec3 uMat[3];
const float RR=11.;` + NOISE + `
float smin(float a,float b,float k){float h=clamp(.5+.5*(b-a)/k,0.,1.);return mix(b,a,h)-k*h*(1.-h);}
float caps(vec2 p,float r1,float r2,float h){p.x=abs(p.x);float b=(r1-r2)/h;float a=sqrt(1.-b*b);float k=dot(p,vec2(-b,a));if(k<0.)return length(p)-r1;if(k>a*h)return length(p-vec2(0.,h))-r2;return dot(p,vec2(a,b))-r1;}
float sdf(vec2 p){
  float d=1e4;
  if(uBody>.5)for(int b=0;b<3;b++){vec4 B=uBand[b];if(B.y>B.x){float wv=noise(vec2(p.x*.021,B.x*.37))*8.;vec2 q=abs(p-vec2((B.x+B.y)*.5,-400.+wv))-vec2((B.y-B.x)*.5,400.);d=min(d,length(max(q,0.))+min(max(q.x,q.y),0.));}}
  float dd=1e4;
  for(int i=0;i<24;i++){if(i>=uN)break;vec4 D=uDrip[i];if(abs(p.x-D.x)<70.)dd=smin(dd,caps(p-vec2(D.x,-8.),D.z,D.w,D.y+8.),5.);}
  for(int i=0;i<10;i++){vec3 O=uDrop[i];if(O.z>0.&&abs(p.x-O.x)<60.)dd=smin(dd,length(p-O.xy)-O.z,10.);}
  return smin(d,dd,13.);
}
float hgt(float d,vec2 p){
  float t=clamp(-d/RR,0.,1.);
  float h=RR*sqrt(1.-(1.-t)*(1.-t));
  h+=t*((noise(vec2(p.x*.085,p.y*.03-uTime*.22))-.5)*2.4+(noise(p*.03+uTime*.04)-.5)*2.6);
  return h;
}
void main(){
  vec2 p=vec2(gl_FragCoord.x,uRes.y-gl_FragCoord.y)/uDpr;p.y-=uEdge;
  float d=sdf(p);
  float h=hgt(d,p),hx=hgt(sdf(p+vec2(1.,0.)),p+vec2(1.,0.)),hy=hgt(sdf(p+vec2(0.,1.)),p+vec2(0.,1.));
  vec3 N=normalize(vec3(-(hx-h),-(hy-h),1.));
  vec3 col=uCol[0],mat=uMat[0];
  if(p.x>=uBand[1].x-34.&&p.x<=uBand[1].y+34.&&uBand[1].y>uBand[1].x){col=uCol[1];mat=uMat[1];}
  if(p.x>=uBand[2].x-34.&&p.x<=uBand[2].y+34.&&uBand[2].y>uBand[2].x){col=uCol[2];mat=uMat[2];}
  vec2 mo=clamp((uMouse-p)/900.,-.25,.25);
  vec3 L=normalize(vec3(-.45+mo.x,-.6+mo.y,.66)),V=vec3(0.,0.,1.);
  float nl=max(dot(N,L),0.);
  vec3 c=col*(1.+.6*(nl-L.z));
  float thin=1.-smoothstep(0.,RR*1.25,-d);
  c=mix(c,col*1.45+vec3(.07,.03,.03),thin*mat.y*.75);
  c*=mix(1.,.5,pow(1.-N.z,2.5)*mat.z*smoothstep(-.2,.6,N.x+N.y));
  vec3 R=vec3(2.*N.z*N.x,2.*N.z*N.y,2.*N.z*N.z-1.);
  float key=smoothstep(.8,.96,dot(R,normalize(vec3(-.5+mo.x*1.4,-.58+mo.y*1.4,.64))));
  float strip=smoothstep(.06,0.,abs(R.x-.52))*smoothstep(.5,-.3,R.y)*smoothstep(-.98,-.4,R.y);
  float spec=pow(max(dot(N,normalize(L+V)),0.),150.);
  c+=(key*.5+strip*.3+spec*.75)*mat.x;
  float aa=clamp(.5-d*uDpr,0.,1.);
  float ds=sdf(p-vec2(7.,12.));
  float sh=(1.-smoothstep(-3.,17.,ds))*.2*step(-3.,p.y);
  float fade=smoothstep(-27.,-7.,p.y);
  gl_FragColor=vec4(c*aa,aa+(1.-aa)*sh)*fade;
}`;

function mkGL(canvas, fs, opts) {
  let gl = null;
  try { gl = canvas.getContext('webgl', Object.assign({ antialias: false }, opts)); } catch (e) { gl = null; }
  if (!gl) return null;
  const sh = (t, s) => { const o = gl.createShader(t); gl.shaderSource(o, s); gl.compileShader(o); if (!gl.getShaderParameter(o, gl.COMPILE_STATUS)) { console.error('AAEFX shader: ' + gl.getShaderInfoLog(o)); return null; } return o; };
  const v = sh(gl.VERTEX_SHADER, VS), f = sh(gl.FRAGMENT_SHADER, fs);
  if (!v || !f) return null;
  const pr = gl.createProgram(); gl.attachShader(pr, v); gl.attachShader(pr, f); gl.linkProgram(pr);
  if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) { console.error('AAEFX link: ' + gl.getProgramInfoLog(pr)); return null; }
  gl.useProgram(pr);
  const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(pr, 'a'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const U = {};
  return { gl, u: (n) => (n in U ? U[n] : (U[n] = gl.getUniformLocation(pr, n))) };
}
/* the brightness of the pixel at p of RGBA data, 0-255 */
const lum = (a, p) => (a[p] * 77 + a[p + 1] * 150 + a[p + 2] * 29) >> 8;
const rng = (a) => () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
const rgb = (h) => { const n = parseInt(h.slice(1), 16); return [n >> 16, n >> 8 & 255, n & 255]; };
const mix = (h, amt) => { const c = rgb(h), t = amt < 0 ? 0 : 255, a = Math.abs(amt); return c.map((v) => Math.round(v + (t - v) * a)); };
const css = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
const rgb01 = (h) => { const c = rgb(h); return { r: c[0] / 255, g: c[1] / 255, b: c[2] / 255 }; };

const KIND = { paste: 0, jam: 0, glaze: 1, powder: 2, poppy: 3, sesame: 4, flakes: 5, raisin: 6 };
let baker = null, bakerFail = false;
/* bake({mat,hex,w,h,seed,extra,coarse}) -> blob URL, or null when WebGL is not there */
function bake(o) {
  if (bakerFail) return null;
  if (!baker) { const c = document.createElement('canvas'); const g = mkGL(c, BAKE_FS, { preserveDrawingBuffer: true, alpha: false }); if (!g) { bakerFail = true; return null; } baker = { c, g }; }
  const { c, g } = baker, gl = g.gl, k = KIND[o.mat] || 0, R = rng(o.seed * 7 + 1), asp = o.w / o.h;
  c.width = o.w; c.height = o.h; gl.viewport(0, 0, o.w, o.h);
  let cx = R() * asp, cy = R(), px = 0, py = 26;
  if (k === 0) { const inside = R() < .45; cx = inside ? (.2 + R() * .6) * asp : (R() < .5 ? -.35 - R() * .5 : asp + .35 + R() * .5); cy = inside ? .2 + R() * .6 : -.3 + R() * 1.6; px = o.extra === 'pieces' ? 2 : o.mat === 'jam' ? 1 : 0; py = (inside ? 15 : 10) + R() * 4; }
  else if (k === 2) { const an = R() * 6.283, ax = (.2 + R() * .6) * asp, ay = .2 + R() * .6; cx = ax + Math.cos(an) * .62; cy = ay + Math.sin(an) * .62; px = o.groove === false ? 0 : 1; py = o.coarse || 1; }
  const col = rgb(o.hex);
  gl.uniform2f(g.u('uRes'), o.w, o.h); gl.uniform3f(g.u('uCol'), col[0] / 255, col[1] / 255, col[2] / 255);
  gl.uniform1f(g.u('uSeed'), (o.seed % 97) * 1.37 + 2.1); gl.uniform1f(g.u('uKind'), k); gl.uniform4f(g.u('uP'), px, py, cx, cy);
  gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  if (gl.getError() !== gl.NO_ERROR) { bakerFail = true; return null; }
  const bin = atob(c.toDataURL('image/jpeg', .9).split(',')[1]), u8 = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
  return URL.createObjectURL(new Blob([u8], { type: 'image/jpeg' }));
}
function releaseBaker() { if (baker) { const x = baker.g.gl.getExtension('WEBGL_lose_context'); if (x) x.loseContext(); baker = null; } }

/* ---------- Liquid: bands = [{el, drip, rgb:{r,g,b}, gloss, trans, rim}] ; drip.geo = [{x,L,hw,src}] in band px ---------- */
class Liquid {
  constructor(canvas, o) {
    this.view = canvas; this.cv = document.createElement('canvas'); this.o = Object.assign({ edge: 30, dprMax: 1.5, drops: true, body: true }, o);
    this.g = mkGL(this.cv, LIQ_FS, { alpha: true, premultipliedAlpha: true }); this.ok = !!this.g; this.vx = this.ok ? canvas.getContext('2d') : null;
    this.bands = []; this.drops = []; this.rel = []; this.mouse = [0, -9999]; this.next = 2.5; this.last = 0;
    this.fD = new Float32Array(96); this.fO = new Float32Array(30); this.fB = new Float32Array(12); this.fC = new Float32Array(9); this.fM = new Float32Array(9);
  }
  addBand(b) { this.bands.push(Object.assign({ gloss: 1, trans: .6, rim: .7 }, b)); return this; }
  destroy() { if (this.ok) { const x = this.g.gl.getExtension('WEBGL_lose_context'); if (x) x.loseContext(); this.ok = false; } }
  frame(t) {
    if (!this.ok) return;
    const cv = this.cv, vw = this.view, gl = this.g.gl, u = this.g.u, dpr = Math.min(this.o.dprMax, window.devicePixelRatio || 1), w = vw.clientWidth, h = vw.clientHeight;
    if (!w || !h) return;
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = vw.width = Math.round(w * dpr); cv.height = vw.height = Math.round(h * dpr); }
    const dt = Math.min(.05, Math.max(0, t - this.last)); this.last = t;
    const cr = vw.getBoundingClientRect(); let n = 0; const D = this.fD;
    this.fB.fill(0);
    this.bands.forEach((b, bi) => {
      const r = b.el.getBoundingClientRect(); b.x0 = r.left - cr.left; b.x1 = r.right - cr.left;
      this.fB[bi * 4] = b.x0; this.fB[bi * 4 + 1] = b.x1; this.fC.set([b.rgb.r, b.rgb.g, b.rgb.b], bi * 3); this.fM.set([b.gloss, b.trans, b.rim], bi * 3);
      const geo = b.drip.geo || [];
      for (let i = 0; i < geo.length && n < 24; i++) { const o = geo[i], s = o.src; D[n * 4] = b.x0 + o.x; D[n * 4 + 1] = Math.max(2, o.L + (s.ext || 0)); D[n * 4 + 2] = o.hw * .8; D[n * 4 + 3] = o.hw * 1.28 * (s.bul || 1); n++; }
    });
    /* a drop forms at a tip, the neck stretches, the drop falls */
    if (this.o.drops && t > this.next) {
      this.next = t + 1.4 + Math.random() * 3; const b = this.bands[(Math.random() * this.bands.length) | 0], geo = (b && b.drip.geo || []).filter((o) => o.L > 44 && !o.src.rel);
      if (geo.length) { const o = geo[(Math.random() * geo.length) | 0]; o.src.rel = { t0: t, done: false }; this.rel.push({ b, s: o.src }); }
    }
    for (let i = this.rel.length - 1; i >= 0; i--) {
      const { b, s } = this.rel[i], x = t - s.rel.t0;
      if (x < 1) { const e = x * x; s.bul = 1 + .5 * e; s.ext = 9 * e; }
      else { if (!s.rel.done) { s.rel.done = true; const g0 = (b.drip.geo || []).find((o) => o.src === s); if (g0 && this.drops.length < 10) this.drops.push({ b, s, y: g0.L + 9, r: s.hw * 1.2 * 1.5 * .74, vy: 26 }); }
        if (x < 1.25) { const k = (x - 1) / .25; s.bul = 1.5 - .72 * k; s.ext = 9 - 19 * k; }
        else if (x < 2.8) { const y = x - 1.25, w2 = Math.exp(-4 * y) * Math.cos(9 * y); s.bul = 1 - .22 * w2; s.ext = -10 * w2; }
        else { s.bul = 1; s.ext = 0; s.rel = null; this.rel.splice(i, 1); } }
    }
    this.fO.fill(0);
    for (let i = this.drops.length - 1; i >= 0; i--) {
      const o = this.drops[i]; o.vy += 1150 * dt; o.y += o.vy * dt;
      if (o.y > h + 30) { this.drops.splice(i, 1); continue; }
      this.fO[i * 3] = o.b.x0 + o.s.fx * (o.b.x1 - o.b.x0); this.fO[i * 3 + 1] = o.y; this.fO[i * 3 + 2] = o.r;
    }
    gl.viewport(0, 0, cv.width, cv.height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.uniform2f(u('uRes'), cv.width, cv.height); gl.uniform1f(u('uDpr'), dpr); gl.uniform1f(u('uTime'), t); gl.uniform1f(u('uEdge'), this.o.edge); gl.uniform1f(u('uBody'), this.o.body ? 1 : 0);
    gl.uniform2f(u('uMouse'), this.mouse[0] - cr.left, this.mouse[1] - cr.top - this.o.edge); gl.uniform1i(u('uN'), n);
    gl.uniform4fv(u('uDrip[0]'), D); gl.uniform3fv(u('uDrop[0]'), this.fO); gl.uniform4fv(u('uBand[0]'), this.fB); gl.uniform3fv(u('uCol[0]'), this.fC); gl.uniform3fv(u('uMat[0]'), this.fM);
    gl.enable(gl.SCISSOR_TEST);
    for (const b of this.bands) { const sx = Math.max(0, Math.floor((b.x0 - 44) * dpr)); gl.scissor(sx, 0, Math.ceil((b.x1 - b.x0 + 88) * dpr), cv.height); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); }
    gl.disable(gl.SCISSOR_TEST);
    this.vx.clearRect(0, 0, vw.width, vw.height); this.vx.drawImage(cv, 0, 0);
  }
}

/* ---------- Crumbs ---------- */
function sprite(size, draw) { const k = 3, c = document.createElement('canvas'); c.width = c.height = Math.ceil(size * k); const x = c.getContext('2d'); x.scale(k, k); x.translate(size / 2, size / 2); draw(x); return { c, s: size }; }
function poly(R, r, n) { const pts = []; for (let i = 0; i < n; i++) { const a = i / n * 6.283 + R() * .5, rr = r * (.68 + R() * .5); pts.push([Math.cos(a) * rr, Math.sin(a) * rr]); } return pts; }
function trace(x, pts) { x.beginPath(); pts.forEach((p, i) => i ? x.lineTo(p[0], p[1]) : x.moveTo(p[0], p[1])); x.closePath(); }
function makeSprites(hex, type, seed, photo) {
  const R = rng(seed || 5), S = { crumb: [], cols: [] };
  for (let i = 0; i < 6; i++) S.cols.push(photo ? photo[i % photo.length] : css(mix(hex, (R() - .55) * .5)));
  for (let i = 0; i < 9; i++) {
    const r = type === 'seed' ? 1.7 + R() * 1 : 1.1 + R() * 1.4, tone = (R() - .5) * .3;
    S.crumb.push(sprite(r * 2 + 5, (x) => {
      const pts = type === 'seed' ? null : poly(R, r, 6 + (R() * 4 | 0));
      const shape = (dx, dy) => { if (pts) { x.save(); x.translate(dx, dy); trace(x, pts); x.restore(); } else { x.beginPath(); x.ellipse(dx, dy, r, r * .84, .4, 0, 7); } };
      x.fillStyle = 'rgba(0,0,0,.2)'; shape(r * .14, r * .3); x.fill();
      const g = x.createRadialGradient(-r * .35, -r * .42, r * .08, 0, 0, r * 1.2);
      const base = css(mix(photo ? photo[i % photo.length] : hex, photo ? tone * .5 : tone)).replace('rgba(', '').split(',').slice(0, 3).map(Number), hx = '#' + base.map((v) => v.toString(16).padStart(2, '0')).join('');
      g.addColorStop(0, css(mix(hx, type === 'seed' ? .5 : .36))); g.addColorStop(.5, css(mix(hx, .02))); g.addColorStop(1, css(mix(hx, -.5)));
      x.fillStyle = g; shape(0, 0); x.fill();
      x.fillStyle = `rgba(255,255,255,${type === 'seed' ? .55 : .22})`; x.beginPath(); x.arc(-r * .32, -r * .38, r * (type === 'seed' ? .16 : .2), 0, 7); x.fill();
    }));
  }
  return S;
}
/* The lower edge of a dry band (powder, seeds): the photo of the band runs on below the edge, mirrored at the
   edge so the colours go on without a step, and ends in a ragged contour; then grains cut out of the same photo,
   densest at the contour, with their own shade and a soft shadow. All of it lies on the page background, under
   the band: nothing inside the band is cut. Grains are fixed to the left edge of the band, so they stay in place
   while the band changes its width; a grain outside the band fades out, so there is no straight cut. */
/* dz: how far the contour runs below the edge; ch: rows of grains below the edge; oct: [wavelength, weight] of
   the contour noises; gr: grain radius; fall: how far the grains fall, px */
/* dz: how deep the product runs on below the band (px at a wall 432 px high); the wet bands run on by about as much */
const EDGE = { seed: { dz: 22, ch: 96, n: 1500, oct: [[34, .45], [12, .35], [5, .2]], gr: [1.4, 2.9], fall: 7 },
  powder: { dz: 30, ch: 116, n: 7600, oct: [[48, .45], [15, .33], [5, .22]], gr: [.35, 1.9], fall: 11 } };
class Edge {
  constructor(band, src, type, seed) {
    this.T = EDGE[type === 'seed' ? 'seed' : 'powder'];
    this.type = type; this.band = band; this.pad = 16; this.seed = seed || 7; this.sig = ''; this.MW = 0;
    const cv = this.cv = document.createElement('canvas'); cv.className = 'band__edge'; cv.setAttribute('aria-hidden', 'true');
    band.append(cv);
    this.x = cv.getContext('2d');
    this.img = new Image(); this.img.decoding = 'async'; this.img.onload = () => { this.sig = ''; this.draw(); }; this.img.src = src;
  }
  /* masks and grains in band coordinates, built once for the widest band */
  build(W, d, z) {
    const T = this.T, MW = Math.ceil(W + this.pad * 2), MH = Math.round(T.ch * z), R = rng(this.seed), dz = T.dz * z;
    const layer = () => { const c = document.createElement('canvas'); c.width = Math.ceil(MW * d); c.height = Math.ceil(MH * d); const x = c.getContext('2d'); x.scale(d, d); return [c, x]; };
    /* the contour: a ragged line made of 2 or 3 noises, below the edge */
    const step = 1 / d, cols = Math.ceil(MW * d) + 1, yc = new Float32Array(cols), oct = T.oct;
    const knots = oct.map(([lam]) => Array.from({ length: Math.ceil(MW / lam) + 3 }, () => R()));
    for (let i = 0; i < cols; i++) {
      const px = i * step; let v = 0;
      oct.forEach(([lam, amp], o) => { const f = px / lam, k = Math.floor(f), t = f - k, w = (1 - Math.cos(t * Math.PI)) / 2; v += amp * (knots[o][k] * (1 - w) + knots[o][k + 1] * w); });
      yc[i] = dz * (.15 + .85 * Math.pow(v, 1.3));
    }
    const [mA, a] = layer(); a.fillStyle = '#000';
    a.beginPath(); a.moveTo(0, 0); for (let i = 0; i < cols; i++) a.lineTo(i * step, yc[i]); a.lineTo(MW, 0); a.closePath(); a.fill();
    /* grains: densest at the contour, fewer further down; their mask, shade and shadow */
    const [mG, gx] = layer(), [mS, sx] = layer(), [mH, hx] = layer(), gr = T.gr, n = Math.round(T.n * MW / 720);
    for (const [o, al] of [[4, .05], [2, .09]]) { hx.fillStyle = `rgba(48,30,18,${al})`; hx.beginPath(); hx.moveTo(0, 0); for (let i = 0; i < cols; i++) hx.lineTo(i * step, yc[i] + o); hx.lineTo(MW, 0); hx.closePath(); hx.fill(); }   /* a soft shadow of the heap */
    for (let i = 0; i < n; i++) {
      const xg = R() * MW, dy = -Math.log(1 - R() * .999) * T.fall * z, r = this.type === 'seed' ? gr[0] + R() * (gr[1] - gr[0]) : gr[0] + R() * R() * (gr[1] - gr[0]);
      const y = yc[Math.min(cols - 1, Math.round(xg * d))] + dy - r * .5; if (y > MH - 3) continue;
      const rot = .5 + R() * .3, sides = 5 + (R() * 4 | 0), jit = Array.from({ length: sides }, () => .7 + R() * .45);
      const shape = (c, ox, oy, k) => { c.beginPath(); if (this.type === 'seed') c.ellipse(xg + ox, y + oy, r * k, r * .82 * k, rot, 0, 7); else { for (let j = 0; j < sides; j++) { const t = j / sides * 6.283, rr = r * k * jit[j]; c[j ? 'lineTo' : 'moveTo'](xg + ox + Math.cos(t) * rr, y + oy + Math.sin(t) * rr); } c.closePath(); } };
      gx.fillStyle = '#000'; shape(gx, 0, 0, 1); gx.fill();
      if (r > .8) { const sg = sx.createRadialGradient(xg - r * .35, y - r * .4, r * .1, xg, y, r * 1.15); sg.addColorStop(0, `rgba(255,255,255,${this.type === 'seed' ? .14 : .07})`); sg.addColorStop(.5, 'rgba(0,0,0,0)'); sg.addColorStop(1, 'rgba(0,0,0,.24)'); sx.fillStyle = sg; sx.beginPath(); sx.arc(xg, y, r * 1.2, 0, 7); sx.fill(); }
      hx.fillStyle = `rgba(48,30,18,${r > .8 ? .2 : .09})`; shape(hx, r * .3, r * .65, 1.15); hx.fill();
    }
    this.L = { mA, mG, mS, mH, MW, MH }; this.MW = W; this.d = d; this.z = z; this.cv.style.height = MH + 'px';
    this.G = document.createElement('canvas');
  }
  draw() {
    const b = this.band, bw = b.clientWidth, bh = b.clientHeight, img = this.img, W = (b.parentElement || b).clientWidth;
    const d = Math.min(2, devicePixelRatio || 1);
    if (!bw || !bh || !img.complete || !img.naturalWidth) return;
    const sig = [bw, bh, W, d].join(',');
    if (sig === this.sig) return; this.sig = sig;
    const z = Math.round(Math.min(1.15, Math.max(.65, bh / 432)) * 20) / 20;   /* depth follows the wall height */
    if (W > this.MW || d !== this.d || z !== this.z) this.build(Math.max(W, this.MW), d, z);
    const L = this.L, pad = this.pad, cw = bw + pad * 2, ch = L.MH, cv = this.cv, x = this.x;
    if (cv.width !== Math.round(cw * d) || cv.height !== Math.round(ch * d)) { cv.width = Math.round(cw * d); cv.height = Math.round(ch * d); }
    /* the photo as CSS draws it: center/cover in a box as tall as the band and this canvas, so below the band the same
       photo simply runs on (palette.css .band__tex) */
    b.style.setProperty('--sp', L.MH + 'px');
    const BH = bh + L.MH, s = Math.max(bw / img.naturalWidth, BH / img.naturalHeight), dw = img.naturalWidth * s, dh = img.naturalHeight * s;
    const g = this.G; g.width = cv.width; g.height = cv.height; const k = g.getContext('2d'); k.setTransform(d, 0, 0, d, 0, 0); k.imageSmoothingQuality = 'high';
    k.drawImage(img, pad + (bw - dw) / 2, (BH - dh) / 2 - bh, dw, dh);
    /* the photo part down to the contour, inside the band columns; the grains anywhere */
    x.setTransform(d, 0, 0, d, 0, 0); x.clearRect(0, 0, cw, ch);
    x.globalCompositeOperation = 'source-over'; x.drawImage(L.mH, 0, 0, L.mH.width / d, L.mH.height / d);
    const P = document.createElement('canvas'); P.width = g.width; P.height = g.height; const pk = P.getContext('2d');
    pk.drawImage(g, 0, 0); pk.globalCompositeOperation = 'destination-in'; pk.setTransform(d, 0, 0, d, 0, 0); pk.drawImage(L.mA, 0, 0, L.mA.width / d, L.mA.height / d);
    pk.setTransform(1, 0, 0, 1, 0, 0); pk.globalCompositeOperation = 'destination-in'; pk.fillRect(pad * d, 0, bw * d, P.height);
    k.globalCompositeOperation = 'destination-in'; k.setTransform(d, 0, 0, d, 0, 0); k.drawImage(L.mG, 0, 0, L.mG.width / d, L.mG.height / d);
    k.globalCompositeOperation = 'source-atop'; k.drawImage(L.mS, 0, 0, L.mS.width / d, L.mS.height / d);
    x.drawImage(g, 0, 0, cw, ch); x.drawImage(P, 0, 0, cw, ch);
    /* the contour shadow and the grains outside the band fade out */
    x.globalCompositeOperation = 'destination-out';
    for (const [x0, x1] of [[0, pad], [cw, cw - pad]]) { const f = x.createLinearGradient(x0, 0, x1, 0); f.addColorStop(0, '#000'); f.addColorStop(1, 'rgba(0,0,0,0)'); x.fillStyle = f; x.fillRect(Math.min(x0, x1), 0, pad, ch); }
    x.globalCompositeOperation = 'source-over';
  }
  /* colours of the photo near its lower edge: the flying crumbs take them */
  colors(k = 12) {
    const img = this.img; if (!img.complete || !img.naturalWidth) return null;
    const c = document.createElement('canvas'); c.width = 48; c.height = 12; const x = c.getContext('2d', { willReadFrequently: true });
    x.drawImage(img, 0, img.naturalHeight * .8, img.naturalWidth, img.naturalHeight * .2, 0, 0, 48, 12);
    const px = x.getImageData(0, 0, 48, 12).data, out = [], R = rng(this.seed + 11);
    for (let i = 0; i < k; i++) { const j = ((R() * 48 | 0) + (R() * 12 | 0) * 48) * 4; out.push('#' + [px[j], px[j + 1], px[j + 2]].map((v) => v.toString(16).padStart(2, '0')).join('')); }
    return out;
  }
}

/* A dry band drawn from one photo of the product that ends in its own heap edge, the paper keyed out (tools/key_heap.py).
   The layer fills the band; below the band the same photo shows the edge and the grains on the page. e: the row (part of
   the height) where the layer ends. Below the band a side on the page rounds up into the band corner (Heap.edge),
   except at the edge of the page. */
class Heap {
  constructor(band, src, e) {
    this.band = band; this.e = e; this.sig = ''; this.seed = [...src].reduce((a, c) => a + c.charCodeAt(0), 0) % 97;
    const cv = this.cv = document.createElement('canvas'); cv.className = 'band__heap'; cv.setAttribute('aria-hidden', 'true'); band.append(cv);
    this.x = cv.getContext('2d', { willReadFrequently: true });   /* draw() reads the corners back */
    this.img = new Image(); this.img.decoding = 'async'; this.grains = []; this.loose = null;
    this.img.onload = () => { this.sig = ''; this.find(); band.classList.add('has-heap'); this.draw(); }; this.img.src = src;
  }
  /* the loose grains of the photo below its heap edge (Heap.grains) and which pixels are theirs, once per photo */
  find() {
    const img = this.img, w = img.naturalWidth, r0 = Math.floor(this.e * img.naturalHeight), h = img.naturalHeight - r0;
    this.r0 = r0;
    if (h <= 0) return;
    const c = document.createElement('canvas'); c.width = w; c.height = h; const k = c.getContext('2d', { willReadFrequently: true });
    k.drawImage(img, 0, -r0); const px = k.getImageData(0, 0, w, h).data, a = new Uint8Array(w * h);
    for (let i = 0; i < a.length; i++) a[i] = px[i * 4 + 3];
    const loose = this.loose = new Uint8Array(w * h);
    this.grains = Heap.grains(a, w, h, this.seed, loose).map((g) => ({ x: g.x / w, y: (g.y + r0) / img.naturalHeight, r: g.r / w, u: g.u }));
  }
  /* The grains in an alpha map w x h whose first row is the heap edge: each run of 4-connected pixels of alpha 40 or more
     that does not reach that row (what does is the heap itself). x, y: its centre, r: the radius of its area, px;
     u: a fixed random number of the grain, 0-1. loose, if given, gets 1 on every pixel of a grain. */
  static grains(a, w, h, seed = 1, loose = null) {
    const seen = new Uint8Array(w * h), st = new Int32Array(w * h), out = [], R = rng(seed);
    for (let i0 = 0; i0 < a.length; i0++) {
      if (seen[i0] || a[i0] < 40) continue;
      let sp = 0, n = 0, sx = 0, sy = 0, heap = false; const run = []; st[sp++] = i0; seen[i0] = 1;
      while (sp) {
        const i = st[--sp], x = i % w, y = (i - x) / w; n++; sx += x; sy += y; run.push(i); if (y === 0) heap = true;
        for (const j of [x > 0 ? i - 1 : -1, x < w - 1 ? i + 1 : -1, y > 0 ? i - w : -1, y < h - 1 ? i + w : -1]) if (j >= 0 && !seen[j] && a[j] >= 40) { seen[j] = 1; st[sp++] = j; }
      }
      if (heap) continue;
      out.push({ x: sx / n, y: sy / n, r: Math.sqrt(n / Math.PI), u: R() });
      if (loose) for (const i of run) loose[i] = 1;
    }
    return out;
  }
  /* How likely a grain dist px inside the edge line (Heap.edge) is to be gone: all at the line, none 2 F in, so the
     grains thin out towards the side instead of stopping at a line, and none is cut in two. */
  static thin(dist, F) { const k = Math.max(0, 1 - dist / (2 * F)); return k * k; }
  /* How far in from the band side the heap ends, px, t px under the band (R: px, seed: which wave). At the wall line it
     ends at the side itself; it rounds in over R deep, as the lip of a wet band rounds up into its corner, so where a
     heap meets a wet band both end in the one corner; lower down it keeps going in slowly, with a slow wave, so the
     heap narrows like a pile and no side runs straight down. */
  static edge(t, R, seed = 0) {
    const k = Math.min(1, t / R), ph = seed * 2.399;
    const wave = .6 * Math.sin(t / (1.9 * R) + ph) + .4 * Math.sin(t / (.9 * R) + 2.1 * ph + 1.3);
    return (R * Math.sqrt(1 - (1 - k) * (1 - k)) + .35 * Math.max(0, t - R)) * (1 + .12 * wave * k);
  }
  /* What stays of a pixel of the heap near that line: al its alpha, light its brightness (0-1), u px past the line
     (less than 0: inside the heap). The line goes through the powder the way the powder is built: a dense, light grain
     stays up to G px past it, loose and dark powder goes up to G px before it, with a 1.2 px soft edge, so the edge is
     the powder's own, never a line, a veil or pixel steps (owner 07.12). */
  static keep(al, light, u, G = 3) {
    const v = al / 255 * (.4 + .6 * light), k = Math.min(1, Math.max(0, .5 + (G * (2 * v - 1) - u) / 1.2));
    return Math.round(al * k);
  }
  draw() {
    const b = this.band, bw = b.clientWidth, bh = b.clientHeight, img = this.img, W = (b.parentElement || b).clientWidth;
    if (!bw || !bh || !img.complete || !img.naturalWidth) return;
    const d = Math.min(2, devicePixelRatio || 1), outL = b.offsetLeft < .5, outR = b.offsetLeft + bw > W - .5;
    const sig = [bw, bh, d, outL, outR].join(','); if (sig === this.sig) return; this.sig = sig;
    const iw = img.naturalWidth, ih = img.naturalHeight, z = Math.min(1.15, Math.max(.65, bh / 432)), off = 6 * z;
    const s = Math.max(bw / iw, (bh + off) / (this.e * ih)), top = bh + off - this.e * ih * s, H = Math.ceil(top + ih * s);
    const cv = this.cv, x = this.x, cw = Math.ceil(bw * d), chh = Math.ceil(H * d);
    if (cv.width !== cw || cv.height !== chh) { cv.width = cw; cv.height = chh; }
    cv.style.height = H + 'px';
    x.setTransform(d, 0, 0, d, 0, 0); x.globalCompositeOperation = 'source-over'; x.clearRect(0, 0, bw, H); x.imageSmoothingQuality = 'high';
    const x0 = (bw - iw * s) / 2;
    x.drawImage(img, x0, top, iw * s, ih * s);
    /* below the band a side on the page: the heap rounds up into the band corner along Heap.edge, cut the way the powder
       is built (Heap.keep) as deep as the heap reaches (3 R); lower down there is only dust and loose grains, so a plain
       smooth line does. The loose grains are never cut, they thin out towards the line whole (Heap.thin). */
    const F = Math.min(18 * z, bw * .2), R = Math.min(2 * F, bw * .3), sides = [[!outL, true, 0], [!outR, false, 1]].filter((v) => v[0]);
    const y0 = Math.floor(bh * d), rows = Math.min(chh - y0, Math.ceil(3 * R * d)), loose = this.loose, G = 3;
    if (chh <= y0 || !sides.length) return;
    x.setTransform(1, 0, 0, 1, 0, 0);
    for (const [, left, k] of sides) {
      const n = Math.min(cw >> 1, Math.ceil((Heap.edge(rows / d, R, this.seed + k) + G + 3) * d));
      const X = left ? 0 : cw - n, im = x.getImageData(X, y0, n, rows), a = im.data;
      /* the light of a grain against its strip: the brightest twentieth of the solid pixels is 1 */
      const hist = new Uint32Array(256); let solid = 0;
      for (let p = 0; p < a.length; p += 4) if (a[p + 3] > 200) { hist[lum(a, p)]++; solid++; }
      let hi = 255; for (let acc = 0; hi > 0 && acc < solid * .05; hi--) acc += hist[hi];
      for (let r = 0; r < rows; r++) {
        const t = r / d, line = Heap.edge(t, R, this.seed + k), py = Math.floor((bh + t - top) / s) - this.r0;
        /* only the columns near the line: further out all goes, further in all stays */
        const c0 = Math.max(0, Math.floor((line - G - 2) * d)), c1 = Math.min(n, Math.ceil((line + G + 2) * d));
        for (let i = 0; i < n; i++) {
          const c = left ? i : n - 1 - i, p = (r * n + c) * 4;
          if (i >= c1) break;
          if (!a[p + 3]) continue;
          const xc = (X + c + .5) / d;
          if (loose && py >= 0) { const qx = Math.floor((xc - x0) / s); if (qx >= 0 && qx < iw && loose[py * iw + qx]) continue; }
          a[p + 3] = i < c0 ? 0 : Heap.keep(a[p + 3], Math.min(1, lum(a, p) / Math.max(1, hi)), line - (left ? xc : bw - xc), G);
        }
      }
      x.putImageData(im, X, y0);
    }
    x.setTransform(d, 0, 0, d, 0, 0); x.globalCompositeOperation = 'destination-out'; x.fillStyle = '#000';
    const yS = (y0 + rows) / d;
    if (yS < H) for (const [, left, k] of sides) {
      x.beginPath(); x.moveTo(left ? 0 : bw, yS);
      for (let t = yS - bh; ; t = Math.min(H - bh, t + 2)) { const sx = Heap.edge(t, R, this.seed + k); x.lineTo(left ? sx : bw - sx, bh + t); if (t >= H - bh) break; }
      x.lineTo(left ? 0 : bw, H); x.closePath(); x.fill();
    }
    x.beginPath();
    for (const g of this.grains) {
      const gx = x0 + g.x * iw * s, gy = top + g.y * ih * s, gr = g.r * iw * s;
      if (gy <= bh || gx + gr < 0 || gx - gr > bw) continue;
      let gone = false;
      for (const [, left, k] of sides) {
        const line = Heap.edge(gy - bh, R, this.seed + k), dist = left ? gx - gr - line : bw - line - gx - gr;
        if (dist < 0 || g.u < Heap.thin(dist, F)) gone = true;
      }
      if (gone) { const rr = gr * 1.3 + 1 / d; x.moveTo(gx + rr, gy); x.arc(gx, gy, rr, 0, 7); }
    }
    x.fill(); x.globalCompositeOperation = 'source-over';
  }
  /* colours of the layer just above its edge: the flying crumbs take them */
  colors(k = 12) {
    const img = this.img; if (!img.complete || !img.naturalWidth) return null;
    const c = document.createElement('canvas'); c.width = 48; c.height = 12; const x = c.getContext('2d', { willReadFrequently: true });
    x.drawImage(img, 0, img.naturalHeight * (this.e - .1), img.naturalWidth, img.naturalHeight * .09, 0, 0, 48, 12);
    const px = x.getImageData(0, 0, 48, 12).data, out = [], R = rng(17);
    for (let i = 0; i < k; i++) { const j = ((R() * 48 | 0) + (R() * 12 | 0) * 48) * 4; out.push('#' + [px[j], px[j + 1], px[j + 2]].map((v) => v.toString(16).padStart(2, '0')).join('')); }
    return out;
  }
}

class Crumbs {
  constructor(canvas, host, o) {
    this.cv = canvas; this.cx = canvas.getContext('2d'); this.host = host; this.o = Object.assign({ max: 1500, settle: true }, o);
    this.em = []; this.L = [[], [], []]; this.lines = []; this.lineEls = []; this.m = { x: -9e3, y: -9e3, vx: 0, vy: 0 }; this.run = false; this.f = 0; this.k = 1; this.acc = 0; this.tPrev = 0; this.n = 0;
    this.size = this.size.bind(this); this.tick = this.tick.bind(this); addEventListener('resize', this.size); this.size();
    host.addEventListener('pointermove', (e) => { const r = host.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, m = this.m; if (m.x > -9e3) { m.vx = m.vx * .5 + (x - m.x) * .5; m.vy = m.vy * .5 + (y - m.y) * .5; } m.x = x; m.y = y; if (Math.abs(m.vx) + Math.abs(m.vy) > 3) this.wipe(e.clientX, e.clientY); }, { passive: true });
    host.addEventListener('pointerleave', () => { this.m.x = this.m.y = -9e3; this.m.vx = this.m.vy = 0; });
  }
  size() { const d = Math.min(2, window.devicePixelRatio || 1); this.W = this.host.offsetWidth; this.H = this.host.offsetHeight; this.cv.width = this.W * d; this.cv.height = this.H * d; this.d = d; }
  add(el, o) { const e = Object.assign({ el, type: 'powder', rate: 1, st: [] }, o); e.S = makeSprites(e.hex, e.type, this.em.length * 7 + 3); for (let i = 0; i < 6; i++) e.st.push({ fx: Math.random(), w: .03 + Math.random() * .09, ph: Math.random() * 6.3, sp: .25 + Math.random() * .6 }); this.em.push(e); return e; }
  /* letters catch the powder: a mask of each line of type, and a small canvas inside the line for what has settled */
  setLines(els) {
    this.lineEls = els || this.lineEls; this.lines.forEach((l) => l.cv.remove()); this.lines = [];
    if (!this.o.settle) return;
    const probe = document.createElement('canvas').getContext('2d'); if (!('letterSpacing' in probe)) return;
    this.lineEls.forEach((el) => {
      const cs = getComputedStyle(el), r = el.getBoundingClientRect(), w = Math.ceil(r.width), h = Math.ceil(r.height); if (!w || !h) return;
      const pr = document.createElement('i'); pr.style.cssText = 'display:inline-block;width:0;height:0;vertical-align:baseline'; el.appendChild(pr); const by = pr.getBoundingClientRect().top - r.top; pr.remove();
      const m = document.createElement('canvas'); m.width = w; m.height = h; const c = m.getContext('2d'); c.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`; c.letterSpacing = cs.letterSpacing; c.textBaseline = 'alphabetic';
      let txt = el.textContent; if (cs.textTransform === 'uppercase') txt = txt.toUpperCase(); c.fillText(txt, 0, by);
      const data = c.getImageData(0, 0, w, h).data, a = new Uint8Array(w * h); for (let i = 0; i < a.length; i++) a[i] = data[i * 4 + 3] > 110 ? 1 : 0;
      const cv = document.createElement('canvas'); cv.width = w * this.d; cv.height = h * this.d; cv.style.cssText = 'position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none'; cv.setAttribute('aria-hidden', 'true');
      if (getComputedStyle(el).position === 'static') el.style.position = 'relative'; el.appendChild(cv);
      const sx = cv.getContext('2d'); sx.scale(this.d, this.d);
      this.lines.push({ el, w, h, a, cv, sx, pile: new Float32Array(w), x: 0, y: 0 });
    });
  }
  wipe(cx, cy) {
    for (const l of this.lines) { const r = l.el.getBoundingClientRect(); if (cx < r.left - 20 || cx > r.right + 20 || cy < r.top - 20 || cy > r.bottom + 20) continue;
      const lx = cx - r.left, ly = cy - r.top; let had = 0; for (let i = Math.max(0, (lx - 22) | 0); i < Math.min(l.w, lx + 22); i++) { if (l.pile[i] > .4) had++; l.pile[i] = 0; }
      if (!had) continue;
      l.sx.save(); l.sx.globalCompositeOperation = 'destination-out'; const g = l.sx.createRadialGradient(lx, ly, 6, lx, ly, 30); g.addColorStop(0, 'rgba(0,0,0,1)'); g.addColorStop(1, 'rgba(0,0,0,0)'); l.sx.fillStyle = g; l.sx.fillRect(lx - 30, 0, 60, l.h); l.sx.restore();
      const hr = this.host.getBoundingClientRect(), e = this.em[(Math.random() * this.em.length) | 0]; if (!e) continue;
      for (let i = 0; i < Math.min(14, had); i++) this.L[1].push({ x: cx - hr.left + (Math.random() - .5) * 30, y: cy - hr.top + (Math.random() - .5) * 14, vx: this.m.vx * .25 + (Math.random() - .5) * 2, vy: this.m.vy * .25 - Math.random() * 1.6, g: .03, dr: .985, r: .6 + Math.random() * 1.2, rot: 0, vr: 0, sp: null, c: e.S.cols[(Math.random() * 6) | 0], a: .9, l: 0, m: 120 + Math.random() * 80, e, col: false, t: 0 });
    }
  }
  /* the crumbs of a band take the colours of its photo */
  recolor(el, photo) { const e = this.em.find((x) => x.el === el); if (e && photo) e.S = makeSprites(e.hex, e.type, this.em.indexOf(e) * 7 + 3, photo); }
  burst(el, n) { const e = this.em.find((x) => x.el === el); if (e) for (let i = 0; i < n; i++) this.spawn(e, true); }
  spawn(e, hot) {
    if (this.n > this.o.max) return;
    const r = e.el.getBoundingClientRect(), hr = this.host.getBoundingClientRect(), x0 = r.left - hr.left, w = r.width, y0 = r.bottom - hr.top;
    const st = e.st[(Math.random() * e.st.length) | 0], gs = (Math.random() + Math.random() + Math.random() - 1.5) / 1.5;
    const x = Math.min(x0 + w - 2, Math.max(x0 + 2, x0 + (Math.random() < .3 ? Math.random() : st.fx + gs * st.w) * w)), q = Math.random(), lay = q < .44 ? 0 : 1, seed = e.type === 'seed';
    const big = seed || (lay === 1 && Math.random() < .09), S = e.S;
    const p = { x, y: y0 - 1 + Math.random() * 5, vx: (Math.random() - .5) * (seed ? .9 : .35), vy: seed ? .6 + Math.random() * 1.6 : .1 + Math.random() * .55 + (hot ? Math.random() * 1.4 : 0), l: 0, e, rot: Math.random() * 6.3, vr: (Math.random() - .5) * (seed ? .3 : .1), b: 0, t: seed ? 1 : 0 };
    if (big) { p.sp = S.crumb[(Math.random() * S.crumb.length) | 0]; p.sc = (lay === 0 ? .62 : 1) * (.8 + Math.random() * .5); p.g = seed ? .1 : .05; p.dr = .992; p.a = lay === 0 ? .7 : 1; p.m = 400; p.col = lay === 1 && Math.random() < .7; }
    else { p.sp = null; p.r = (lay === 0 ? .38 : .5) + Math.random() * Math.random() * 1.15; p.c = S.cols[(Math.random() * S.cols.length) | 0]; p.g = .011 + Math.random() * .009; p.dr = .9885; p.a = lay === 0 ? .5 : .92; p.m = 300 + Math.random() * 260; p.col = lay === 1 && Math.random() < .75; }
    this.L[lay].push(p);
  }
  land(p, l, lx, ly) {
    let sy = ly; while (sy > 0 && l.a[(sy - 1) * l.w + lx]) sy--;
    if (ly - sy > 7) return false;
    const cap = p.t ? 3.2 : 5.5; if (l.pile[lx] >= cap) return false;
    const y = sy - l.pile[lx], sx = l.sx;
    if (p.sp) { const s = p.sp.s * (p.sc || 1); sx.save(); sx.translate(lx, y - s * .22); sx.rotate(p.rot); sx.drawImage(p.sp.c, -s / 2, -s / 2, s, s); sx.restore(); }
    else { sx.fillStyle = p.c; sx.globalAlpha = .95; sx.beginPath(); sx.arc(lx + (Math.random() - .5), y - p.r * .4, p.r * 1.05, 0, 7); sx.fill(); sx.globalAlpha = 1; }
    const inc = p.sp ? 1.4 : .6; for (let i = -3; i <= 3; i++) { const c = lx + i; if (c >= 0 && c < l.w) l.pile[c] += inc * (1 - Math.abs(i) / 4); }
    return true;
  }
  tick(now) {
    if (!this.run) return; requestAnimationFrame(this.tick);
    const t = now / 1000, cx = this.cx, d = this.d, W = this.W, H = this.H, m = this.m, hr = this.host.getBoundingClientRect(); this.f++;
    if (this.tPrev) { this.acc = this.acc * .95 + (now - this.tPrev) * .05; if (this.f % 90 === 0) { if (this.acc > 24) this.k = Math.max(.3, this.k * .75); else if (this.acc < 18) this.k = Math.min(1, this.k * 1.1); } } this.tPrev = now;
    for (const l of this.lines) { const r = l.el.getBoundingClientRect(); l.x = r.left - hr.left; l.y = r.top - hr.top; }
    cx.setTransform(d, 0, 0, d, 0, 0); cx.clearRect(0, 0, W, H);
    for (const e of this.em) {
      const r = e.el.getBoundingClientRect(), x0 = r.left - hr.left, w = r.width, y0 = r.bottom - hr.top;
      for (const s of e.st) s.fx = (s.fx + Math.sin(t * s.sp + s.ph) * .0006 + 1) % 1;
      let want = e.rate * (e.type === 'seed' ? .34 : 4.4) * (w / 290) * this.k * (.45 + .85 * (.5 + .5 * Math.sin(t * .9 + e.st[0].ph)));
      while (want > 0) { if (Math.random() < want) this.spawn(e); want--; }
    }
    let n = 0; const fadeY = H - 50;
    for (let lay = 0; lay < 3; lay++) {
      const arr = this.L[lay];
      for (let i = arr.length - 1; i >= 0; i--) {
        const p = arr[i]; p.l++;
        p.vy += p.g; p.vx += Math.sin(p.x * .011 + t * 1.3 + p.y * .007) * Math.cos(p.y * .013 - t * .9) * (p.sp ? .012 : .034);
        const dx = p.x - m.x, dy = p.y - m.y, d2 = dx * dx + dy * dy;
        if (d2 < 19600) { const f = 1 - Math.sqrt(d2) / 140, ff = f * f; p.vx += m.vx * ff * .07 + dx * ff * .0016; p.vy += m.vy * ff * .07 + dy * ff * .001; }
        p.vx *= p.dr; p.vy *= p.dr; p.x += p.vx; p.y += p.vy; p.rot += p.vr;
        if (p.l > p.m || p.y > H + 14 || p.x < -20 || p.x > W + 20) { arr[i] = arr[arr.length - 1]; arr.pop(); continue; }
        if (p.col && p.vy > 0) for (const l of this.lines) {
          const lx = (p.x - l.x) | 0, ly = (p.y - l.y) | 0; if (lx < 0 || ly < 0 || lx >= l.w || ly >= l.h || !l.a[ly * l.w + lx]) continue;
          if (p.t && p.b < 2 && p.vy > 1.4) { let sy = ly; while (sy > 0 && l.a[(sy - 1) * l.w + lx]) sy--; if (ly - sy > 9) { p.col = false; break; } p.y = l.y + sy - 1; p.vy *= -.32; p.vx += (Math.random() - .5) * 1.8; p.vr *= 2; p.b++; break; }
          if (this.land(p, l, lx, ly)) { arr[i] = arr[arr.length - 1]; arr.pop(); p.dead = true; } else p.col = false; break;
        }
        if (p.dead) continue;
        n++;
        const a = p.a * Math.min(1, p.l / 10) * Math.min(1, (p.m - p.l) / 60) * (p.y > fadeY ? Math.max(0, 1 - (p.y - fadeY) / 50) : 1);
        cx.globalAlpha = a;
        if (p.sp) { const s = p.sp.s * (p.sc || 1), st = 1 + Math.min(.9, Math.abs(p.vy) * .05); cx.setTransform(d, 0, 0, d, p.x * d, p.y * d); if (lay === 2 || p.t) cx.scale(1, st); cx.rotate(lay === 2 ? 0 : p.rot); cx.drawImage(p.sp.c, -s / 2, -s / 2, s, s); cx.setTransform(d, 0, 0, d, 0, 0); }
        else { cx.fillStyle = p.c; if (p.r < .75) cx.fillRect(p.x - p.r, p.y - p.r, p.r * 2, p.r * 2 * (1 + Math.min(1.2, p.vy * .3))); else { cx.beginPath(); cx.ellipse(p.x, p.y, p.r, p.r * (1 + Math.min(.8, p.vy * .2)), 0, 0, 7); cx.fill(); } }
      }
    }
    this.n = n; cx.globalAlpha = 1;
  }
  start() { if (!this.run) { this.run = true; this.tPrev = 0; requestAnimationFrame(this.tick); } }
  stop() { this.run = false; }
}

/* ---------- Runs: where the glaze runs down from an edge. Feeds Liquid through .geo ---------- */
class Runs {
  constructor(host, o) { this.host = host; Object.assign(this, { min: 26, max: 150, gap: 60, seed: 7, ks: 1, kh: 1, grow: 1, beads: true, geo: [] }, o); this.build(); }
  build() { const w = this.host.offsetWidth || 300, R = rng(this.seed); this.d = []; let x = 12 + R() * 26;
    while (x < w - 20) { const k = this.beads ? R() : R() * .65, hw = k < .25 ? 8 + R() * 6 : k < .65 ? 6 + R() * 6 : 7 + R() * 8, L = k < .25 ? this.min + (.55 + .45 * R()) * (this.max - this.min) : k < .65 ? this.min + (.12 + .3 * R()) * (this.max - this.min) : 8 + R() * 16;
      this.d.push({ fx: (x + hw) / w, hw, L, ph: R() * 6.3, sp: .5 + R() * .9 }); x += hw * 2 + this.gap * (.5 + R() * 1.2); } }
  update(t) { const w = this.host.offsetWidth, k = this.ks * this.kh; this.geo.length = 0; if (this.grow > .02) for (const o of this.d) this.geo.push({ x: o.fx * w, L: Math.max(o.hw + 6, o.L * (k + .05 * Math.sin(t * o.sp + o.ph)) * this.grow), hw: o.hw, src: o }); }
}

window.AAEFX = { bake, releaseBaker, Liquid, Crumbs, Runs, Edge, Heap, makeSprites, rgb01, rng, gl: () => !bakerFail };
})();
