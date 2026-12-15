// Host for AXIOM WebAssembly modules (written by axs, core/native/self/axs.axc).
// A browser can only start WebAssembly from JavaScript, so this is the whole JavaScript part: it
// gives the module its three host routines and calls its entries. No AXIOM logic runs here.
//   axiom.exit(code)                 stop: 0 done, 1 an AXIOM failure, 3 beyond 63 bits or a full stack
//   axiom.write(fd, address, length) bytes from the module's memory to fd 1 (output)
//   axiom.clock_us()                 monotonic microseconds (native_ms / native_us of UI apps)

class AxiomExit extends Error {
  constructor(code) { super(`exit ${code}`); this.code = code; }
}

// Instantiate; enter(name, ...args) calls an export and answers null while the program goes on, or
// its exit code once it stopped (after which it must not be entered again).
export async function loadAxiom(bytes, write) {
  let memory = null;
  const imports = {
    axiom: {
      exit(code) { throw new AxiomExit(code); },
      write(fd, address, length) { write(fd, new Uint8Array(memory.buffer, address, length).slice()); },
      clock_us() { return Math.floor(performance.now() * 1000); },
    },
  };
  const { instance } = await WebAssembly.instantiate(bytes, imports);
  memory = instance.exports.memory;
  const enter = (name, ...args) => {
    try {
      instance.exports[name](...args);
      return null;
    } catch (e) {
      if (e instanceof AxiomExit) return e.code;
      // The engine's own call stack ran out before AXIOM's depth limit: a full stack, as exit 3.
      if (e instanceof RangeError) return 3;
      throw e;
    }
  };
  return { exports: instance.exports, memory, enter };
}

// A program with main: run it to the end and resolve to its exit code.
export async function runAxiom(bytes, write) {
  const m = await loadAxiom(bytes, write);
  return m.enter('run') ?? 0;
}
