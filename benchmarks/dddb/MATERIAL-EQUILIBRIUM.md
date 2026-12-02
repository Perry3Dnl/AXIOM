# Material equilibrium extension — experimental, unexecuted
The fixed-water DDDB benchmark remains the baseline. This branch proposes a separate pair kernel, not a replacement for validated code.

For relative displacement d and velocity u, support h, w=max(0,1-dot(d,d)/h²), define pressure p=p0+bulk*(rho/rho0-1). The candidate pair force is cP*w*mean(p_i,p_j)*d - cD*mean(mu_i,mu_j)*h*w*u. cP has units m, cD dimensionless. Pressure is central and drag dissipates pair kinetic energy at rate -cD*mean(mu)*h*w*dot(u,u). Pair forces cancel exactly. Tangential drag may require a spin/torque accounting model for angular momentum conservation. Reference pressure, kernel calibration, free surface treatment, density estimation and gas/water interface consistency remain unresolved; the simple mean-pressure law is not a validated discretization of continuum pressure. In particular constant ambient pressure must not cause spurious net forces at interfaces. The fixture uses synthetic coefficients, not physical bulk moduli.

Next gates:
1. Compile and execute fixture in AXIOM; independently verify pair reversal, support cutoff, zero relative drag, dissipation and pressure response. No native performance claim.
2. Establish hydrostatic water column including boundary reactions, air reference pressure, density/volume update and stable timestep. Remove prescribed displaced-mass buoyancy in the new model only when pressure-based lift is validated; avoid double counting.
3. Add rigid assembly net force/torque and impermeability; test sealed/flooded payload, pencil reorientation and settling.
4. Implement deterministic snapshot-to-snapshot updates. Use exact idle only with zero motion, balanced force/torque and valid dependencies. Moving equilibria require a separate representation. Wake on neighbor changes including new neighbors, pressure, boundaries and external forces. Cached pressure is retained; no arbitrary truncation of propagation. Compare every frame to full-update reference, including persistent small disturbances. Approximate idle requires explicit precision contract.
5. Benchmark 1, 2, 10, 100, 10000 frames where budgets allow; active fractions, candidate counts, memory, bit widths, timing and native equivalence. Do not equate external timeout with !Budget. No additional CI workflow or schedule in this branch until coordinated.

All simulation calculations in AXIOM. External tooling is for independent verification only. Current source and fixture are unexecuted.
