// Run an AXIOM WebAssembly module from the command line: node web/wasm/run.mjs prog.wasm
// Output goes to standard output; @In.line reads standard input; @File[path] and >File[path] use
// files relative to the current directory. The exit code is the program's.
// >File replaces a file as the native targets do (docs/FILES.md): write path.tmp, flush it to disk,
// rename it over path; on any failure the temporary file is removed and the old file is unchanged.
import { chmodSync, closeSync, fsyncSync, mkdirSync, openSync, readdirSync, readFileSync, renameSync, rmdirSync, rmSync, unlinkSync, writeSync } from 'node:fs';
import { runAxiom, lines } from './axiom-wasm.mjs';

let input = null;
const files = {
  line() { input ??= lines(new Uint8Array(readFileSync(0))); return input(); },
  read(path) { try { return new Uint8Array(readFileSync(path)); } catch { return null; } },
  op(code, a, b) {
    try {
      if (code === 1) mkdirSync(a, 0o755);
      else if (code === 2) unlinkSync(a);
      else if (code === 3) rmdirSync(a);
      else if (code === 4) renameSync(a, b);
      else if (code === 5) chmodSync(a, 0o755);
      else return false;
      return true;
    } catch { return false; }
  },
  list(path) {
    try {
      return readdirSync(path, { withFileTypes: true, encoding: 'buffer' })
        .map((e) => ({ name: new Uint8Array(e.name), dir: e.isDirectory() }));
    } catch { return null; }
  },
  save(path, bytes) {
    const tmp = path + '.tmp';
    let fd = null, made = false;
    try {
      fd = openSync(tmp, 'w', 0o644); made = true;
      for (let at = 0; at < bytes.length;) at += writeSync(fd, bytes, at);
      fsyncSync(fd); closeSync(fd); fd = null;
      renameSync(tmp, path);
      return true;
    } catch {
      if (fd !== null) try { closeSync(fd); } catch {}
      if (made) try { rmSync(tmp, { force: true }); } catch {}
      return false;
    }
  },
};
const code = await runAxiom(readFileSync(process.argv[2]), (fd, bytes) => writeSync(fd, bytes), files);
process.exitCode = code;
