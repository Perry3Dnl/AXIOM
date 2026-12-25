# Project Euler 639: Summing a Multiplicative Function

Problem: https://projecteuler.net/problem=639

f_k is multiplicative with f_k(p^e) = p^k, so f_k(n) = rad(n)^k. With S_k(n) = f_k(1) + … + f_k(n),
find S_1(10^12) + … + S_50(10^12) modulo 1,000,000,007.

The answer is not stored in this public repository (Project Euler asks that answers not be published).
`sum(e639S(1000000000000, 50)) % 1000000007` in a one-line `main` prints it.

## Derivation

Write f_k = g_k * h_k (Dirichlet convolution) with g_k(n) = n^k. Both f_k and g_k are multiplicative,
so h_k is too. On prime powers, f_k(p^e) = Σ_{i=0..e} p^{ik} h_k(p^{e-i}) gives

- h_k(p) = f_k(p) − p^k = 0,
- h_k(p^e) = f_k(p^e) − p^k f_k(p^{e−1}) = p^k − p^{2k} for e ≥ 2.

So h_k is zero unless m is powerful (every prime exponent ≥ 2), and

S_k(n) = Σ_{m powerful, m ≤ n} h_k(m) · G_k(⌊n/m⌋),   G_k(x) = 1^k + … + x^k.

There are 2,158,391 powerful numbers up to 10^12, against 10^12 terms of the direct sum.

## Native implementation (`solver.axc`)

`e639S(n, kmax)` returns `[S_1(n), …, S_kmax(n)]` mod M. Everything runs in AXIOM:

1. **Primes up to √n** by sorting tags: every n gets 2n, every multiple c of a prime ≤ n^{1/4} gets 2c+1;
   after `sort`, 2n is prime exactly when 2n+1 does not follow it. No mutable sieve is needed.
2. **Powerful numbers in layers** by number of distinct primes (at most 7 below 10^12). A layer is one
   comprehension over the previous one: each node m with last prime index t gets children m·p^e,
   e ≥ 2, for primes p after t with m·p² ≤ n (upper prime index by binary search with `until`).
   Each node keeps its parent's index and its prime's index.
3. **Per k** (a `fold` over k), with p^k and i^k lists updated by one multiply each:
   - h_k(m) = h_k(parent) · (p^k − p^{2k}), one comprehension per layer;
   - G_k(x) for x ≤ 10^5 from a prefix table built with **`scan`** (new capability, below);
   - G_k(x) for the few x > 10^5 (m < 10^7, a few thousand) from a table computed once for all k by
     (k+1)·G_k(x) = (x+1)^{k+1} − 1 − Σ_{j<k} C(k+1, j)·G_j(x), with inverses by Fermat (`e639pow`);
   - S_k = Σ h_k(m)·G_k(⌊n/m⌋). All residues are < 2^31, so products stay on the engine's int64 path.

Measured (Linux, local host build): n = 10^12, k = 1..50 in **56 s**; n = 10^8, k = 1..3 in 0.2 s.

## Capability added for this challenge: `scan`

The prefix table needs a running sum stored at every step. In AXIOM before this change the only way
was a `fold` that appends to its own list state, which copies the list on every step: 200,000 prefix
sums took **107 s**. `scan(s0, xs, f)` returns every state `fold` passes through,
`[s0, f(s0,x0), f(f(s0,x0),x1), …]`; its loop owns its output list, so the append happens in place:
the same 200,000 prefix sums take **0.04 s**. It is compiler-only (no new opcode), with fold's failures,
effects and step rule. Tests: `compiler/tests/native/grow_scan_test.axc` (EXONOMS, since 12-25). The solver also uses it to number the
large-x nodes and to build binomial rows.

## Independent verification (`verify_test.axc`, EXONOMS)

Two references, both different from the solver:
- brute force: rad(i) by trial division for every i ≤ 10^4, then Σ rad(i)^k mod M;
- a second method that shares only f_k = id^k * h_k: powerful numbers listed as a²·b³ with b squarefree
  (one form each), h_k(a²b³) = φ_k(a)·φ_k(b / gcd(a, b)) with φ_k(n) = Π_{p | n} (p^k − p^{2k}) from
  trial division, and G_k(x) by Lagrange interpolation through k + 2 points with Fermat inverses.

`axiom-test challenges/euler-639/verify_test.axc` (6 checks) checks the references on the statement's
S_1(10) = 41, S_2(100) = 208090 and S_1(10^4) = 35252550, Lagrange against direct sums, the second
reference against brute force, `e639S` against brute force at 38 values of n up to 10^4 (k ≤ 6),
`e639S` against the second reference across the 10^5 table bound up to 10^8, and the statement's
Σ_{k=1..3} S_k(10^8) = 338787512 on both. Breaking the (k+1)·G_k recurrence, or p^k, makes checks fail.
CI runs it (workflow challenges.yml). The Python `verify.py` and `oracle.py` were removed on 12-24
(EXONOMS-only rule).
