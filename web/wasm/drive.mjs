// Test driver: runs an AXIOM UI app module through a fixed list of steps with a fixed clock and
// prints what it drew, for comparison with another backend of the same app.
//   node web/wasm/drive.mjs app.wasm '<steps as JSON>'
// Steps: ["setup", w, h, words] · ["call", entry, ...args] · ["clock", ns] (advance the clock).
// The clock starts at 1 s and moves 1 ms per reading, like core/native/android/test_direct.py's model.
// Output (JSON): per call step, the exit code (null while running), the 32 state slots and the
// frame's SHA-256.
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';

let ns = 1000000000;
// The imports of axiom-wasm.mjs, with the model clock in place of the real one.
const bytes = readFileSync(process.argv[2]);
const { instance } = await WebAssembly.instantiate(bytes, {
  axiom: {
    exit(code) { throw Object.assign(new Error('exit'), { code }); },
    write() {},
    clock_us() { const us = Math.floor(ns / 1000); ns += 1000000; return us; },
  },
});
const x = instance.exports;
let w = 0, h = 0;
const out = [];
for (const [kind, ...args] of JSON.parse(process.argv[3])) {
  if (kind === 'clock') { ns += args[0]; continue; }
  let code = null;
  try {
    if (kind === 'setup') { [w, h] = args; x.setup(...args); } else x[args[0]](...args.slice(1));
  } catch (e) {
    if (e.code === undefined) throw e;
    code = e.code;
  }
  const slots = new BigInt64Array(x.memory.buffer, 6144, 32);
  const frame = new Uint8Array(x.memory.buffer, x.frame.value, w * h * 4);
  out.push({ code, slots: Array.from(slots, (v) => String(v >> 1n)),
             frame: createHash('sha256').update(frame).digest('hex') });
}
console.log(JSON.stringify(out));
