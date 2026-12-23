# GPU Python removal: recovery review (W-0092)

**Recommendation: split W-0068 into shader production and Vulkan execution.** W-0068
stays blocked until both slices are independently verified; then reopen it for
integration. This is a recovery review, not evidence that any Python replacement runs.

## What blocked the original item

The manager's block records repeated sessions without a verified result, not a
finding that the GPU work is infeasible. C-0232 and C-0234 inventoried the stack
without code changes; C-0240 recorded a transient provider exit. C-0248 ended at
its request limit with a writer draft that failed compilation. No prior session
showed a checked replacement, much less the planner, two hosts, test coverage,
and production cutover required in one item.

The retained patch identifies C-0248 and has the recorded SHA-256
`b01e4f1b57712055fefa7395b0d2b02e4abbcc35d6257de57e74ce03a13731b2`.
`git apply --check` passed. Applying it added only `core/gpu/spirv.axc` (248
lines). Running the existing `compiler/axc.py` with that file and `-o` reproduced
`line 8:16: expected 'name', found '119734787'` (exit 1). The patch was then
reverted. The first syntax error is not a diagnosis of the whole port: for
example, the draft also maps unknown opcode names to zero, whereas the old
writer's lookup rejects them. Require checked function contracts and an executable
fixture before counting any part of this draft as reusable implementation.

The six Python files still total 3,170 lines. `test_gpu.py --no-gpu` exited 0 on
the existing site/planner cases, but logged `spirv-val not installed: skipped`.
The review sandbox is x86-64 with `qemu-aarch64`; no Vulkan loader or ICD was
found there. The existing `gpu.yml` provisions lavapipe for x86-64 and native
ARM64, and installs `spirv-tools` for the former. Neither Vulkan test job was
run in this review. The current `axs` WebAssembly pixel GLSL path is not a
replacement for this integer compute backend.

## Two independently testable slices

### 1. Produce and validate SPIR-V compute kernels in EXONOMS

Port `spirv.py` and `kernel.py`: writer, site lifting, interval/width and guard
analysis, lowering, cost/selection, exact reference, and plan/report/emit tool.
Port the site and validator checks from `test_gpu.py`. Start with the writer
alone: require a checked native `axiom.test` for instruction encoding, layout,
ID/interning, and little-endian output, plus a validated minimal compute module.
Then run the existing planner cases against EXONOMS and compare selected and
refused sites, reasons, widths, checks, and break-even decisions with the legacy
baseline. Validate every supported corpus kernel in its 64-bit-capable and
32-bit-only configurations with `spirv-val --target-env vulkan1.1`; explicitly
compare expected refusals. The validator must not silently skip in CI. Use
checked compiler input or frozen legacy bytecode fixtures during development;
this slice needs neither a Vulkan driver nor the new host.

### 2. Execute pinned SPIR-V kernels through the EXONOMS Vulkan hosts

Port the `vkrun.py` test runner and `host_arm64.py` machine-code emitter. Test
against pinned, validated shaders and site descriptors from the current backend,
including expectations from independent exact results and the existing C engine.
Fixtures must document their provenance and use the existing buffer/control ABI
and site metadata (including width, break-even, and fallback). This slice need
not import the new planner or build its fixtures with it. Run AXIOM-authored
fixture tests on x86-64 lavapipe and emitted ARM64 executables on native ARM64
lavapipe, with an invalid ICD as the forced-CPU control. Cover both integer
configurations, real dispatch, budget and failure-flag fallback, and repeated
steps. Check result, exit/failure and actual GPU-vs-CPU route, not just matching
output. Test the host's relocatable Android/library-mode ABI, including
remembered failure to open Vulkan. Keep the test host independent of the
emitted production host so one does not serve as its own oracle.

## Integration gates (W-0068 after both slices)

Connect newly produced kernels to the new hosts and rerun the full corpus.
`core/native/arm64/bytecode_native.py` imports both planner and emitter and
uses the host data layout; `lowering.py` inserts the optional GPU path ahead of
the CPU loop. Android `direct.py --engine` imports `bytecode_native` in library
mode. Coordinate cutover with the native compiler and Android replacement
work; don't break those still-live callers or remove GPU support just to retire
the Python backend. Keep `gpu-app.yml`'s app checks passing. If not already
covered by the slices or a compiler migration, add workflow path filters for the
new dependencies at cutover.

| Python file | Replacement and evidence required before deletion |
| --- | --- |
| `spirv.py` | Checked EXONOMS word/byte writer; encoding fixtures and Vulkan 1.1 validator. |
| `kernel.py` | Checked EXONOMS planner/lowering, exact reference, and report/emit tool; decisions, reasons, emitted kernels and exact GPU agreement. |
| `vkrun.py` | EXONOMS Vulkan test host; actual dispatch on lavapipe, with and without `shaderInt64`. |
| `host_arm64.py` | EXONOMS native emitter and compiler wiring; executable and relocatable library host with CPU fallback. |
| `test_gpu.py` | `axiom.test` site/width/rejection and validator checks; exact edge and seeded differential, C-engine, repeated dispatch and mutation checks. Reject all three existing mutants: missing overflow check, truncating remainder, and unguarded checks. |
| `test_native_gpu.py` | `axiom.test` native GPU/no-driver/engine comparisons across the existing cases, including exit status and trace-based route assertions. |

Retarget both `gpu.yml` Python steps to the verified EXONOMS tools/tests and
update usage in `core/gpu/README.md` and progress in `docs/NO_PYTHON.md`. Keep
the Python files and workflows until parity is demonstrated and all consumers
have a replacement. Neither a no-GPU smoke test nor valid SPIR-V alone is
sufficient to delete the execution checks.
