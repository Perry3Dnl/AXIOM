// Host for AXIOM WebAssembly modules (written by axs, core/native/self/axs.axc).
// A browser can only start WebAssembly from JavaScript, so this is the whole JavaScript part: it
// gives the module its three host routines and calls its entries. No AXIOM logic runs here.
//   axiom.exit(code)                 stop: 0 done, 1 an AXIOM failure, 3 beyond 63 bits or a full stack
//   axiom.write(fd, address, length) bytes from the module's memory to fd 1 (output)
//   axiom.clock_us()                 monotonic microseconds (native_ms / native_us of UI apps)
//   axiom.device(id, a, b, c)        a device_* call (core/native/device/INTERFACE.md); AXIOM has
//                                    checked the arguments' ranges; i64 values are BigInts here
//   axiom.input(kind, path, length)  byte count of the next input line (kind 0), of the file at
//                                    path (kind 1) or of the folder listing at path (kind 2, as
//                                    linux_dirent64 records, like getdents64 on Linux ARM64),
//                                    -1 when there is none; the bytes wait for take
//   axiom.take(address)              copy those bytes to the module's memory
//   axiom.save(path, length, data, length)  write a whole file; 0 when written
//   axiom.fileop(op, a, length, b, length)  1 make folder a, 2 remove file a, 3 remove empty
//                                    folder a, 4 rename a to b; 0 when done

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

// Files and input lines: line() the next line's bytes without its newline or null at the end,
// read(path) a file's bytes or null, save(path, bytes) true when written, list(path) a folder's
// entries [{name: bytes, dir: true when a folder}] or null. Paths are UTF-8 text.
// This one has none of them; run.mjs gives node's standard input and files.
// op(code, a, b) does make_dir (1), remove_file (2), remove_dir (3) or rename (4), true when done.
export const noFiles = { line: () => null, read: () => null, save: () => false, list: () => null, op: () => false };

// Folder entries as linux_dirent64 records (inode and offset 0, record length, type 4 for a folder
// or 8, the name, a NUL, padded to 8 bytes): the bytes the prelude of axs reads (docs/FILES.md).
export function dirents(entries) {
  const size = (e) => (19 + e.name.length + 1 + 7) & ~7;
  const out = new Uint8Array(entries.reduce((n, e) => n + size(e), 0));
  let at = 0;
  for (const e of entries) {
    const n = size(e);
    out[at + 16] = n & 255; out[at + 17] = n >> 8; out[at + 18] = e.dir ? 4 : 8;
    out.set(e.name, at + 19);
    at += n;
  }
  return out;
}

// Lines of a whole input (bytes): each ends at a newline; a last line without one still counts.
export function lines(bytes) {
  let at = 0;
  return () => {
    if (at >= bytes.length) return null;
    let end = bytes.indexOf(10, at);
    if (end < 0) end = bytes.length;
    const line = bytes.subarray(at, end);
    at = end + 1;
    return line;
  };
}

// Instantiate; enter(name, ...args) calls an export and answers null while the program goes on, or
// its exit code once it stopped (after which it must not be entered again).
export async function loadAxiom(bytes, write, device = noDevice, files = noFiles) {
  let memory = null;
  let waiting = new Uint8Array(0);
  const text = new TextDecoder();
  const at = (address, length) => new Uint8Array(memory.buffer, address, length);
  const imports = {
    axiom: {
      exit(code) { throw new AxiomExit(code); },
      write(fd, address, length) { write(fd, new Uint8Array(memory.buffer, address, length).slice()); },
      clock_us() { return Math.floor(performance.now() * 1000); },
      device(id, a, b, c) { return device(id, a, b, c); },
      input(kind, path, length) {
        const where = kind === 0 ? null : text.decode(at(path, length));
        const listed = kind === 2 ? (files.list ?? noFiles.list)(where) : null;
        const got = kind === 0 ? files.line() : kind === 1 ? files.read(where) : listed && dirents(listed);
        waiting = got ?? new Uint8Array(0);
        return got === null || got === undefined ? -1n : BigInt(got.length);
      },
      take(address) { at(address, waiting.length).set(waiting); waiting = new Uint8Array(0); },
      save(path, length, data, dlength) {
        return files.save(text.decode(at(path, length)), at(data, dlength).slice()) ? 0 : 1;
      },
      fileop(op, a, alength, b, blength) {
        return (files.op ?? noFiles.op)(op, text.decode(at(a, alength)), text.decode(at(b, blength))) ? 0 : 1;
      },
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
// The app buffer is set before run so native_load and native_store work in programs run from the
// command line (axiom-test --wasm and run.mjs), as in UI apps. Without a setup the buffer has 0
// words and every native_load/native_store fails (exit 1). 4x4 is the smallest frame; 16 words
// (128 bytes) is enough for a test probe, and an index past 16 still fails as on Android.
export const runSetup = { width: 4, height: 4, words: 16 };
export async function runAxiom(bytes, write, files = noFiles) {
  const m = await loadAxiom(bytes, write, noDevice, files);
  m.exports.setup(runSetup.width, runSetup.height, runSetup.words);
  return m.enter('run') ?? 0;
}
