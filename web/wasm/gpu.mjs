// GPU scenes for AXIOM apps in the browser (core/native/device/INTERFACE.md, "GPU scenes").
// The app's own pixel function, ui_pixel, was compiled by axs to GLSL ES 3.00 and travels in the
// module's custom section "axiom.glsl". This host only hands things over: each frame it copies the
// buffer words the scene names into a texture, turns the scene's polygons into triangles placed at
// the pixels the app computed, and lets WebGL2 run the app's pixel function on every covered pixel
// with a depth test. Then the app's own frame (text and anything else it drew, with alpha) goes on
// top. The vertex stage is fixed: it places a vertex and hands u, v, z on, interpolated in
// perspective.
const VERTEX = `#version 300 es
precision highp float;
precision highp int;
in vec2 a_xy;
in vec3 a_uvz;
in int a_face;
uniform vec2 ax_size;
out highp vec3 ax_uvz;
flat out highp int ax_face;
invariant gl_Position;
void main() {
  float z = a_uvz.z, n = 40.0, f = 400000.0;
  vec2 ndc = vec2(a_xy.x / ax_size.x * 2.0 - 1.0, 1.0 - a_xy.y / ax_size.y * 2.0);
  gl_Position = vec4(ndc * z, (f + n) / (f - n) * z - 2.0 * f * n / (f - n), z);
  ax_uvz = a_uvz;
  ax_face = a_face;
}`;
// The depth pass: the same vertex stage (invariant, so the depths match exactly), no colour.
const DEPTH_F = `#version 300 es
precision mediump float;
out vec4 colour;
void main() { colour = vec4(0.0); }`;
const QUAD_V = `#version 300 es
in vec2 a_xy;
out vec2 v_uv;
void main() { v_uv = vec2(a_xy.x * 0.5 + 0.5, 0.5 - a_xy.y * 0.5); gl_Position = vec4(a_xy, 0.0, 1.0); }`;
const QUAD_F = `#version 300 es
precision mediump float;
uniform sampler2D u_frame;
in vec2 v_uv;
out vec4 colour;
void main() { colour = texture(u_frame, v_uv); }`;

function compile(gl, type, src) {
  const s = gl.createShader(type);
  gl.shaderSource(s, src);
  gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error('GPU shader: ' + gl.getShaderInfoLog(s));
  return s;
}
function link(gl, vs, fs) {
  const p = gl.createProgram();
  gl.attachShader(p, compile(gl, gl.VERTEX_SHADER, vs));
  gl.attachShader(p, compile(gl, gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error('GPU program: ' + gl.getProgramInfoLog(p));
  return p;
}

// gpuHost(canvas, module, W, H) returns null when there is no pixel function or no WebGL2; then the
// page shows the app's frame the usual way. Otherwise draw(memory, frameAt, bufferAt) shows the
// app's newest frame: the scene named by state slot 28 (0: none), then the app's frame over it.
export function gpuHost(canvas, module, W, H) {
  const sec = WebAssembly.Module.customSections(module, 'axiom.glsl');
  if (sec.length === 0) return null;
  const gl = canvas.getContext('webgl2', { antialias: false, alpha: false, premultipliedAlpha: false });
  if (!gl) return null;
  const scene = link(gl, VERTEX, new TextDecoder().decode(sec[0]));
  const quad = link(gl, QUAD_V, QUAD_F);
  const depth = link(gl, VERTEX, DEPTH_F);
  const at = (p, n) => gl.getAttribLocation(p, n);
  const u = (p, n) => gl.getUniformLocation(p, n);
  const vbo = gl.createBuffer(), qbo = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, qbo);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
  const bufTex = gl.createTexture(), frameTex = gl.createTexture();
  for (const t of [bufTex, frameTex]) {
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  }
  // Memory stays flat from frame to frame: textures and the vertex buffer are made once (or grow),
  // and every later frame only overwrites them.
  gl.activeTexture(gl.TEXTURE1);
  gl.bindTexture(gl.TEXTURE_2D, frameTex);
  gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, W, H);
  // The card draws RW x RH pixels (the canvas's own size), W x H unless resize() says fewer: on a
  // phone, the pixels the screen really shows. The scene's coordinates stay W x H.
  let RW = W, RH = H, again = false;
  // Numbers for a debug panel: the graphics chip, the size drawn, the last scene, how long the host
  // took to hand a frame over (ms) and how long the card took (ms, where the browser can time it).
  const info = gl.getExtension('WEBGL_debug_renderer_info');
  const timer = gl.getExtension('EXT_disjoint_timer_query_webgl2');
  const stats = { renderer: info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
                  width: W, height: H, faces: 0, words: 0, hostMs: 0, gpuMs: timer ? 0 : -1, drawn: 0, overlays: 0 };
  const queries = [];
  function pollTimer() {
    while (queries.length > 0) {
      const q = queries[0];
      if (!gl.getQueryParameter(q, gl.QUERY_RESULT_AVAILABLE)) break;
      if (!gl.getParameter(timer.GPU_DISJOINT_EXT)) stats.gpuMs = gl.getQueryParameter(q, gl.QUERY_RESULT) / 1e6;
      gl.deleteQuery(q); queries.shift();
    }
  }
  function resize(w, h) {
    RW = Math.max(4, Math.min(W, Math.round(w))); RH = Math.max(4, Math.min(H, Math.round(h)));
    if (canvas.width !== RW || canvas.height !== RH) { canvas.width = RW; canvas.height = RH; again = true; }
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, frameTex);
    const f = RW === W && RH === H ? gl.NEAREST : gl.LINEAR;
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, f);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, f);
  }
  let words32 = new Int32Array(0), rowsMade = 0, overlayShown = 0;
  let verts = new Float32Array(0), faces = new Int32Array(0), vboSize = 0, nv = 0;
  const stride = 6 * 4; // x, y, u, v, z as floats, the face as an int (bit copy)
  function vertex(x, y, pu, pv, pz, f) {
    if ((nv + 1) * 6 > verts.length) {
      const more = new Float32Array(Math.max(6144, verts.length * 2));
      more.set(verts); verts = more; faces = new Int32Array(verts.buffer);
    }
    const i = nv * 6;
    verts[i] = x; verts[i + 1] = y; verts[i + 2] = pu; verts[i + 3] = pv; verts[i + 4] = pz; faces[i + 5] = f;
    nv++;
  }

  // Buffer words 0 .. used-1 to the texture as 32-bit integers, 1024 a row.
  function upload(memory, bufferAt, used) {
    const rows = Math.max(1, Math.ceil(used / 1024));
    if (words32.length < rows * 1024) words32 = new Int32Array(rows * 1024);
    // A word holds 2v in 64 bits; its low 32 bits of v are (low >>> 1) | (high << 31).
    const halves = new Int32Array(memory.buffer, bufferAt, 2 * used);
    for (let i = 0; i < used; i++) words32[i] = (halves[2 * i] >>> 1) | (halves[2 * i + 1] << 31);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, bufTex);
    if (rows > rowsMade) {
      rowsMade = Math.max(rows, 2 * rowsMade);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32I, 1024, rowsMade, 0, gl.RED_INTEGER, gl.INT, null);
    }
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, 1024, rows, gl.RED_INTEGER, gl.INT, words32, 0);
  }
  // Draws the nv vertices collected with vertex() as triangles, running the app's pixel function.
  // Draws vertices from .. from + count - 1 with program p (the scene's or the depth pass's).
  function tris(p, from, count) {
    const axy = at(p, 'a_xy'), auvz = at(p, 'a_uvz'), aface = at(p, 'a_face');
    gl.enableVertexAttribArray(axy); gl.vertexAttribPointer(axy, 2, gl.FLOAT, false, stride, 0);
    if (auvz >= 0) { gl.enableVertexAttribArray(auvz); gl.vertexAttribPointer(auvz, 3, gl.FLOAT, false, stride, 8); }
    if (aface >= 0) { gl.enableVertexAttribArray(aface); gl.vertexAttribIPointer(aface, 1, gl.INT, stride, 20); }
    gl.drawArrays(gl.TRIANGLES, from, count);
    gl.disableVertexAttribArray(axy);
    if (auvz >= 0) gl.disableVertexAttribArray(auvz);
    if (aface >= 0) gl.disableVertexAttribArray(aface);
  }
  function uniforms(p, used, slots) {
    gl.useProgram(p);
    gl.uniform2f(u(p, 'ax_size'), W, H);
    if (p !== scene) return;
    gl.uniform1i(u(scene, 'ax_buf'), 0);
    gl.uniform1i(u(scene, 'ax_words'), used);
    gl.uniform1i(u(scene, 'ax_h'), RH);
    gl.uniform1iv(u(scene, 'ax_slots'), Int32Array.from(slots, (v) => v | 0));
  }
  function sendVerts() {
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    if (verts.byteLength > vboSize) { vboSize = verts.byteLength; gl.bufferData(gl.ARRAY_BUFFER, vboSize, gl.DYNAMIC_DRAW); }
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, verts, 0, nv * 6);
  }
  // All vertices with the scene's program, no depth test (the probe).
  function triangles(used, slots) {
    sendVerts();
    uniforms(scene, used, slots);
    tris(scene, 0, nv);
  }
  // A frame: first the depths of the solid polygons (vertices 0 .. solid - 1), with no pixel
  // function, then the pixel function only where a polygon is the nearest (each pixel once: the
  // pixel function may leave pixels, so the card cannot skip hidden ones by itself), then the
  // see-through polygons over them.
  function frame(used, slots, solid) {
    sendVerts();
    gl.enable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    gl.colorMask(false, false, false, false);
    gl.depthMask(true);
    gl.depthFunc(gl.LESS);
    uniforms(depth, used, slots);
    tris(depth, 0, solid);
    gl.colorMask(true, true, true, true);
    gl.depthMask(false);
    gl.depthFunc(gl.LEQUAL);
    uniforms(scene, used, slots);
    tris(scene, 0, solid);
    gl.depthMask(true);
    gl.depthFunc(gl.LESS);
    // See-through polygons blend: a colour 0xTTRRGGBB has opacity (255 - 2T)/255 (glass).
    gl.enable(gl.BLEND);
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE);
    if (nv > solid) tris(scene, solid, nv - solid);
    gl.disable(gl.BLEND);
  }
  const slotsAt = 6144; // the 32 state slots, tagged words, as axs lays them out

  // Shows the app's newest frame: only when the app drew since the last one. State slot 28 >= 0
  // names a frame not shown yet; once shown, the host writes -1 - slot 28 there, and the canvas
  // keeps its picture until the app draws again (writes slot 28 anew). Answers whether it drew.
  // A scene whose background word has bit 24 set moves by itself (fire, water): while it is the
  // newest, the card draws it again about 30 times a second with a later clock (state slot 27,
  // ms within the hour, written before every draw), with nothing new from the app.
  let moving = false, lastUsed = 0, lastSolid = 0, lastMove = 0;
  const host = { clock: () => Math.floor(performance.now()) % 3600000 };
  function draw(memory, frameAt, bufferAt) {
    const slot = new BigInt64Array(memory.buffer, slotsAt, 32);
    if (timer) pollTimer();
    const shown = Number(slot[28] >> 1n);
    const now = performance.now();
    const replay = shown < 0 && !again && moving && now - lastMove >= 33;
    if (shown < 0 && !again && !replay) return false;
    lastMove = now;
    slot[27] = BigInt(2 * host.clock());
    const t0 = performance.now();
    const q = timer && queries.length < 4 ? gl.createQuery() : null;
    if (q) gl.beginQuery(timer.TIME_ELAPSED_EXT, q);
    const s = shown < 0 ? -1 - shown : shown;
    again = false;
    const slots = Array.from(slot, (v) => Number(v >> 1n));
    slots[28] = s;
    gl.viewport(0, 0, RW, RH);
    if (s > 0 && replay) {
      gl.clearDepth(1);
      gl.depthMask(true);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      frame(lastUsed, slots, lastSolid);
    } else if (s > 0) {
      const head = new BigInt64Array(memory.buffer, bufferAt + 8 * s, 3);
      const n = Number(head[0] >> 1n), used = Number(head[1] >> 1n), bg = Number(head[2] >> 1n);
      stats.faces = n; stats.words = used;
      upload(memory, bufferAt, used);
      // Faces: [face word, vertex count (+ 1024: see-through), then x, y (16ths of a pixel), z, u,
      // v per vertex], as fans; the solid ones first.
      nv = 0;
      let solid = 0;
      const w = words32;
      for (const see of [0, 1]) {
        let p = s + 3;
        for (let k = 0; k < n; k++) {
          const face = w[p], cn = w[p + 1] & 1023;
          if ((w[p + 1] >= 1024 ? 1 : 0) === see) {
            const c = (j) => p + 2 + 5 * j;
            for (let j = 1; j + 1 < cn; j++) {
              for (const q of [c(0), c(j), c(j + 1)]) vertex(w[q] / 16, w[q + 1] / 16, w[q + 3], w[q + 4], w[q + 2], face);
            }
          }
          p += 2 + 5 * cn;
        }
        if (see === 0) solid = nv;
      }
      gl.clearColor(((bg >> 16) & 255) / 255, ((bg >> 8) & 255) / 255, (bg & 255) / 255, 1);
      gl.clearDepth(1);
      gl.depthMask(true);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      frame(used, slots, solid);
      moving = ((bg >> 24) & 1) === 1; lastUsed = used; lastSolid = solid;
    } else {
      moving = false;
      gl.clearColor(0, 0, 0, 1);
      gl.clear(gl.COLOR_BUFFER_BIT);
    }
    // The app's own frame on top (transparent where it drew nothing).
    gl.disable(gl.DEPTH_TEST);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(quad);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, frameTex);
    // State slot 29 > 0 is the version of what the app drew on its frame: the same version as last
    // time means the card still holds it, so the 8 MB copy is skipped (0: copy it every time).
    if (slots[29] <= 0 || slots[29] !== overlayShown) {
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, W, H, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(memory.buffer, frameAt, W * H * 4));
      overlayShown = slots[29];
      stats.overlays++;
    }
    gl.uniform1i(u(quad, 'u_frame'), 1);
    gl.bindBuffer(gl.ARRAY_BUFFER, qbo);
    const qa = at(quad, 'a_xy');
    gl.enableVertexAttribArray(qa); gl.vertexAttribPointer(qa, 2, gl.FLOAT, false, 0, 0);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
    gl.disableVertexAttribArray(qa);
    if (q) { gl.endQuery(timer.TIME_ELAPSED_EXT); queries.push(q); }
    slot[28] = BigInt(2 * (-1 - s));
    stats.hostMs = performance.now() - t0; stats.drawn++; stats.width = RW; stats.height = RH;
    return true;
  }
  // probe runs the card's pixel function at given points, [x, y, u, v, z, face] each (distinct
  // pixels), with the scene's buffer words, and answers the colours (-1 where it drew nothing), so a
  // host can compare them with the same function run on the CPU (the export ui_pixel).
  function probe(memory, bufferAt, slots, points) {
    const s = slots[28];
    const used = Number(new BigInt64Array(memory.buffer, bufferAt + 8 * s, 2)[1] >> 1n);
    upload(memory, bufferAt, used);
    resize(W, H);
    // Into a buffer of its own, which keeps the alpha (the canvas has none): a transparent colour
    // 0xTTRRGGBB comes back whole.
    const rb = gl.createRenderbuffer(), fb = gl.createFramebuffer();
    gl.bindRenderbuffer(gl.RENDERBUFFER, rb);
    gl.renderbufferStorage(gl.RENDERBUFFER, gl.RGBA8, W, H);
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, rb);
    gl.viewport(0, 0, W, H);
    gl.clearColor(1 / 255, 2 / 255, 3 / 255, 1); // 0x010203 marks "nothing drawn"
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    // One small triangle around each pixel's centre (and no other), with the same u, v, z, face at
    // its corners.
    nv = 0;
    for (const [x, y, pu, pv, pz, f] of points) {
      vertex(x + 0.2, y + 0.2, pu, pv, pz, f); vertex(x + 0.9, y + 0.2, pu, pv, pz, f); vertex(x + 0.2, y + 0.9, pu, pv, pz, f);
    }
    triangles(used, slots);
    const px = new Uint8Array(W * H * 4);
    gl.readPixels(0, 0, W, H, gl.RGBA, gl.UNSIGNED_BYTE, px);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.deleteFramebuffer(fb); gl.deleteRenderbuffer(rb);
    return points.map(([x, y]) => {
      const i = 4 * ((H - 1 - y) * W + x);
      const c = (px[i] << 16) | (px[i + 1] << 8) | px[i + 2];
      return c === 0x010203 ? -1 : c + ((255 - px[i + 3]) >> 1) * 16777216;
    });
  }
  return { draw, probe, resize, gl, stats, setClock: (f) => { host.clock = f; } };
}
