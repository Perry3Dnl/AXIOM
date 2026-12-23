# Taking Python out of AXIOM

Owner direction (Perry, 2026-12-16): "i dont like using other languages so lets get that out our
project again". Earlier (2026-12-03): everything native AXIOM, no Python or C compiler in the
toolchain. This file is the inventory and the order of work. Roadmap: bootstrap.003 (checker
parity) and bootstrap.007 (removal of obsolete bootstrap dependencies), issue #168.

Rules for every slice: a Python file is deleted only when AXIOM does its job, with evidence (tests
run and passing), never by dropping the check it performed. No new Python or other foreign-language implementation code, including temporary stopgaps or inline CI implementation, is permitted. All new implementation and verification code is EXONOMS; any unavoidable new external-language implementation requires explicit owner approval. Existing dependencies remain migration debt until verified replacement. See the binding policy in [README](../README.md) and [AGENTS](../AGENTS.md).

## What is left (2026-12-16, main at c3e26f6)

194 Python files, 41,700 lines (the repository has 12,100 lines of AXIOM).

| Group | Files | Lines | What it is | Replaced by |
|---|---:|---:|---|---|
| A1 checker and bytecode | 8 | 4,365 | `compiler/axc.py`, `axc_parse`, `axc_modules`, `axc_registry`, `axc_native_objects`, `axc1`, `axrepresentation`, `lincert_verify` | axcheck, the checker written in AXIOM (stage 4) |
| A2 native code generator | 12 | 8,252 | `compiler/axfacts.py`, `core/native/arm64/bytecode_native.py`, `lowering.py`, `direct.py`, … | axs: missing features (big integers, failure arms, sort, …), facts, register allocation (stages 5, 6) |
| A3 registry generator | 1 | 289 | `tools/gen_registry.py` | an AXIOM program |
| B target emitters | 33 | 8,399 | Android (`core/native/android`), Windows PE, x86-64, GPU SPIR-V (`core/gpu`), UI (`ui/axui`, `ui/renderer`, `ui/tools`) | axs back ends (stage 7) |
| C test runners | 84 | 13,934 | `compiler/tests/*.py`, `conformance/run_conformance.py`, `core/native/*/test_*.py`, UI and physics tests | AXIOM tests (`axiom.test`, `axiom-test`) |
| D challenges and benchmarks | 43 | 4,774 | `challenges/*/verify.py`, `oracle.py`, `benchmarks/*` drivers | AXIOM tests with AXIOM-written reference solutions; benchmark drivers in AXIOM (`run_process`) |
| E other tools | 18 | 1,780 | `tools/flow.py`, `evidence.py`, runtime bundles, `axiom_adapter/tools`, water verify | AXIOM programs, or deleted when unused |

Also Python inside CI: about 120 `python3 …` steps in `.github/workflows`, five with inline
Python, twelve `pip install` / `unittest` steps. They go with the file they run.

Other languages besides Python, for later and listed so nothing is hidden: the C engine and hosts
(`axiom_adapter`, 32 files, 8,900 lines; retired at stage 7), a JavaScript runner for WebAssembly
(`web/wasm/*.mjs`, 556 lines; a browser needs some JavaScript to start a module), Java (19 files,
Android framework calls Perry allowed for GPS and permissions), and the comparison programs of the
language benchmark (Rust, Go, …), which are the subject of that benchmark, not toolchain.

## Before assigning a Python-removal item: mandatory inventory and three gates

Every Python-removal item (O-0005) records all six inventory fields below before it is assigned,
and closes three distinct gates. A missing field, or a cutover step without a named check, sends
the item back for scoping. A deletion item may not name only the file it would delete.

1. **Direct consumers** — every file that imports, executes, parses or reads the target, with
   `path:line`.
2. **Transitive consumers** — every second- and later-hop caller, including generated artifacts,
   workflow steps, MCP actions, benchmarks and documented commands.
3. **Independent oracles and their verification environments** — the program or test that decides
   parity, and the environment where it can run (host, ARM64/qemu, Android emulator/Unicorn,
   Vulkan/lavapipe, Windows/macOS runner, network); state when the offline worker sandbox lacks it.
4. **Separate modes** — every distinct way the target runs (CLI, library import, `--engine`, matrix
   target, `--reference`, receipt aggregation, `--annex`, writer/code-patch paths, ...). Each mode
   needs its own check.
5. **Pinned consumer paths** — exact `path:line` for every import and every no-CI entry point
   (script command, MCP action, workflow step, README command).
6. **Backend prerequisites** — the native capabilities the replacement needs (axs gaps, registry
   generation, device/runtime APIs, validators, runners) and their current status.

The gates are distinct and close in order; the last valid result stands until the next gate is
verified:

1. **Replacement-parity gate.** The AXIOM replacement gives the same results as the Python
   original on the recorded oracle evidence for every separate mode and every numeric boundary
   fixture (S-0022 below). Name the check per mode (for example an `axiom-test` file or a CI job)
   and record its result. Passing this gate does not allow deleting the original.
2. **Caller-cutover gate.** Every direct and transitive consumer and every no-CI entry point is
   switched to the replacement, and **every import and every no-CI entry point has a named cutover
   check** that runs the caller through the new path (a workflow job, an `axiom-test` file, or an
   exact script command). "Needs a check" is not a cutover check: write the check name next to the
   `path:line`. No import or Python entry point is deleted until all its caller-cutover checks pass.
3. **Oracle-cutover gate.** The independent Python oracle is replaced by AXIOM check/fixtures that
   keep every expected value (a small passing sample is not enough), and every oracle workflow or
   no-CI oracle command gets a named replacement check. Where the oracle needs an environment the
   worker lacks (Unicorn/Android, Vulkan, Windows/macOS), record the required environment; the
   Python oracle stays until the replacement check passes there.

**S-0022 numeric boundary fixtures (required before cutover).** Before any caller cutover, add
fixtures derived from what the original parser/oracle accepts, not only canonical inputs: signed
zero (`-0`), unsigned values in noncanonical representations (including high-bit U64 and values
outside a native adapter's canonical scalar range), and any value the Python origin normalises
before a native call. The fixtures must cross the adapter boundary (JSON/receipt/CLI arguments,
machine trace values, SPIR-V word immediates, parsed integers) and fail if the noncanonical form
reaches the native side; W-0137 (jq 1.7 `-0`) is the recorded example. No oracle-cutover gate
closes without these fixtures.

## Order (worst offender first)

Everything a program goes through passes `compiler/axc.py` first: the tool server, the test
runner, every build script. So the checker comes first.

1. **axcheck: the checker in AXIOM** (stage 4). Lexer, parser to a tree, names and arity, domains
   (U8 ⊂ N ⊂ I ⊂ Q, B, Text, Seq, records), failures and effects with signature checks, linear facts
   (Fourier–Motzkin, integer rows), `need`, index and division proofs, recursion measures, match
   coverage, modules with pins and exports. Built by axs, run natively. Parity is measured by an AXIOM
   program on the conformance cases and every `.axc` in the repository: same accept or refuse, same
   message. Slices: 4a parse and names, 4b domains and facts (with value matches), 4c failures and
   effects (signatures, failure arms), 4e recursion measures, 4f modules and pins, 4g screen observations and app calls. (4d, facts, went
   into 4b: domains cannot be checked without them.) When parity holds, axcheck becomes the gate in
   `compile-checked.sh`, the tool server and `axiom-test`, and `axc.py` stops being called.
2. **Bootstrap without Python.** Today `axc.py` turns `axs.axc` into engine bytecode once, and the C
   engine runs it to write `axs1`. Replaced by a checked-in or released `axs` seed executable whose
   output is verified by the fixed point (seed → axs1 → axs2, byte-identical).
3. **Registry generator in AXIOM** (`tools/gen_registry.py`).
4. **axs native coverage** until `bytecode_native.py` is not needed: big integers and rationals,
   failure arms, `sort`, `budget`, `enc(Json)`, text indexing, `split`/`join`
   (core/native/NATIVE_GAPS.md). Then `bytecode_native.py`, `lowering.py`, `axfacts.py` go.
5. **Test runners → AXIOM tests**, file by file, as their programs run on axs.
6. **Target emitters as axs back ends**: Android, Windows, x86-64, GPU, UI.
7. **Challenges and benchmarks**: reference solutions in AXIOM, drivers in AXIOM.

## Progress

| Slice | State | PR |
|---|---|---|
| inventory and plan (this file) | done | |
| 4a: axcheck lexer, parser, header lines; parity tool; checker cases | done: same messages as axc.py on 36 checker cases and 750 fuzzed programs; 0 differ on the repository's 202 programs | 227 |
| 4b: domains of every expression, linear facts and their counterexamples, specialisation per argument domains, function values, built-ins, value matches, the definition checks before analysis | done: 93 checker cases; about 980 fuzzed programs with type and fact errors, 0 differ; on the repository's 241 programs 234 same, 0 differ. Not judged yet (accepted, `--why` says why): modules (4f), failure arms and undeclared failures or effects (4c), screen observations, app calls; recursion measures (4e) | 230 |
| 4c + 4e: signatures that do not declare a failure or effect the body has (with origin lines: the need, call or expression it comes from, and the facts that leave a need unproven), match arms for failures (!F, !_), recursion groups (Tarjan) and their strictly decreasing measure | done: 109 checker cases; about 650 fuzzed programs (also mutating failure names, signatures and measures), 0 differ; on the repository's 308 programs 295 same, 0 differ. Not judged yet: modules (4f), screen observations, app calls | 242 |
| 4f: modules: header lines and `use`, module roots, loading each module once, the loader's checks (names, imports, hidden names, exported signatures), the header check (qualified names, pins, effects, unused lines, with the corrected header), identity by SHA-256 written in EXONOMS, linking under internal names | done: 130 checker cases; about 210 fuzzed module programs (pins, effects, members), 0 differ; on the repository's 323 programs 319 same, 0 differ (parity now passes `--cwd`). Not judged yet: artifact declarations, screen observations, app calls | 245 |
| 4g: screen observations `@s[…]` (regions, positions, flat indices, `s.w`/`s.h` inside the selection, the bounds proof that leaves out !Oob, the extent of a region) and app calls (registry app_calls: arity, integer arguments, effect, !Range) | done: 145 checker cases; 33 hand-written mutants, 0 differ; on the repository and the checker cases (490 programs) 490 same, 0 not judged, 0 differ. Not judged yet: artifact declarations with a valid digest (they need a symbolic-link test the runtime does not offer yet) | 246 |
| swap: axcheck is the gate in `compile-checked.sh`, `axiom-test`, the tool server (`axiom_check`, `axiom_run`, `axiom_test`) and the build scripts (test runner, tool server, parity, Procrastinate); a rule it does not judge yet is refused, never accepted | done: checker cases 148/148 (3 for facts past 63 bits: axcheck switches to exact big numbers there, as Python integers are), parity 505/505 same, Procrastinate (with its modules) the same messages as axc.py, the tool server's self-check 0 failures, AXIOM tests pass. axc.py is still started for the first `axs1` (stage 2), the Python native path (A2), `--at`/`--modules`/`--interface`, the parity comparison, and the Python test runners, challenges and benchmarks (C, D) | |

How to measure (no Python in either tool; `parity` starts axc.py only to compare):

```
sh tools/test/build.sh && tools/test/build/axiom-test --checker core/native/self/checks
sh tools/parity/build.sh && tools/parity/build/parity $(git ls-files '*.axc')
```

`parity` counts each program as same, not checked by axcheck yet (axc.py refuses it for a rule
axcheck does not have yet) or differ. The second number goes to 0 slice by slice; differ must stay 0.

### W-0057 recovery review (W-0084)

**Recommendation: split; keep W-0057 blocked until both parts are verified.**
The recorded blocker was three Cursor `request_limit` exits (C-0201, C-0209,
C-0217), with no result demonstrating an implementation failure. The first
review, C-0265, stopped on a transient CLI exit. The review pack supplied no
retained patch or provenance, so there was no prior code change to assess.

1. **Native tool-server lookups.** Move `axiom_modules`, `axiom_interface`, and
   `axiom_context` (`--at`) to axcheck and keep the MCP response contract.
   Start with module enumeration and checked interfaces, then add a position
   probe to the existing checker analysis rather than build a separate scope
   index. The current `--modules=DIR` only sets a root; it does not list
   modules. Use the existing module and context tests as migration oracles.
   Add EXONOMS tests for module ordering, namespace and pinned interface
   output, missing and ambiguous modules, and context scope, facts and open
   checks, including partial JSON on rejection and invalid positions. Exercise
   all three MCP requests after building with `python3` unavailable to the
   server. This does not require changing parity, bootstrap, or `axiom_run`.
2. **Replace the live Python parity gate.** Establish a fresh full-tree baseline
   with the current comparator before retiring it. Use bounded batches if
   needed and account for every tracked `.axc` path. Resolve discrepancies or
   keep the comparison in place; a small passing sample is not enough. Carry
   the corpus coverage forward with an EXONOMS CI check against reviewed
   expected verdicts and first refusal diagnostics, and keep the existing
   checker fixture gate. Verify the replacement catches a changed verdict and
   a changed diagnostic with no Python process after build, then remove the
   live comparison and record its retirement here. This does not depend on the
   MCP changes. The separate Python build bootstrap is W-0056.

Review checks on this snapshot: both build scripts succeeded on x86-64 with
`qemu-aarch64` for execution; the native checker fixture suite passed 148/148.
The existing Python context tests passed and the module suite passed 108/108.
Parity matched on a two-file smoke test and a separate 24-fixture batch. The
single invocation over all 367 tracked `.axc` files exited 137 without a tally;
its cause was not established. The historical full-tree tally in the table
above is not a fresh result. No lookup was migrated and no check was retired.

## Device interface deletion gate

`core/native/device/interface.py` and `core/native/device/__init__.py` are still present: the
interface metadata is now reproduced in AXIOM at `core/native/device/interface.axc` and checked by
`core/native/device/interface_test.axc`, but deletion of `interface.py` and `__init__.py` remains
gated on cutting the Android callers (`core/native/android/device.py`) over to the AXIOM metadata
and confirming no Python importer remains.

## Audit record: inventory and gates applied (W-0233, 2026-12-23)

Paths and lines were checked against this tree. Each case names the check for every import and
every no-CI entry point, as the cutover gate requires.

### W-0088 / W-0104: device interface and the self-hosting test oracle

- **Direct consumers:** `core/native/android/device.py:18` (`import interface as ax`), the only
  direct import of `core/native/device/interface.py`.
- **Transitive consumers:** `core/native/android/direct.py:10` (`import device`), `:49`
  (`OPTIONAL_ARITY=device.ax.UI_OPTIONAL_ARITY`, the map at `interface.py:48`), used at `:78`,
  `:577-578`, `:819`; every importer of `android/direct.py` or its wrapper
  `android/test_direct.py:5-6`: `test_device.py:9-12`, `test_optimize_parity.py:25,30`,
  `test_place.py:11-12` (via `test_device`), `settling_benchmark.py:12`,
  `core/native/x64/test_parity.py:22,24`, `core/native/windows/app.py:33,36`,
  `core/native/self/test_axs.py:283` (`import test_direct as td`, using `td.backend`/`td.Machine`
  at `:300`, `:302`, `:313`), the six `core/physics/spatial` tests
  (`test_harddisk2d.py:7`, `test_physical_motion2d.py:6`, `test_physical_scene2d.py:7`,
  `test_pressure2d.py:7`, `test_scale2d.py:6`, `test_spatial.py:6`),
  `core/physics/water/test_native.py:24`, `conformance/run_conformance.py:28`,
  `tools/check/native_adapter.py:10`, `tools/unicorn_run.py:7`,
  `ui/axui/tests/native_run.py:8`.
- **Independent oracles and environments:** `core/native/device/interface_test.axc` (parity with
  `interface.py` and the `compiler/axc_registry.py` `APP_CALLS` `device_*` entries at `:237+`,
  run by `axiom-test`); `core/native/android/test_direct.py:8-9` imports `unicorn`, which W-0088
  found missing in the offline sandbox; the `direct.py` lowering steps run on x86-64
  `ubuntu-24.04` runners (`ui-android-native.yml:41,55,72`, `android-device.yml:24`,
  `quantum-app.yml:28`, `gpu-app.yml:26`, `ui-test-app.yml:38,52`, `buoyancy-android.yml:24`,
  `aam-pressure-scale-recheck.yml:51`, `aam-physical-dynamics.yml:23`) and only emit ARM64
  code; CI executes that code in Unicorn (`ui-android-native.yml:40,54`, `android-device.yml:23`,
  `buoyancy-android.yml:23`, `quantum-app.yml:26-27`, `gpu-app.yml:25`, `ui-test-app.yml:39,53`)
  or on an x86-64 Android emulator with ARM64 translation (`android-device.yml:38-59`), and
  `test_axs.py` runs on the `ubuntu-24.04-arm` host in `self-hosting.yml:32`.
- **Separate modes:** interface/registry parity; Android metadata import and direct lowering;
  `--engine` Android builds; the self-hosting driver's app trace comparison.
- **Pinned consumer paths:** imports `device.py:18`, `direct.py:10,49`,
  `android/test_direct.py:5-6`, `test_device.py:9-12`, `test_optimize_parity.py:25,30`,
  `test_place.py:11-12`, `settling_benchmark.py:12`, `x64/test_parity.py:22,24`,
  `windows/app.py:33,36`, the six `physics/spatial` tests, `physics/water/test_native.py:24`,
  `conformance/run_conformance.py:28`, `tools/check/native_adapter.py:10`,
  `tools/unicorn_run.py:7`, `ui/axui/tests/native_run.py:8`, `test_axs.py:283`. CI runs
  `test_device.py`, `test_direct.py` and `test_place.py` through `unittest discover -s
  core/native/android` (`ui-android-native.yml:40,54`, `android-device.yml:23`,
  `buoyancy-android.yml:23`); the six `physics/spatial` tests at `aam-pressure-2d.yml:17-18`,
  `aam-pressure-scale-recheck.yml:36,38,41,44` and `aam-spatial.yml:18`; `native_run.py` at
  `ui-test-app.yml:39,53`; `native_adapter.py` through `make -C tools/check native` at
  `aam-pressure-scale-recheck.yml:47` and `aam-physical-dynamics.yml:19`; `unicorn_run.py`
  through `quantum-app.yml:26-27` and `gpu-app.yml:25`; `test_axs.py` at `self-hosting.yml:32`.
  No workflow step runs `x64/test_parity.py` (its `X64Machine` is imported by
  `test_direct.py:220`), `test_optimize_parity.py`, `settling_benchmark.py`, `windows/app.py`
  (`core/native/windows/build-demo.sh:13`), `physics/water/test_native.py`, or `interface_test.axc`
  (no-CI oracle command `axiom-test core/native/device/interface_test.axc`).
- **Backend prerequisites:** `core/native/device/interface.axc` exists but does not export
  `UI_OPTIONAL_ARITY` (`grep -rn UI_OPTIONAL_ARITY` finds only `interface.py:48` and
  `direct.py:49`), so replacement parity is not met; the W-0104 EXONOMS self-hosting driver is
  not in the tree; Unicorn/Android emulator is needed for live `Machine` traces and absent offline.
- **Replacement-parity gate: OPEN.** Named check: `axiom-test --timeout=180
  core/native/device/interface_test.axc` once `interface.axc` exports the same metadata (including
  `UI_OPTIONAL_ARITY`) and the test covers every `device_*` entry at
  `compiler/axc_registry.py:237+`.
- **Caller-cutover gate: OPEN.** Named checks: `device.py:18` -> AXIOM interface module and
  `python3 core/native/android/direct.py --engine ui/apps/device/device.axc`
  (`android-device.yml:24`) plus `ui-android-native.yml:41,55,72`; `direct.py:49` arity reads ->
  `ui-android-native.yml:72` and the `:78/:577/:819` arity requirements; `test_axs.py:283,302` ->
  the W-0104 driver check at `self-hosting.yml:32` with the reference-input trace comparison;
  each remaining import keeps its existing CI step, retargeted to the AXIOM interface/direct
  path: `test_direct.py:5-6`, `test_device.py:9-12` and `test_place.py:11-12` through the
  `unittest discover -s core/native/android` steps (`ui-android-native.yml:40,54`,
  `android-device.yml:23`, `buoyancy-android.yml:23`); the six `physics/spatial` tests at
  `aam-pressure-2d.yml:17-18`, `aam-pressure-scale-recheck.yml:36,38,41,44`,
  `aam-spatial.yml:18`; `native_adapter.py:10` at `aam-pressure-scale-recheck.yml:47` and
  `aam-physical-dynamics.yml:19`; `unicorn_run.py:7` at `quantum-app.yml:26-27` and
  `gpu-app.yml:25`; `native_run.py:8` at `ui-test-app.yml:39,53`; `run_conformance.py:28` in
  the W-0063 runner (`platform-conformance.yml:40,43,63,95,98`). No workflow step runs
  `test_optimize_parity.py:25,30`, `settling_benchmark.py:12`, `x64/test_parity.py:24`,
  `windows/app.py:36`, `physics/water/test_native.py:24` or `interface_test.axc`: each needs a
  new named CI step running its `axiom-test` port (or, for `interface_test.axc`, the
  `axiom-test` check above).
- **Oracle-cutover gate: OPEN.** Named replacements: `interface_test.axc` replaces `interface.py`
  as expected-value source; the Unicorn `test_direct.py` oracle stays until W-0104 compares
  independently obtained traces for lab, device, device-range and optional particles (32 slots,
  frame and failure status) and rejects injected mismatches.
- **S-0022 fixtures required before cutover:** signed zero and noncanonical unsigned encodings in
  device metadata and trace values (screen/device integers, frame/status words) added to
  `interface_test.axc` and the W-0104 trace check.

### W-0063: conformance runner

- **Direct consumers:** `.github/workflows/platform-conformance.yml:9` (path filter), `:40`
  (`--native-target`, matrix), `:43` (`--reference`), `:63` (`--native-reports receipts`), `:95`
  and `:98` (`--android-serial emulator-5554`, optimized and reference); manual-case host
  workflows `prime-count.yml:21`, `artp-exact-optimization.yml:20`,
  `relay-portability.yml:62`; `compiler/tests/test_annex.py:85` (`--annex`);
  `tools/evidence.py:39`; `README.md:119-120`.
- **Transitive consumers:** the shared results (`platform-results/optimized`,
  `platform-results/reference`, `receipts`) and the aggregation job "Identical source and complete
  results" (`platform-conformance.yml:52`) that consumes them; every workflow above uses the
  runner's exit code.
- **Independent oracles and environments:** `conformance/cases.json` expected values (56/56 per
  `conformance/RECOVERY_W0063.md`: 31 success, 20 runtime-failure, 5 compile-error) and
  `conformance/platform.axc`; environments are the five desktop targets at
  `platform-conformance.yml:22,24,26,28,30` (linux-x64, linux-arm64, windows-x64, macos-x64,
  macos-arm64), the Android x86_64 emulator job at `:65,79` (`emulator-5554`), a local host, and
  the offline sandbox (no network, no emulator, no Windows/macOS runners).
- **Separate modes:** matrix `--native-target` optimized; `--reference`; `--native-reports`
  receipt aggregation; `--android-serial`; positional host manual case (`prime-count.yml:21`,
  `artp-exact-optimization.yml:20`, `relay-portability.yml:62`); `--annex` (`test_annex.py:85`).
- **Pinned consumer paths:** the workflow steps above, `compiler/tests/test_annex.py:85`,
  `tools/evidence.py:39`, and the documented no-CI command `README.md:119-120`.
- **Backend prerequisites:** `conformance/platform.axc` and `cases.json` exist; there is no AXIOM
  conformance runner in the tree (the directory holds only `platform.axc`, `cases.json`,
  `run_conformance.py`, `README.md`, `RECOVERY_W0063.md` and `.gitattributes`); Windows/macOS/Android runners and the emulator
  are CI environments unavailable offline.
- **Replacement-parity gate: OPEN.** Named checks: a new AXIOM runner test in `axiom-test` covering
  the 56/56 expected results, failure groups, unknown-ID exit 2, single-case selection (`hex2`)
  and `--annex`; the matrix output must match the recorded expected values for all five targets.
- **Caller-cutover gate: OPEN.** Named checks: `platform-conformance.yml:40` -> matrix job per
  target comparing `platform-results/optimized` JSON; `:43` -> same job with `--reference`;
  `:63` -> the aggregation job at `:52` using `--native-reports`; `:95,:98` -> the Android job at
  `:65` (`emulator-5554`); `prime-count.yml:21`, `artp-exact-optimization.yml:20`,
  `relay-portability.yml:62` -> each host manual-case run with the same output;
  `test_annex.py:85` -> AXIOM test running `--annex`; `tools/evidence.py:39` -> evidence tool
  test/command emitting AXIOM runner evidence; `README.md:119-120` -> update and run both commands
  (`--native-target auto`, `--reference`).
- **Oracle-cutover gate: OPEN.** Named replacements: `cases.json` values plus `platform.axc`
  become AXIOM fixtures; each oracle workflow is retargeted; the Python oracle stays until the
  Windows, macOS and Android emulator checks pass there.
- **S-0022 fixtures required before cutover:** numeric adapter-boundary fixtures in the
  conformance catalog (quotient/remainder/addition results, receipt JSON integers), signed zero and
  high-bit U64/noncanonical unsigned encodings, so a native target cannot pass on canonical inputs
  alone.

### W-0115: GPU SPIR-V writer

- **Direct consumers:** `core/gpu/kernel.py:39` (`import spirv`), writer use at `:778-798`,
  `:824-825`, `:913-914`, `:938`, and direct word patching of forward `OpPhi` operands at
  `:841-849`, `:903-904` (`m.code[...] = ...`).
- **Transitive consumers:** `core/gpu/test_gpu.py:28` (`import kernel`), `core/gpu/vkrun.py:20`
  (`import kernel`), `core/gpu/host_arm64.py:32` (`import kernel`); `core/gpu/test_native_gpu.py:33`
  imports `bytecode_native` and reaches `kernel` through `vkrun.py:20`.
- **Independent oracles and environments:** the C engine (`make -C axiom_adapter axiom-host`,
  `gpu.yml:26`) and Vulkan lavapipe (`gpu.yml:24` installs `mesa-vulkan-drivers spirv-tools`) as
  reference, plus `spirv-val`; GPU CI jobs are lavapipe at `gpu.yml:18-28` (`test_gpu.py`) and the
  native job at `gpu.yml:29-39` (`test_native_gpu.py`). Offline workers have no lavapipe or ARM64
  GPU.
- **Separate modes:** module construction (types, constants, decorations, entry interface);
  loop/fold sites with forward `OpPhi` operand patching; 32-bit and 64-bit integer/unsigned word
  widths; execution under lavapipe and native ARM64.
- **Pinned consumer paths:** `kernel.py:39`; `test_gpu.py:28`; `vkrun.py:20`;
  `host_arm64.py:32`; `test_native_gpu.py:33`; CI steps `gpu.yml:28` and `:39`.
- **Backend prerequisites:** `core/gpu/spirv.axc` is absent from this tree (`git ls-files
  '*spirv*'` lists only `core/gpu/spirv.py`; the C-0398 reply's `spirv.axc`, `spirv_test.axc` and
  `spirv_range_test.axc` are not here), and W-0115 is blocked; the replacement needs
  `Module`/`Id`/`Word`/`Entry`, opcodes including `SLessThanEqual`, and forward operand patching.
- **Replacement-parity gate: OPEN.** Named checks: `axiom-test --timeout=180
  core/gpu/spirv_test.axc` (11 checks including `SLessThanEqual`) and `spirv_range_test.axc` (all
  192 ranged words in `0x00140000..0x001400bf`), plus word-for-word writer output per mode
  validated by `spirv-val` (`gpu.yml:24`).
- **Caller-cutover gate: OPEN.** Named checks: `kernel.py:39` -> AXIOM writer and a named AXIOM
  kernel-build check emitting every kernel mode, validating with `spirv-val` and running it; the
  GPU jobs `gpu.yml:28` (lavapipe) and `:39` (native ARM64) for `test_gpu.py:28`, `vkrun.py:20`,
  `host_arm64.py:32` and `test_native_gpu.py:33`; the `m.code` patches at `kernel.py:847,849,903-904`
  -> a named OpPhi word-comparison fixture that fails on a wrong forward operand.
- **Oracle-cutover gate: OPEN.** Named replacements: retarget `gpu.yml:28` and `:39` to the AXIOM
  check; keep the C engine reference (`axiom_adapter`) and lavapipe comparison until both jobs
  pass; the Python `test_gpu.py`/`test_native_gpu.py` invocations stay until then.
- **S-0022 fixtures required before cutover:** word-boundary fixtures for SPIR-V immediates and
  kernel arguments (signed vs unsigned 32-bit words `0x7fffffff`, `0x80000000`, `0xffffffff`,
  high-bit U64 parameters, negative constants written as unsigned words) across the
  Python-to-AXIOM writer boundary.

### W-0059: axs native gaps and `bytecode_native` dependents

- **Direct consumers:** `core/native/arm64/test_bytecode_native.py:25,383,486-501`;
  `core/native/arm64/benchmark_coverage.py:7,52`; `core/native/arm64/native_memory.py:30`;
  `core/native/arm64/check_tier.py:56`; `core/native/android/direct.py:894`
  (`importlib.import_module("bytecode_native")`) and `--engine` at `:1020` (documented at `:3,903`);
  `core/gpu/test_native_gpu.py:33`; `tools/mcp/axiom_mcp.axc:213,220-223` (spawns `python3
  .../core/native/arm64/bytecode_native.py`); benchmarks `benchmarks/languages/compare_arm64.py:29,115`,
  `benchmarks/matrix-product/direct_arm64.py:7,33`,
  `benchmarks/nqueens/direct_arm64.py:18,51,72`,
  `benchmarks/prime-count/direct_benchmark.py:57,90,96`,
  `benchmarks/segmented-sieve/direct_arm64.py:19,37,140,166`.
- **Transitive consumers:** every Android `--engine` app build and GPU native test importing
  `direct.py`/`vkrun.py`; six workflows that depend on `bytecode_native`, four with inline
  `import bytecode_native` (`aam-quotient.yml:58,82`, `eam-algebra.yml:35,55`,
  `eam-convolution.yml:24,40`, `eam-residue.yml:28,43`), `direct-arm64.yml:69` running
  `test_bytecode_native.py`, and `gpu.yml` (path filter on `core/native/arm64/bytecode_native.py`,
  job `:39` running `test_native_gpu.py`).
- **Independent oracles and environments:** `test_bytecode_native.py:1-30` compares each program's
  native ARM64 exit status and output with the interpreter (`compiler/axc.py` + `axiom-host`) on
  ARM64 or `qemu-aarch64`; `axiom-test`/`axs` locally; CI `direct-arm64.yml:69` (`--fuzz 60`),
  the four inline-import jobs above and `gpu.yml:39`; benchmarks on host/ARM64; offline workers
  have no network.
- **Separate modes:** native executable compile (`compile_program`), library/`--engine` mode,
  MCP compile-and-run action (no CI job), benchmark drivers, CI inline compile, fuzz mode, tier
  check, memory/arena overrides (`test_bytecode_native.py:486-501`).
- **Pinned consumer paths:** direct consumers above; no-CI entry points
  `tools/mcp/axiom_mcp.axc:220` MCP compile action, benchmark drivers without workflow steps,
  `core/native/arm64/benchmark_coverage.py`, `check_tier.py`; CI entry points
  `direct-arm64.yml:69`, `aam-quotient.yml:58`, `eam-algebra.yml:35`, `eam-convolution.yml:24`,
  `eam-residue.yml:28`, `gpu.yml:39`.
- **Backend prerequisites:** `core/native/NATIVE_GAPS.md` records these gaps open: values passed
  between functions are returned rather than passed, more text forms (enc/dec Hex2/BoolText/Utf8,
  indexing, slicing, folding over text chars), effects (random, files, JSON decode, devices,
  mailboxes), exact integers beyond int64, budgets, and character literal syntax; it lists
  rationals, failure matching and the axs prelude split as closed (W-0059's item intent named
  big integers/rationals, failure-pattern arms, `sort`, `budget`, `enc(Json)`, text indexing and
  split/join). Library/`--engine` mode and memory-report parity are missing from axs, and no open
  gap above is closed in this tree.
- **Replacement-parity gate: OPEN.** Named checks: `axiom-test --timeout=180
  compiler/tests/axiom/native_axs_test.axc` plus the targeted/fuzz native-vs-interpreter rule at
  `test_bytecode_native.py:1-30` ported to AXIOM, and one named parity check per mode.
- **Caller-cutover gate: OPEN.** Named checks: `direct.py:894,1020` -> `android-device.yml:24`,
  `ui-android-native.yml:41,55,72`, `quantum-app.yml:28`, `gpu-app.yml:26` through axs;
  `test_native_gpu.py:33` -> `gpu.yml:39`; `check_tier.py:56`, `benchmark_coverage.py:52`,
  `native_memory.py:30` -> `direct-arm64.yml:69` plus an AXIOM memory-report check;
  `axiom_mcp.axc:220` no-CI entry -> the MCP tool test (`ai-tools.yml`) running the axs backend;
  each benchmark driver -> its named benchmark workflow or explicit command; inline CI imports
  `aam-quotient.yml:58,82`, `eam-algebra.yml:35,55`, `eam-convolution.yml:24,40`,
  `eam-residue.yml:28,43` -> replace each inline script with the axs CLI command in the same job.
- **Oracle-cutover gate: OPEN.** Named replacements: the interpreter comparison in
  `test_bytecode_native.py` becomes AXIOM fixture outputs recorded from the interpreter; every CI
  step above is retargeted; the Python interpreter oracle stays until the axs parity checks pass
  on ARM64/qemu and in each workflow.
- **S-0022 fixtures required before cutover:** boundary fixtures for parsed integers and values
  crossing the native CLI/JSON adapter: signed zero, high-bit U64 and noncanonical unsigned
  representations, plus the `NATIVE_GAPS.md` numeric gaps; add them to the AXIOM native test and
  each caller check before any consumer cutover.
