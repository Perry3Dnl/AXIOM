# Adaptive matter — physical pressure transfer

Owner-directed replacement. The phone scene starts with one water and one air
region in a 2m × 3m box with a fixed 1m extrusion. It uses no individual molecule
records, accuracy slider, artificial force multiplier or old particle solver.
Both fluids share the hard maximum of **15,000 active droplets**.

## Implemented physical step

`adaptive_acoustics2d.axc` implements **linear, small-disturbance acoustics** about
the existing analytical hydrostatic reference. Each region carries reference
geometry, conserved mass, two momentum components and a volume perturbation.
Water uses the existing 2.2GPa bulk modulus. Air uses the local hydrostatic
pressure as its isothermal bulk modulus. These are physical material laws;
reference-density and hydrostatic initialization retain their existing midpoint
and first-order approximations.

The equations represented are `rho du/dt = -grad(p)` and
`dp/dt = -K div(u)`. For a region, `p = -K dV/V0`. Each timestep:

1. Validate the represented state and cache each region's pressure once.
2. Discover shared faces by pruning the existing subdivision trees, including
   partially overlapping faces between coarse and fine neighbors.
3. Evaluate one pressure traction per face. At water/air boundaries, solve the
   frozen linear acoustic interface with both materials' impedances and normal
   velocities. Apply equal/opposite impulses to the two neighbors. Book the
   opposite of every wall impulse to the container.
4. Calculate trial velocities, then one shared volume flux per face. Add that
   volume to one region and subtract it from the other.
5. Validate every trial state before committing momenta, compression volumes,
   container impulses or simulation time. A rejected step can alter scratch and
   variation diagnostics but leaves that physical state unchanged.
6. Refine resolvable pressure/velocity variation within the count and scheduling
   budgets. Recombine exact compatible states immediately; recombine quiet
   near-uniform states only under the precision and timing contract below.

Symplectic Euler advances momentum before compression. The timestep bound is
`min(region side)/(4 × upper acoustic speed)`, also limited to 1,000us. The
acoustic speed bound is derived from `K V0/m` with exact integer ceiling of its
square root. The bound changes numerical scheduling, not material properties.

Mass and represented total volume survive split/merge exactly. Face exchanges
preserve momentum and total compression volume exactly on the represented
integer lattice. Momentum of the closed matter-plus-container system remains
constant; an imposed touch impulse is tracked in a separate external account.

## Representation and resource contract

Coordinates: micrometres. Reference/perturbation volumes: nL. Mass: ng. Momentum:
fN·s. Pressure perturbations: mPa. Velocity used for face flux: micrometres/s.
Conversions truncate toward zero; each rounded face exchange is shared by its
two neighbors. Exact extensive conservation does **not** imply zero numerical
phase error, energy error or sub-lattice residual recovery.

This native realization rejects pressure perturbations beyond ±100,000Pa,
nonpositive absolute pressure, volume strain beyond 0.1%, trial velocities above
1m/s, unsupported arithmetic domains and timesteps below the 1us lattice.
These are explicit realization/model limits, not material clamps or language
number limits. Refinement that would exhaust the temporal lattice stays
unresolved. Scheduling allows eight splits per rendered frame.

There are at most 29,998 tree nodes with 18 words each and 16 metadata words.
A reusable 128-pair traversal stack adds 256 words: **540,236 allocated words,
4,321,888 bytes**. Released sibling slots are reused. The shared native app
allocation ceiling is 589,824 words; the allocation ceiling is not a droplet
count or a language numeric limit.

The older `ar_adapt` prescribed variation shape remains only a representation
test fixture. The phone now uses physical pressure/velocity variation. Touch
imposes a localized initial velocity increment of 1mm/s and books its impulse;
release does not clear the resulting wave. It is an initial-condition probe,
not boat drag. Colors show material and pressure perturbation. Geometry shown
on screen is the reference partition, not a moving free surface. The dashboard
shows simulated time, timestep and failure status; one physical step is taken
per frame, so real-time playback is not claimed.

## Remaining physical scope

This completes a conservative pressure-transfer kernel. It is not a complete
nonlinear fluid simulator. Advective transport, moving/deforming boundaries,
free surfaces, acoustic interface reconstruction, physical viscosity, surface
tension, thermal evolution, energy-preserving remapping and rigid-boat coupling
remain to implement. The linear acoustic step has bounded measured energy error
in the checked example; no general energy-conservation or stability proof is
claimed. Hydrostatic balance is represented analytically; dynamic buoyancy due
to density perturbations is outside this acoustic model.

## Earlier executed verification (5,000-region configuration)

AXIOM assertions are registered in `tools/check/native-manifest.txt` and run as
emitted ARM64 instructions via `make -C tools/check native`. Coverage includes:

- Correct 111,112Pa bottom reference pressure, derived from the shared constants.
- 5,000 active-region limit after free-list reuse, split/merge conservation and
  restoration to two initial regions. Capacity filling revisits reused slots
  below the traversal cursor; a single increasing pass was insufficient.
- Exact reciprocal face impulse, six coarse/fine faces in a predetermined scene,
  hydrostatic equilibrium, wave evolution, container momentum balance, rejected
  timestep/state transactions and refusal of lossy recombination.
- Sixty actual phone callbacks including touch, motion and release, with five
  calls to the shared production physical update per test callback (300 physical
  updates). The previously failing interaction occurred at update 225.
- A 256-region homogeneous standing-wave fixture: 100Pa initial cosine pressure,
  rho=998kg/m³, K=2.2GPa, reflecting 2m box, 600us evolution, comparison against
  `p(x,t)=100 cos(pi x/2) cos(sqrt(K/rho) pi t/2)` with 5Pa tolerance.

Independent local experiments additionally compared all state components for
100 steps against an all-pairs face oracle on 50 regions/112 faces, checked 209
integer ceiling-square-root cases, and ran the acoustic AXIOM fixture with full
buffer parity on ARM64/x86-64 in both optimized and reference lowering modes.
The existing cross-architecture parity suite passed 588 calls, including native
`until` zero/exact/exhausted bounds, nested loops and ordered effects.

The standing-wave experiment measured pressure L2 error normalized by initial
amplitude of 1.2855% at 600us and maximum physical-energy deviation of 2.5469%
over those 60 steps. This is one homogeneous small-disturbance example, not a
performance result or validation of nonlinear water/air flow.

The Android AArch64 shared library compiles directly; its dynamic dependencies
are libandroid, liblog and libdl. Physical device execution and a newly signed APK
are not established by these local checks. Persistent signing remains governed
by `ui/apps/physical-scene/SIGNING.md`.

## Water/air transmission and quiet recombination

Build21's E1 was reproduced on the actual callback composition at frame225.
The mixed boundary previously used a central arithmetic pressure average and
then a trial velocity average. It now uses the linear acoustic interface state:

- `u* = (ZL uL + ZR uR + pL - pR)/(ZL + ZR)`
- `p* = (ZR pL + ZL pR + ZL ZR (uL-uR))/(ZL + ZR)`

Here the formula uses coherent SI units; the native implementation converts
mPa, micrometres/s and milli-Rayl explicitly. Both transmitted values use the
same frozen input state. Each material's `Z=sqrt(rho K)` is selected by exact
wide-product comparisons and rounded down to 0.001Rayl, then cached until a
split or merge changes the leaf. The rounded CFL speed is **not** substituted
into the force law. Impedances outside the native realization are rejected.
Same-material faces retain the existing symplectic central scheme. No physical
material constant, strain limit or positive-pressure check was relaxed.

The native interface fixture checks a 1000Pa stationary water disturbance
transmits below 1Pa into air, reciprocal impulses/volume flux, common-state
preservation and the contribution from relative normal velocity.

Recombination formerly required exact ratios, so rounding remnants could keep
quiet cells split indefinitely. It now certifies a parent representation whose
re-split differs from either child by at most **one nL** in compression and
**one micrometre/s** in each momentum-derived velocity. Pressure differences
must fit the corresponding represented pressure quantum, and recorded neighbor
variation must also be quiet. Only sibling regions with unchanged tiling,
material and original mass partition qualify. The sums of mass, volume,
compression volume and both momenta are preserved exactly. This is a declared
coarsening error at the existing state lattice; it is not exact preservation of
sub-lattice spatial variation or its kinetic/compression energy.

A qualifying pair stays quiet for one parent acoustic crossing time, measured
in **simulated time**. Any resolvable disturbance restarts this interval. A
crossing-time refinement cooldown plus one/two-quantum merge/refine hysteresis
prevents numerical chatter; a disturbance larger than four quanta bypasses the
cooldown. No age-only merge, velocity zeroing, force gain, artificial damping or
user accuracy control is introduced. Uniformly translating regions can combine
when their internal variation is sufficiently small.

The independent AXIOM quiet-region fixture evolves the real physical kernel
until recombination and verifies exact extensive balances. It also checks that
age cannot erase fast relative motion, strong disturbances refine again, and a
material/geometry mismatch cannot be merged. The dashboard's MERGES row counts
completed recombinations. Leaf acoustic speed and impedance reuse the existing
node slots10/17; a branch uses slot17 as its quiet-since timestamp. The cap was subsequently increased to 15,000; the same node layout and traversal stack are retained. Physical viscosity/thermalization and
nonlinear free-surface motion remain outside this acoustic model.

## 15,000-region build

Owner requested 15,000 combined active fluid droplets. Shared capacity, derived tree and traversal workspace offsets, native allocation ceiling, manifest and APK compilation are updated together. The capacity fixture now fills 15,000 leaves, refuses a further split and recombines to two roots with exact extensive balances. The dashboard reads ar_cap() directly. The new configuration requires native verification; earlier 5,000-region evidence does not establish its performance. Physical laws, timestep bounds and coarsening criteria are unchanged.

## Characteristic flux and recombination revision (verification pending)

The central same-material stencil can leave a grid-scale pressure/velocity mode invisible to face averaging. The replacement uses the same impedance-weighted frozen characteristic interface state at all faces, with reflecting-wall characteristic pressure. This is first-order upwind acoustic transport, not physical drag or viscosity; its numerical dissipation must be checked against the unchanged analytical standing-wave tolerance. Reciprocal impulses and volume exchanges remain exact on the represented lattice. The pressure and velocity jump indicators use each material's own impedance. Newly split leaves are not eligible for recursive refinement from inherited variation during the same update; their marks are restored after coarsening. Quiet sibling reconstruction is evaluated from their actual extensive state, not disqualified by an external face jump alone. The crossing-time guard, material/geometry checks and one-quantum reconstruction limits remain. A multi-region regression exercises alternating pressure evolution and actual reduction in active count with the production adaptation enabled. No forced age-only merge or physical constant change. The 15,000 cap is retained.

## Build 25 source and scale-aware refinement (verification pending)

Phone touch now applies a localized 100 Pa pressure perturbation with equal compensating expansion distributed by reference volume through the rest of the same material. This is a diagnostic pressure initial condition, not boat coupling. It introduces no directed momentum and preserves total represented compression exactly. The source support is refined to a maximum 125 mm side when geometry and capacity allow. This replaces the previous horizontal momentum input in the phone only. The existing directional impulse calculator remains available for independent tests.

Refinement indicators now estimate internal variation from each cell's normal width relative to the center-to-center separation, rather than assigning the same full jump to both coarse and fine cells. The unresolved counter reports variation above the represented state quantum, not every nonzero integer residual. No material constant, merge reconstruction tolerance, or 15,000 cap is changed. Axis-aligned first-order characteristic flux remains; this change removes the directional source and reduces one source of over-refinement, but does not establish isotropic wave propagation. Physical viscosity and local timestep integration remain unimplemented. Tests cover conservation and coarse/fine indicator scaling; actual circular wave accuracy and long-duration settling require additional evidence.

## Build 25 verification repair

Build 25 passed the first 18 native checks, including 300 phone physical updates and the standing-wave and recombination regressions. The final pressure-source fixture exhausted its cumulative 2-billion-instruction emulator budget while running 100 adaptive steps in a single entry. The existing native adapter now supports repeated headless entries with one initialization, preserving all 100 updates and conservation assertions, with the same per-entry budget used for phone callbacks. No tolerance or physics limit is relaxed. Avoid evaluating acoustic speed/quantum for zero or negative refinement candidates; those cannot qualify. New build verification pending.

## Build 27 — physical shear and refinement hysteresis (pending verification)

Owner requested more relative-motion resistance, less subdivision and easier recombination. Add reciprocal Newtonian tangential shear across existing shared faces, using reference dynamic viscosities at 20 C (water 1.002 mPa*s, air 0.0181 mPa*s), half-width series resistance at material interfaces, and signed integer nPa traction. Equal/opposite impulses conserve momentum; common tangential translation produces zero shear. This is a linear tangential diffusion contribution, not a complete viscous stress tensor or heat solver; no artificial drag coefficient. Physical viscosity at these scales is weak, so the main expected computational effect is changed refinement hysteresis. The preview's explicit numerical reconstruction contract allows two state quanta (2 nL, 2 um/s and twice the pressure quantum); split threshold changes from 2 to 4 pressure quanta and cooldown bypass from 4 to 8. Unresolved diagnostic counts above split threshold. This intentionally trades some spatial approximation accuracy for fewer regions, without changing material laws or cap. Existing analytical wave test remains unchanged. Added independent Couette shear impulse and uniform translation test. Axis-aligned wave anisotropy remains unresolved; no circular-wave or sustained settling claim.

## Build 29: immersed rigid log (verification pending)

Reintroduces a 400 kg/m³ rectangular wooden log (0.4 m × 0.12 m × 1 m depth, mass 19.2 kg, inertia 0.27904 kg m²). Shared adaptive_rigid2d clips its four rotated edges to the existing adaptive leaf rectangles and integrates frozen-state moving-wall characteristic pressure and tangential Newtonian shear. Reciprocal dynamic impulses are applied in the same acoustic transaction; torque, linear momentum and pose persist. Hydrostatic gauge traction is integrated separately and gravity applied from the material mass; their combined impulse and explicit touch input are booked in the reference ledger. Positions use picometres, angle picoradians, explicit orientation/traction rounding. A conservative 3 us body stability guard also respects the fluid CFL. The screen draws the integrated rotated pose and tapping the log applies an explicit downward 0.02 m/s impulse; tapping fluid still creates a pressure pulse.

This is an immersed surface approximation, not a cut-cell solid: reference fluid still occupies the log footprint and the fixed water/air plane remains. No excluded-volume mass remapping, exact fluid angular momentum ledger, moving free surface, or solid-wall contact yet. The dynamic reaction generates pressure disturbances and drives normal adaptive refinement, but cannot certify physical displacement or correct added mass. A pose outside tank bounds is rejected transactionally. Body state uses 32 words after the existing traversal workspace; cap remains 15,000 and all existing non-body acoustic entry points remain available. Native regression checks asymmetric pressure torque, reciprocal combined linear balance, physical movement after touch, mass/compression conservation and cap over 80 production steps. Existing phone callback test now exercises the coupled body. No tests have been executed for this commit yet.

## Build 30 — independently moving adaptive material volumes (pending native verification)

Owner clarified that droplets must not be stationary cells. Replaces fixed-reference geometry of the adaptive acoustic implementation. Each active region has its own current picometre bounds, conserved reference volume and mass, two momentum components and physical volume perturbation. Each acoustic update integrates its center from its own momentum and deforms its rectangular support from directional interface volume flux. Other extent is computed from exact represented volume by two-stage integer division. The allocation tree is refitted postorder to actual bounds and used only to prune current contact pairs, including non-sibling descendants. No dense pair table. Splits partition the actual moving support and conserve mass, reference/perturbation volume and momentum. Coarsening is limited to currently contiguous, nearly rectangular siblings with compatible states and reconstructs their current centroid and volume, not old coordinates. Physical volume is independent of geometric area rounding. Near-contact reconstruction accepts a 0.1% normal gap/overlap band; larger double-axis overlap is rejected on the next force pass. Rectangular supports remain an explicit small-deformation approximation and do not yet guarantee a conforming space-filling tessellation, arbitrary shape changes or non-sibling merging. Wall support projection confines geometry; characteristic wall traction still supplies the physical momentum reaction. Air reference bulk is computed from conserved reference mass and volume (isothermal EOS); material CFL upper bounds 1500/310 m/s. One additional x-flux scratch word per possible node, 570266 words (4562128 bytes) including existing body state; 15000 active limit retained. Rigid contact clipping and drawing now use current geometry; fix Build29's reserved identifier `by`. Immersed body remains approximate, fluid still occupies its footprint, hydrostatic background is analytic; no fully moving free-surface gravity solution or exact fluid–solid exclusion claimed. Native tests retain prior analytical wave and conservation gates, add independently calculated translation, deformation, BVH refit and repeated production evolution. No stationary runtime fallback. Build29 stopped at syntax validation before coupled numerical tests; new build not yet verified.

## Build 31 — EAM exact work elimination (pending verification)

Owner prioritizes solver physical-time throughput rather than drawing. The existing merged EAM polynomial/moment and integer affine recurrence modules (2fc15db) were inspected: their exact constant-coefficient contracts do not directly apply to the moving, topology-changing, rounded acoustic system. This batch applies the same work-elimination principle to the shared physical kernel: fuse pressure impulse, shear and volume flux into one traversal of the frozen current-contact BVH, preserving per-face rounding, reciprocal updates, associative maximum marks and all trial validation. Both old face projections remain mathematical test entry points, not a second production execution backend. The rigid edge query now prunes using the already-refitted shared BVH rather than scanning every node for each edge. Shared exact quotient calculation selects a quotient/remainder decomposition when its bounded intermediate products fit; otherwise uses the existing wide comparison implementation. No approximation or material coefficient change. Skip no-motion geometry writes only when computed bounds already match. Child subdivision uses the actual prospective minimum child extent for CFL admission. Add differential native test comparing all face accumulator values and exact 2:1 traversal visit counts against separate projections. Extra one-word visit counter in production, fixture-only snapshot. No measured phone speedup or larger timestep claimed. Local multirate integration requires conservative synchronized flux registers, contact events and independent accuracy checks; direct affine exponentiation or arbitrary CFL relaxation is invalid for this changing system. Build30 passed all22 checks and APK packaging (48262962058); owner screenshot reports 887 leaves, 15719us solve, 422us draw, 1us step. Main bottleneck remains the global minimum acoustic timestep and explicit solid coupling bound. Future EAM work should target multirate or implicit interface integration, not render optimization.

## Build 32 — material-derived water display (pending verification)

Owner approved a continuous water visualization instead of debug rectangles. Default WATER mode paints the actual current water support with a shared tank-depth gradient, suppresses internal outlines, and highlights the topmost occupied water pixel in each column. Consistent half-open pixel-center rasterization eliminates artificial one-pixel cracks caused by independent minimum rectangle sizes. Genuine resolved gaps are not filled; no fake waves, time-based animation or interpolated displacement is introduced. Air and water paint in deterministic order (water wins in the small permitted overlap band). DROPLETS mode retains geometry outlines and PRESSURE mode uses signed pressure-perturbation colors without outlines (blue expansion, red compression, saturation ±100 Pa). The pressure display is piecewise constant per current region, not interpolated. The three mode controls are render-only; no changes to solver settings. Surface scratch adds 300 words (2400 bytes), only to phone/UI test buffer. Native fixture checks exact surface pixels and empty columns plus render-only state isolation; existing 300-step phone fixture now switches modes. The log still uses its actual integrated pose; excluded fluid volume, full free-surface physics and multirate stepping are NOT solved by the overlay. Build31 failed before execution at extra closing parenthesis in shared quotient helper; fixed without changing mathematics. Existing EAM contact fusion and validation gates retained. No APK or numerical performance claim before CI results.
