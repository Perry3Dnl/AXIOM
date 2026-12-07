# Exactness and determinism acceptance suite

One AXIOM source, six independently checked quantities in four workload families plus a small native positive control. All actual mathematical operations and assertions execute in AXIOM. Shell orchestration compares raw output bytes and traces. No Python test wrapper; Python is the current compiler bootstrap.

| Workload | Independent reference |
|---|---|
| C(200,100) and C(200,100)/101 | factorial quotient, exact integer arithmetic |
| Weighted probability | coefficients of (1+2x+3x²)^20 for degrees >=25, divided by 6^20 |
| Constrained paths | independent two-dimensional integer recurrence on 41×41 grid |
| Hilbert determinant | product of (i!)^4 / ((2i)!(2i+1)!), i=0..7 |
| C(30,15) | factorial quotient |

The fixed reference values are independently calculated, not embedded as workload outputs. The large binomial and lattice counts exceed unsigned 64-bit capacity; the binomial is not exactly representable in binary64. No approximation or fixed-width numerical contract is used.

Each case evaluates unbudgeted, cost(), exact step/cell thresholds and thresholds one below (when a nonzero cell threshold exists), and combined thresholds. Repeated runs, record/replay and cross-mode replay compare bytes including cost counts. Wall clock budgets intentionally excluded. The current native module mode is hybrid, **not** standalone native. The legacy runner is only a migration diagnostic, to be removed with the superseded backend under #168. Existing pure native ARM64 compiler is probed separately and explicit rejection is recorded as a blocker. No full direct x64 Linux emitter is available in the current repository. Suite completion requires genuine native execution and native resource accounting/record-replay on both architectures, not merely hybrid parity.

Run diagnostic: make -C axiom_adapter axiom-host && sh benchmarks/exact-determinism/verify.sh /tmp/axiom-exact
