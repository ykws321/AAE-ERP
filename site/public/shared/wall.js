/* wall.js: the 5 bands of the palette hero in 1 WebGL layer, and the grains that fall from the dry ones.

   Each band is a photo of the product that ends in its own lower edge: a lip with drips (wet) or a heap (dry). Nothing
   is cut and nothing is pasted over: a band is a mesh, and the mesh bends the photo.
   - Where 2 bands meet, their lower edges come to 1 height. The edge of each photo goes there over a short way, so the
     line under the wall is one line from side to side. A heap runs on a little behind its neighbour, a lip lies over
     it with a round corner, as thick puree lies over powder.
   - A drip hangs from the first frame as a round drop, then runs out: its tip goes down as it is and its neck gets
     longer (run). Nothing is pressed flat.
   - A drip that a band side would cut stays up: a small swell of the lip.
   The photo grows with a band that is wider than it, so the lower part never parts from the upper one.
   PHOTOS: facts of each photo in its px, made by site/tools/wall_edges.py. cut: the columns a phone shows; a phone loads
   them alone (<photo>-m.webp, site/tools/phone_cut.py). */
(() => {
  'use strict';
  const PHOTOS = {
    rasp: { src: '/media/flow/rasp.webp', w: 1032, h: 1536, row: 903, cut: [350, 710], tones: ['#580004', '#67000e', '#760917', '#811e26', '#97343e'],
      drips: [[33, 116, 43, 105, 1013, 932, 979], [221, 367, 231, 333, 1064, 957, 1017], [367, 675, 453, 579, 1130, 986, 1081], [675, 771, 699, 769, 1023, 955, 994], [862, 988, 870, 975, 1073, 949, 1031]],
      edge: [909,911,914,922,930,930,931,931,932,932,933,933,934,934,934,922,916,914,912,912,912,914,917,921,924,927,930,935,935,935,936,936,937,938,938,939,940,941,942,942,943,944,944,945,945,945,945,945,945,945,945,945,945,945,945,946,946,946,946,946,946,946,946,946,946,947,947,947,947,947,947,947,947,947,948,948,948,948,948,948,948,948,948,948,948,947,946,944,943,941,939,937,936,934,933,933,921,914,910,909,909,911,913,915,919,924,932,935,935,935,935,935,935,935,935,935,935,935,935,935,935,935,935,932,928,927,924,924] },
    apple: { src: '/media/flow/apple.webp', w: 1032, h: 1536, row: 954, cut: [440, 800], tones: ['#ae5801', '#c16401', '#ce6806', '#d07706', '#cb6f31'],
      drips: [[36, 132, 42, 126, 1084, 992, 1051], [201, 415, 243, 375, 1199, 1036, 1118], [559, 752, 597, 708, 1131, 1016, 1091], [814, 993, 879, 976, 1113, 1032, 1065]],
      edge: [962,966,974,981,987,987,987,987,987,987,987,987,987,987,987,987,985,979,972,969,971,975,981,984,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,981,978,972,965,963,966,966,967,967,966,966,965,969,974,976,978,981,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,987,989,989,988,989,990,990,990,990,990,990,990,989,989,989,989,988,988,988,988,987,987,987,987,986,986,986,986,986,982,972,966,963,962] },
    cocoa: { src: '/media/band/cocoa.webp', w: 1000, h: 1336, row: 811, cut: [0, 400], tones: ['#2b0f04', '#481100', '#4d1e0e', '#582b1a', '#703620'],
      drips: [],
      edge: [817,818,819,821,823,825,828,832,836,840,844,849,854,859,861,863,864,864,865,867,872,878,885,890,892,890,883,872,859,847,841,840,842,847,852,856,859,859,858,857,858,861,864,868,874,881,887,892,895,897,899,902,907,914,924,934,941,944,944,944,945,948,950,951,950,946,941,937,934,931,927,924,921,921,921,922,923,925,927,928,928,926,925,923,922,921,920,917,913,906,898,892,887,885,885,885,884,881,877,875,877,881,887,892,895,896,894,889,878,865,855,850,851,854,855,854,850,846,842,840,840,842,845,847,847,844,838,831] },
    paprika: { src: '/media/band/paprika.webp', w: 1000, h: 1250, row: 908, cut: [330, 790], tones: ['#6c1100', '#8c1903', '#aa2802', '#b83512', '#bb4a27'],
      drips: [],
      edge: [915,917,921,924,925,925,924,925,928,933,938,941,944,946,947,949,952,957,962,966,969,972,974,976,978,978,977,974,969,965,961,959,957,955,954,953,953,953,953,954,954,954,953,951,948,945,942,940,938,936,934,935,938,941,945,948,950,951,952,952,952,953,955,955,955,955,957,960,965,971,978,982,983,980,975,973,973,974,976,977,977,976,973,968,961,955,950,945,940,935,931,929,927,926,925,923,922,922,923,925,929,932,934,935,936,939,946,953,962,968,971,971,970,968,965,962,956,950,941,934,928,925,925,926,927,926,924,921] },
    poppy: { src: '/media/band/poppy.webp', w: 1000, h: 1250, row: 867, cut: [596, 1000], tones: ['#181f21', '#2b303a', '#3a3f4d', '#454d58', '#4b5463'],
      drips: [],
      edge: [896,905,913,917,918,918,916,916,916,919,924,929,934,938,939,937,933,927,920,913,907,902,896,893,895,903,917,929,939,943,944,943,943,944,946,948,949,948,942,933,923,915,909,908,910,914,920,927,933,938,943,948,952,956,958,958,956,953,948,943,937,932,930,930,931,933,934,934,936,940,947,956,965,973,979,981,981,981,979,976,972,963,952,941,932,926,921,919,918,918,916,914,911,910,911,911,911,909,905,901,901,903,908,915,922,928,934,938,943,946,947,946,943,938,933,928,924,920,914,906,898,892,888,885,883,880,877,875] }
  };
  /* the motion of a band, set in the CRM («Сайт» → «Товары»). A product whose photo here moves in another way, or that has
     no photo here, takes the shape of the photo named by the motion. */
  const SHAPES = { drip: 'apple', dust: 'paprika', seed: 'poppy' };
  const flowOf = (id) => id === SHAPES.seed ? 'seed' : PHOTOS[id].drips.length ? 'drip' : 'dust';
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const smooth = (a, b, v) => { const t = clamp((v - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };

  /* ---------- geometry: plain functions, px of the page unless said otherwise */

  /* the lower edge of the photo at a column (both in photo px). Past its sides the photo goes on as in a mirror. */
  const edgeAt = (p, x) => { x = x < 0 ? -x : x > p.w ? 2 * p.w - x : x; const n = p.edge.length, f = clamp(x / p.w * n - .5, 0, n - 1), i = Math.min(n - 2, Math.floor(f)); return p.edge[i] + (p.edge[i + 1] - p.edge[i]) * (f - i); };

  /* The photo of a phone: the columns `cut` of the whole one, with the facts moved to them. A drip that the cut goes
     through stays in the list: it is a drip that a band side would cut. */
  const cutOf = (p) => {
    const [a, b] = p.cut, w = b - a, n = p.edge.length;
    return { ...p, src: p.src.replace('.webp', '-m.webp'), w, cut: [0, w], edge: Array.from({ length: n }, (_, i) => edgeAt(p, a + (i + .5) * w / n)),
      drips: p.drips.filter((v) => v[1] > a && v[0] < b).map(([l, r, x, y, ...rows]) => [l - a, r - a, x - a, y - a, ...rows]) };
  };

  /* How high a drip l px long is drawn, a share of the still. flare, tip: the parts that keep their shape, the first at
     the lip, the other at the end. While there is no neck between them they are lower than in the still, never lower
     than START: a round drop. From there to the whole shape the change is soft. */
  const START = .8;
  const heightOf = (l, flare, tip) => { const x = l / (flare + tip); return x < .8 ? x : x < 1.2 ? 1 - (1.2 - x) * (1.2 - x) / .8 : 1; };

  /* What a drip l px long shows y px below the lip: 2 rows of the still, px below its lip, and how much of the second,
     0-1. The first row belongs to the flare, which hangs on the lip; the second to the tip, which has gone up as a whole
     by what the neck is shorter. They change over in the neck: its sides run straight down there, so no seam is seen. */
  const run = (y, { full, l, flare, tip, g }) => {
    if (y <= 0 || l >= full) return [y, y, 0];
    const a = flare * g, b = l - tip * g, mid = (a + b) / 2, half = Math.max((b - a) / 2, .3 * tip * g);
    return [y / g, full - (l - y) / g, smooth(Math.max(0, mid - half), mid + half, y)];
  };

  /* The drip nearest to a column, as it is there: its lengths in px from the lip at this column. Between the drips there
     is nothing below the lip, so the change from one to the next is not seen. A drip that a band side would cut is only a
     swell a few px high: its length goes to 0 at its sides, else it has a straight bottom. */
  const dripAt = (p, col, base, k, ls) => {
    let j = -1, off = 1e9;
    p.drips.forEach((v, i) => { const o = Math.max(0, v[0] - col, col - v[1]); if (o < off) { off = o; j = i; } });
    if (j < 0) return null;
    const [a, b, , , low, from, to] = p.drips[j], [whole, flare, tip] = partsOf(p, j, k), full = Math.max(1, (low - base) * k), g = heightOf(ls[j], flare, tip);
    const u = (2 * col - a - b) / (b - a), round = Math.max(0, 1 - u * u), l = clamp(ls[j] + full - whole, .01, full);
    return { full, l: l * (round + (1 - round) * smooth(.3, START, g)), flare: Math.max(0, (from - base) * k), tip: (low - to) * k, g };
  };
  /* a drip in its middle, px: its whole length, its flare and its tip */
  const partsOf = (p, j, k) => { const [, , a, b, low, from, to] = p.drips[j], base = edgeAt(p, (a + b) / 2); return [low - base, Math.max(0, from - base), low - to].map((v) => v * k); };

  /* How long a drip is t s after its start, 0-1: it starts and ends without a jolt and creeps at the end, as thick
     puree does. */
  const grow = (t, tau) => { if (t <= 0) return 0; const u = t / tau; return u > 10 ? 1 : 1 - (1 + u) * Math.exp(-u); };

  /* The place of a photo in a band x..x + w of a wall h high: k, its scale; x0, y0, its corner. The photo is as high as
     the wall asks and never narrower than the band; between the two the scale turns softly. */
  const place = (p, focus, x, w, h) => {
    const a = h / p.row, b = w / p.w, m = Math.max(a, b), k = m * Math.pow(Math.pow(a / m, 8) + Math.pow(b / m, 8), 1 / 8);
    return { k, x0: clamp(x + w / 2 - focus * p.w * k, x + w - p.w * k, x), y0: h - p.row * k };
  };

  /* Which column of the photo stands in the middle of the band, 0-1. A lip: the one whose sides cut no drip at the 2
     usual widths (narrow: a neighbour is open; rest) and that shows more whole drips. A heap: the one whose edge is at
     the sides already near the height where the neighbours meet (deep, px below the wall), so it bends the least. */
  const focusOf = (p, narrow, rest, h, deep = 0) => {
    let best = .5, top = -1e9;
    for (let c = .06; c <= .94; c += .005) {
      let score = -Math.abs(c - .5) * 8;
      for (const w of [narrow, rest]) {
        const g = place(p, c, 0, w, h), l = -g.x0 / g.k, r = l + w / g.k; let worst = 40;
        if (!p.drips.length) { score -= 2 * Math.max(...[l, r].map((x) => Math.abs(g.y0 + edgeAt(p, x) * g.k - h - deep))); continue; }
        for (const [, , a, b] of p.drips) {
          const whole = a >= l && b <= r;
          worst = Math.min(worst, whole ? Math.min(a - l, r - b) : b <= l ? l - b : a >= r ? a - r : -40);
          if (whole) score += 14;
        }
        score += worst;
      }
      if (score > top) { top = score; best = c; }
    }
    return best;
  };

  /* How far the edge of a photo moves at a column, so that it meets its neighbour. d: px from the band side (less than 0:
     past it), way: how far in the bend goes, by: the move at the side itself. Past the side a heap goes up behind the
     neighbour. */
  const bend = (d, way, by) => d >= way ? 0 : d >= 0 ? by * Math.pow(1 - (d / way) * (d / way), 2) : by + d * .5;

  /* The round corner of a lip at a band side: how far it goes up, d px from the side, r: its radius. */
  const corner = (d, r) => d >= r ? 0 : r * (1 - Math.sqrt(Math.max(0, 1 - Math.pow(1 - Math.max(0, d) / r, 2))));

  /* ---------- drawing */
  const VS = `#version 300 es
in vec2 p; in vec3 uv; in vec4 f; uniform vec2 size; out vec3 vuv; out vec4 vf;
void main(){ vuv = uv; vf = f; gl_Position = vec4(p.x / size.x * 2. - 1., 1. - p.y / size.y * 2., 0., 1.); }`;
  /* uv: a column of the photo and 2 of its rows, f.w: how much of the second row is seen (run).
     f.x: px below the heap, f.y: px past the band side, f.z: px of the screen above the end of the column (a swell ends
     where the photo does not: its edge is made smooth here). Far from the heap the grains thin out whole: the threshold of
     their alpha goes up, so the small ones go first and none turns into a grey spot. Seeds are large and
     alike: that would bite pieces off them, so they fade as they are. Past the band side the mass breaks up into grains
     (noise): a lump that fades is a ghost.
     lod: the size of the photo on the screen. It is 1 for the whole band: a neck that stretches must not go blurred.
     mode 0: the photo as it is; 1: another photo in the shape of this one, a lip (wet) also in its light, else the drips
     lie flat; 2: 1 colour in the shape and light of it. */
  const FS = `#version 300 es
precision highp float; in vec3 vuv; in vec4 vf; out vec4 o;
uniform sampler2D tex; uniform sampler2D other; uniform int mode; uniform vec3 hue; uniform vec3 far; uniform vec4 cover; uniform float lod; uniform bool seed; uniform bool wet;
float hash(vec2 p){ p = fract(p * vec2(123.34, 345.45)); p += dot(p, p + 34.345); return fract(p.x * p.y); }
float noise(vec2 p){ vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y); }
vec3 photo(vec2 at){ return texture(other, at * cover.xy + cover.zw).rgb; }
void main(){ vec4 c = mix(textureLod(tex, vuv.xy, lod), textureLod(tex, vuv.xz, lod), vf.w);
  if (vf.w > 0. && vf.w < 1. && c.a > 0.) c *= smoothstep(.25, .75, c.a) / c.a; /* 2 sides a hair apart are 1 clean side */
  if (mode > 0 && c.a > 0.) { vec3 own = c.rgb / c.a;
    float light = clamp(dot(own, vec3(.3, .6, .1)) / .33, .35, 1.6);
    c.rgb = c.a * (mode == 1 ? mix(photo(vuv.xy), photo(vuv.xz), vf.w) * (wet ? light : 1.) : hue * light); }
  float t = smoothstep(far.x, far.y, vf.x), side = smoothstep(far.z * .2, far.z, vf.y);
  if (side > 0.) c *= seed ? 1. - side : smoothstep(side * 1.2 - .2, side * 1.2, noise(vuv.xy * vec2(textureSize(tex, 0)) / 7.));
  if (seed) c *= 1. - t;
  else if (t > 0. && c.a > 0.) { float a = smoothstep(t * .92, t * .92 + .28, c.a) * c.a * (1. - t); c *= a / c.a; }
  o = c * clamp(vf.z, 0., 1.); }`;
  const ROWS_UP = [0, .3, .45, .55, .65, .75, .84, .92, 1], ROWS_LOW = 30, PARTS = [['p', 2], ['uv', 3], ['f', 4]], SIZE = 9;

  class Wall {
    /* wall: the element with the bands. reach: how far the layer goes below the wall, a share of its height. phone: the
       bands are narrow, their photos are the cut ones. A computer that would draw it without its graphics card gets the
       plain pictures: they do not jerk. */
    constructor(wall, { reduce = false, reach = .34, phone = false } = {}) {
      this.phone = phone; this.wall = wall; this.reduce = reduce; this.reach = reach; this.items = []; this.sig = ''; this.ok = false; this.t0 = reduce ? -Infinity : Infinity;
    }
    /* the layer itself. false: there is no WebGL, or it would be drawn without the graphics card */
    open() {
      const cv = this.cv = document.createElement('canvas'); cv.className = 'wall__cv'; cv.setAttribute('aria-hidden', 'true');
      const gl = this.gl = cv.getContext('webgl2', { alpha: true, premultipliedAlpha: true, antialias: false, depth: false, powerPreference: 'high-performance', failIfMajorPerformanceCaveat: true });
      if (!gl) return false;
      const pr = this.pr = gl.createProgram();
      for (const [type, src] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, FS]]) { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); gl.attachShader(pr, s); }
      gl.linkProgram(pr);
      cv.addEventListener('webglcontextlost', () => { this.ok = false; cv.remove(); this.wall.classList.remove('on'); this.plain(); });
      this.wall.append(cv); return true;
    }
    /* The graphics card builds the program beside the page. Asked for its result too early, it holds the page for 0.3 s, so
       the page first asks if the work is done, for 5 s at most. */
    async build() {
      const { gl, pr } = this, par = gl.getExtension('KHR_parallel_shader_compile');
      for (let i = 0; par && i < 300 && !gl.getProgramParameter(pr, par.COMPLETION_STATUS_KHR); i++) await new Promise((next) => setTimeout(next, 16));
      if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(pr) || 'the layer has no program');
      gl.useProgram(pr); this.u = {}; for (const n of ['size', 'tex', 'other', 'mode', 'hue', 'far', 'cover', 'lod', 'seed', 'wet']) this.u[n] = gl.getUniformLocation(pr, n);
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer());
      let at = 0; for (const [name, n] of PARTS) { const l = gl.getAttribLocation(pr, name); gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, n, gl.FLOAT, false, SIZE * 4, at * 4); at += n; }
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.uniform1i(this.u.tex, 0); gl.uniform1i(this.u.other, 1);
    }
    /* band: element; id: its product; flow: the motion; photo: the product photo of the site, for a product without a
       photo here; hex */
    add(band, id, { flow = '', photo = null, hex = '#888888' } = {}) {
      const own = PHOTOS[id] && (!SHAPES[flow] || flowOf(id) === flow) ? PHOTOS[id] : null, whole = own || PHOTOS[SHAPES[flow] || SHAPES.dust], p = this.phone ? cutOf(whole) : whole;
      const it = { band, p, wet: p.drips.length > 0, mode: own ? 0 : photo ? 1 : 2, photo, hex, tones: own ? own.tones : [hex], seed: whole === PHOTOS[SHAPES.seed], focus: .5, home: [] };
      this.items.push(it);
      it.load = Promise.all([this.picture(p.src), it.mode === 1 ? this.picture(photo).catch(() => { it.mode = 2; }) : null])
        .then((pics) => { it.pics = pics; }).catch((e) => { console.error(e); it.failed = true; });
      return it;
    }
    /* In the first second the graphics card is busy with the first frames of the page, and a layer asked for then holds the
       page until the card is free, 0.3-0.6 s. So a worker waits for it. No worker, or no answer in 1.5 s: the page goes on. */
    free() {
      return new Promise((next) => {
        setTimeout(next, 1500);
        try { const w = new Worker('/shared/free.js'); w.onmessage = w.onerror = () => { w.terminate(); next(); }; } catch (e) { next(); }
      });
    }
    /* all photos have come (or failed), then the layer: from here the page may be shown */
    async ready() {
      await Promise.all([this.free(), ...this.items.map((it) => it.load)]);
      try {
        if (this.items.every((it) => it.pics) && this.open()) {
          await this.build();
          for (const it of this.items) { [it.tex, it.other] = it.pics.map((pic) => pic && this.texture(pic)); it.pics = null; }
          this.sig = ''; this.ok = !this.gl.isContextLost();
        }
      } catch (e) { console.error(e); }
      if (this.ok) this.wall.classList.add('on'); else { if (this.cv) this.cv.remove(); this.plain(); }
    }
    async picture(src) {
      const img = new Image(); img.fetchPriority = 'high'; img.src = src; await img.decode();
      try { return await createImageBitmap(img, { premultiplyAlpha: 'premultiply' }); } catch (e) { return img; /* old browser: the image itself */ }
    }
    texture(pic) {
      const gl = this.gl, t = gl.createTexture(), w = pic.naturalWidth || pic.width, h = pic.naturalHeight || pic.height; gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, t);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, !pic.close);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, pic); gl.generateMipmap(gl.TEXTURE_2D);
      for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.MIRRORED_REPEAT], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
      if (pic.close) pic.close();
      return { t, w, h };
    }
    /* no WebGL: the same photos as plain pictures, their edges as they are. A photo that is missing leaves the product
       photo of the site or the colour of the band. */
    plain() {
      const h = this.wall.clientHeight, [narrow, rest, wide] = this.widths();
      for (const it of this.items) {
        const el = it.band.querySelector('.band__tex'), p = it.p, own = it.mode === 0 && !it.failed;
        if (own) {
          const g = place(p, focusOf(p, narrow, rest, h), 0, rest, h), k = Math.max(g.k, wide / p.w);
          Object.assign(el.style, { height: h * (1 + this.reach) + 'px', background: `url(${p.src}) ${g.x0 / g.k * k}px ${h - p.row * k}px / ${p.w * k}px auto no-repeat` });
        } else if (it.photo) el.style.backgroundImage = `url(${it.photo})`;
        it.band.style.background = own ? 'none' : '';
      }
      if (!this.flat) { this.flat = true; addEventListener('resize', () => this.plain()); }
    }
    /* the widths of a band, px: 1 neighbour is open, all are alike, it is open itself (palette.css .band:hover) */
    widths() {
      const w = this.wall.clientWidth, n = this.items.length, open = parseFloat(getComputedStyle(this.wall).getPropertyValue('--open')) || 1;
      return [w / (n - 1 + open), w / n, w * open / (n - 1 + open)];
    }
    /* the drips run out, one band after another */
    play() { if (!this.reduce) this.t0 = performance.now(); this.sig = ''; }
    size() {
      const w = this.wall.clientWidth, h = this.wall.clientHeight, H = Math.ceil(h * (1.04 + this.reach));
      let d = Math.min(3, devicePixelRatio || 1); d = Math.min(d, Math.sqrt(8e6 / (w * H)));
      const cv = this.cv; cv.width = Math.round(w * d); cv.height = Math.round(H * d); cv.style.height = H + 'px';
      this.w = w; this.h = h; this.H = H; this.d = d; this.z = clamp(h / 400, .6, 1.35); this.sig = '';
      this.fit();
    }
    /* which part of its photo each band shows, and which of its drips are whole there at the 2 usual widths */
    fit() {
      const [narrow, rest] = this.widths();
      for (const it of this.items) {
        it.focus = focusOf(it.p, narrow, rest, this.h, 18 * this.z);
        const g = place(it.p, it.focus, 0, narrow, this.h), l = -g.x0 / g.k, r = l + narrow / g.k, m = 8 / g.k;
        it.home = it.p.drips.map(([, , a, b]) => a >= l + m && b <= r - m);
      }
    }
    /* the common height of 2 neighbours below the wall: a lip a little higher than the heap it lies on */
    meet(plan) {
      const side = (v, o) => o ? (v.it.wet ? 15 : o.it.wet ? 20 : 17) * this.z : null;
      plan.forEach((v, i) => { v.left = side(v, plan[i - 1]); v.right = side(v, plan[i + 1]); });
    }
    /* the length of each drip now, px, and if any of them still moves */
    lengths(it, i, g, x, w, now) {
      let live = false;
      const l = it.p.drips.map(([, , a, b], j) => {
        if (it.home[j]) {
          const [full, flare, tip] = partsOf(it.p, j, g.k), drop = START * (flare + tip), t = (now - this.t0) / 1000 - i * .22 - (j % 3) * .3, v = grow(t, .55 + full * .005);
          if (v < 1) live = true;
          return drop + (full - drop) * v;
        }
        const near = Math.min(g.x0 + a * g.k - x, x + w - g.x0 - b * g.k);
        return clamp(near * .5, 1.5, 7 * this.z);
      });
      return [l, live];
    }
    /* The mesh of 1 band between xa and xb. Returns the vertices, SIZE numbers each: place on the page; column and 2 rows
       of the photo; px below the heap, px past the band side, px of the screen above the end of the column, share of the
       second row. over: the grains go past
       the side step by step, from the lower edge of the wall down. */
    mesh(it, g, box, ls, xa, xb, over = false) {
      const { p } = it, { h, z } = this, { x, w, left, right } = box, rows = ROWS_UP.length + ROWS_LOW;
      /* a column every 3.5 px, and 1 on each side of a drip, so what is beside the drip does not bend with it */
      const xs = []; for (let c = 0, m = Math.max(1, Math.ceil((xb - xa) / 3.5)); c <= m; c++) xs.push(xa + (xb - xa) * c / m);
      for (const v of p.drips) for (const s of [v[0], v[1]]) { const X = g.x0 + s * g.k; if (X > xa && X < xb) xs.push(X); }
      xs.sort((a, b) => a - b); const n = xs.length;
      const deep = p.drips.length ? Math.max(...p.drips.map((v) => v[4])) - Math.min(...p.edge) + 6 : 110 * z / g.k;
      const way = Math.min(84 * z, .42 * w), r = Math.min(13 * z, w * .12), out = new Float32Array(n * rows * SIZE);
      const at = (X) => g.y0 + edgeAt(p, (X - g.x0) / g.k) * g.k;
      const byL = left == null ? 0 : h + left - at(x), byR = right == null ? 0 : h + right - at(x + w);
      let o = 0;
      for (let c = 0; c < n; c++) {
        const X = xs[c], col = (X - g.x0) / g.k, base = edgeAt(p, col), dl = X - x, dr = x + w - X;
        let move = 0;
        if (left != null) move += bend(dl, way, byL); if (right != null) move += bend(dr, way, byR);
        if (it.wet) { if (left != null) move -= corner(dl, r); if (right != null) move -= corner(dr, r); }
        const past = Math.max(0, -dl, -dr), yb = g.y0 + base * g.k, drip = dripAt(p, col, base, g.k, ls);
        for (let q = 0; q < rows; q++) {
          const up = q < ROWS_UP.length, s = up ? 0 : (q - ROWS_UP.length + 1) / ROWS_LOW * deep * g.k, [one, two, mix] = drip ? run(s, drip) : [s, s, 0];
          const y0 = up ? g.y0 + base * ROWS_UP[q] * g.k : yb + s, y = y0 + move * smooth(h * .4, h * .97, y0), row = (v) => (up ? base * ROWS_UP[q] : base + v / g.k) / p.h;
          out.set([X, y, col / p.w, row(one), row(two), s, over ? past / Math.max(.05, smooth(h, h + 16 * z, y)) * 1.3 : past, drip ? (yb + drip.l - y0) * this.d : 1, mix], o); o += SIZE;
        }
      }
      return { v: out, n, rows };
    }
    /* side: how far past the band side grains are seen, before the scale of the wall */
    paint(it, k, m, side = 30) {
      const gl = this.gl, { n, rows } = m;
      gl.bufferData(gl.ARRAY_BUFFER, m.v, gl.DYNAMIC_DRAW);
      const idx = new Uint16Array((n - 1) * (rows - 1) * 6); let o = 0;
      for (let c = 0; c < n - 1; c++) for (let q = 0; q < rows - 1; q++) { const a = c * rows + q, b = a + rows; idx[o++] = a; idx[o++] = a + 1; idx[o++] = b; idx[o++] = b; idx[o++] = a + 1; idx[o++] = b + 1; }
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.DYNAMIC_DRAW);
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, it.tex.t);
      gl.uniform1i(this.u.mode, it.mode); gl.uniform1f(this.u.lod, Math.max(0, -Math.log2(k * this.d)));
      if (it.mode === 1) { const a = it.p.w / it.p.h, b = it.other.w / it.other.h, sx = a > b ? 1 : a / b, sy = a > b ? b / a : 1; gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, it.other.t); gl.uniform4f(this.u.cover, sx, sy, (1 - sx) / 2, (1 - sy) / 2); }
      if (it.mode === 2) { const c = parseInt(it.hex.slice(1), 16); gl.uniform3f(this.u.hue, (c >> 16) / 255, (c >> 8 & 255) / 255, (c & 255) / 255); }
      if (it.wet) gl.uniform3f(this.u.far, 1e6, 2e6, 1e6); else gl.uniform3f(this.u.far, (it.seed ? 30 : 8) * this.z, (it.seed ? 100 : 88) * this.z, side * this.z);
      gl.uniform1i(this.u.seed, it.seed ? 1 : 0); gl.uniform1i(this.u.wet, it.wet ? 1 : 0);
      gl.drawElements(gl.TRIANGLES, idx.length, gl.UNSIGNED_SHORT, 0);
    }
    /* Draws if anything has changed. Returns true while a drip moves. */
    draw(now = performance.now()) {
      if (!this.ok || !this.wall.classList.contains('on')) return false;
      const wr = this.wall.getBoundingClientRect();
      if (!this.w || Math.abs(wr.width - this.w) > .5 || Math.abs(wr.height - this.h) > .5) this.size();
      const d = this.d, snap = (v) => Math.round(v * d) / d; let live = false, sig = '';
      const plan = this.items.map((it, i) => {
        const b = it.band.getBoundingClientRect(), x = snap(b.left - wr.left), w = snap(b.right - wr.left) - x, g = place(it.p, it.focus, x, w, this.h);
        const [ls, moves] = this.lengths(it, i, g, x, w, now); if (moves) live = true;
        sig += [x, w, ...ls.map((v) => v.toFixed(2))].join() + ';';
        return { it, x, w, g, ls };
      });
      if (sig === this.sig) return live;
      this.sig = sig; this.plan = plan;
      this.meet(plan);
      const gl = this.gl; gl.viewport(0, 0, this.cv.width, this.cv.height); gl.uniform2f(this.u.size, this.w, this.H); gl.disable(gl.SCISSOR_TEST); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      /* first what a heap has past its sides, only below the wall; then each band between its sides */
      gl.enable(gl.SCISSOR_TEST); gl.scissor(0, 0, this.cv.width, this.cv.height - Math.round(this.h * d));
      for (const v of plan) if (!v.it.wet) {
        const { it, x, w, g, ls } = v, i = plan.indexOf(v), ext = 40 * this.z, far = (o) => o.it.wet ? 18 : 40; /* behind a lip only as far as its round corner */
        if (v.left != null) { this.paint(it, g.k, this.mesh(it, g, v, ls, x - ext, x), far(plan[i - 1])); }
        if (v.right != null) { this.paint(it, g.k, this.mesh(it, g, v, ls, x + w, x + w + ext), far(plan[i + 1])); }
      }
      gl.disable(gl.SCISSOR_TEST);
      for (const v of plan) this.paint(v.it, v.g.k, this.mesh(v.it, v.g, v, v.ls, v.x, v.x + v.w));
      /* where 2 heaps meet, grains of one lie over the other, so no straight cut goes down between them. Powder lies over
         seeds: a seed that fades looks bitten, a pinch of powder does not. */
      gl.enable(gl.SCISSOR_TEST);
      plan.forEach((v, i) => {
        const o = plan[i - 1]; if (!o || v.it.wet || o.it.wet) return;
        const far = 30 * this.z, t = v.it.seed && !o.it.seed ? o : v, a = t === o ? v.x : v.x - far, b = a + far;
        this.paint(t.it, t.g.k, this.mesh(t.it, t.g, t, t.ls, a, b, true));
      });
      return live;
    }
    /* a place on the edge of a dry band for a grain to fall from: u 0-1 across the band */
    spot(it, u) {
      const v = this.plan && this.plan.find((q) => q.it === it); if (!v) return null;
      const X = v.x + v.w * u, way = Math.min(84 * this.z, .42 * v.w), edge = (x) => v.g.y0 + edgeAt(it.p, (x - v.g.x0) / v.g.k) * v.g.k; let y = edge(X);
      if (v.left != null) y += bend(X - v.x, way, this.h + v.left - edge(v.x)); if (v.right != null) y += bend(v.x + v.w - X, way, this.h + v.right - edge(v.x + v.w));
      return { x: X, y };
    }
  }

  /* A few grains fall from the heaps, behind the title, and are gone above the text. Time in s, so they move alike on any
     screen. */
  class Dust {
    /* rate: grains a second from a band 300 px wide */
    constructor(canvas, wall, { rate = 5 } = {}) {
      this.cv = canvas; this.x = canvas.getContext('2d'); this.wall = wall; this.rate = rate; this.list = []; this.run = false; this.last = 0; this.w = 0;
      this.from = wall.items.filter((it) => !it.wet).map((it) => ({ it, due: Math.random(), pics: Dust.pics(it) }));
      this.tick = this.tick.bind(this);
    }
    static pics(it) {
      return it.tones.map((tone, n) => {
        const c = document.createElement('canvas'); c.width = c.height = 32; const x = c.getContext('2d'); x.translate(16, 16); x.rotate(n * 1.3); x.beginPath();
        if (it.seed) x.ellipse(0, 0, 13, 10, 0, 0, 7); else for (let i = 0; i < 9; i++) { const a = i / 9 * 6.283, r = 9.5 + 3.5 * Math.sin(n * 7 + i * 2.6); x.lineTo(Math.cos(a) * r, Math.sin(a) * r); }
        x.closePath(); x.fillStyle = tone; x.fill();
        const l = x.createRadialGradient(-4, -5, 1, 0, 0, 14); l.addColorStop(0, 'rgba(255,255,255,.22)'); l.addColorStop(.6, 'rgba(255,255,255,0)'); l.addColorStop(1, 'rgba(0,0,0,.25)'); x.fillStyle = l; x.fill();
        return c;
      });
    }
    size() {
      const W = this.wall.w, h = this.wall.h, host = this.cv.parentElement.clientHeight; this.fall = clamp((host - h) * .62, 120, 420);
      const d = this.d = Math.min(2, devicePixelRatio || 1), H = this.fall + 40; this.cv.width = Math.round(W * d); this.cv.height = Math.round(H * d);
      Object.assign(this.cv.style, { top: h - 20 + 'px', width: '100%', height: H + 'px' }); this.w = W; this.h = h;
    }
    step(dt, now) {
      for (const f of this.from) {
        const { seed } = f.it, v = this.wall.plan && this.wall.plan.find((q) => q.it === f.it); if (!v) continue;
        f.due += dt * this.rate * (seed ? .45 : 1) * v.w / 300;
        while (f.due >= 1) {
          f.due -= .6 + Math.random() * .8;
          const s = this.wall.spot(f.it, .14 + .72 * (Math.random() + Math.random()) / 2), r = seed ? 2 + Math.random() * .5 : .7 + Math.random() * Math.random() * 1.7;
          this.list.push({ x: s.x, y: s.y - 4, y0: s.y, v: 8 + Math.random() * 14, top: seed ? 420 : 70 + r * 62, r, seed, pic: f.pics[Math.random() * f.pics.length | 0], a: Math.random() * 6.3, turn: (Math.random() - .5) * 3, ph: Math.random() * 6.3 });
        }
      }
      this.list = this.list.filter((g) => {
        g.v += (g.top - g.v) * Math.min(1, dt * (g.seed ? 1.5 : 2.2)); g.y += g.v * dt; g.x += Math.sin(now * 1.4 + g.ph) * (g.seed ? 2 : 7) * dt; g.a += g.turn * dt;
        return g.y < this.h + this.fall;
      });
    }
    tick(ms) {
      if (!this.run) return; requestAnimationFrame(this.tick);
      const dt = this.last ? Math.min(.05, (ms - this.last) / 1000) : 0; this.last = ms;
      if (!this.wall.w) return;
      if (this.w !== this.wall.w || this.h !== this.wall.h) this.size();
      this.step(dt, ms / 1000);
      const x = this.x, d = this.d, top = this.h - 20; x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, this.cv.width, this.cv.height);
      for (const g of this.list) {
        x.globalAlpha = 1 - smooth(this.h + this.fall * .45, this.h + this.fall, g.y);
        const c = Math.cos(g.a) * d, s = Math.sin(g.a) * d; x.setTransform(c, s, -s, c, g.x * d, (g.y - top) * d); x.drawImage(g.pic, -g.r * 1.25, -g.r * 1.25, g.r * 2.5, g.r * 2.5);
      }
    }
    start() { if (this.run) return; this.run = true; this.last = 0; requestAnimationFrame(this.tick); }
    stop() { this.run = false; }
  }

  window.AAEWall = { Wall, Dust, PHOTOS, START, SIZE, cutOf, edgeAt, heightOf, run, partsOf, grow, place, focusOf, bend, corner };
})();
