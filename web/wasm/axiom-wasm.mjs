// Host for AXIOM WebAssembly modules (written by axs, core/native/self/axs.axc).
// A browser can only start WebAssembly from JavaScript, so this is the whole JavaScript part: it
// gives the module its three host routines and calls its entries. No AXIOM logic runs here.
//   axiom.exit(code)                 stop: 0 done, 1 an AXIOM failure, 3 beyond 63 bits or a full stack
//   axiom.write(fd, address, length) bytes from the module's memory to fd 1 (output)
//   axiom.clock_us()                 monotonic microseconds (native_ms / native_us of UI apps)
//   axiom.device(id, a, b, c)        a device_* call (core/native/device/INTERFACE.md); AXIOM has
//                                    checked the arguments' ranges; i64 values are BigInts here

export class AxiomExit extends Error {
  constructor(code) { super(`exit ${code}`); this.code = code; }
}

// A device that has nothing: no sensors, no screen size, no files, no location. Every answer says
// so the way the interface does (0, -1, state "unsupported"). device.mjs is the browser's device.
export function noDevice(id, a, b) {
  if (id === 17 || id === 19) return -1n;         // device_file_size, device_file_next
  if (id === 18) throw new AxiomExit(1);          // device_file_read: no such word is a fault
  if (id >= 12 && id <= 15) {                     // *_state: support 2 (unsupported), the rest unknown
    const field = id === 12 ? b : a;
    return field === 0n ? 2n : 0n;
  }
  return 0n;
}

// Instantiate; enter(name, ...args) calls an export and answers null while the program goes on, or
// its exit code once it stopped (after which it must not be entered again).
export async function loadAxiom(bytes, write, device = noDevice) {
  let memory = null;
  const imports = {
    axiom: {
      exit(code) { throw new AxiomExit(code); },
      write(fd, address, length) { write(fd, new Uint8Array(memory.buffer, address, length).slice()); },
      clock_us() { return Math.floor(performance.now() * 1000); },
      device(id, a, b, c) { return device(id, a, b, c); },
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
