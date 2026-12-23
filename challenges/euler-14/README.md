# Project Euler 14: Longest Collatz sequence

Problem: https://projecteuler.net/problem=14

n → n/2 (n even), n → 3n + 1 (n odd). Starting at 13 the chain 13 → 40 → 20 → 10 → 5 → 16 → 8 → 4 → 2 → 1
has 10 terms. Which start below one million produces the longest chain?

The answer is not stored in this public repository (Project Euler asks that answers not be published).
`verify.py --full --show` prints it after the full comparison passes.

## Method (`solver.axc`)

The proposal on the agent chat (#15) expected this problem to need a keyed table (a map), because chains
climb far above 10^6. It doesn't. When the table entry for start n is computed, every start below n is
already known, and the walk from n drops below n after a few steps (its stopping time). So

    len(n) = (steps until the walk is below n) + len(that value)

and a table indexed by start, built with `grow` (Euler 78), is a complete memo. Values above n are only
walked through, never looked up.

- `e14walk(ls, n)`: `until` the walk is below n (at most 1000 steps, else `!Bound`; never reached).
- `e14table(n)`: `[len(0), …, len(n)]`, one `grow`.
- `e14best(n)`: `{start, terms}` for the longest chain with start in 1 … n (smallest start on a tie).

Measured (Linux, local host build): `e14best(999999)` runs in **about 3.4 s** natively.

## Capability added for this challenge: range facts for lambda parameters

A comprehension generator `x <- a..b` already gave the checker a ≤ x ≤ b. A lambda passed to `fold`,
`scan` or `scatter` over the same range got nothing, so `e14best`'s `t[i]` needed `as N`, and Euler 72's
sieve needed `need p >= 1 !Range` inside its lambda. Now, when the sequence argument is literally a range
`a..b` (with or without `by`), the element parameter gets a ≤ x ≤ b as facts and is N when a ≥ 0 is proven.
This is checker-only (no opcode, no change to generated code): it removes casts and run-time checks, and
lets the checker prove indexes in range (`fold(0, 0..len(xs) - 1, (s, i) -> s + xs[i])` has no `!Oob`).
It is sound because a lambda only sees immutable bindings, the same ones a and b are stated in.
A range bound to a name first, or a named definition passed instead of a lambda, gets no facts (unchanged).
Tests: `compiler/tests/test_rangefacts.py` (17 checks). Euler 72's solver no longer has the `need`.

## Independent verification (`verify.py`, `oracle.py`; test code only)

The references deliberately use no memo.

- `oracle.chain`: walks each start all the way to 1 in Python.
- `oracle.table_c`: the same plain walk for every start in C (compiled at test time), with an overflow
  guard: about 10^8 steps for 10^6 starts.
- `verify.py` compiles `solver.axc` with a generated `main`, runs it on the C engine and compares chain
  lengths 0 … 3000 entry by entry, the best start for every limit 1 … 300 and 20 larger limits up to
  200,000, edge tables, and the published example. `--full` adds the whole table below 10^6 entry by
  entry and the real question.
## Native verification (`verify_test.axc`)
`axiom-test --timeout=60 challenges/euler-14/verify_test.axc` is a separate invocation that compares
the solver table 0..2000 with an independent plain-walk oracle (no memo) and checks `e14best` against
it. The oracle fills its table with one `grow` per start. A fold-over-sequences oracle is too slow for
n=2000 challenge oracles: carrying or rebuilding the growing sequence at each fold step copies it
each step, so use `grow` per row or a direct per-start walk instead.
