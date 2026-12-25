# W-0790 work-item draft

Source: `docs/notes/W-0005-discovery.md`, top-ranked candidate
("4) Water-solver density constraint kernel"). This is one bounded follow-up
item for objective O-0002. It does not repeat W-0005 discovery or take the
rest of W-0005.

## Proposed work item

- title: `Extract conservative particle density-constraint math into axiom.particle_constraints with exact tests`
- intent: Move the stateless, material-independent mathematics of the water
  solver's unilateral density constraint into a shared AXIOM module with
  checked public contracts, and prove it with independent AXIOM tests. Do not
  change the water scene, its state machine or its Python verification scripts.
- cost: 220
- depends: none (the discovery report in W-0005 is complete)
- objective: O-0002

### Acceptance conditions

1. New shared module `compiler/modules/axiom/particle_constraints.axc` exports
   the pure fixed-point mathematics listed below, with complete checked
   signatures (AGENTS.md rule 5), no phases, scene records, rendering types,
   hard-coded water masses, sleep/wake state or file I/O. Its public contract
   must state the integer scales and the unilateral (nonnegative cumulative
   multiplier) rule.
2. The exact test cases below are implemented in
   `compiler/tests/axiom/particle_constraints_test.axc` (written in AXIOM,
   expected values written independently in the test, not recomputed with the
   module's own helpers). The test file passes under
   `/work/tools/bin/axiom-test --timeout=180 compiler/tests/axiom/particle_constraints_test.axc`
   from `/work/axiom` with no `--root` flag. The module is imported by its
   pinned `axiom.particle_constraints#<interface hash>` declaration, exactly as
   `compiler/tests/axiom/structured_test.axc` does; obtain the pin without
   Python by running `/work/tools/bin/axcheck --path=compiler/modules` on a
   probe, which prints the corrected header. `.github/workflows/axiom-test.yml`
   already watches `compiler/modules/**` and `compiler/tests/axiom/**`, so no
   workflow or Python change is needed or allowed.
3. No existing shared core is duplicated: `compiler/modules/axiom/constraints.axc`
   (`axiom.constraints`, exact dense linear constrained projection) and
   `compiler/modules/axiom/sparse.axc` (`axiom.sparse`, weighted sparse graph
   apply/solve) remain unchanged and are cited in the module header as the
   related exact solvers; the new module owns only the local nonlinear particle
   density kernel. `axiom.sparse` already exports the exact nearest-rounded
   product quotient `rounded_product_quotient(a,b,d)` (ties away from zero,
   without constructing `a*b`), whose rounding rule is identical to `wsDiv`'s;
   the new module must reuse it (pinned import) for the `wsMove` displacement
   quotients instead of duplicating it, or state explicitly in its contract why
   a local helper is needed. `core/physics/water/solver.axc` is not edited in
   this item.

### Exact code locations to read and cite

All line numbers refer to the work-item base
`a29522dc52da95fdfb539e14cc1386b0d4732d77`.

- Source of the mathematics: `core/physics/water/solver.axc`
  - constants: `wsW0`/`wsD0` at lines 31-33 (`2097152`, `3356664`);
  - rounding/truncation: `wsDiv` at lines 42-44 (nearest, ties away from zero),
    `wsTrunc` at lines 118-120 (toward zero);
  - kernel and pair terms: `wsR`, `wsKer`, `wsPair` at lines 95-112;
  - density Newton multiplier: `wsLam` at lines 167-178;
  - shared-mobility scaling: `wsShare` at lines 183-186;
  - conservative pair move: `wsMove` at lines 191-198;
  - round-level nonnegative multiplier clamp: `wsRound` at lines 221-232.
- New shared implementation: `compiler/modules/axiom/particle_constraints.axc`
  (public module `axiom.particle_constraints`). Keep the exported functions
  flat-`Seq[I]`/integer in the style of the existing `axiom.*` modules.
  Suggested exact exports (implementer chooses the exact names; the semantics and expectations below
  are normative):
  - `kernel_weight(dx:I, dy:I) : I` (caller-independent cubic weight with
    radius 8192; `shr((8192-r)^3, 18)`, zero for `r >= 8192`);
  - `pair_terms(px:Seq[I], py:Seq[I], i:N, j:N) : Seq[I] !Range !Oob`
    returning `[w, gx, gy]` exactly as `wsPair` does, including the
    index-ordered coincidence tie-break and truncating gradient division;
  - `density_lambda(...) : Seq[I] !Range !Oob` implementing `wsLam`'s pure
    scalar calculation (`c`, `own`, weighted gradient square sum `den`,
    dominant packet and `trunc(c*2^36, den+1)`) from caller-supplied `psi`,
    pair terms and inverse masses; no scene fields;
  - `share_scale(dominators:Seq[I], lambdas:Seq[I], sentinel:N) : Seq[I] !Range !Oob`
    implementing `wsShare`: divide each lambda by the number of constraints
    naming its dominant packet, truncating toward zero; sentinel unchanged;
  - `conservative_move(...) : Seq[I] !Range !Oob` implementing `wsMove`'s
    pair exchange `[dx, dy]`, including the `2^30 * 2` fixed-point denominator
    and nearest rounding, so an equal inverse-mass pair gets equal and
    opposite displacement and a zero-mobility packet gets `[0,0]`;
  - `clamp_lambda(old:I, delta:I) : I` returning `max(0, old + delta)` for the
    unilateral cumulative pressure.
- New test: `compiler/tests/axiom/particle_constraints_test.axc`.
- Existing conventions: `compiler/tests/axiom/structured_test.axc` (pinned
  module + `axiom.test`), `docs/TESTING.md`, and
  `.github/workflows/axiom-test.yml`.
- Shared-core check (do not duplicate): `compiler/modules/axiom/constraints.axc`
  lines 43-72 (`constraint_gram_apply` 43-47, `constraint_multipliers` 51-56,
  `constraint_project` 62-72) and `compiler/modules/axiom/sparse.axc` lines
  17-106 (`rounded_product_quotient` 17-38, `sparse_graph_apply` 62-64,
  `sparse_graph_solve` 77-106). Neither provides a nonlinear local particle
  density constraint, so the new kernel complements them rather than replacing
  them; `rounded_product_quotient` is the one directly reusable helper.

### Exact test cases required

All tests use h = 8192 and the kernel's fixed integer scale; expected values
below are plain arithmetic, not calls into the new module.

1. **Kernel weight table** (`kernel_weight`):
   `kernel_weight(0,0)=2097152`;
   `kernel_weight(4096,0)=262144`;
   `kernel_weight(8128,0)=1`;
   `kernel_weight(8155,0)=0` (e=37 truncates the cube to zero);
   `kernel_weight(8191,0)=0`;
   `kernel_weight(8192,0)=0` (outside the open radius);
   `kernel_weight(6000,6000)=0` (`isqrt(72000000)=8485 >= 8192`);
   `kernel_weight(4096,4096)=52734` (r=5792 since `5792^2=33547264 <= 2^25 < 5793^2`,
   e=2400).
2. **Pair terms and antisymmetry** (`pair_terms`):
   `px=[4096,0], py=[0,0]`, i=0,j=1 returns `[262144,-12288,0]`; the same
   positions with i=1,j=0 must return `[262144,12288,0]` (exact opposite
   gradient). Coincident `px=[0,0], py=[0,0]`, i=0,j=1 returns
   `[2097152,49152,0]`; i=1,j=0 returns `[2097152,-49152,0]` (index tie-break
   along x). Non-axis `px=[4096,4096], py=[0,0]`, i=0,j=1 returns
   `[52734,-2982,-2982]` (r=5792, a=4218, `trunc(4218*4096,5792)=2982`). At
   `px=[8192,0]` returns `[0,0,0]`. The weight-zero/nonzero-gradient boundary
   `px=[8155,0]` returns `[0,-1,0]` (a=1, w=0); do not early-return when `w==0`.
3. **Density multiplier** (`density_lambda`): with one mobile self particle
   (inverse mass 1), one coincident neighbour (`dx=dy=0`, pair `[2097152,49152,0]`),
   neighbour inverse mass 1, `psi_neighbour=65`, and caller-supplied rest
   density `4194304`, assert `c=32768`, `own=49920^2=2492006400`,
   `sh[0]=49152^2=2415919104`, `den=4907925504`, dominant packet is self
   (since `2*own=4984012800 >= den`), and `lambda=458808` (from
   `trunc(32768*2^36, 4907925504+1)`, remainder `4328587208`). With no
   neighbour and rest density equal to W0, `c=0`, `den=0`, top stays self so
   `dom=i` (because `2*0 >= 0`), and `lambda=0`. With a negative `c`, lambda
   is negative and the cumulative value is clamped to 0 by `clamp_lambda`;
   assert `clamp_lambda(5,-8)=0` and `clamp_lambda(5,-2)=3` and
   `clamp_lambda(0,458808)=458808`. A zero-mobility self particle returns
   lambda 0 and the caller's sentinel dominant index `n`.
4. **Shared mobility** (`share_scale`): dominators `[0,0,2,4]` with
   lambdas `[12,12,8,5]` and sentinel 4 return `[6,6,8,5]`; negative values
   `[-7,-7]` with dominators `[0,0]` return `[-3,-3]` (truncation toward zero,
   not floor); an unshared dominant packet is unchanged.
5. **Conservative pair move** (`conservative_move`): for two mobile particles
   with inverse masses `[1,1]`, `psi=[64,64]`, positions `[0,4096]` (so the
   gradient on particle 0 toward particle 1 is `+12288`, pair weight 262144),
   and multipliers `[2^36,2^36]`, assert displacements `[-786432,+786432]`
   (equal and opposite, momentum conserved). With inverse masses `[0,1]` the
   displacement on particle 0 is 0 (`w=0`) and on particle 1 is `+786432`.
   With multipliers `[2,0]` and inverse masses `[1,1]`, `px=24576` on particle
   0 is below `2^30`, so nearest rounding to `2^31` gives displacement `[0,0]`
   (the threshold where the fixed-point move vanishes); document this as the
   exact rounding contract, matching `wsMove`.
6. **Checked signature and contract check**: the module has no side effects,
   no mutable state and no water phases; `axcheck` accepts it and the test file
   compiles/runs through `axiom-test`.

### Explicitly out of scope for this bounded item

`wsInertia` added-mass closure (lines 147-153 and its comment block 137-146),
`wsRigid` shape matching (lines 202-215), `wsNb` spatial neighbour grid (lines
124-135), `wsVisc` XSPH (lines 248-251), the sleep/wake state machine (lines
265-340, including constants `wsEps`/`wsWake`/`wsRest`, `wsAny`, `wsTick`,
`wsTickAwake` and `wsRun`), scene loading/output, and editing
`core/physics/water/solver.axc`, `verify.py`, `test_native.py`, `native.axc`
or any other foreign-language file. Those can be separate items under W-0005
after this kernel is correct and tested.

### Verification of this draft (performed at base a29522dc)

- Every source line range above was printed with `nl`/`sed -n` line reads from
  `core/physics/water/solver.axc`, `compiler/modules/axiom/constraints.axc`
  and `compiler/modules/axiom/sparse.axc`; the first and last line of each
  cited block are the definition start and the final body line.
- Every numeric expectation was recomputed independently with shell integer
  arithmetic (`$((...))`): kernel weights 2097152, 262144, 1, 0, 52734;
  `a` values 12288, 49152, 4218, 1; gradient truncations 12288 and 2982;
  `d0=3356664`, `c=32768`, `own=2492006400`, `sh=2415919104`,
  `den=4907925504`, `lambda=458808` with remainder `4328587208`; moves
  786432 and 0. All intermediate values (largest `c*2^36` = 2^51) fit in signed 64-bit integers.
- `/work/tools/bin/axiom-test --timeout=180 compiler/tests/axiom/structured_test.axc`
  printed `PASS ... (8 checks)` from `/work/axiom` with no `--root` flag,
  confirming the stated test invocation style.
