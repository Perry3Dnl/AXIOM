// Runs an app's own performance tests in node: the host part only. It loads the app (setup, ui_gpu,
// ui_init), presses key B (66), which makes the app time its own cases in EXONOMS and write its table
// to the output, and passes that output on. The verdict is the app's: its last line says
// "bench: P passed, F failed"; this exits 1 when F > 0 or the line is missing.
//   node web/wasm/bench.mjs app.wasm [W H WORDS]
import { readFileSync } from 'node:fs';
import { loadAxiom } from './axiom-wasm.mjs';

const [path, W = 1920, H = 1080, WORDS = 196608] = process.argv.slice(2);
let text = '';
const app = await loadAxiom(readFileSync(path), (fd, b) => { const t = new TextDecoder().decode(b); text += t; process.stdout.write(t); });
const x = app.exports;
x.setup(+W, +H, +WORDS);
if (x.ui_gpu) x.ui_gpu(+W, +H);
x.ui_init();
x.ui_frame();
x.ui_key(66, 0, 0, 0);
const m = /bench: (\d+) passed, (\d+) failed/.exec(text);
process.exit(m && m[2] === '0' ? 0 : 1);
