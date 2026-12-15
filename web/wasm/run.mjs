// Run an AXIOM WebAssembly module from the command line: node web/wasm/run.mjs prog.wasm
// Output goes to standard output; the exit code is the program's.
import { readFileSync, writeSync } from 'node:fs';
import { runAxiom } from './axiom-wasm.mjs';

const code = await runAxiom(readFileSync(process.argv[2]), (fd, bytes) => writeSync(fd, bytes));
process.exitCode = code;
