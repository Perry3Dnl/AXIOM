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

This completes scratch lifetime reuse and call-argument spill reduction. General
register allocation across calls, leaf-frame elimination, heap allocation reuse,
and additional proven check elimination remain open. No Windows executable,
platform integration or device performance result is supplied by this change.

This branch does not change Claude's branches or the shared emitter interface.
Port these two lowering rules into the target-neutral compiler once that split
is ready. No GitHub Actions dispatch, APK build, artifact upload or PR creation
was needed for these local checks. Existing Python correctness oracles remain
in place while the AXIOM-native runner is developed.
