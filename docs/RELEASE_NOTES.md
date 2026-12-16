# EXONOMS release notes

What changed on `main`, newest first, in plain words. Each line links the merged pull request
that holds the code, tests and evidence. Numbers are the measurements recorded in those pull
requests, not new claims. Roadmap: `docs/development-roadmap.json` (published on exonoms.com).

How to add an entry: after a pull request merges, add one line under its date range with what a
user or developer can now do, and the link. Group lines by area, not by author.

## 2026-12-16: Android lifecycle and navigation

- Android apps can receive pause/resume, focus, surface and stop notifications, plus navigation
  keys such as Enter and opt-in Back. Events run in order on the app worker, including while
  paused. Backgrounding or losing the input/surface cancels a held drag
  ([#224](https://github.com/Perry3Dnl/AXIOM/pull/224)).
- Verification: 53 emitted-ARM64 tests and both native APK audits passed. The
  [Android emulator run](https://github.com/Perry3Dnl/AXIOM/actions/runs/49767595033) checked Enter,
  held-drag cancellation, pause/focus loss, state kept on resume and Back delivery. This is
  Android 11 with ARM64 translation and target SDK 35, not physical-phone verification.
- Still pending: Unicode/IME text entry, multi-touch, predictive Back and automatic restoration
  after process death. The key-based Back profile explicitly opts out of predictive Back.

## 2026-12-16: AI writing tools

- Testing: tests of AXIOM code are written in AXIOM. A test program names `axiom.test` and reports
  its checks (PASS/FAIL with what it got and expected, exit 1 on a failure); the runner
  `tools/test/axiom_test.axc`, itself AXIOM built by the self-hosted compiler, checks, compiles and
  runs test programs as ARM64 executables or WebAssembly. The self-hosted compiler now compiles
  module header lines ([#221](https://github.com/Perry3Dnl/AXIOM/pull/221)).
- AI models: `docs/AI_GUIDE.md` is a compact guide to writing AXIOM (syntax, checker rules, what runs
  natively, common errors and fixes) with 15 examples that are compiled and run natively.
  `tools/mcp/axiom_mcp.py` is an MCP tool server: an AI checks a program, runs it as native code
  (no interpreter fallback), asks what can be written at a position and gets a module's pinned
  header line ([#216](https://github.com/Perry3Dnl/AXIOM/pull/216)).
- Processes: AXIOM programs can start other programs with `run_process(path, args, input)` and read
  their own command-line arguments with `program_args()` (ARM64 executables from axs;
  `docs/PROCESSES.md`). The MCP tool server is now written in AXIOM (`tools/mcp/axiom_mcp.axc`) and
  the Python server is removed ([#219](https://github.com/Perry3Dnl/AXIOM/pull/219)).

## 2026-12-16: files and folders

- File management: `make_dir`, `remove_file`, `remove_dir` and `rename` (atomic move), and
  `@Bytes[path]` to read binary files byte for byte, on the engine, in ARM64 executables and in
  WebAssembly ([#218](https://github.com/Perry3Dnl/AXIOM/pull/218)).

- Files: one written contract for `@File`/`>File` (`docs/FILES.md`). Executables from the
  self-hosted compiler now refuse an empty path or a path with a NUL inside (before, `a\0b` wrote
  the file `a`) and remove the temporary file when a replacement fails, like the engine; the
  WebAssembly host replaces files atomically too ([#215](https://github.com/Perry3Dnl/AXIOM/pull/215)).
- Folders: `@Dir[path]` lists a folder's names, sorted, folders ending in `/`, on the engine, in
  ARM64 executables and in WebAssembly. Fixed on the way: an empty text literal `""` in programs
  built by the self-hosted compiler pointed at the next literal, so `"" ++ "q"` gave `"qq"`
  ([#215](https://github.com/Perry3Dnl/AXIOM/pull/215)).

## 2026-12-14 to 2026-12-15: native-only execution begins

- Native-only (#168): the C-generating `axnative` accelerator and its fall-back to the interpreter
  are removed. Programs run through the direct native backends
  ([#204](https://github.com/Perry3Dnl/AXIOM/pull/204)).
- The remaining gap between the interpreter and native code is measured and ranked in
  `core/native/NATIVE_GAPS.md`. Native `main` gains run-time arithmetic, text `++` and input
  failures `!Empty`/`!Parse` ([#205](https://github.com/Perry3Dnl/AXIOM/pull/205)).
- Memory: native ARM64 programs measure their own memory use (peak, free lists, resident pages) and
  give the pages of large freed objects back to the system; after a 48 MiB peak, 2.3 MiB stays
  resident instead of 62.5 MiB (`core/native/arm64/NATIVE_MEMORY.md`,
  [#207](https://github.com/Perry3Dnl/AXIOM/pull/207)).
- Web: the self-hosted compiler (axs) writes WebAssembly. Programs run in any browser or under
  node, and UI apps run in a canvas page, frame for frame equal to the Android build
  ([#209](https://github.com/Perry3Dnl/AXIOM/pull/209)). UI apps can use the device interface in
  the browser: motion sensors, screen, location and the app's own files
  ([#212](https://github.com/Perry3Dnl/AXIOM/pull/212)). Web programs read input lines and files,
  and the AXIOM compiler itself runs in the browser and compiles itself there
  ([#212](https://github.com/Perry3Dnl/AXIOM/pull/212)).
- Math library (EAM): four new exact modules written in AXIOM. `axiom.combinatorics` (binomials,
  Catalan, Stirling, Bell, Lucas), `axiom.finite_field` (proven primality, inverses, square roots
  mod a prime), `axiom.toeplitz` (Toeplitz, Hankel and circulant matrices without building them)
  and `axiom.real_roots` (every real root of an integer polynomial, boxed with a proof). Karatsuba
  multiplication in `axiom.convolution` (`docs/EAM_ALGEBRA.md`,
  [#214](https://github.com/Perry3Dnl/AXIOM/pull/214)).
- Release notes start (this file, [#207](https://github.com/Perry3Dnl/AXIOM/pull/207)).
- Built-in namespace: the bundled `std.text` and `std.stats` modules are now `axiom.text` and
  `axiom.stats`. Header lines change from `std.` to `axiom.`; the pins stay the same.
- ARM64: dead division and shift operands reuse their registers
  ([#195](https://github.com/Perry3Dnl/AXIOM/pull/195)).
- The UI demo uses the EXONOMS name ([#185](https://github.com/Perry3Dnl/AXIOM/pull/185)).

## 2026-12-07 to 2026-12-09: contracts, public modules and EAM mathematics

- Binding direction: native-only execution
  ([#169](https://github.com/Perry3Dnl/AXIOM/pull/169)). Uniform function contracts are adopted and
  enforced on every native source path ([#171](https://github.com/Perry3Dnl/AXIOM/pull/171)), and
  the compiler exposes them ([#172](https://github.com/Perry3Dnl/AXIOM/pull/172)).
- Public core capabilities are published through ordinary pinned modules
  ([#187](https://github.com/Perry3Dnl/AXIOM/pull/187)). Native object files resolve verified
  function symbols ([#191](https://github.com/Perry3Dnl/AXIOM/pull/191)).
- EAM (EXONOMS Adaptive Mathematics): exact polynomial operators and recurrence acceleration
  ([#188](https://github.com/Perry3Dnl/AXIOM/pull/188), [#189](https://github.com/Perry3Dnl/AXIOM/pull/189)),
  transforms and convolutions ([#192](https://github.com/Perry3Dnl/AXIOM/pull/192),
  [#194](https://github.com/Perry3Dnl/AXIOM/pull/194), [#198](https://github.com/Perry3Dnl/AXIOM/pull/198)),
  constrained projection ([#193](https://github.com/Perry3Dnl/AXIOM/pull/193)), residue arithmetic
  and reconstruction ([#199](https://github.com/Perry3Dnl/AXIOM/pull/199), [#201](https://github.com/Perry3Dnl/AXIOM/pull/201)),
  exact matrix products and contractions ([#200](https://github.com/Perry3Dnl/AXIOM/pull/200),
  [#203](https://github.com/Perry3Dnl/AXIOM/pull/203)), and the quotient-grouped prime count
  ([#178](https://github.com/Perry3Dnl/AXIOM/pull/178), [#190](https://github.com/Perry3Dnl/AXIOM/pull/190)).
- Benchmarks: the three-way native matrix and prime-count comparisons are complete
  ([#182](https://github.com/Perry3Dnl/AXIOM/pull/182), [#197](https://github.com/Perry3Dnl/AXIOM/pull/197)).
- Numbers: adaptive exact execution and representation facts
  ([#140](https://github.com/Perry3Dnl/AXIOM/pull/140), [#141](https://github.com/Perry3Dnl/AXIOM/pull/141),
  [#170](https://github.com/Perry3Dnl/AXIOM/pull/170)).
- UI: checked static HTML output, responsive grid, and the `axiom.theme` theme
  ([#173](https://github.com/Perry3Dnl/AXIOM/pull/173), [#175](https://github.com/Perry3Dnl/AXIOM/pull/175),
  [#174](https://github.com/Perry3Dnl/AXIOM/pull/174)).
- Platforms: one conformance script runs on Linux, Windows, Android and Apple
  ([#180](https://github.com/Perry3Dnl/AXIOM/pull/180)); the shared platform plan and desktop
  device parity ([#117](https://github.com/Perry3Dnl/AXIOM/pull/117)); AXIOM.Web browser roadmap
  ([#116](https://github.com/Perry3Dnl/AXIOM/pull/116)).
- Physics: water-air waves, droplets and pressure dynamics
  ([#179](https://github.com/Perry3Dnl/AXIOM/pull/179), [#184](https://github.com/Perry3Dnl/AXIOM/pull/184),
  [#96](https://github.com/Perry3Dnl/AXIOM/pull/96)); the integer water solver and its native port
  ([#110](https://github.com/Perry3Dnl/AXIOM/pull/110), [#111](https://github.com/Perry3Dnl/AXIOM/pull/111)).
- Self-hosting: an ARM64 encoder written in AXIOM ([#109](https://github.com/Perry3Dnl/AXIOM/pull/109)).

## 2026-12-04 to 2026-12-06: native engine, GPU and device features

- Native engine: AXIOM's own object memory, cheaper calls and unchecked list loops where proven
  ([#126](https://github.com/Perry3Dnl/AXIOM/pull/126), [#133](https://github.com/Perry3Dnl/AXIOM/pull/133),
  [#128](https://github.com/Perry3Dnl/AXIOM/pull/128)). Android apps run on it
  ([#132](https://github.com/Perry3Dnl/AXIOM/pull/132)).
- GPU: loops the compiler proves suitable run on the GPU with AXIOM's own SPIR-V and exact checks
  ([#125](https://github.com/Perry3Dnl/AXIOM/pull/125), [#127](https://github.com/Perry3Dnl/AXIOM/pull/127),
  [#129](https://github.com/Perry3Dnl/AXIOM/pull/129), [#130](https://github.com/Perry3Dnl/AXIOM/pull/130),
  [#131](https://github.com/Perry3Dnl/AXIOM/pull/131), [#134](https://github.com/Perry3Dnl/AXIOM/pull/134),
  [#135](https://github.com/Perry3Dnl/AXIOM/pull/135)).
- Self-hosting: `axs`, the AXIOM compiler written in AXIOM, compiles itself to the same bytes
  ([#112](https://github.com/Perry3Dnl/AXIOM/pull/112)).
- Device interface: sensors, rotation, app files, location and state codes on Android
  ([#114](https://github.com/Perry3Dnl/AXIOM/pull/114), [#115](https://github.com/Perry3Dnl/AXIOM/pull/115),
  [#118](https://github.com/Perry3Dnl/AXIOM/pull/118), [#119](https://github.com/Perry3Dnl/AXIOM/pull/119)).
- Exact square-root-of-two numbers in core and the Quantum demo
  ([#121](https://github.com/Perry3Dnl/AXIOM/pull/121)). Windows demo apps as direct x86-64
  executables ([#120](https://github.com/Perry3Dnl/AXIOM/pull/120)).
- Testing: the AXIOM test runner and CI budget rules
  ([#113](https://github.com/Perry3Dnl/AXIOM/pull/113), [#122](https://github.com/Perry3Dnl/AXIOM/pull/122),
  [#124](https://github.com/Perry3Dnl/AXIOM/pull/124)).

## 2026-12-01 to 2026-12-03: foundations

- Import of the AXIOM v0.5.5 bundle and integration of the first open pull requests
  ([#1](https://github.com/Perry3Dnl/AXIOM/pull/1), [#31](https://github.com/Perry3Dnl/AXIOM/pull/31)).
  Shared registry for engine and compiler tables ([#18](https://github.com/Perry3Dnl/AXIOM/pull/18)).
- Direct ARM64 machine code without generated C: bootstrap, sequences, tables, collections and
  exact rationals ([#81](https://github.com/Perry3Dnl/AXIOM/pull/81), [#97](https://github.com/Perry3Dnl/AXIOM/pull/97),
  [#103](https://github.com/Perry3Dnl/AXIOM/pull/103), [#105](https://github.com/Perry3Dnl/AXIOM/pull/105),
  [#98](https://github.com/Perry3Dnl/AXIOM/pull/98), [#94](https://github.com/Perry3Dnl/AXIOM/pull/94)).
- Performance work against C: sieve, segmented prime count and N-Queens
  ([#62](https://github.com/Perry3Dnl/AXIOM/pull/62), [#64](https://github.com/Perry3Dnl/AXIOM/pull/64),
  [#70](https://github.com/Perry3Dnl/AXIOM/pull/70), [#67](https://github.com/Perry3Dnl/AXIOM/pull/67),
  [#80](https://github.com/Perry3Dnl/AXIOM/pull/80)), with the explanation of why C is still faster
  ([#74](https://github.com/Perry3Dnl/AXIOM/pull/74)).
- Modules v2: global full names with pinned header lines
  ([#77](https://github.com/Perry3Dnl/AXIOM/pull/77)).
- DHMP networking: IPv6, mailbox relay, large messages and sealed records
  ([#55](https://github.com/Perry3Dnl/AXIOM/pull/55), [#41](https://github.com/Perry3Dnl/AXIOM/pull/41),
  [#82](https://github.com/Perry3Dnl/AXIOM/pull/82), [#100](https://github.com/Perry3Dnl/AXIOM/pull/100)).
- AXIOM UI: a rasteriser written in AXIOM, a direct ARM64 Android UI with no Java or C bridge,
  and styles without CSS ([#75](https://github.com/Perry3Dnl/AXIOM/pull/75), [#76](https://github.com/Perry3Dnl/AXIOM/pull/76),
  [#88](https://github.com/Perry3Dnl/AXIOM/pull/88), [#101](https://github.com/Perry3Dnl/AXIOM/pull/101),
  [#106](https://github.com/Perry3Dnl/AXIOM/pull/106)).
- Project Euler and CSES challenges solved in AXIOM, with new builtins where needed
  ([#42](https://github.com/Perry3Dnl/AXIOM/pull/42) to [#65](https://github.com/Perry3Dnl/AXIOM/pull/65),
  [#89](https://github.com/Perry3Dnl/AXIOM/pull/89), [#90](https://github.com/Perry3Dnl/AXIOM/pull/90),
  [#91](https://github.com/Perry3Dnl/AXIOM/pull/91)).
- Verification: hardened verifiers and failure tags ([#85](https://github.com/Perry3Dnl/AXIOM/pull/85)),
  measured cost and budgets ([#36](https://github.com/Perry3Dnl/AXIOM/pull/36),
  [#99](https://github.com/Perry3Dnl/AXIOM/pull/99)).
