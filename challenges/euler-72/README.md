# Project Euler 72: Counting fractions

Problem: https://projecteuler.net/problem=72

A reduced proper fraction is n/d with 0 < n < d and gcd(n, d) = 1. For d ≤ 8 there are 21 of them.
How many are there for d ≤ 1,000,000?

The answer is not stored in this public repository (Project Euler asks that answers not be published).
`verify.py --full --show` prints it after the full comparison passes.

## Method (`solver.axc`)

Denominator d has φ(d) numerators, so the answer is φ(2) + … + φ(N). The totient table is a sieve:
start with t[i] = i; for p = 2, 3, …, N in order, if t[p] is still p then no smaller prime divides p,
so p is prime, and every multiple m of p gets t[m] = t[m] − t[m]/p (Euler's product factor 1 − 1/p).

- `e72phi(n)` is `[φ(0), …, φ(n)]`, one `scatter`.
- `e72count(n)` sums entries 2 … n.

Measured (Linux, local host build): `e72count(1000000)` runs in **about 1 s** natively
(about 2.9 million table writes).

The lambda that lists the multiples gets p ≥ 2 from the range `2..n` (range facts for lambda
parameters, added with Euler 14), which is what `t[p]` and the step of `p..n by p` need. Before that it
had to start with `need p >= 1 !Range`.

## Capability added for this challenge: `scatter`

`grow` (Euler 78) lets a new entry *read* any earlier one. A sieve is the opposite shape: step p
*writes* into many later entries. Before this change AXIOM could only do that by rebuilding the table
in a `fold` (a copy per step) or by tagging and sorting (Euler 639).

`scatter(t0, xs, g, f)`: starting from table `t0`, for each `x` in `xs` in order, every index `i`
listed by `g(t, x)` gets `t[i] = f(t[i], x)`. `g` sees the table as written so far, which is what
lets the sieve recognise primes; `f` gets the old entry and `x`. An index outside the table is
`!Oob`. The loop owns the table, `g` and `f` only borrow it, so each write is in place: the total is
linear in `len(t0) + len(xs) +` the number of listed indices, plus the callbacks' own work.

Engine: new opcode 67 `SETX d a i v` (d = a with a[i] = v; in place when d = a and the list has a single
owner, like PUSH; otherwise a copy; never stores a list inside itself). It is used only by `scatter`;
a bare `set` inside a `fold` would copy every step, because the fold's register still holds the state
during the call.

| totient sieve, n = 20,000 | time |
|---|---|
| table rebuilt per prime in a `fold` | 8.1 s |
| `scatter` | 0.03 s |

Other uses: histograms (`g = (t, x) -> [bucket(x)]`, `f = (c, x) -> c + 1`), smallest-prime-factor
and Möbius sieves, any "for each item, update these slots" loop. Tests: `compiler/tests/test_scatter.py`
(order of writes, writes visible to later `g`, `!Oob`, the caller's table unchanged, `g` returning the
table itself, failure propagation, budgets, 10^6 in linear time, checker errors).

## Independent verification (`verify.py`, `oracle.py`; test code only)

The references deliberately do not use a totient sieve.

- `oracle.farey`: walks the Farey sequence F_n term by term and counts the terms between 0 and 1.
- `oracle.by_gcd`: φ(d) by counting numerators with `math.gcd`.
- `oracle.pairs`: coprime pairs a < b ≤ n by the recursion P(n) = n(n−1)/2 − Σ_{g≥2} P(⌊n/g⌋)
  (every pair with gcd g is g times a coprime pair), with no per-number function at all.
- `verify.py` compiles `solver.axc` with a generated `main`, runs it on the C engine and compares
  φ(0..2000) entry by entry, the count for every limit 0 … 300, edge tables, and the count at 20 limits
  up to 200,000. `--full` adds d ≤ 10^6 and φ at large points.
