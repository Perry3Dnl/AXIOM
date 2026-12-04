# Generic scalar call and frame optimization

2026-12-04. Branch `gpt/core-call-frames`, based on Claude's `2bb0b58`.

## Scope

Claude's direct-operand, immediate and condition lowering is included unchanged.
This follow-up changes the existing bootstrap emitter, `core/native/android/direct.py`:

- Reuse expression scratch slots after the expression returns its result in x0.
  The caller's saved arguments, lexical bindings and active fold state remain live
  below that expression's allocation mark. Size each frame from its high-water mark.
- Load literal and immutable lexical call arguments straight into x0..x6, after
  evaluating and saving the other arguments in their original order. Nested calls
  cannot overwrite an argument that has already been saved.
- Make the shared Unicorn Machine zero-initialize its native buffer, as the Android
  loader does. Previously its whole-file write could put section-table bytes there.

The reference path (`OPTIMIZE=False`) retains its original lowering. Bounds,
arithmetic checks, int64 restrictions, function validation and recursion rejection
are retained. The change uses no new registers or runtime dependencies and changes
no application source. It leaves x13..x15 available for Claude's loop-local work.

This is direct ARM64 scalar code generation using a transitional Python compiler.
The independent reference tests run AXIOM on the existing C interpreter. Neither
the bootstrap compiler nor that reference interpreter is a self-hosting claim.

## Executed correctness checks

- Original `2bb0b58`: 15 direct tests passed; quick optimizer parity compared
  235 calls successfully before editing.
- Updated backend: 17 direct tests passed; full optimizer parity compared
  1,069 calls successfully (106 targeted calls and 963 scene calls). After
  moving buffer initialization into Machine, quick parity also passed 247 calls.
- New `lifetimes` differential fixture: mixed seven-argument calls, ordered
  side effects, nested calls, branch bindings and nested folds. Included in the
  optimizer parity run, comparing result/fault/context/slots/every buffer word.
- A 600-update function executes successfully with a frame of at most 32 bytes;
  monotonically allocating dead scratch would exceed the 4KB frame limit.
- An in-memory mutation resetting the scratch mark to 8, prematurely reusing live
  argument and binding slots, is caught by `lifetimes`: 18 differences, starting
  with `args(0)` returning 42 instead of 79. The mutation was never saved.
- `core/physics/water/test_native.py`: all three full scenes match `solver.axc`
  on the existing reference engine: bare 200 ticks, column 420, mixed 320. The
  column sleeps at tick 78, wakes on the tick-150 push and sleeps again at tick 200.

Local commands (existing test dependency: Unicorn 2.1.4):

```sh
python3 core/native/android/test_direct.py
python3 core/native/android/test_optimize_parity.py
make -s -C axiom_adapter axiom-host
python3 core/physics/water/test_native.py
```

## Instruction counts, separate from correctness

Both columns use `OPTIMIZE=True`, the identical source and call sequence, and
Unicorn's per-instruction code hook. Before = `2bb0b58`; after = this branch.
These are instruction counts, not hardware timings or FPS measurements.

| Workload | Before instructions | After instructions | Reduction | Largest frame before / after |
|---|---:|---:|---:|---:|
| `PROGRAMS["frames"]` | 19,658 | 17,906 | 8.9% | 144 / 80 bytes |
| `PROGRAMS["conditions"]` | 1,615 | 1,575 | 2.5% | 64 / 32 bytes |
| `PROGRAMS["buffer"]` | 2,610 | 2,562 | 1.8% | 64 / 64 bytes |
| `PROGRAMS["lifetimes"]` | 8,261 | 7,675 | 7.1% | 112 / 80 bytes |
| Water, 8x4, K=4, one awake tick | 4,561,557 | 4,330,339 | 5.1% | Not measured |

The first four workloads are the named fixtures in `test_optimize_parity.py`;
use this branch's fixture source for both versions, since `lifetimes` is new.
Compile each fixture with the UI stubs from that file, enable 16 buffer words
only for `buffer`, install a `UC_HOOK_CODE` counter and run its listed calls in
order. Counts include the harness return sentinel and platform stubs equally
on both sides. Frame sizes are the entry instruction's SUB-SP immediate.

The water command was identical on both versions:

```sh
python3 core/physics/water/native_profile.py --cols 8 --rows 4 --ticks 1 --k 4
```

## Remaining work and integration

This completes scratch lifetime reuse and call-argument spill reduction. The
follow-up below adds leaf and forwarding-call optimization. General register
allocation across calls, heap allocation reuse, and additional proven check
elimination remain open. No Windows executable,
platform integration or device performance result is supplied by this change.

This branch does not change Claude's branches or the shared emitter interface.
Port these two lowering rules into the target-neutral compiler once that split
is ready. No GitHub Actions dispatch, APK build, artifact upload or PR creation
was needed for these local checks. Existing Python correctness oracles remain
in place while the AXIOM-native runner is developed.

## Follow-up: leaf functions and final calls

Based on the published first pass `fdf9050` (same tree as local `f9bb65d`).

After emitting a function, classify its actual machine-code calls. A function
with no non-tail calls does not save or reload LR. If it also needs no scratch
or parameter slots, remove its frame entirely. A literal-returning function is
now just MOV + RET. Removed prologue instructions rebase all labels and pending
fixups; fault stubs and conditional targets continue to resolve normally.

An unconditional final scalar or capability call becomes a tail branch. All
arguments finish evaluating before the caller restores LR (if needed), releases
its frame and branches. A call in a conditional arm or a result followed by
arithmetic is left alone. All graph edges remain, so tail and mutual recursion
are still rejected. No call-register convention or platform interface changes.

The new `transfers` differential fixture exercises leaf arithmetic, capability
forwarding, nested argument calls, non-tail callers, branch joins, loops and a
fault through two forwarding functions. The ABI test checks the returned value,
SP, LR and x18..x28 after each call, verifies MOV + RET for the frameless constant,
and checks that forwarding functions end in B rather than BL/RET.

Final local verification: 18 direct-backend tests passed; full optimizer parity
compared 1,088 calls successfully (125 targeted, 963 scene calls). An in-memory
mutation replacing the final B of `forward` with BL lost the caller's return
address and was caught by the bounded execution assertion. The mutation was
never saved.

Executed counts with identical fixture source/calls, against the first pass:

| Workload | First pass | Follow-up | Further reduction |
|---|---:|---:|---:|
| frames | 17,906 | 17,706 | 1.1% |
| conditions | 1,575 | 1,516 | 3.7% |
| buffer | 2,562 | 2,536 | 1.0% |
| lifetimes | 7,675 | 7,600 | 1.0% |
| transfers | 2,211 | 1,953 | 11.7% |
| Water, 8x4, K=4, one awake tick | 4,330,339 | 4,233,432 | 2.2% |

The water count is 7.2% lower than `2bb0b58` across both passes. These are
instruction counts under emulation; device throughput remains unmeasured.
The independent reference solver again matched all three full physics scenes
(200/420/320 ticks), including the column's wake and re-settle sequence.
