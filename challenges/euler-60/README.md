# Project Euler 60: Prime pair sets

Problem: https://projecteuler.net/problem=60

The primes 3, 7, 109 and 673 are remarkable: concatenating any two of them, in either order, gives a
prime (7109 and 1097 both are). Their sum, 792, is the lowest for a set of four such primes. Find the
lowest sum for a set of five primes in which any two concatenate to a prime.

The answer is not stored in this public repository (Project Euler asks that answers not be published).
`e60solve(5, 30000)` in a one-line `main` prints it.

## Method (`solver.axc`)

Everything runs in AXIOM on the engine.

- **Primality: deterministic Miller–Rabin with `powmod`** (new, below). Division by the primes up to 13,
  then strong-probable-prime tests to the bases 2, 3, 5, 7 and 11, which together make no mistake below
  2,152,302,898,747 (Jaeschke 1993). `e60prime` fails `!Unproven` at and above that bound, so a "prime" is
  always a proof, never a guess. Concatenations here stay below 10¹⁰.
- **Pairs:** `e60cat(a, b) = a · 10^digits(b) + b`. A cheap necessary condition goes first: if neither
  prime is 3 and they differ mod 3, then pq ≡ p + q ≡ 0 (mod 3).
- **Search:** `e60dfs` is a depth-first clique search over the primes below `lim`, in increasing order,
  with the best sum so far as a bound `b`. Taking prime j as the smallest of the k still to choose,
  `s + k · p_j ≥ b` ends the loop's usefulness for j and every later one; a later candidate x is kept only
  if `s + (k − 1) · p_j + p_x < b` and it pairs with j. Pairs are tested only when needed, never as a
  table (the full 3,245 × 3,245 table was 14 s; the lazy search is 4.5 s).
- **Why the result is the minimum:** `e60solve(k, lim)` returns the least sum among sets of primes below
  `lim`. A set with a smaller sum has every member below that sum, so the result is the true minimum when
  it is at most `lim`; otherwise `!NotFound`. For five primes, `lim = 30000` is enough, and the search proves it.
- **Native:** every function of the pair test (`e60prime`, `e60mr`, `e60spp`, `e60sq`, `e60odd`,
  `e60twos`, `e60pow10`, `e60cat`, `e60pair`, ...) touches only integers and Booleans, so
  the former `axnative.py` translated 18 of the program's functions, with 0 bails (that accelerator was
  removed under native-only, #168; its timings below are historical).
- **Cross-check without `powmod`:** `e60tdsolve` runs the same search with trial division and no mod-3
  shortcut.

| run (this container) | time |
|---|---:|
| `e60solve(5, 30000)`, interpreted | 4.5 s |
| `e60solve(5, 30000)`, `axiom-host --native` | 1.1 s |
| same search with a precomputed pair table, interpreted / native | 14.4 s / 3.4 s |
| `oracle.min_clique(5, 30000)` (Python, every pair tested) | 13.6 s |

## Capability added for this challenge: `powmod(b, e, m)` (opcode 75, provisional)

- **Meaning:** `b^e mod m` with AXIOM's Euclidean `%` (0 ≤ r < |m|), computed by square-and-multiply so
  `b^e` is never built. `e : N` is checked; `0^0 = 1`; `m = 0` is `!Div0` (in F unless m is proven ≠ 0).
- **Facts:** `r ≥ 0`, and `r ≤ m − 1` when `m ≥ 1` is proven: a result indexes a table of m entries
  without `!Oob`.
- **Engine:** int64 fast path with 128-bit products (a portable shift-and-add `mulmod` for compilers
  without a 128-bit type, i.e. MSVC), exact big path in `axiom_num.c` (`axb_powmod`) when any of b, e, m
  is beyond int64. One step, like any instruction.
- **Native backend (historical, removed in #168):** `axnative.py` translated POWMOD directly (`axn_powmod`); results always fit, so it
  bailed only on `m = 0` and `e < 0`.
- Today `b ^ e % m` has no counterpart (there is no `^`), and a `fold` of multiplications builds a
  number with e · log b digits: `powmod(7, 10^200, 10^9 + 7)` is instant.

Also in this change, for the checker only: **a quotient by a constant is a linear fact.** For
`q = a // c` with a literal c ≥ 2: `c·q ≤ a ≤ c·q + c − 1`, `q ≥ 0` when a ≥ 0, and `q ≤ a − 1` when
a ≥ 1. So `twos(m) = m > 0 and even(m) ? true -> 1 + twos(m // 2) | ...` is accepted as structural
recursion (manual §8) without an `until`, which keeps those functions native.

Tests: `compiler/tests/native/powmod_test.axc` in EXONOMS (since 12-25; checked against square-and-multiply) and checker cases `core/native/self/checks/powmod_*`. Before that the Python test `test_powmod.py` (int64 path 1,161 cases and big path 1,590 cases against Python's
`pow`, edges, the definition `b^e % m` in AXIOM itself, Fermat on 2¹²⁷ − 1, `!Div0`, checker rules, the
table-index fact, a 10²⁰⁰ exponent, the `// 2` measure). Also under ASan+UBSan. `test_native.py` gains
a `powmod` case and the Euler 60 solver.

## Independent verification (`verify_test.axc`, EXONOMS)

The oracle tests primality by trial division over 6k ± 1 (no Miller–Rabin, no `powmod`) and finds the
least sum by listing every set of primes that pair up, level by level. `axiom-test
challenges/euler-60/verify_test.axc` checks `e60prime` on 0..5,000 and on 114 large numbers (strong
pseudoprimes to bases 2, 3, 5, 7 such as 3,215,031,751, Carmichael numbers, semiprimes near 10^12, primes
and random values), `!Unproven` at and past 2,152,302,898,747, `e60pair` on 206 prime pairs, the least
sums for k = 2, 3, 4 at seven limits with both `e60solve` and the powmod-free `e60tdsolve`, and the
statement's 792. Raising the proof limit by one, or accepting n − 2 in the strong-probable-prime test,
makes checks fail. CI runs it (workflow challenges.yml). The Python `verify.py` and `oracle.py` were
removed on 12-24 (EXONOMS-only rule). `powmod` is in the axs prelude since 12-24.
