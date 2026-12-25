# Project Euler 78: Coin partitions

Problem: https://projecteuler.net/problem=78

p(n) is the number of ways n coins can be separated into piles (p(5) = 7). Find the least n for
which p(n) is divisible by one million.

The answer is not stored in this public repository (Project Euler asks that answers not be published).
The native verification below checks the solver against an independent oracle; it does not print the answer.

## Method (`solver.axc`)

Euler's pentagonal number theorem gives, for n ≥ 1,

p(n) = Σ_{k≥1} (−1)^{k+1} · ( p(n − k(3k−1)/2) + p(n − k(3k+1)/2) ),  p(m) = 0 for m < 0,

so p(n) reads about 2·√(2n/3) earlier entries of the same table. Only divisibility matters, so every
entry is kept mod d.

- `e78next(d, ps)` computes p(n) mod d from the prefix `ps = [p(0), …, p(n−1)]` with one comprehension
  over k.
- `e78table(d, n)` is `[p(0), …, p(n−1)] mod d`.
- `e78first(d, m)` grows the table until its last entry is 0 (n ≥ 1) and returns that index; more than
  m entries is `!Bound`.

Measured (Linux, local host build): `e78first(1000000, 1000000)` runs in **5.5 s** natively.

## Capability added for this challenge: `grow`

Every entry is computed from earlier entries of the list that is being built, the shape of most
dynamic programming. Before this change AXIOM could only do that with `until` or `fold` whose state is
the list itself and `xs ++ [v]` at every step, which copies the list each time: quadratic.
`scan` doesn't help, because it only sees the previous state.

`grow(p, f, xs0, m)` is `until` for lists: starting from `xs0`, while `p(xs)` is false, append `f(xs)`;
at most m appends, else `!Bound`. `f` gets the whole prefix and reads any entry by index in O(1). The
loop owns the list; `p` and `f` only borrow it, so after each call the list has a single owner again
and the append happens in place. It is compiler-only (no new opcode), with `until`'s failures, effects
and step rule.

| 100,000 entries, each from the two before | time |
|---|---|
| `until` with `xs ++ [v]` | 29 s |
| `grow` | 0.05 s |

For this problem the gap is smaller, because each entry also does a few hundred additions: the same
solver with `until` and `++` takes 14 s instead of 5.5 s. Tests: `compiler/tests/native/grow_scan_test.axc` (EXONOMS, since 12-25).

## Independent verification (`verify_test.axc`, EXONOMS)

The oracle deliberately does not use the pentagonal recurrence: it is a coin-change DP over part
sizes, mod 10^6 like the solver. `axiom-test challenges/euler-78/verify_test.axc` compares p(0), p(1),
p(5) = 7 and the whole table 0 … 2000 entry by entry. CI runs it (workflow challenges.yml). The
Python `verify.py` and `oracle.py` were removed on 12-24 (EXONOMS-only rule).
