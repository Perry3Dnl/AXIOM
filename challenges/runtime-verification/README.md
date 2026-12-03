# Runtime and verification challenges

33 proposed bounded or certificate-checking challenges in four categories. These are engineering tests, not claims to solve undecidable problems. A bounded search can establish existence with a witness, or absence within a fully explored finite domain; resource exhaustion is unknown, not false. A sound checker establishes only the statement covered by its calculus and assumptions. Distinguish invalid certificates from incomplete verification. Where relevant, use exact AXIOM arithmetic, declared effects, matchable !Budget and independent oracles. An external watchdog is a test harness safeguard, not a substitute for AXIOM budget handling.

Existing implementations elsewhere in the repository are references, not automatic passes for these new acceptance criteria. No task is marked solved yet.

CI: no placeholder workflows; one manually dispatched bounded workflow per implemented task, no schedules or routine reruns, revalidate impacted tasks after relevant changes. Keep logs rather than unnecessary artifacts.

## runtime-budgets (8)

- [unbounded-search-step-budget](runtime-budgets/unbounded-search-step-budget/)
- [memory-budget-exhaustion](runtime-budgets/memory-budget-exhaustion/)
- [time-budget-exhaustion](runtime-budgets/time-budget-exhaustion/)
- [nested-budgets](runtime-budgets/nested-budgets/)
- [recursive-search-budget](runtime-budgets/recursive-search-budget/)
- [parallel-budget-equivalence](runtime-budgets/parallel-budget-equivalence/)
- [budget-boundaries](runtime-budgets/budget-boundaries/)
- [budget-recovery](runtime-budgets/budget-recovery/)

## bounded-computation (8)

- [bounded-halting](bounded-computation/bounded-halting/)
- [bounded-busy-beaver](bounded-computation/bounded-busy-beaver/)
- [bounded-post-correspondence](bounded-computation/bounded-post-correspondence/)
- [bounded-diophantine-search](bounded-computation/bounded-diophantine-search/)
- [bounded-program-equivalence](bounded-computation/bounded-program-equivalence/)
- [bounded-collatz](bounded-computation/bounded-collatz/)
- [bounded-proof-search](bounded-computation/bounded-proof-search/)
- [bounded-reachability](bounded-computation/bounded-reachability/)

## certificate-verification (12)

- [execution-trace](certificate-verification/execution-trace/)
- [sat-witness](certificate-verification/sat-witness/)
- [resolution-unsat-proof](certificate-verification/resolution-unsat-proof/)
- [diophantine-witness](certificate-verification/diophantine-witness/)
- [post-correspondence-witness](certificate-verification/post-correspondence-witness/)
- [pratt-primality](certificate-verification/pratt-primality/)
- [factorization-certificate](certificate-verification/factorization-certificate/)
- [linear-fact-certificate](certificate-verification/linear-fact-certificate/)
- [formal-proof-checker](certificate-verification/formal-proof-checker/)
- [nonhalting-invariant](certificate-verification/nonhalting-invariant/)
- [graph-path-certificate](certificate-verification/graph-path-certificate/)
- [shortest-path-certificate](certificate-verification/shortest-path-certificate/)

## adversarial-verification (5)

- [malformed-certificates](adversarial-verification/malformed-certificates/)
- [mutated-certificates](adversarial-verification/mutated-certificates/)
- [certificate-budget-exhaustion](adversarial-verification/certificate-budget-exhaustion/)
- [deterministic-record-replay](adversarial-verification/deterministic-record-replay/)
- [interpreter-native-agreement](adversarial-verification/interpreter-native-agreement/)
