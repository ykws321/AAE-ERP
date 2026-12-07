/* flow.js: the wet bands of the palette hero, and the unpacker of packed footage (the task layout).

   Flow: one still per band, the product with its drips, cut from real footage. The band ends inside the mass of the
   product: below its edge the same still runs on to the product's own wavy lip, so there is no line where the band
   stops. The picture below the wall is drawn in columns. A drip is never squeezed or stretched: its lower part slides
   down from under the lip (a shift of the picture, the shape stays), once, with a soft ease, after the intro.
   A drip hangs at most `reach` of the wall height below the band: a longer one shows its tip and less of its stalk.
   A drip that a side of the band would cut goes up under the lip, so no half drip with a straight edge shows;
   the lip itself never moves and only rounds off at a corner of the band.
   A shadow baked into the still would stay behind a drip that moves: the stills carry none (site/tools/unshadow.py),
   and the canvas casts one shadow from the shape it has drawn (SHADOW: the baked one, fitted on both stills). */
(() => {
  'use strict';
  const VS = 'attribute vec2 p;varying vec2 v;void main(){v=p*.5+.5;gl_Position=vec4(p,0.,1.);}';
  /* e: how far the alpha is taken in at the edge, in parts of the packed frame; lo: where the alpha starts.
     A keyed edge keeps a thin rim of the old background: taking the alpha in by 1-2 px removes it.
     st: the colour half holds straight colour that runs on past the edge, so it is multiplied here. */
  const FS = 'precision mediump float;varying vec2 v;uniform sampler2D t;uniform vec2 e;uniform float lo;uniform float st;'
    + 'float al(vec2 u){return texture2D(t,u+vec2(.5,0.)).g;}'
    + 'void main(){vec2 u=vec2(v.x*.5,1.-v.y);vec3 c=texture2D(t,u).rgb;float g=al(u);'
    + 'if(e.x>0.){g=min(g,min(min(al(u+vec2(e.x,0.)),al(u-vec2(e.x,0.))),min(al(u+vec2(0.,e.y)),al(u-vec2(0.,e.y)))));}'
    + 'float a=smoothstep(lo,.97,g);gl_FragColor=vec4(st>.5?c*a:min(c,vec3(a)),a);}';
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  /* the shadow under the product, in px of the 1032 px frame: offset right and down, gaussian sigma (canvas blur = 2 sigma) */
  const SHADOW = { color: 'rgba(27,19,16,.38)', dx: 15, dy: 27, sigma: 6.5 };
  const SEAM = .035;   /* the rows where a drip's neck blends into its shifted stalk, a part of the frame height */
  const RAMP = 28;     /* px of band side over which a drip goes up under the lip before the side reaches it */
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
    /* wall: the element that holds the bands. reduce: no motion, the drips hang from the start.
       reach: how far below the band a drip may hang, a share of the wall height. */
    constructor(wall, { reduce = false, reach = .5, dprMax = 2, base = 'flow/' } = {}) {
      this.wall = wall; this.reduce = reduce; this.reach = reach; this.dprMax = dprMax; this.base = base; this.items = []; this.sig = ''; this.t = 0;
      const cv = this.cv = document.createElement('canvas'); cv.className = 'wall__flow'; cv.setAttribute('aria-hidden', 'true'); wall.append(cv);
      this.x = cv.getContext('2d');
    }
    /* band: element. d: frame facts in parts of the frame:
       lip    the row that sits on the lower edge of the band
       prof   the lowest row of the product in each column (lip and drips)
       focus  [[band width / frame width, column to centre], ...]; focusSmall for a phone */
    add(band, d) {
      const it = Object.assign({ band, img: new Image(), t0: this.reduce ? -Infinity : Infinity }, d);
      it.ar = d.vw / d.vh;
      /* the drips: runs of columns where the product hangs well below its own lip (the lowest fifth of the profile).
         A run takes in the flare of its neck too, down the slope to the lip: a drip goes under the lip with its neck,
         so a cut or a hidden drip leaves a flat lip and no curved stub (owner 07.12). */
      const p = d.prof, n = p.length, base = [...p].sort((a, b) => a - b)[Math.floor(n * .2)], thr = base + .045; it.segs = [];
      let end = 0;
      for (let i = 0; i < n; i++) if (p[i] > thr) {
        let j = i, D = 0; while (j < n && p[j] > thr) D = Math.max(D, p[j++]);
        let a = i, b = j;
        while (a > end && p[a - 1] < p[a] && p[a - 1] > base + .006) a--;
        while (b < n && p[b] < p[b - 1] && p[b] > base + .006 && !(p[b] > thr)) b++;
        it.segs.push({ x0: a / n, x1: b / n, D, lip0: Math.min(p[Math.max(0, a - 1)], p[Math.min(n - 1, b)]), side: 1, off: 0 });
        end = b; i = b - 1;
      }
      it.src = null;
      it.img.onload = () => { it.src = it.img; this.sig = ''; };
      it.img.src = this.base + d.id + '.webp';
      this.items.push(it); return it;
    }
    /* The drips run out of the lip, one band after another (stagger: s between bands). */
    play(stagger = .4) {
      if (this.reduce) return;
      const now = performance.now();
      this.items.forEach((it, i) => { it.t0 = now + i * stagger * 1000; });
      this.sig = '';
    }
    /* How much of a drip shows, 0-1, ms after its start: a slow start, a soft stop, no jolt at either end. */
    static grow(ms, dur) { const t = clamp(ms / dur, 0, 1); return t * t * t * (t * (t * 6 - 15) + 10); }
    /* How far a drip hangs out, 0-1, from inside: px from the drip to the side of the band. It follows the band side,
       not a clock: the drip is all up before the side reaches it and comes out as the side moves away, so the side
       never cuts a drip in half, however fast the band changes (owner 07.12). */
    static side(inside) { return sstep(1, 1 + RAMP, inside); }
    /* The widest a band may grow so that the still is never stretched: the width of its frame. */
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
    /* Each drip: yA, the row where it leaves the lip; off, px of its upper part kept under the lip. */
    hang(it, g, now, dt) {
      const outL = g.bx < .5, outR = g.bx + g.bw > this.w - .5;   /* a side on the edge of the page: the product runs on past it */
      const low = this.h * (1 + this.reach);
      let live = false;
      it.segs.forEach((s, k) => {
        const inside = Math.min(outL ? 1e9 : g.fx + s.x0 * g.fw - g.bx, outR ? 1e9 : g.bx + g.bw - (g.fx + s.x1 * g.fw));
        const lip = s.lip0, len = Math.max(1, (s.D - lip) * g.fh);
        s.yA = lip * g.fh;
        s.side = Flow.side(inside);
        /* the start: drips of one band one after another, a long one a little longer */
        const ms = now - it.t0 - k * 140, dur = 1300 + len * 2.4, grown = Flow.grow(ms, dur);
        if (ms > -400 && ms < dur) live = true;
        const vis = Math.min(1, Math.max(0, (low - s.yA) / len)) * grown * s.side;
        s.off = (1 - vis) * len;
      });
      return live;
    }
    draw() {
      const x = this.x, now = performance.now(), wr = this.wall.getBoundingClientRect(), dt = this.t ? Math.min(100, now - this.t) : 0;
      this.t = now;
      if (!this.w || Math.abs(wr.width - this.w) > .5 || Math.abs(wr.height - this.h) > .5) this.size();
      let sig = '', live = false; const plan = [];
      for (const it of this.items) {
        const g = this.geo(it, wr);
        if (this.hang(it, g, now, dt)) live = true;
        plan.push(g);
        sig += [g.bx.toFixed(2), g.bw.toFixed(2), g.fx.toFixed(2), g.fw.toFixed(1), !!it.src, it.segs.map((s) => s.off.toFixed(2)).join(' ')].join(',') + ';';
      }
      if (sig === this.sig) return live;
      this.sig = sig;
      const d = this.dpr, x1px = 1 / d, cv = this.cv; x.setTransform(d, 0, 0, d, 0, 0); x.clearRect(0, 0, this.w, this.H); x.imageSmoothingQuality = 'high';
      /* below the wall the columns go to a second canvas first; it is copied with one shadow under the whole shape */
      const o = this.o || (this.o = document.createElement('canvas'));
      if (o.width !== cv.width || o.height !== cv.height) { o.width = cv.width; o.height = cv.height; }
      const ox = o.getContext('2d'); ox.setTransform(d, 0, 0, d, 0, 0); ox.imageSmoothingQuality = 'high';
      this.items.forEach((it, i) => {
        const g = plan[i], src = it.src;
        if (!src) return;
        /* the body: inside the band. The clip takes whole device pixels, so no light hairline stays between this band
           and the next one */
        const y0 = this.h, xa = Math.floor(g.bx * d + .01) / d, xb = Math.ceil((g.bx + g.bw) * d - .01) / d;
        const outL = g.bx < .5, outR = g.bx + g.bw > this.w - .5;
        x.save(); x.beginPath(); x.rect(xa, 0, xb - xa, y0); x.clip(); x.drawImage(src, g.fx, 0, g.fw, g.fh); x.restore();
        /* the lip and the drips: below the wall, in columns. A drip column takes its rows down to yA as they are and its
           rows from yA + off on, drawn at yA: the lower part of the drip hangs from the lip, shifted, not scaled. Over the
           SEAM rows below yA the neck fades into the shifted stalk, so a neck wider than the stalk tapers into it. */
        const Z = Math.min(16, .2 * g.bw), segs = it.segs;
        const col = (px) => {
          const u = (px - g.fx) / g.fw; let k = 0;
          while (k < segs.length && segs[k].x1 < u) k++;
          const S = segs[k] && u >= segs[k].x0 ? segs[k] : null, off = S ? S.off : 0, yA = S && off > .01 ? Math.round(S.yA * d) / d : 0;
          let lf = 0; const de = Math.min(outL ? 1e9 : px - g.bx, outR ? 1e9 : g.bx + g.bw - px);   /* at a corner of the band the lip rounds off */
          if (de < Z) { const p = this.prof(it, u) * g.fh, len = Math.max(0, (yA && p > yA ? Math.max(yA, p - off) : p) - y0), q = 1 - clamp(de / Z, 0, 1); lf = Math.round(len * (1 - Math.sqrt(1 - q * q)) * d) / d; }
          return [lf, yA, yA ? off : 0, yA ? 1 - sstep(0, F, off) : 1];
        };
        const H = this.H, kx = src.width / g.fw, ky = src.height / g.fh, F = Math.round(SEAM * g.fh * d) / d;
        const strip = (x0, x1, [lf, yA, off, keep]) => {
          /* source rows s0..s1 (canvas units) go to d0 */
          const part = (d0, s0, s1) => { const sy = s0 * ky, sh = Math.min(src.height - sy, (s1 - s0) * ky); if (sh <= .5) return; ox.drawImage(src, (x0 - g.fx) * kx, sy, (x1 - x0) * kx, sh, x0, d0, x1 - x0, sh / ky); };
          if (!yA) { part(y0, y0 + lf, H + lf); return; }
          /* at a corner of the band the whole column goes up by lf, the neck of a drip too */
          const top = yA - lf;
          part(y0, y0 + lf, yA);
          /* the seam: both pictures added with weights that sum to 1, so the stalk stays opaque. Rows of 1 device px on
             the device grid (yA and F are on it): a row edge between device px would leave a light hairline.
             keep: the neck fades out as the drip goes up, so a drip under the lip leaves no stub of its neck; the stalk
             takes the rest of the weight, so where both are there the drip stays opaque. */
          ox.globalCompositeOperation = 'lighter';
          for (let r = 0; r < F - 1e-6; r += x1px) {
            const t = sstep(0, F, r + x1px / 2);
            ox.globalAlpha = (1 - t) * keep; part(top + r, yA + r, yA + r + x1px);
            ox.globalAlpha = 1 - (1 - t) * keep; part(top + r, yA + off + r, yA + off + r + x1px);
          }
          ox.globalAlpha = 1; ox.globalCompositeOperation = 'source-over';
          part(top + F, yA + off + F, H);
        };
        const same = (p, q) => Math.abs(p[0] - q[0]) < .2 && Math.abs(p[1] - q[1]) < .2 && Math.abs(p[2] - q[2]) < .2 && Math.abs(p[3] - q[3]) < .01;
        ox.clearRect(xa, y0, xb - xa, H - y0);
        let s0 = xa, c0 = col(xa + x1px / 2);
        for (let px = xa + x1px; px <= xb + 1e-6; px += x1px) {
          const c = px < xb - 1e-6 ? col(px + x1px / 2) : null;
          if (!c || !same(c, c0)) { strip(s0, Math.min(px, xb), c0); s0 = px; c0 = c; }
        }
        /* the shadow takes device px, the scale of the frame on the page; it is kept below the wall */
        const k = g.fw / it.vw * d, X0 = Math.round(xa * d), Y0 = Math.round(y0 * d), W0 = Math.round(xb * d) - X0;
        x.save(); x.setTransform(1, 0, 0, 1, 0, 0); x.beginPath(); x.rect(0, Y0, cv.width, cv.height - Y0); x.clip();
        x.shadowColor = SHADOW.color; x.shadowBlur = 2 * SHADOW.sigma * k; x.shadowOffsetX = SHADOW.dx * k; x.shadowOffsetY = SHADOW.dy * k;
        x.drawImage(o, X0, Y0, W0, cv.height - Y0, X0, Y0, W0, cv.height - Y0);
        x.restore();
      });
      return live;
    }
  }
  window.AAEFlow = { Flow, Unpack };
})();
