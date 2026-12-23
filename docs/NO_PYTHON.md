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

## Device interface deletion gate

`core/native/device/interface.py` and `core/native/device/__init__.py` are still present: the
interface metadata is now reproduced in AXIOM at `core/native/device/interface.axc` and checked by
`core/native/device/interface_test.axc`, but deletion of `interface.py` and `__init__.py` remains
gated on cutting the Android callers (`core/native/android/device.py`) over to the AXIOM metadata
and confirming no Python importer remains.

## Before a Python-removal item is created

A Python-removal item must pass one `--effects=` line per file or group, in the form
`FILE_OR_GROUP: AXIOM effects the replacement needs`, taken from `docs/AI_GUIDE.md`,
`core/native/NATIVE_GAPS.md` and `docs/PROCESSES.md` (for example `@File/>File plus run_process`,
`@Net/dhmp_open`, `FFI/UDP`, `RND`, `JSON`, `Windows @Proc`). `exco item` treats an item as a
Python removal when it names a `.py` file in `--title=`, `--intent=`, `--accept=` or `--scope=`,
when its title, intent or acceptance names Python together with a removal word
(remove/delete/port/migrate/rewrite/replace/retire/drop/...), or when it is a part
(`--part-of=` or a `recovery-part:W-NNNN:n` scope) of such an item. It refuses the item until at
least one line covers every `.py` file the item names, and stores the lines as
`effects:` fields that `exco context W-NNNN` and the `exco context` overview print before a
worker starts.

Coverage reads only the key before the first `:` of each line, never the effects text: the key
names the file exactly, or it is a directory group key ending in `/` that starts the file path,
so `core/native/: @File/>File, run_process` covers `core/native/foo.py` while
`core/native/foo.py: @File` covers no sibling. A brace group such as
`core/physics/water/{verify,native_profile}.py` stands for each file it lists, so a directory
group key covers all of them or one line must name each file. A part that gives no `--effects=` of its own
inherits its parent's lines and then must cover the `.py` files the parent names. When a needed effect does not exist in AXIOM yet, name it in the
line and add `--depends=W-...` on the item that provides it.
