# W-0005 recovery review (W-0014)

**Decision: split.** The original discovery item remains blocked until both
investigations below are verified. Then reopen it to reconcile the findings
with PR #15 and active work, complete the inventory and ranking, and record
which candidates should advance to implementation. This review changes no
engine or EAM code.

## What blocked, and what survived

The recorded blocker is three worker sessions ending without a result, not a
finding that game-engine reuse is infeasible. C-0063 explicitly reported
provider credits unavailable. C-0064 and C-0065 recorded inventory and report
work as unfinished; C-0068, C-0070 and C-0072 retained artifacts but still
listed candidate verification or follow-on scoping as outstanding. The
supplied records do not establish why the later sessions stopped.

The supplied `review-patch-from` identifies C-0072. `git apply --stat` and
`git apply --check` showed a cleanly applicable 59-line addition to
`docs/notes/W-0005-discovery.md`, with no implementation, fixtures or measured
comparison. Keep the patch as provenance, not as the accepted discovery
report. Spot-checks against the supplied snapshot (`a29522d`):

- The [polynomial](../../compiler/modules/axiom/polynomial.axc),
  [recurrence](../../compiler/modules/axiom/recurrence.axc) and
  [transform](../../compiler/modules/axiom/transforms.axc) exports exist, as do
  their [polynomial/recurrence](../../core/exact/tests/polynomial_sum.axc) and
  [transform](../../core/exact/tests/transforms.axc) fixtures. The former
  compares bounded folds and separately checks a billion-step affine case
  against a literal expected value; it does not run a billion-step fold.
  `polynomial_sum` uses Newton differences, while `polynomial_matrix_vector`
  contracts shared moments before Horner evaluation. Neither the patch nor a
  search of `games` and `compiler/modules/axiom/game` identified an engine
  consumer of these three modules. They establish shared capabilities, not
  evidence of a game-to-core migration.
- The top-ranked water method is real, but the
  [prototype README](../../core/physics/water/README.md) and
  [coordination handoff](../../AGENT_COORDINATION.md)
  describe a separate reduced 2D buoyancy experiment, not the shipped game's
  solver. The [native port notes](../../core/physics/water/NATIVE.md) report
  historical per-tick parity but explicitly say the UI is not connected. The
  patch also overlooks [`axiom.constraints`](../../docs/EAM_CONSTRAINTS.md):
  it solves an exact rational, weighted linear equality projection and is a
  small-system reference, not a drop-in replacement for iterative, rounded,
  unilateral particle pressure. No extraction priority follows from those
  sources alone. The historical water and exact-core suites were not rerun.
- Live PR #15, other active PRs and issue activity were not available in this
  offline snapshot. The local coordination file and supplied work board are
  not substitutes. In particular, W-0013 (3D rotations) was awaiting
  verification; neither split task claims that API or changes a rotation
  representation. Confirm upstream overlap before selecting a migration.

## Two independently testable investigations

Both start from the [actual game](../GAME_ENGINE.md). They share neither a new
API nor a code dependency, and can earn acceptance with a measured decision
not to migrate. The first is a narrow reuse opportunity with a concrete
lowering obstacle; the second investigates broader geometric reuse with a
higher precision and shader compatibility risk. Neither ranking implies a
measured speedup.

### 1. Qualify reuse of exact integer roots in game code

[`axiom.game.math.sqrt_floor`](../../compiler/modules/axiom/game/math.axc#L21)
returns the exact floor root **after saturation** to `[0, 2^60−1]`; its current
implementation tries 30 root bits. It is used by
[Procrastinate](../../games/procrastinate/procrastinate.axc) for distances and
raster spans and by [the renderer](../../compiler/modules/axiom/game/render.axc)
for lengths. The [registered `isqrt(N):N`](../../registry/registry.json)
has no such saturation. A direct replacement would lose the signed and
large-input contract and is not supported by the observed browser toolchain.

**Acceptance:** Produce a checked EXONOMS fixture and a same-target comparison
of the current function against one portable exact alternative, on the
browser WebAssembly path. Test negatives, 0, adjacent values around perfect
squares, and both sides of the upper clamp against an independent floor-root
inequality using the clamped input. Include representative squared-distance
and disc-span batches and report runtime, work and memory (or a stated,
reproducible proxy) on identical inputs. Record `isqrt` lowering status
separately and recommend keep or adopt; no compiler changes or game rewiring
in this item.

### 2. Qualify reuse of the renderer's segment–box predicate

[`gsep`/`gblock`](../../compiler/modules/axiom/game/render.axc#L1072) implement
six separating-axis tests for the box-local shadow segment. The caller
passes doubled half-extents; the midpoint is doubled and the nominal doubled
half-vector is scaled by 39/40 and quantized as `v*39//40` separately on each axis.
Before rounding, that scale trims `1/80` at each end, not `1/40` as the comment
says. For example, for the axis-aligned segment starting at `(0,0,0)` with
`v=(80,0,0)` and unit half-extents, the source tests `[1,79]` on x (touches),
whereas trimming `1/40` per end gives `[2,78]` (misses). This is a source
calculation, not an executed shader test. Quantization, signed division and
shader bounds matter; neither an exact segment predicate nor the renderer's
other, rounded `slab` helpers are presumed equivalent to the shadow policy.
The scoped search of shared modules and `core/physics` did not identify a
reusable segment–AABB export; the latter's
[spatial search](../../core/physics/spatial/spatial.axc) handles radius queries,
not segment clipping. Keep shadow trim and box transforms out of a proposed
shared contract.

**Acceptance:** Supply a checked EXONOMS fixture and an independent exact slab
oracle for a closed segment against an axis-aligned box. Cover parallel axes,
zero-length segments, tangencies, reversed directions and boundary cases;
compare with the existing quantized predicate on representative shadow inputs
and explicitly record rounding/trim disagreements and 32-bit realization
bounds. Report same-workload runtime, work and memory (or a stated proxy) for
those predicates on a common available native target, identifying shader
checks not run. Recommend whether to pursue a reusable primitive; no changes
to the shader or rounded-shape code in this item.

## Local checks for this review

- `git apply --check /work/in/review.patch` succeeded. Source checks above were
  against the worktree, not assertions that the retained patch's suggested
  migrations were tested.
- Bootstrapped `axcheck` and `axs1` during `timeout 90 sh
  games/procrastinate/build.sh`; the full build timed out without a game
  artifact. Separately, `axcheck` accepted `validate_test.axc` with an absolute
  `games/modules` path, then `axs1` built its WebAssembly with absolute
  `compiler/modules` and `games/modules` paths. `node web/wasm/run.mjs` ran
  that artifact: 10 cabin, 6 calendar, 12 outdoors and 2 words checks passed.
  The test runner invocation with a relative `--path=games/modules` reported
  checker refusal; the direct absolute-path check is the passing baseline,
  not a claim of runner, full game or GPU validation.
- The minimal probe `f(n:N) : N = isqrt(n)` with
  `main = >Out enc(Dec, f(9))` passed `axcheck` but failed `axs1` WebAssembly
  generation with `line 1:14: unknown definition`. That is a concrete target
  limitation in this snapshot, not the cause of the historical worker stops.
