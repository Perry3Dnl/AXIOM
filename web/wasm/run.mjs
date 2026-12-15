// Run an AXIOM WebAssembly module from the command line: node web/wasm/run.mjs prog.wasm
// Output goes to standard output; @In.line reads standard input; @File[path] and >File[path] use
// files relative to the current directory. The exit code is the program's.
import { readFileSync, writeFileSync, writeSync } from 'node:fs';
import { runAxiom, lines } from './axiom-wasm.mjs';

let input = null;
const files = {
  line() { input ??= lines(new Uint8Array(readFileSync(0))); return input(); },
  read(path) { try { return new Uint8Array(readFileSync(path)); } catch { return null; } },
  save(path, bytes) { try { writeFileSync(path, bytes); return true; } catch { return false; } },
};
const code = await runAxiom(readFileSync(process.argv[2]), (fd, bytes) => writeSync(fd, bytes), files);
process.exitCode = code;
