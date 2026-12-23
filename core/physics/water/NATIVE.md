# Water solver, native port (Android direct ARM64)

`native.axc` is the water solver of PR #110 (`solver.axc`) written in the scalar profile that
`core/native/android/direct.py` compiles straight to ARM64: integer functions, folds over ranges, and the
one word buffer (`native_load` / `native_store`). It adds no physics and no compiler feature. Nothing in it
is interpreted, generated C or Java, or hand-written assembly.

- `test_native.py` runs the same scenes through `solver.axc` on the C engine and through `native.axc` as
  ARM64 code in Unicorn, and compares every number each tick.
- `wnKick(i, vy)` wakes one packet with a vertical velocity: the hook for touches and pushes.
- `native_scaling.py` counts the ARM64 instructions each tick executes, for pools of growing size, and
  `native_profile.py` splits one tick by phase.

```sh
make -C axiom_adapter axiom-host                       # the C engine, for the reference side
python3 core/physics/water/test_native.py              # about 6 minutes (emulated ARM64 is slow)
python3 core/physics/water/native_scaling.py --ticks 1   # about 3 minutes
python3 core/physics/water/native_profile.py              # per-phase counts
```

No APK and no CI job. The UI is not connected yet (see "Not done").

## Parity

Each tick compares x, y, u, v, the kept pressure, the rest counters, the neighbour counts, and the tick's
awake, moved, pair and reset counts. At the end it also compares the nine largest-intermediate bounds.

| scene | packets | ticks | covers | result |
|---|---|---|---|---|
| bare | 79 (water, 1 air) | 200 | air in water, no added mass (C = 0), sleep off | bit-identical |
| column | 68 (20 water) | 420 | settling, group sleep (tick 78), asleep ticks; at tick 150 two surface packets pushed down: trial wake (up to 10 awake), asleep again at tick 200 | bit-identical |
| mixed | 104 (water, 1 air, 2 × 2 wood dropped in) | 320 | added mass, rigid body, kept-pressure resets, K = 3 | bit-identical |

## Layout

One buffer of `wnWords()` = 227,393 words (1.73 MiB) for `wnCap()` = 1024 packets. The tests compile
with a 400,000-word buffer (3.05 MiB) and check that `wnWords()` fits.

| words | what |
|---|---|
| 0..63 | header: packet count, wood range, wall x limit, scene parameters, tick results, scratch (14, 15, 18, 19), bounds (20..28) |
| 64.. | 43 arrays of `wnCap()` words: phase, wall weight, x, y, u, v, kept pressure, rest counter, neighbour count, and per-tick scratch (including each constraint's sums) |
| then | 4 neighbour arrays of `wnCap() × 40`: neighbour index, kernel value, gradient x, gradient y; then the counts |
| then | grid: 96 × 96 cell starts and fill cursors |

The size grows as 204 words per packet plus 18,497. A 12,640-packet pool would need about 2.60 M
words (20.8 MiB). `direct.py`'s command line allows 147,456 words today, so the full pool needs that limit
raised. The tests set it directly.

A packet keeps at most 40 neighbours. More sets an overflow flag (header 13), and the tests fail on it.
The reference has no cap. A fold index may not pass 1,000,000, so the list offsets limit a pool to 25,000
packets.

## Precision and overflow

- Every value and every rounding is the reference's, so the results are the same bits.
- The shared scalar profile now supports signed Euclidean `//` and `%`. The solver's older
  sign-split helpers (`wnTrunc`, `wnDiv`, `wnFloor`) retain their original rounding contracts;
  they have not been migrated in this arithmetic foundation change.
- The profile has no `isqrt`. `wnSqrt` is exact integer Newton from above (40 steps from 2^31 below 2^62,
  checked on 200,000 random values and every n below 2^16). For pair distances only r < 8192 matters:
  `wnSqrtPair` returns 8192 for n >= 2^26, else starts one Newton step above a = 2^(j-1) (n < 4^j),
  which is never below the floor root, and takes 4 steps. Checked against the exact floor root for
  every n below 2^26.
- The reference's largest intermediate is `c · 2^36` at 2^60, 3 bits under the limit. AXIOM integers never
  wrap, so the reference would stay exact past 2^63. The ARM64 code checks every add, subtract and
  multiply, and stops with a fault instead. A fault cannot give a wrong position; it ends the program.
- The bounds are recorded in the header, as in the reference.

## Cost

ARM64 instructions per tick, K = 4, every instruction counted in Unicorn (a code hook). The first
version of this table used Unicorn's block hook, which under-counts chained blocks: its numbers were
about 3 times too low.

`native_profile.py` gives each instruction to the innermost function on the call stack that has a
phase. 20 × 12 water pool, 240 movable packets, first awake tick:

| phase | baseline (68841e1) | now | change |
|---|---|---|---|
| grid | 18.35 M | 0.47 M | counts only the cells a query can reach |
| neighbour lists | 4.34 M | 2.20 M | the trial halo only; awake packets keep their list |
| pair data | 16.30 M | 22.95 M | now also makes each constraint's sums (moved here from lambda) |
| square root | 25.62 M | 8.25 M | start within 25 %, 4 steps instead of 16 |
| inertia | 0.92 M | 0.92 M | |
| setup (mass, warm start) | 2.26 M | 2.26 M | |
| lambda | 12.66 M | 8.01 M | sums come from the pair pass; one walk left |
| correction | 15.44 M | 11.61 M | one walk for x and y; gradient bound on the lambda walk |
| other round work | 2.52 M | 2.52 M | |
| viscosity | 2.53 M | 2.53 M | |
| halo, flags, sleep, state | 4.90 M | 4.90 M | |
| **total** | **105.84 M** | **66.62 M** | **−37 %** |

All three parity scenes are still bit-identical, bounds included.

By pool size (`native_scaling.py`):

| pool | movable | baseline | now | per movable packet now | asleep tick |
|---|---|---|---|---|---|
| 4 × 4 | 16 | 24.5 M | 5.75 M | 359 k | 505 |
| 8 × 6 | 48 | 36.7 M | 14.9 M | 310 k | 505 |
| 12 × 8 | 96 | 53.9 M | 27.6 M | 288 k | 505 |
| 16 × 10 | 160 | 82.1 M | 48.1 M | 300 k | 505 |
| 20 × 12 | 240 | 105.8 M | 66.6 M | 278 k | 505 |

- At about 275 k per packet, a 12,640-packet pool awake costs about 3.5 G instructions per tick (5.6 G
  before). That is still about 50 to 100 times too slow for 60 ticks per second. Asleep, a tick costs
  505 instructions.
- **Where it goes now: calls.** One awake tick makes 1.5 M calls: 456 k `native_load`, 179 k
  `native_store`, and about 870 k AXIOM function calls, of which 300 k are the constants `wnCap`,
  `wnMaxNb` and `wnArrays`. Every call saves and restores x19 to x28 and the link register in a 4 KiB
  frame, and every intermediate goes through the stack. That is most of the 66 M, and it is the
  compiler's to fix (GPT's branch), not the solver's.
- **Tried and left out: each pair computed once.** W is symmetric and G antisymmetric, so the entry of j
  for i can be copied from i's entry for j. It halves the square roots (8.3 M to 4.5 M), but with
  today's code the extra loads, stores and reverse-index walk cost more: 77.6 M per tick against 66.6 M.
  Worth trying again once loads are inline and values stay in registers.

## Not done

- **The UI contract.** The buoyancy app (`ui/apps/buoyancy`) drives `core/physics/dddb/dynamic.axc` through
  `init_scene`, `physics`, `spawn_log`, `wake_scene`, the drag slots and `drag_velocity`. This port does
  not plug into it yet. That needs a log made of wood packets that can be dragged, and the app's pixel
  scale, and it should follow a decision on the speed above.
- **Speed.** The levers left are in the compiler: inline constants and small functions, inline
  `native_load`/`native_store`, keep values in registers, right-size frames, and an exact `isqrt` (a
  hardware square-root guess with integer correction). On the solver side, computing each pair once comes
  back after that.

## Runner decision and qemu instruction counts (W-0379; replaces the stale S-0021 probe)

Update 2026-12-23 (worker-deployds-1798025436726137, commit 41eecb59): the earlier probe result that
`qemu-aarch64` exits 1 on an axs1 binary was wrong for a fresh binary. A fresh
`compiler/examples/hello.axc` compiled with `/work/tools/bin/axs1` runs under
`qemu-aarch64 -one-insn-per-tb -d exec -D LOGFILE` with exit 0 and a 6025-line trace (an earlier `main() = 0` program gave 61 lines = 61 one-instruction blocks); the third
`PT_LOAD` at `0x10000000` (`MemSiz 0x50000000`) is not itself a fault (the earlier failure was a probe
binary with a shrunk BSS, MemSiz 0x1000000).

**Calibration of the trace line count (meets the W-0379 calibration condition).** A counted loop

```text
main =
  s = fold(0, 1..N, (a, i) -> a + i);
  >Out "ok\n"
```

was compiled with `axs1` and run under `qemu-aarch64 -one-insn-per-tb -d exec -D LOG`. Measured trace
lines: N=0: 1886, N=1: 1938, N=2: 1990, N=100: 7086, N=1000: 53886. The expected line count is
`1886 + 52*N` (52 instructions per loop iteration), and the measured count equals the expected count
exactly for all five N. In the N=1000 trace the loop-body PCs (0x40135c and 0x40136c..0x40138c step 4) each occur exactly
1001 = N+1 times, confirming that each trace line is one executed instruction and the `pc` field is
`split('/')[1]` inside the bracket.

**Historical compiler refusal for a native.axc driver (closed in C-2044/C-2087; see the final runner
decision below).** `axcheck` accepts a concatenation of `native.axc`
with a `main` that calls `wnReset`, `wnWalls`, `wnBlock`, `wnFinish` and `wnTick` (exit 0), but
`axs1` refused to lower it to ARM64 before the op-62 lowering:

```text
app calls (native_*, device_*) are compiled for the WebAssembly target only (.wasm output)
```

(axs.axc error 30). So `native.axc` cannot yet be compiled by `axs1` for qemu-aarch64 at this commit;
the native_* ARM64 lowering (or an axs label map plus a checked driver) is required before per-tick
instruction counts and innermost-phase attribution can be produced under qemu. `solver.axc` also has
no `main`, and a checked driver must either import exports or be built with its own `main`; adding
`main` to `solver.axc` itself would collide with the `main` that `test_native.py` appends.

**Decision.** The four Python files (`test_native.py`, `verify.py`, `native_profile.py`,
`native_scaling.py`) stay for now: no ARM64 runner yet executes `native.axc` with exact per-tick
counts and innermost-phase attribution. Do not substitute elapsed time for instruction counts. The
next session on W-0379 should close the `native_*` ARM64 refusal (or record why it cannot), add the
checked native/solver drivers, and finish the per-tick phase attribution before replacing this
interim decision.

**Exact remaining refusals and lowering path (W-0379, session worker-deployds-1798027223911554, base
41eecb59; verified by running the commands below).**

- `native.axc` driver: `/work/tools/bin/axcheck` reports `no 'main' definition` on `native.axc`
  itself and exits 0 on `native.axc` plus a `main` calling `wnReset`/`wnWalls`/`wnBlock`/`wnFinish`/
  `wnTick`; `/work/tools/bin/axs1` on `native.axc` exits 1 with
  `core/physics/water/native.axc: line 14:1: app calls (native_*, device_*) are compiled for the
  WebAssembly target only (.wasm output)`. This is error 30 from the ELF path of `axs.axc` line 1937,
  which uses `[op(30, 0, 30) | o <- code, o.o == 62]` for every APP instruction; `emit()` has no op 62
  arm (only the .wasm path maps op 62 through `wcall`, `axs.axc` line 1526). Resolve maps app names at
  `axs.axc` line 651 (`appid`: 3 = `native_load` arity 1, 4 = `native_store` arity 2). To close it,
  place a fixed buffer in the unused BSS gap `0x14001000..0x20000000` (`native.axc` needs
  `wnWords() = 227393` words = 1.82 MiB), emit op 62 appid 3/4 inline with an unsigned bounds check
  against the buffer size and tagged AXIOM words (an integer v is stored as 2v; the Python
  `direct.py` profile uses untagged raw words, but the buffer is only read back through
  `native_load`, so the tagged round-trip is parity-exact), then rebuild a stage-2 `axs` by compiling
  the edited `axs.axc` with the existing `axs1` and check the two-stage fixed point.
- `solver.axc` driver: `/work/tools/bin/axcheck core/physics/water/solver.axc` exits 1 with
  `core/physics/water/solver.axc: no 'main' definition`, and `/work/tools/bin/axs1` on `solver.axc`
  exits 1 at `line 129:31: a function value here is not compiled yet (only directly in fold, until,
  scan, grow, scatter)` (the `i -> key[i as N]` function value passed to `sort`). So `solver.axc`
  cannot yet be compiled by `axs1` for ARM64 either, even with a driver; an `axiom-test` run needs
  that higher-order `sort` form lowered or a rewritten solver driver that avoids passing a function
  value. Do not add `main` to `native.axc` or `solver.axc`: `test_native.py` concatenates its own
  prelude and `main` onto both.

## ARM64 `native_load`/`native_store` lowering (C-2044)

The ELF refusal is closed in `core/native/self/axs.axc` `emit()`: appid 3 (`native_load`) and appid 4
(`native_store`) lower on the ARM64 path against a fixed zero-initialised word buffer at `0x14001000`
(262144 words = 2 MiB, inside the unused BSS gap between value-stack end `evalend()=0x14001000` and
heap start `0x20000000`). Words are untagged signed integers as in `direct.py`; the index is untagged
and bounds-checked unsigned against 262144 (out of range exits 1), and other appids still raise error 30.

Verified: `/work/tools/bin/axcheck core/native/self/axs.axc` rc 0; `axs1` compiles the edited
`axs.axc` to `/work/scratch/axs2`, and `axs2` compiles the same source to `/work/scratch/axs3`
(`cmp` identical, 893496 bytes: stage-3 fixed point). Under `qemu-aarch64`: `native_store(3,42)` then
`native_load(3)` passes `== 42` (exit 0) and fails `== 43` (exit 1); `native_load(0) == 0` passes;
`native_load(262144)` exits 1.

Closed after this section was written: the op-62 lowering above, the checked `native.axc` driver
(`core/physics/water/native_driver.axc`), the qemu per-tick counts and innermost-phase attribution,
the recorded `solver.axc` refusal in "Not done", and the final runner decision at the end of this file.

## Final runner decision (W-0379, C-2087)

**Decision.** `qemu-aarch64 -one-insn-per-tb -d exec -D LOG` is the calibrated runner for exact
instruction counts and per-phase attribution of the native water solver. The program under test is
the checked `core/physics/water/native_driver.axc` appended after `native.axc` (never add `main` to
`native.axc` itself: `test_native.py` concatenates its own prelude and `main`), compiled by `axs`
with a `--map=FILE` input line, which writes the ELF label map (`name address` in decimal, one line
per defined function). The four Python files (`test_native.py`, `verify.py`, `native_profile.py`,
`native_scaling.py`) **remain** for now: they are still the only bit-exact parity harness against
`solver.axc`, the deterministic verifier, and the large-scene profile; they are deleted only when
AXIOM does each job with tests run and passing (docs/NO_PYTHON.md, W-0103/W-0121/W-0122).

Rationale and limits of the decision: qemu single-step tracing is exact (calibration 1886 + 52*N
above) but its log is one line per executed instruction, so it is practical for small scenes: the
4 x 2 pool below (8 movable packets, K = 1, two ticks) writes 19,143,569 lines (17.7 s here). An awake
tick of the 20 x 12 pool runs ~66-77 million instructions (see Cost), about 1 GB of trace per tick,
so the default 20 x 12 profile stays on Unicorn (`native_profile.py`) until an in-program counter or
a trace filter exists.

**Label map in `axs`.** `core/native/self/axs.axc` accepts an optional `--map=FILE` input line before
the source path (read in `readopts` alongside the `--path=DIR` module roots;
options are input lines, not program arguments: `program_args` is native-only and the engine denies
it). `compile(bs, wasm, mk)` passes `mk` to `image`, and `elmap(c, ds, its, nb)` builds the same
`scatter` label table as `assemble` once (linear in the item count, computed only when `mk` is true)
and emits `word(c, df.name) ++ " " ++ address` for every function definition whose entry label
appears (`address = base() + codeoff() + 4 * tab[plab(df.entry)]`). Verified:
`/work/tools/bin/axcheck core/native/self/axs.axc` rc 0; `axs1` compiles the edited `axs.axc` to
`/work/scratch/axs2` (893,496 bytes); `axs2` fed `--map`, the source path and the output path as
input lines compiles the same source to `/work/scratch/axs3` and `cmp axs2 axs3` is identical
(stage-3 fixed point); the map has 491 lines for `axs.axc` and 187 lines for the driver program.

**Checked driver and end-to-end run.** `core/physics/water/native_driver.axc` defines `drvLine(t)` and
`main`: `wnReset(); wnWalls(4, 6); wnBlock(1, 0, 0, 4, 2); wnFinish(24, 2, 128, 400000);` then two
ticks `wnTick(1); drvLine(1); wnTick(1); drvLine(2);`, printing header fields awake, moved, pairs,
inval, ticks. Commands:

```text
cat core/physics/water/native.axc core/physics/water/native_driver.axc > /work/scratch/drv.axc
/work/tools/bin/axcheck /work/scratch/drv.axc                 # exit 0
printf '%s\n%s\n%s\n' '--map=/work/scratch/drv.map' '/work/scratch/drv.axc' \
  '/work/scratch/drv.elf' | qemu-aarch64 /work/scratch/axs2 # exit 0, 173,152 bytes
chmod +x /work/scratch/drv.elf && qemu-aarch64 /work/scratch/drv.elf
qemu-aarch64 -one-insn-per-tb -d exec -D /work/scratch/drv.log /work/scratch/drv.elf
```

Output (exit 0 in both runs):

```text
tick 1 awake 8 moved 287 pairs 96 inval 8 ticks 1
tick 2 awake 8 moved 243 pairs 103 inval 0 ticks 2
```

**Per-tick instruction counts and innermost-phase attribution.** The trace has 19,143,569 lines. It
is read with the same hook rule as `native_profile.py`: a line whose pc is a function entry from the
map pushes (`PHASES[name]`, or the caller's phase when the function has none, `prev_pc + 4`); frames
pop while pc equals the top return address; every line counts to the innermost phase on the stack.
Only the two `wnTick` calls are counted (the Python profiler also attaches its hook after scene
setup): 6,937,624 lines are inside the ticks and 12,205,945 are scene setup and driver glue, mostly
`wnFinish`'s `wnNewton` warm start (7,742,284) and runtime helpers below the first function label
(2,586,275). Tick 1 = 3,426,051 instructions, tick 2 = 3,511,573 instructions, split by phase:

| phase | tick 1 | tick 2 |
|---|---:|---:|
| pairs | 739881 | 784413 |
| correction | 479024 | 484469 |
| sleep + state | 451514 | 451526 |
| isqrt | 339779 | 354980 |
| setup (mass, warm start) | 265636 | 272060 |
| grid | 231286 | 231286 |
| halo + flags | 229010 | 233567 |
| lambda | 188293 | 190699 |
| lists | 173785 | 174638 |
| viscosity | 144538 | 149532 |
| round other | 129326 | 127966 |
| inertia | 52504 | 54962 |
| rigid | 834 | 834 |
| other | 641 | 641 |
| **total** | **3426051** | **3511573** |

**`solver.axc` driver.** Not compilable yet; the exact refusal is recorded in "Not done" above:
`/work/tools/bin/axcheck core/physics/water/solver.axc` exits 1 with `no 'main' definition`, and
`/work/tools/bin/axs1` exits 1 at `line 129:31: a function value here is not compiled yet (only
directly in fold, until, scan, grow, scatter)` (`i -> key[i as N]` passed to `sort`). Lowering that
function value or writing a checked driver that avoids it is the remaining solver work.

**Python files kept:** `core/physics/water/test_native.py`, `verify.py`, `native_profile.py`,
`native_scaling.py` (all four still present; `git ls-files core/physics/water/*.py` lists them).
