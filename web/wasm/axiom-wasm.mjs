// Host for AXIOM WebAssembly modules (written by axs, core/native/self/axs.axc).
// A browser can only start WebAssembly from JavaScript, so this is the whole JavaScript part: it
// gives the module its two host routines and runs it. No AXIOM logic runs here.
//   axiom.exit(code)                 stop: 0 done, 1 an AXIOM failure, 3 beyond 63 bits or a full stack
//   axiom.write(fd, address, length) bytes from the module's memory to fd 1 (output)
// runAxiom(bytes, write) resolves to the exit code; write(fd, Uint8Array) receives the output.

class AxiomExit extends Error {
  constructor(code) { super(`exit ${code}`); this.code = code; }
}

export async function runAxiom(bytes, write) {
  let memory = null;
  const imports = {
    axiom: {
      exit(code) { throw new AxiomExit(code); },
      write(fd, address, length) { write(fd, new Uint8Array(memory.buffer, address, length).slice()); },
    },
  };
  const { instance } = await WebAssembly.instantiate(bytes, imports);
  memory = instance.exports.memory;
  try {
    instance.exports.run();
    return 0;
  } catch (e) {
    if (e instanceof AxiomExit) return e.code;
    // The engine's own call stack ran out before AXIOM's depth limit: a full stack, as exit 3.
    if (e instanceof RangeError) return 3;
    throw e;
  }
}
