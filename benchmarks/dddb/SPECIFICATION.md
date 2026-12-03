# DDDB: exact discrete displacement and shielded payload benchmark

Status: first native force-test milestone, separate from ARTP.
Requested coupling: rigid solid assembly and fixed water probes first; moving water later.

## Exact model

Shared r>0 and Vd>0, m=rho*Vd. For solid i and water j:
d2=(xi-xj)^2+(yi-yj)^2+(zi-zj)^2; threshold=4r^2.
w=1-d2/threshold when d2<threshold, otherwise zero. Contact is strict.
Displaced mass is sum(w*m_water); wetness phi=min(1,sum(w)).
Repulsion on solid is k_rep*w*(p_s-p_w); water receives the exact negative force.
mu_eff=mu_air+phi*(mu_water-mu_air); rho_eff=rho_air+phi*(rho_water-rho_air).
Drag force is -(c1*mu_eff*r+c2*rho_eff*r^2*(v dot v))*v.
Net solid force is repulsion + (0,g*(displaced_mass-mass),0) + drag.
g=981/100; dt=1/100. Symplectic Euler updates velocity before position.

Defaults: r=1/2, Vd=1, rho_water=1025, mu_water=109/100000,
mu_air=181/10000000, rho_air=1225/1000, c1=c2=k_rep=1.
The drag coefficients are explicit synthetic benchmark defaults.
Role labels are diagnostics and must not suppress a contact.

## Rigid assembly and fixed probes

Sum all solid forces, divide by the total mass of all 27 solids (11,600),
and translate their common center/velocity by symplectic Euler. Every shell/inner
mass contributes, including a dry payload. The symmetric first fixture is translation-only;
general rotation/torque dynamics are not implemented. Drag uses common assembly velocity.

Fixed water probes accumulate opposite repulsion diagnostically but do not move.
Their fixed constraint, gravity/buoyancy model and drag prevent a closed-system
momentum-conservation claim. Only the repulsion subsystem cancels pairwise exactly.

## Tier-1 fixtures

Solids: x,z=0,1,2; y=-2,-1,0. This translates the requested 3x3x3 cube
downward by 2; geometric side length L=2. Boundary points are 26 shell packets
with rho=400; center (1,-1,1) is one inner payload with rho=1200.
Total solid mass = 11,600.

Unmodified pool: 125 probes, x,z=-1/2,1/2,3/2,5/2,7/2; y=-5,-4,-3,-2,-1.
All lie below y=0. Total probe mass = 128,125.

The flooded control uses that unmodified lattice.
The sealed-initial-cavity fixture removes four probes strictly inside
(0,2)x(-2,0)x(0,2), replacing them with remote noncontact probes
(-3-i,-5,-3), i=0..3, retaining 125 water packets. Initialization is geometric,
not a role filter. Every probe is then at least 2r from the inner packet.

Thus dryness is a conditional contact check, not proof that repulsion dynamically
keeps a cavity watertight. Moving water must establish/preserve that condition later.
Coincident-pair repulsion is zero (w=1 but its direction vector is zero); no invented
normal resolves it.

## Exact scaling specialization

On half-grid coordinates store twice each physical coordinate as an integer.
For delta in those units: u=max(0,4-(dx^2+dy^2+dz^2)).
Then w=u/4, displaced mass=1025*u/4, and repulsion components=u*delta/8.
Variant A evaluates uncached rational radius/distance equations.
Variant B uses squared integer-grid distance and the cached threshold.
Variant C uses B after traversing 27 neighboring buckets of width 2r=1.

Native force accumulation uses exact scale 80,000,000 to clear the fixed drag,
gravity and repulsion denominators. solver.axc contains the general Q formula
and algebraically equivalent scaled specialization. There is no rounding.
Native sums have conservatively checked signed-int64 bounds.

Grid construction uses native floor for negative half-grid coordinates.
Tier-1 fixed query-cell keys are cached from static solid geometry; bucket contents
and linked lists are built natively. This is a fixed-probe/static-query test,
not a general moving-grid implementation. Grid speed is linear only with bounded
occupancy; concentrated droplets can still produce quadratic candidate counts.

## Verification and limits

Check immutable mass, exact A/B/C equivalence, candidate completeness/no duplicates,
strict threshold/negative-coordinate cells, equal/opposite repulsion, dry sealed payload,
wet flooded control and aggregate mass/first step with/without drag.

Displaced mass is deliberately uncapped. One water packet can contribute to several
solids and sum(w) can exceed one; clipping phi does not clip displaced mass.
Therefore 27*1025=27,675 is a nominal packet-volume comparison, not a guaranteed total
displacement. Report actual sums/double-counting rather than changing the equations
or claiming validated Archimedean fluid behavior.

Native AXIOM !Budget handling/recovery is not yet supported; process timeout must
never be reported as !Budget. Keep this check pending until implemented.

## Tiers

- Tier 1: 27 solid + 125 water. Native exact first-force/rigid-step tests.
- Tier 2: 1,000 solid + 9,000 water. Placement, moving-water/index lifecycle and bounds pending.
- Tier 3: 10,000 solid + 90,000 water. Same prerequisites; no unbounded naive CI runs.

All execution stays on GitHub Actions ARM64. No C engine/library, generated C
or interpreter fallback is permitted in measured executables. Python is build/test
tooling and the independent oracle only. No sqrt, clipping or impulse solver is used.
