/* flow.js: the unpacker of packed footage (the task layout). The hero of the palette layout is shared/wall.js. */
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

  window.AAEFlow = { Unpack };
})();
