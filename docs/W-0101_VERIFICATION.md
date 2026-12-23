# Exact root2 and spatial test migration (W-0101)

This is a check-to-replacement map, not a deletion approval. Existing fixtures
listed as partial cover only the named assertions; the legacy checks and their
callers stay until the missing checks have replacements and CI passes.

| Legacy check | EXONOMS replacement or overlap | Still needed before removal |
|---|---|---|---|
| `core/exact/test_root2.py` | `core/exact/tests/native_arithmetic.axc` preserves fixed scalar boundary assertions. `core/exact/tests/native_root2.axc` adds signed wide-square certificates, seeded sign and floor/ceiling cases, the radical sweep and large inputs, exact products/norm, rotation recurrence and both pixel projections, and the generated Pell sweep below `2^61` with the binary64 disagreement count and quoted example. `root2_test_ediv_edges` and `root2_test_ediv_seeds` check the legacy Euclidean edge cross-product (`MIN`, `MIN+1`, `-high`, `-7`, `-1`, `0`, `1`, `7`, `high-1`, `high`) and 300 seeded division/modulo/ceil pairs on ARM64; `core/exact/tests/root2_faults/` checks `MIN % -1 == 0`, `MIN // -1` native fault (exit 3), and `// 0` / `% 0` faults (exit 1) on ARM64; `root2_faults/budget_refusal.axc` checks instruction-budget refusal with subsequent successful calls on the hosted interpreter (see below). | Binary64 rotation float comparisons (the new `root2_test_rot_float_bounds` checks both pixel projections stay within 1 of floor using rational `707107/1000000` sqrt2/2, not a binary64 oracle); the same Euclidean edge/seed division matrix and fault messages on x64 in optimized and reference modes (blocked: no `unicorn`/x64 runner; the direct emitters are Android-library or straight-line only; W-0066/W-0059); instruction-budget refusal on a native target (`bytecode_native.py` rejects the `budget(...)` closure as not native, so only the hosted interpreter run below exercises it here; the legacy per-call harness limit needs W-0066/W-0059 or a Unicorn-enabled host). |
| `core/physics/spatial/test_harddisk2d.py` | No matching hard-disk step fixture identified. `native_math.axc` checks two `pc_sweep` boundaries, not the composed `hd_step` contract. | Independent clamped-time swept-pair and wall oracle, including tangency, near miss, tunnelling, wall rejection, mixed seeded 64-particle scenes, whole-state publication/rollback, and exact momentum and energy for 1000 reciprocal impulses. |
| `core/physics/spatial/test_physical_motion2d.py` | `native_scene.axc` runs forward/reverse packed motion and checks aggregate mobility at 27/24/20 mm. | Unpacked and packed sequential swept-pair certification with bounds, actual moved counts and unchanged material arrays; begin/move/end protocol rejections and stationary sweep; independent packed diameter calculation, pressure-contract rejection without mutation, and nanometre compression boundaries. Preserve per-call instruction limits. |
| `core/physics/spatial/test_physical_scene2d.py` | `native_scene.axc` checks the packed populations at three resolutions, total volumes, positive mass and diameters, and recomputed pressure at reference volumes. This is not an independent EOS oracle. | Unpacked per-particle geometry and containment, water count, independent hydrostatics and mass, exact EOS at reference and two compressed volumes for every particle, cross-resolution mass invariance, initializer rejection and exact SI impulse ratios. |
| `core/physics/spatial/test_pressure2d.py` | `native_math.axc` checks selected wide-product and multiply/divide edges and two high-precision tangency boundaries. | Independent exact contact and sweep oracle over both ranges, additional wide-product and bounded multiply/divide cases, water/air equations including invalid input and material tags, and the monotonic compression series. |
| `core/physics/spatial/test_scale2d.py` | No matching 8192-particle scale/pressure fixture identified; physical scene mobility checks exercise different kernels. | Same 8192-particle scene and both eight-step sequences under the native budget, unique initial positions, swept geometry in actual update order, rejection rollback, fixed solids, movement accounting, and exact per-particle impulse ledger and conservation against an independent pair traversal. |
| `core/physics/spatial/test_spatial.py` | No matching `sp_*` fixture identified. | Independent counts and all 27 directional minima with deterministic distance/ID ties; coincident and cutoff/cell boundaries; all queries for the small and 320-particle scenes and sampled queries for 8192 particles; signed move/residual conservation, cache predicates and invalid IDs/coordinates/counts under the native budget. |

Spatial fixture paths above are relative to `core/physics/spatial/tests/`.

## Local root2 verification

The checked source is the concatenation of the production core and the new
fixture. The Pell check models rounding the integer multiplier and then its
product with the stored binary64 square root. It compares the integer on the
left exactly against that rounded product, as the legacy Python comparison does.

`core/exact/tests/native_root2.axc` also checks the legacy Euclidean division
formulas against an independent bit-at-a-time oracle (no `//` or `%` in the
oracle itself): remainder `a % abs(b)`, quotient `(a - remainder) // b`, and
ceiling `-((-a) // b)` for `b > 0`. `root2_test_ediv_edges` runs the complete
ordered cross-product of the ten legacy edge values (`MIN`, `MIN+1`, `-high`,
`-7`, `-1`, `0`, `1`, `7`, `high-1`, `high`) with nonzero divisors, and
`root2_test_ediv_seeds` runs 300 seeded pairs with `a` in `[-high, high]` and
nonzero `b` of magnitude up to `high` (deterministic draws, matching the legacy
oracle range). Each case compares the bytecode result of `a % b`,
`r2_div(a, b)` and, for `b > 0`, `r2_ceil(a, 0, b)`. For `a = MIN, b = -1` the
quotient would overflow the native int64, so the case asserts `MIN % -1 == 0`
and the separate fault fixture checks the quotient refusal.

The fault fixtures in `core/exact/tests/root2_faults/` are each concatenated
after `core/exact/root2.axc`, compiled the same way, and then run:

| Fixture | Program | ARM64 bytecode exit | stderr/out |
|---|---|---|---|
| `div0.axc` | `r2_div(1,0)` | 1 | `axiom: failure (an AXIOM failure was raised)` |
| `mod0.axc` | `1%0` | 1 | `axiom: failure (an AXIOM failure was raised)` |
| `min_mod_neg1.axc` | `MIN % -1` | 0 | prints `0` |
| `min_div_neg1.axc` | `MIN // -1` | 3 | `axiom: the exact result is beyond this native realization (int64, native stack)` |

With `axcheck` and `qemu-aarch64` on PATH, from the repository root:

```sh
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
{
  cat core/exact/root2.axc core/exact/tests/native_root2.axc
  printf '\nmain = >Out enc(Dec, native_test())\n'
} > "$work/root2.axc"
axcheck "$work/root2.axc" &&
  python3 compiler/axc.py "$work/root2.axc" -o "$work/root2.axiom" &&
  python3 core/native/arm64/bytecode_native.py "$work/root2.axiom" -o "$work/root2.elf" &&
  chmod +x "$work/root2.elf" &&
  result=$(qemu-aarch64 "$work/root2.elf") && test "$result" = 0
```

Observed on 2026-12-23 on commit 9b5b6443995aa7bcb7a08722eb56219e9c9a806d:
`axcheck` exit 0 (two unrelated `even(n)` warnings from the composed fixture),
`compiler/axc.py` exit 0, `bytecode_native.py` exit 0, and `qemu-aarch64`
printed `0` and exited 0 (about 20 s total). The four fault fixtures compiled
with `compiler/axc.py` and produced the exit codes and messages in the table.
The same recipe was re-run after widening the seeded divisor range to the full
signed 63-bit range (`[-high, high]`): `axcheck` exit 0, `compiler/axc.py`
exit 0, `bytecode_native.py` exit 0, and `qemu-aarch64` printed `0` and exited
0. As a sensitivity check, a scratch copy with `root2_test_ediv_case` forced
to report a mismatch made `native_test()` return `8`, so the division edge
and seed assertions are live.

### Hosted interpreter run (x86-64)

`axiom_adapter/axiom-host` is the hosted engine that counts steps and enforces
`budget(...)`. The prebuilt `bin/linux-x86_64/axiom-host` rejects bytecode from
this compiler (`F_PROGRAM_FORMAT` at instruction 16), so build the host from
source (`make -C axiom_adapter axiom-host AX_TLS=none -j4`, about 8 s; these
console programs need no OpenSSL). Each composed source was then compiled with
`python3 compiler/axc.py` and run as `./axiom_adapter/axiom-host file.axiom`:

| Program | Hosted exit | Output |
|---|---|---|
| composed `native_root2.axc` fixture | 0 | `0` |
| `div0.axc` | 1 | `{"status":"failed","issue":"!Div0","instruction":0,"function":1,"at":3}` |
| `mod0.axc` | 1 | `{"status":"failed","issue":"!Div0","instruction":0,"function":0,"at":9}` |
| `min_mod_neg1.axc` | 0 | `0` |
| `min_div_neg1.axc` | 0 | `9223372036854775808` |
| `budget_refusal.axc` | 0 | `0` |

The hosted engine realizes integers exactly (big integers), so `MIN // -1`
returns the exact `2^63` there instead of the native int64 refusal; the native
refusal is the ARM64 row above. `budget_refusal.axc` composes after
`core/exact/root2.axc` like the other fault fixtures. It asserts that
`budget({steps: 10}, () -> r2_floor_root2(100))` raises `!Budget`, that the
same call succeeds with `{steps: 1000000}` returning `141`, and that
`r2_div(7,3)==2`, `r2_div(-7,3)==-3`, `r2_floor_root2(2)==2` and
`r2_ceil(7,0,3)==3` then succeed on the same machine; its output is 0 when all
hold and 1/2/4/8/16 locate the failed check. Scratch mutations of the two
budgets returned `1` (no refusal at `10^6` steps) and `2` (the wide call
refused at 10 steps), so both branches are live. `bytecode_native.py` refuses
the composed budget program with exit 2, `bytecode-arm64: main: not native
(calls interpreted function 1 at 0)`: the native realizations do not compile
`budget(...)`. This is hosted x86-64 execution, not the native x64 emitter in
optimized and reference modes, so the x64 part of the first acceptance
condition remains open.

This uses the existing bootstrap to execute native ARM64 instructions; it does
not demonstrate Python-free infrastructure or Android/x64 runtime parity. The
current axs1 rejects `4611686018427387904` in the production core (line 38,
integer literal beyond 63 bits), even with a trivial rational-only caller. Do
not rewrite the source under test to work around this limit.

Not verifiable in this worker image (none of these is claimed as passing):

- x64 parity and the optimized/reference matrix: `core/native/x64/test_parity.py`
  and `tools/unicorn_run.py` require the `unicorn` module, which is absent.
  `core/native/android/direct.py` (the scalar/engine direct codegen behind the
  legacy per-case calls) emits an Android shared library, and
  `core/native/arm64/direct.py` is the straight-line bootstrap emitter that
  refuses multi-function programs (`direct-arm64: only one straight-line entry
  function supported`, exit 2), so neither can run the composed root2 fixture
  or the fault programs here. Native x64 execution remains W-0066/W-0059.
- Instruction-budget refusal on a native target:
  `core/native/arm64/bytecode_native.py` refuses a program that calls a
  `budget(...)` closure (`bytecode-arm64: main: not native (calls interpreted
  function 1 at 0)`, exit 2). The hosted interpreter run below checks the
  refusal and the subsequent successful calls on the same x86-64 hosted
  machine; the legacy `harness.direct` per-call instruction limit stays
  W-0066/W-0059 or a Unicorn-enabled host.

## Cutover gates

- Migrate the root2 caller in `quantum-app.yml` without dropping the separate
  `test_qsim.py`, app checks, and Android preview checks.
- Retarget `aam-spatial.yml`, `aam-pressure-2d.yml`, and
  `aam-pressure-scale-recheck.yml` to their replacement assertions. Add
  pull-request coverage for the verification jobs currently restricted to named
  branches. Track the kernels, fixtures, and native test tools in the filters;
  remove the obsolete `.py` triggers. Keep unrelated packaging checks separate.
- Require passing CI for the mapped replacements before deleting any legacy
  file. Record the resulting PR in `NO_PYTHON.md`.


## W-0392 session re-verification (2026-12-23, C-1716)

The restored C-1695 checkpoint failed on ARM64: composing core/exact/root2.axc + core/exact/tests/native_root2.axc and running it exited 3 at edge cross-product pair (a=MIN, b=-high). The fixture oracle computed `m=0-a-1` for negative a, and `0-a` overflows int64 when a is MIN. The oracle now uses `m=0-(a+1)` (also |a|-1, with no overflowing intermediate). After this fix, on the base tree of commit 9b5b644 with the documented bootstrap (`axcheck`, `python3 compiler/axc.py`, `python3 core/native/arm64/bytecode_native.py`, `chmod +x`, `qemu-aarch64`):

- composed root2 fixture: axcheck exit 0 (three unrelated `even(n)` warnings), axc.py exit 0, bytecode_native exit 0, qemu-aarch64 printed 0, exit 0.
- `root2_faults/div0.axc`: exit 1, `axiom: failure (an AXIOM failure was raised)`.
- `root2_faults/mod0.axc`: exit 1, same failure.
- `root2_faults/min_mod_neg1.axc`: exit 0, prints 0.
- `root2_faults/min_div_neg1.axc`: exit 3, `axiom: the exact result is beyond this native realization (int64, native stack)`.

x64 native check (new this session): the host is x86-64, so the x64 emitter output was executed directly on the CPU with a scratch C `mmap`/trampoline runner outside the repository (no repo files were added for it). `direct.ScalarCompiler` plus `core/native/x64/emit.py` (`memory_capabilities(c, 64)`) compiled `core/exact/root2.axc` plus `test_mod(n:I,d:I) = n%d` in both `OPTIMIZE=False` (reference) and `OPTIMIZE=True` (optimized), and the emitted machine code ran natively for the 10x10 edge cross-product with nonzero divisors and 300 deterministic `random.Random(127)` full signed-63-bit pairs (390 pairs): every `test_mod`, `r2_div` and positive-divisor `r2_ceil` result matched the Euclidean/floor/ceil oracle in both modes, `r2_div(MIN, -1)` faulted, `test_mod(MIN, -1)` returned 0 without a fault, and `r2_div(1, 0)` and `test_mod(1, 0)` faulted. Note that the AXIOM self-oracle fixture `native_root2.axc` itself uses record states (`{q:0,r:0}`) in fold, and `direct.ScalarCompiler` rejects record expressions (`unsupported native expression rec`), so the fixture was compiled for ARM64 only; on x64 the arithmetic functions of `root2.axc` were checked against the same oracle in Python, as the legacy test does.

Still not verifiable in this image after C-1716: ARM64 `direct.py` reference/optimized output (needs Unicorn in `tools/unicorn_run.py`, and raw emitted code is not an ELF; lifted in the C-1740 section below with a scratch ELF wrapper under `qemu-aarch64`), native instruction-budget enforcement (`bytecode_native` refuses budget closures as not native, exit 2; x64 ScalarCompiler is the scalar profile and the budget fixture is checked on the hosted interpreter built from `axiom_adapter`), and the legacy `direct.py` native fault messages.


## W-0392 ARM64 reference/optimized check without Unicorn (2026-12-23, C-1740)

The ARM64 reference (`OPTIMIZE=False`) and optimized (`OPTIMIZE=True`) scalar
lowerings were executed on this x86-64 host without Unicorn: a scratch script
outside the repository (`/work/r2test/arm64run.py`, not committed, readability
helper only and not implementation code) compiles `core/exact/root2.axc` plus
`core/exact/tests/native_arithmetic.axc` and the UI stubs with
`direct.ScalarCompiler` and `direct.A64`, appends a small A64 harness and
read-only tables, and wraps the emitted words in a static AArch64 ELF (RX code
at `0x400000`, zeroed RW stack at `0x800000`, `exit_group`/`write` syscalls, a
`native_fault` stub) that `qemu-aarch64` runs directly. Because `A64` label
coordinates are page-relative, placing the words at a page-aligned base keeps
every `adrp` and branch valid.

In both modes (`python3 /work/r2test/arm64run.py`):

- `axiom:native_test` returned 0: every assertion of `native_arithmetic.axc`
  passed.
- Over the same 390 pairs as the legacy test (10x10 edge cross-product with
  nonzero divisors plus 300 `random.Random(127)` pairs with `a` in
  `[-high, high]` and nonzero `b` up to `high`), `r2_div`, `test_mod` and
  positive-divisor `r2_ceil(a, 0, b)` matched the Python exact oracle
  (`r = a % abs(b)`, `q = (a - r) // b`, `ceil = -((-a) // b)`); the table
  includes `test_mod(MIN, -1) == 0`.
- `r2_div(MIN, -1)`, `r2_div(1, 0)` and `test_mod(1, 0)` each branched to
  `native_fault`: exit 3 with `AXIOM native fault` on stderr, in both modes.

Together with the x64 native run recorded in C-1716, the 10x10 edge
cross-product and 300 seeded division/modulo/ceil cases have now been run in
all four scalar configurations (ARM64/x64 in reference and optimized modes).
Remaining gaps: native instruction-budget refusal (`bytecode_native` refuses
`budget(...)` closures with exit 2 and the scalar emitters have no instruction
counter; `budget_refusal.axc` is checked on the hosted interpreter only), and
having the qemu ELF `native_fault` stub print the emitted fault-tag text
instead of the wrapper's fixed message.


## W-0392 native instruction-budget refusal and recovery on x86-64 scalar output (2026-12-23, C-1764)

The restored C-1740 tree was re-checked first with the documented bootstrap
(`axcheck`, `python3 compiler/axc.py`, `python3 core/native/arm64/bytecode_native.py`,
`chmod +x`, `qemu-aarch64`) and gave the same results as recorded above: the
composed `core/exact/root2.axc` + `core/exact/tests/native_root2.axc` fixture
exits 0 and prints 0; `root2_faults/div0.axc` and `mod0.axc` exit 1 with
`axiom: failure (an AXIOM failure was raised)`; `min_mod_neg1.axc` exits 0 and
prints 0; `min_div_neg1.axc` exits 3 with `axiom: the exact result is beyond
this native realization (int64, native stack)`.

Instruction-budget refusal: the legacy `core/exact/test_root2.py` enforces its
instruction budget as a per-call harness step limit (`limit=1` refuses
`r2_floor_root2(100)`, then `r2_div(7, 3) == 2` and
`r2_floor(12345, 0, 7, limit=100) == 1763` succeed on the same machine). The
same harness check was run on native x86-64 machine code emitted by
`direct.ScalarCompiler` + `core/native/x64/emit.py` for `core/exact/root2.axc`
plus `core/exact/tests/native_arithmetic.axc` in both lowerings. A scratch
runner outside the repository (`/work/r2test/x64budget.c` and `x64call.S`, not
committed) maps the code at `0x10000000`, state/buffer at `0x20000000` /
`0x30000000`, a fault stub at `0x40000000` that reads the emitted fault message
pointer in `rdx`, and sets the trap flag (`EFLAGS` bit 8) in the call
trampoline; its `SIGTRAP` handler counts traps whose `RIP` lies inside the
emitted code range, refuses the call by `siglongjmp` when the count reaches the
limit, and clears the trap flag once execution returns outside the emitted
code. Results, identical in `OPTIMIZE=False` (reference) and `OPTIMIZE=True`
(optimized):

- `r2_floor_root2(100) == 141` in 48071 (reference) and 34045 (optimized)
  native instructions; `r2_div(7, 3) == 2` in 20 (reference) and 17
  (optimized) instructions.
- `r2_floor_root2(100)` is refused (`budget exhausted`) at `limit=1` and at
  `limit=N-1` (one instruction short of the measured N), in both modes.
- The same process then completes independent calls: `r2_div(7, 3) == 2`,
  `r2_floor(12345, 0, 7)` at `limit=100` -> 1763 (35 reference, 22 optimized
  instructions), `r2_floor_root2(100)` at `limit=N+10` -> 141, and
  `r2_ceil(7, 0, 3) == 3`.
- After a fault the same machine still works: `r2_div(MIN, -1)` faults with
  the emitted message `AXIOM native fault 94 (x64 emit.py line 694, in AXIOM
  function r2_div)` (81 in optimized); `test_mod(MIN, -1)` returns 0 without a
  fault; `r2_div(1, 0)` and `test_mod(1, 0)` fault (`fault 93` / `fault 118`
  at `emit.py` line 680 in reference, `fault 80` / `fault 101` in optimized);
  a later `r2_div(7, 3)` still returns 2.

The language-level `budget({steps: N}, ...)` closure has no native lowering:
`direct.ScalarCompiler` refuses `core/exact/tests/root2_faults/budget_refusal.axc`
with `ValueError: unsupported native capability budget` in both lowerings, and
`core/native/arm64/bytecode_native.py` still exits 2 with
`bytecode-arm64: main: not native (calls interpreted function 1 at 0)`. The
AXIOM fixture `budget_refusal.axc` therefore remains verified on the hosted
interpreter (C-1666), while the legacy harness step limit (`limit=`) is now
shown natively on x86-64 in reference and optimized modes. Not shown here: the
ARM64 harness step limit (this image has no step-counting `qemu-aarch64` plugin
and the emitted ARM64 code has no instruction counter), and the ARM64 qemu ELF
`native_fault` stub still prints its fixed message rather than the emitted
fault-tag text (the x64 runner reads the emitted text above).
