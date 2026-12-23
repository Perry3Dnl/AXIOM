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

## Exact instruction counting and the qemu runner (S-0021, W-0289)

`qemu-aarch64` 8.2.2 counts every executed ARM64 instruction exactly with
`-one-insn-per-tb -d exec -D FILE`: one trace line per instruction, guest PC in field 4 of the
`[cs_base/pc/size/flags]` bracket, and `-d in_asm` shows one single-instruction block per distinct
PC. This supersedes the 2026-12-22 probe: its empty trace and exit 1 were a non-executable output
file (`chmod +x OUT`, S-0065), and the 0x20000000 heap fault came only from a probe binary whose
BSS `MemSiz` had been shrunk; a fresh `axs1` output of `hello.axc` has BSS `MemSiz 0x50000000` and
runs (prints `Hello, World!`, exit 0, 6025 trace lines).

- **Calibration.** `loop(n:N) = fold(0, 0..n, (s, i) -> s + i * 3 + 1)` with
  `main = >Out enc(Dec, loop(N) % 10)` (fixed one-digit output) built by `axs1` gives exact trace
  totals 6261 (N=50), 10111 (N=100), 17811 (N=200): both differences are 77 instructions per
  iteration (`L100-L50 = 50*77`, `L200-L100 = 100*77`), and the per-PC count difference between
  N=100 and N=200 is 100 times each PC's per-iteration multiplicity and sums to 77. `-d in_asm`
  has 913 blocks, all one instruction, 913 distinct PCs.
- **native.axc runner.** `axs1` still refuses `native.axc` for an ELF target (app calls
  `native_load`/`native_store` become error 30 at `core/native/self/axs.axc:1937`), so build the
  image with the existing `core/native/android/direct.py` scalar backend and the checked driver
  `native_main.axc`: source = `native.axc` + `native_main.axc` + the UI stubs
  (`ui_init()=0`, `ui_frame()=0`, `ui_touch(x:I, y:I)=0`), `backend.BUFFER_WORDS = 400000` (the
  CLI `--buffer-words` caps at 196608), then `elf(c)`. The image is `ET_DYN` with
  position-independent code (`TEXT` 0x4000, `DATA` 0x20000); patch ELF header `e_entry` (offset
  24, little-endian u64) to `labels['axiom:main']`, replace main's final `ret` (`0xd65f03c0`)
  with `mov x8,#93` (`0xd2800ba8`) + `svc #0` (`0xd4000001`) (its second word overwrites the
  first word of the next function; keep that function unused), `chmod +x`, then run
  `qemu-aarch64 -one-insn-per-tb -d exec -D trace wn.elf`. `main` returns a state checksum in
  `x0`, so the exit status checks the result (verified: exit 214 on the 3 x 2 scene, 3 ticks,
  k = 2).
- **Per-tick counts and innermost-phase attribution.** Map each trace PC to the image base
  (`first_pc - labels['axiom:main']`), decode `bl` words (`word & 0xfc000000 == 0x94000000` sets
  `x30 = pc + 4`) and replay the `native_profile.profile` rule (push phase function entries with
  the current `x30`, pop when the PC reaches the saved return address); a trace line at
  `labels['axiom:wnTick']` starts a tick. Verified on the 3 x 2 scene, 3 ticks, k = 2: 3,131,596
  trace lines, setup 1,054,916 lines (mostly `isqrt` inside `wnFinish`), tick totals 691525 /
  692816 / 692175 with per-phase counts (grid 53688 each, pairs 165164/165470/165461, isqrt
  65347/66079/66054, correction 114653/114982/114774, halo + flags 33927 each). A cross-run
  against Unicorn (`test_direct.Machine` / `native_profile.profile`) is still open: the worker
  image has no `unicorn` module.
- **solver.axc.** `solver_main.axc` is the checked driver: `axcheck` accepts `solver.axc` +
  `solver_main.axc`, but `axs1` refuses `solver.axc` with
  `line 129:31: a function value here is not compiled yet (only directly in fold, until, scan, grow, scatter)`
  at `sort(i -> key[i as N], 0..n - 1)` in `wsPairs`, so the solver still needs a function value
  in `sort` before `axs1`/`axiom-test` can run it.

Decision: `qemu-aarch64 -one-insn-per-tb -d exec` is the exact instruction counter, and the
`direct.py` image with the `e_entry`/exit patch is the current qemu runner for `native.axc` until
`axs1` lowers `native_load`/`native_store` for ELF or emits a label map. The four Python files
(`test_native.py`, `verify.py`, `native_profile.py`, `native_scaling.py`) stay until this
runner's counts are cross-checked against Unicorn and solver parity evidence exists.
