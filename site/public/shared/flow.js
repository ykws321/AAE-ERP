/* flow.js: real footage of a product that runs down the wall.
   One flow = a start still, a packed video (colour on the left, alpha on the right) and an end still.
   All three share one frame space, so a change of source does not move a pixel.

   The band ends inside the mass of the product: below its edge the same footage runs on to the product's own
   wavy lip, so there is no line where the band stops. Nothing is cut or faded at a band edge. The picture below
   the wall is drawn in thin columns. A drip near a side of the band is drawn squeezed up to the lip, like a drop
   that is still forming, while the band changes its width; the lip itself never moves and only rounds off at a
   corner of the band. */
(() => {
  'use strict';
  const VS = 'attribute vec2 p;varying vec2 v;void main(){v=p*.5+.5;gl_Position=vec4(p,0.,1.);}';
  /* e: how far the alpha is taken in at the edge, in parts of the packed frame; lo: where the alpha starts.
     A keyed edge keeps a thin rim of the old background: taking the alpha in by 1-2 px removes it.
     st: the colour half holds straight colour that runs on past the edge (the drip clips), so it is multiplied here. */
  const FS = 'precision mediump float;varying vec2 v;uniform sampler2D t;uniform vec2 e;uniform float lo;uniform float st;'
    + 'float al(vec2 u){return texture2D(t,u+vec2(.5,0.)).g;}'
    + 'void main(){vec2 u=vec2(v.x*.5,1.-v.y);vec3 c=texture2D(t,u).rgb;float g=al(u);'
    + 'if(e.x>0.){g=min(g,min(min(al(u+vec2(e.x,0.)),al(u-vec2(e.x,0.))),min(al(u+vec2(0.,e.y)),al(u-vec2(0.,e.y)))));}'
    + 'float a=smoothstep(lo,.97,g);gl_FragColor=vec4(st>.5?c*a:min(c,vec3(a)),a);}';
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const sstep = (a, b, v) => { const t = clamp((v - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };

  /* Unpacks one video frame into an RGBA canvas. */
  class Unpack {
    /* w, h: size of the colour half. edge: px of the frame to take the alpha in by; lo: alpha threshold; straight: see st */
    constructor(w, h, { edge = 0, lo = .03, straight = false } = {}) {
      const cv = this.cv = document.createElement('canvas'); cv.width = w; cv.height = h;
      const gl = this.gl = cv.getContext('webgl', { alpha: true, premultipliedAlpha: true, antialias: false, depth: false });
      if (!gl) return;
      const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
      const pr = gl.createProgram(); gl.attachShader(pr, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(pr);
      if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) { this.gl = null; return; }
      gl.useProgram(pr);
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
      const loc = gl.getAttribLocation(pr, 'p'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
      gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
      for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
      gl.uniform2f(gl.getUniformLocation(pr, 'e'), edge / (w * 2), edge / h); gl.uniform1f(gl.getUniformLocation(pr, 'lo'), lo); gl.uniform1f(gl.getUniformLocation(pr, 'st'), straight ? 1 : 0);
      gl.viewport(0, 0, w, h); this.ok = true;
    }
    frame(video) {
      const gl = this.gl;
      try { gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, video); } catch (e) { return false; }
      gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); return true;
    }
  }

  class Flow {
    /* wall: the element that holds the bands. reduce: no motion, the end still only.
       still: no footage, the start still fades into the end still (a phone or a slow device: no video, no WebGL). */
    constructor(wall, { reduce = false, still = false, dprMax = 2, base = 'flow/' } = {}) {
      this.wall = wall; this.reduce = reduce; this.still = still; this.dprMax = dprMax; this.base = base; this.items = []; this.sig = '';
      const cv = this.cv = document.createElement('canvas'); cv.className = 'wall__flow'; cv.setAttribute('aria-hidden', 'true'); wall.append(cv);
      this.x = cv.getContext('2d');
      this.un = null;
    }
    /* band: element. d: frame facts in parts of the frame:
       lip    the row that sits on the lower edge of the band
       prof   the lowest row of the product in each column (lip and drips)
       focus  [[band width / frame width, column to centre], ...]; focusSmall for a phone */
    add(band, d) {
      const it = Object.assign({ band, state: 'a', k: 0, imgA: new Image(), imgB: new Image(), video: null }, d);
      it.ar = d.vw / d.vh;
      /* the drips: runs of columns where the product hangs well below its own lip (the lowest fifth of the profile) */
      const p = d.prof, n = p.length, thr = [...p].sort((a, b) => a - b)[Math.floor(n * .2)] + .045; it.segs = [];
      for (let i = 0; i < n; i++) if (p[i] > thr) { let j = i, D = 0; while (j < n && p[j] > thr) D = Math.max(D, p[j++]); it.segs.push({ x0: i / n, x1: j / n, D }); i = j; }
      const touch = () => { this.sig = ''; };
      it.imgB.onload = touch; it.imgB.src = this.base + d.id + '-b.webp';
      if (this.reduce) it.state = 'b';
      else {
        it.imgA.onload = touch; it.imgA.src = this.base + d.id + '-a.webp';
        if (this.still) { this.items.push(it); return it; }
        const v = it.video = document.createElement('video');
        v.muted = true; v.defaultMuted = true; v.playsInline = true; v.setAttribute('playsinline', ''); v.setAttribute('muted', ''); v.preload = 'auto'; v.crossOrigin = 'anonymous';
        v.className = 'wall__vid'; v.setAttribute('aria-hidden', 'true'); v.tabIndex = -1;
        /* rev: the start of the file's sha256; a new clip gets a new address, so a week-long browser cache never keeps the old one */
        v.src = this.base + d.id + '.mp4' + (d.rev ? '?' + d.rev : ''); this.wall.append(v);
      }
      this.items.push(it); return it;
    }
    /* Starts the footage, one band after another. */
    play(stagger = .4) {
      if (this.reduce) return;
      if (!this.un && !this.still) { const d = this.items[0]; if (d) { const u = new Unpack(d.vw, d.vh, { straight: !!d.straight }); if (u.ok) this.un = u; } }
      this.items.forEach((it, i) => setTimeout(() => this.start(it), i * stagger * 1000));
    }
    start(it) {
      if (it.state !== 'a') return;
      const v = it.video, fail = () => { if (it.state === 'a' || it.state === 'v') { it.state = 'ab'; it.t0 = performance.now(); it.dur = 1800; } };
      if (!this.un || !v) return fail();
      const go = () => { if (it.state !== 'a') return; const p = v.play(); it.state = 'v'; it.t0 = performance.now(); if (p && p.catch) p.catch(fail); };
      if (v.readyState >= 3) go(); else { v.addEventListener('canplay', go, { once: true }); v.addEventListener('error', fail, { once: true }); setTimeout(() => { if (it.state === 'a') fail(); }, 5000); }
    }
    /* An overloaded computer cannot keep the footage smooth: every band goes to its end still at once.
       A band that plays fades out of its video; a band that waits fades from its start still. */
    calm() {
      const now = performance.now();
      for (const it of this.items) {
        if (it.state === 'v') { it.state = 'vb'; it.t0 = now; it.dur = 600; }
        else if (it.state === 'a') { it.state = 'ab'; it.t0 = now; it.dur = 1800; }
      }
      this.sig = '';
    }
    /* How long a drip hangs, 0-1. inside: px from the drip to the side of the band (below 0: the side cuts the drip);
       w: px width of the drip. Inside the band it hangs whole; a cut drip goes up into the lip, gone at a third cut. */
    static dripScale(inside, w) { return inside >= 0 ? 1 : 1 - sstep(0, w / 3, -inside); }
    /* The widest a band may grow so that the footage is never stretched: the width of its frame. */
    frameWidth(it) { return this.wall.clientHeight / it.lip * it.ar; }
    size() {
      const w = this.wall.clientWidth, h = this.wall.clientHeight; let fh = 0;
      for (const it of this.items) fh = Math.max(fh, h / it.lip, w * .5 / it.ar);
      const dpr = Math.min(this.dprMax, devicePixelRatio || 1), H = Math.ceil(fh) + 2, cv = this.cv;
      if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(H * dpr); cv.style.height = H + 'px'; this.sig = ''; }
      this.w = w; this.h = h; this.H = H; this.dpr = dpr;
    }
    prof(it, u) { const p = it.prof, f = clamp(u, 0, 1) * p.length - .5, i = clamp(Math.floor(f), 0, p.length - 2), t = clamp(f - i, 0, 1); return p[i] * (1 - t) + p[i + 1] * t; }
    geo(it, wr) {
      const br = it.band.getBoundingClientRect(), bx = br.left - wr.left, bw = br.width;
      let fh = this.h / it.lip, fw = fh * it.ar; if (fw < bw) { fw = bw; fh = fw / it.ar; }
      /* which column sits in the middle of the band: it follows the band width, so the frame never jumps */
      let focus = it.focusSmall;
      if (this.w >= 900 || focus == null) { const f = it.focus, r = bw / fw; focus = f[0][1];
        for (let i = 0; i < f.length - 1; i++) if (r >= f[i][0]) { const t = clamp((r - f[i][0]) / (f[i + 1][0] - f[i][0]), 0, 1); focus = f[i][1] + (f[i + 1][1] - f[i][1]) * t; } }
      const fx = clamp(bx + bw / 2 - focus * fw, bx + bw - fw, bx);
      return { bx, bw, fx, fw, fh };
    }
    draw() {
      const x = this.x, now = performance.now(), wr = this.wall.getBoundingClientRect();
      if (!this.w || Math.abs(wr.width - this.w) > .5 || Math.abs(wr.height - this.h) > .5) this.size();
      let sig = '', live = false; const plan = [];
      for (const it of this.items) {
        const g = this.geo(it, wr), v = it.video;
        if (it.state === 'v') { live = true; if (v.ended || (v.duration && v.duration - v.currentTime < .03)) { it.state = 'vb'; it.t0 = now; it.dur = 600; v.pause(); } }
        if (it.state === 'vb' || it.state === 'ab') { live = true; const q = clamp((now - it.t0) / it.dur, 0, 1); it.k = q * q * (3 - 2 * q); if (q >= 1) { it.state = 'b'; it.k = 1; if (v) { v.removeAttribute('src'); v.load(); v.remove(); it.video = null; } } }
        plan.push(g);
        sig += [it.state, it.k.toFixed(3), g.bx.toFixed(2), g.bw.toFixed(2), g.fx.toFixed(2), g.fw.toFixed(1), it.imgA.complete, it.imgB.complete, it.video && it.state === 'v' ? it.video.currentTime.toFixed(3) + (now - it.t0 < 450 ? now : '') : ''].join(',') + ';';
      }
      if (sig === this.sig) return live;
      this.sig = sig;
      const d = this.dpr, x1px = 1 / d; x.setTransform(d, 0, 0, d, 0, 0); x.clearRect(0, 0, this.w, this.H); x.imageSmoothingQuality = 'high';
      this.items.forEach((it, i) => {
        const g = plan[i], v = it.video, okA = it.imgA.complete && it.imgA.naturalWidth, okB = it.imgB.complete && it.imgB.naturalWidth;
        const layers = [];
        const fromVideo = (it.state === 'v' || it.state === 'vb') && v && v.readyState >= 2 && this.un.frame(v);
        if (it.state === 'v' && v.readyState >= 2 && !fromVideo) { it.state = 'ab'; it.t0 = now; it.dur = 1800; it.k = 0; v.pause(); this.sig = ''; }
        if (it.state === 'a') { if (okA) layers.push([it.imgA, 1]); }
        else if (it.state === 'v') { if (fromVideo) { const k = clamp((now - it.t0) / 420, 0, 1); if (k < 1 && okA) layers.push([it.imgA, 1 - k]); layers.push([this.un.cv, k < 1 && okA ? k : 1]); } else if (okA) layers.push([it.imgA, 1]); }
        else if (it.state === 'vb') { if (fromVideo && okB) { layers.push([this.un.cv, 1 - it.k]); layers.push([it.imgB, it.k]); } else if (okB) layers.push([it.imgB, 1]); else if (fromVideo) layers.push([this.un.cv, 1]); }
        else if (it.state === 'ab') { if (okA && okB) { layers.push([it.imgA, 1 - it.k]); layers.push([it.imgB, it.k]); } else if (okB) layers.push([it.imgB, 1]); else if (okA) layers.push([it.imgA, 1]); }
        else if (okB) layers.push([it.imgB, 1]);
        it.band.classList.toggle('has-flow', layers.length > 0);
        if (!layers.length) return;
        x.globalCompositeOperation = 'lighter';
        /* the body: inside the band */
        /* the clip takes whole device pixels, so no light hairline stays between this band and the next one */
        const y0 = this.h, xa = Math.floor(g.bx * d + .01) / d, xb = Math.ceil((g.bx + g.bw) * d - .01) / d;
        const outL = g.bx < .5, outR = g.bx + g.bw > this.w - .5;   /* a side on the edge of the page: the product runs on past it */
        x.save(); x.beginPath(); x.rect(xa, 0, xb - xa, y0); x.clip();
        for (const [src, a] of layers) { x.globalAlpha = a; x.drawImage(src, g.fx, 0, g.fw, g.fh); }
        x.restore();
        /* the lip and the drips: below the wall, in columns. A drip inside the band hangs whole. A drip the side of the
           band cuts goes up into the lip (the part below the lip from yA down is drawn squeezed), so no half drip with a
           straight cut edge shows. */
        const Z = Math.min(16, .2 * g.bw), segs = it.segs, e = .5 / it.prof.length;
        for (const s of segs) {
          const inside = Math.min(outL ? 1e9 : g.fx + s.x0 * g.fw - g.bx, outR ? 1e9 : g.bx + g.bw - (g.fx + s.x1 * g.fw)), lip = Math.min(this.prof(it, s.x0 - e), this.prof(it, s.x1 + e));
          s.yA = lip * g.fh; s.sc = Flow.dripScale(inside, (s.x1 - s.x0) * g.fw);
        }
        const col = (px) => {
          const u = (px - g.fx) / g.fw; let k = 0;
          while (k < segs.length && segs[k].x1 < u) k++;
          const S = segs[k] && u >= segs[k].x0 ? segs[k] : null, sc = S ? S.sc : 1, yA = S && sc < .999 ? S.yA : 0;
          let lf = 0; const de = Math.min(outL ? 1e9 : px - g.bx, outR ? 1e9 : g.bx + g.bw - px);   /* at a corner of the band the lip rounds off */
          if (de < Z) { const p = this.prof(it, u) * g.fh, len = Math.max(0, yA ? yA - y0 + (p - yA) * sc : p - y0), q = 1 - clamp(de / Z, 0, 1); lf = len * (1 - Math.sqrt(1 - q * q)); }
          return [lf, yA, yA ? sc : 1];
        };
        const H = this.H, strip = (x0, x1, [lf, yA, sc]) => {
          for (const [src, a] of layers) {
            const kx = src.width / g.fw, ky = src.height / g.fh; x.globalAlpha = a;
            /* source rows s0..s1 (canvas units) go to d0, squeezed by k */
            const part = (d0, s0, s1, k) => { const sy = s0 * ky, sh = Math.min(src.height - sy, (s1 - s0) * ky); if (sh <= 1) return; x.drawImage(src, (x0 - g.fx) * kx, sy, (x1 - x0) * kx, sh, x0, d0, x1 - x0, sh / ky * k); };
            if (yA) { part(y0, y0 + lf, yA + lf, 1); part(yA, yA + lf, H + lf, sc); } else part(y0, y0 + lf, H + lf, 1);
          }
        };
        const same = (p, q) => Math.abs(p[0] - q[0]) < .2 && Math.abs(p[1] - q[1]) < .2 && Math.abs(p[2] - q[2]) < .2;
        let s0 = xa, c0 = col(xa + x1px / 2);
        for (let px = xa + x1px; px <= xb + 1e-6; px += x1px) {
          const c = px < xb - 1e-6 ? col(px + x1px / 2) : null;
          if (!c || !same(c, c0)) { strip(s0, Math.min(px, xb), c0); s0 = px; c0 = c; }
        }
        x.globalAlpha = 1; x.globalCompositeOperation = 'source-over';
      });
      return live;
    }
  }
  window.AAEFlow = { Flow, Unpack };
})();
