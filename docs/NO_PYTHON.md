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

### W-0115: SPIR-V writer and shared GPU types

- **Direct consumer:** `core/gpu/spirv.py` (143 lines).
- **Transitive consumers:** `core/gpu/kernel.py:39` (`import spirv`, using `spirv.Module`,
  `SC_STORAGE_BUFFER`, `DEC_SET`, `DEC_BINDING` and the `patch_body` OpPhi edit);
  `core/gpu/test_gpu.py` and `core/gpu/test_native_gpu.py` through `kernel`; `gpu.yml:18-28`
  (`lavapipe` installs `mesa-vulkan-drivers spirv-tools`, runs `test_gpu.py`) and `gpu.yml:29-39`
  (`native-arm64` runs `test_native_gpu.py`). Two competing ports existed (`core/gpu/spirv.axc`
  from C-0398, 11+ checks, and `compiler/modules/axiom/gpu/spirv.axc` from C-0368); S-0056
  requires deduplicating them first.
- **Independent oracles and environments:** `spirv-val` and lavapipe on x86-64 Ubuntu
  (`gpu.yml:24`); lavapipe on native ARM64 (`gpu.yml:35`); the C engine in `test_native_gpu.py`
  for the kernel modes. The AXIOM checks `core/gpu/spirv_test.axc` (11 checks) and
  `spirv_range_test.axc` are same-family checks, not an independent oracle.
- **Separate modes:** SPIR-V writer library (module IDs/words, OpPhi body patching), 64-bit kernel,
  32-bit-device kernel, overflow-refusal and invalid-kernel modes, and x86-64 lavapipe versus
  native ARM64 Vulkan hosts.
- **Pinned consumer paths:** `core/gpu/spirv.py`, `core/gpu/kernel.py:39,778-798`,
  `core/gpu/test_gpu.py`, `core/gpu/test_native_gpu.py`, `.github/workflows/gpu.yml:18-39`.
- **Backend prerequisites:** axs SPIR-V words/ids, 64-bit integers and module writer; Vulkan host
  access (W-0140/W-0141 are blocked); `spirv-val` in the verification environment.
- **Replacement-parity gate:** identical SPIR-V words/module IDs and kernel behavior as
  `core/gpu/spirv.py` in every kernel mode, validated by `axcheck`/`axiom-test` and compared under
  both Vulkan hosts. The existing 11 checks do not by themselves cover `kernel.py`'s OpPhi patch
  or the 32-bit/overflow modes.
- **Caller-cutover gate (named checks):** the import `core/gpu/kernel.py:39` needs a check that
  builds and runs each kernel mode through the new module; `gpu.yml:28,39` (`test_gpu.py`,
  `test_native_gpu.py`) are the named CI entry points; no-CI entry points include manual
  `python3 core/gpu/test_gpu.py`, manual `test_native_gpu.py`, and direct `patch_body`/writer use.
- **Oracle-cutover gate:** keep `spirv-val`, lavapipe and C-engine comparisons until AXIOM checks
  fail on a wrong module word, wrong ID or wrong kernel result in all four modes and both hosts.
  S-0022 numeric boundary fixtures (64-bit literal bounds, 32-bit overflow inputs, signed zero and
  noncanonical scalar text in kernel arguments/bytecode) are required before cutover.

### W-0059: axs native gaps (`bytecode_native` dependents)

- **Direct consumer:** `core/native/arm64/bytecode_native.py`.
- **Transitive consumers:** `tools/mcp/axiom_mcp.axc:213-220` (`axiom_run` runs
  `python3 core/native/arm64/bytecode_native.py` first, then axs); `core/native/android/direct.py`
  in library mode (`--engine` uses it); benchmarks `benchmarks/languages/compare_arm64.py`,
  `benchmarks/matrix-product/direct_arm64.py`, `benchmarks/nqueens/direct_arm64.py`,
  `benchmarks/prime-count/direct_benchmark.py`, `benchmarks/segmented-sieve/direct_arm64.py`; CI
  workflows `aam-quotient.yml`, `direct-arm64.yml`, `eam-algebra.yml`, `eam-convolution.yml`,
  `eam-residue.yml`, `gpu.yml`.
- **Independent oracles and environments:** axs and the AXIOM test suite as the replacement check;
  engine bytecode written by `compiler/axc.py`; native ARM64 execution (qemu-aarch64 locally,
  `ubuntu-24.04-arm` CI); Windows PE and Android hosts in CI; Unicorn absent offline (S-0047).
  Native gaps tracked in `core/native/NATIVE_GAPS.md` must be listed before assignment (S-0055).
- **Separate modes:** direct bytecode execution (`python3 bytecode_native.py`), Android `--engine`
  library mode, MCP `axiom_run` (bytecode_native first, axs fallback), benchmark driver modes
  (matrix product, n-queens, prime count, segmented sieve, language comparison), and Windows
  PE/Android/GPU workflow hosts.
- **Pinned consumer paths:** `core/native/arm64/bytecode_native.py`,
  `tools/mcp/axiom_mcp.axc:213-220`, `core/native/android/direct.py`, the five benchmark scripts,
  and the six workflow files above.
- **Backend prerequisites:** every axs native gap the affected program needs, MCP JSON/JSON-RPC
  effects, Android library/`--engine`, benchmark process/timing effects, Windows PE emitter and
  GPU host support.
- **Replacement-parity gate:** axs gives the same program results and failures as
  `bytecode_native.py` for each caller's program set and mode, not only the join tests.
- **Caller-cutover gate (named checks):** for each caller: the MCP `axiom_run` check with `python3`
  unavailable (the three MCP requests W-0104 requires), the Android `--engine` library check, one
  named check per benchmark driver, and each of the six workflow jobs' steps pointed at the
  axs-based command and passing before removing the Python fallback. No-CI entry points include
  manual `axiom_run`, manual benchmark runs and manual Android `--engine` builds.
- **Oracle-cutover gate:** keep `bytecode_native.py` and the `axc.py` bytecode producer until axs
  and AXIOM tests cover every listed mode and host and fail on a changed result. S-0022 numeric
  boundary fixtures are required before cutover: bytecode header/field encodings, signed/unsigned
  widths, immediate bounds, floating-point bit forms, JSON numbers in MCP requests and textual
  numeric options in benchmark/Android commands, including `-0` and other noncanonical forms, with
  adapter canonicalization checked in each environment.
