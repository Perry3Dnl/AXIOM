// Compares an app's pixel function on the graphics card with the same function on the CPU.
//   node web/wasm/gpu-check.mjs app.wasm W H WORDS ['<steps as JSON>']
// axs compiles ui_pixel (and what it calls) twice: to WebAssembly (the export ui_pixel) and to GLSL
// (the custom section "axiom.glsl"). This program opens the app in headless Chromium (WebGL2),
// calls setup, ui_gpu(W, H), ui_init and the steps (["frame"] · ["key", k, action] · ["wait", ms] ·
// ["slot", i, v] sets state slot i · ["word", i, v] sets app buffer word i), then
// takes every visible corner and centre of the scene's polygons as a probe point, runs the GLSL at
// those pixels (gpu.mjs probe) and ui_pixel on the CPU, and prints how many colours are equal.
// Both work in whole numbers, so every colour must be the same; exit 1 if one differs.
import { createServer } from 'node:http';
import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const here = dirname(fileURLToPath(import.meta.url));
const [wasmPath, W, H, WORDS] = [resolve(process.argv[2]), +process.argv[3], +process.argv[4], +process.argv[5]];
const steps = JSON.parse(process.argv[6] ?? '[["frame"]]');
const types = { '.html': 'text/html', '.mjs': 'text/javascript', '.wasm': 'application/wasm' };
const server = createServer((q, r) => {
  const name = q.url.split('?')[0];
  const file = name === '/app.wasm' ? wasmPath : name === '/' ? null : join(here, name);
  if (!file) { r.writeHead(200, { 'Content-Type': 'text/html' }); return r.end('<!doctype html><canvas id=c></canvas>'); }
  try { r.writeHead(200, { 'Content-Type': types[file.slice(file.lastIndexOf('.'))] ?? 'text/plain' }); r.end(readFileSync(file)); }
  catch { r.writeHead(404); r.end(); }
}).listen(0);
const port = server.address().port;
const { chromium } = createRequire(import.meta.url)('playwright');
const browser = await chromium.launch();
const page = await browser.newPage();
await page.goto(`http://127.0.0.1:${port}/`);
const result = await page.evaluate(async ({ W, H, WORDS, steps }) => {
  const { loadAxiom } = await import('/axiom-wasm.mjs');
  const { gpuHost } = await import('/gpu.mjs');
  const c = document.getElementById('c'); c.width = W; c.height = H;
  const bytes = await (await fetch('/app.wasm')).arrayBuffer();
  const app = await loadAxiom(bytes, () => {});
  const x = app.exports;
  const g = gpuHost(c, new WebAssembly.Module(bytes), W, H);
  if (!g) return { error: 'no pixel function or no WebGL2' };
  x.setup(W, H, WORDS); x.ui_gpu(W, H); x.ui_init();
  for (const [what, a, b] of steps) {
    if (what === 'frame') x.ui_frame();
    else if (what === 'key') x.ui_key(a, b, 0, 0);
    else if (what === 'wait') await new Promise((r) => setTimeout(r, a));
    else if (what === 'slot') new BigInt64Array(app.memory.buffer, 6144, 32)[a] = BigInt(2 * b);
    else if (what === 'word') new BigInt64Array(app.memory.buffer, x.frame.value + 16777216, a + 1)[a] = BigInt(2 * b);
  }
  const slots = Array.from(new BigInt64Array(app.memory.buffer, 6144, 32), (v) => Number(v >> 1n));
  const s = slots[28];
  if (s <= 0) return { error: 'the app drew no GPU scene (state slot 28 is 0)' };
  const buf = x.frame.value + 16777216;
  const word = (i) => Number(new BigInt64Array(app.memory.buffer, buf + 8 * i, 1)[0] >> 1n);
  const seen = new Map();
  let p = s + 3;
  for (let k = 0, n = word(s); k < n; k++) {
    const face = word(p), nv = word(p + 1) % 1024; // + 1024: see-through (INTERFACE.md)
    const vs = [];
    for (let j = 0; j < nv; j++) {
      const q = p + 2 + 5 * j, iz = word(q + 2);
      vs.push([word(q) / 16, word(q + 1) / 16, word(q + 3), word(q + 4), iz]);
    }
    const mid = vs.reduce((m, v) => m.map((t, i) => t + v[i] / nv), [0, 0, 0, 0, 0]);
    for (const v of [...vs, mid]) {
      const px = Math.floor(v[0]), py = Math.floor(v[1]);
      if (px < 0 || py < 0 || px >= W || py >= H) continue;
      seen.set(py * W + px, [px, py, Math.round(v[2]), Math.round(v[3]), Math.round(v[4]), face]);
    }
    p += 2 + 5 * nv;
  }
  const points = [...seen.values()];
  const gpu = g.probe(app.memory, buf, slots, points);
  const bad = [];
  points.forEach((pt, i) => {
    const cpu = x.ui_pixel(...pt);
    if (cpu !== gpu[i]) bad.push({ point: pt, cpu, gpu: gpu[i] });
  });
  return { points: points.length, equal: points.length - bad.length, bad: bad.slice(0, 10) };
}, { W, H, WORDS, steps });
await browser.close();
server.close();
console.log(JSON.stringify(result));
process.exit(result.error || result.bad.length > 0 ? 1 : 0);
