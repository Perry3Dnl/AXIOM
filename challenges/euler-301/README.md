# Project Euler 301: Nim

Problem: https://projecteuler.net/problem=301

In Nim with three heaps, the player to move loses (with perfect play on both sides) exactly when the
Nim sum, the bitwise XOR of the heap sizes, is zero. For how many 1 ≤ n ≤ 2^30 is the position
(n, 2n, 3n) lost for the player to move?

The answer is not stored in this public repository (Project Euler asks that answers not be published).
The native verification below checks the solver against an independent oracle; it does not print the answer.

## Method (`solver.axc`)

3n = n + 2n, and a + b = xor(a, b) + 2·band(a, b). So xor(n, 2n) = 3n, and the Nim sum is zero,
exactly when band(n, 2n) = 0: n has no two adjacent 1 bits.

- `e301lose(n)`: the definition, `xor(xor(n, shl(n, 1)), 3 * n) == 0`.
- `e301sparse(n)`: the structure, `band(n, shl(n, 1)) == 0`.
- `e301count(lim)`: how many 0 ≤ n ≤ lim have no two adjacent 1 bits, by a bit DP over the binary
  digits of lim from the top (`shr`, `band`). Where lim has a 1, every n that matches lim above that bit
  and has a 0 there is smaller than lim, and its k lower bits are free: there are `free[k]` of those
  (1, 2, 3, 5, 8, …, built with `grow`). Then the walk follows lim's 1, and stops if the bit above was a 1
  too. It works for any limit, including limits far above int64.
- `e301(e) = e301count(shl(1, e)) - 1` (n = 0 is not counted): the question is `e301(30)`.
- `e301brute(lim)`: the definition applied to every n, in blocks of 2^16 (a range is a list in memory,
  and a list of 2^30 is over the engine's sequence limit). It's a second, independent route to the
  answer, inside AXIOM.

Measured (Linux, local host build): `e301(30)` runs in a few milliseconds. `e301brute(2^30)` takes
**about 5 minutes** natively (323 s with other tests running at the same time), about 0.3 µs per n.

## Capability added for this challenge: bitwise operations

AXIOM had no XOR, AND, OR or shifts. Now it has five builtins, which are opcodes 68–72 (provisional,
in `registry/registry.json`):

| Builtin | Opcode | Meaning | Type |
|---|---|---|---|
| `band(a, b)` | 68 BAND | bitwise and | N if a or b is N, else I |
| `bor(a, b)` | 69 BOR | bitwise or | N if both are N |
| `xor(a, b)` | 70 BXOR | bitwise exclusive or | N if both are N |
| `shl(a, k)` | 71 SHL | a · 2^k | N if a is N; k must be N |
| `shr(a, k)` | 72 SHR | floor(a / 2^k) | N if a is N; k must be N |

Integers are unbounded, so the meaning on negative values has to be stated: **infinite two's
complement**, exactly Python's `&`, `|`, `^`, `<<`, `>>`. A negative value has infinitely many leading
1 bits, so −1 is all ones, `band(-1, x) = x`, `xor(x, -1) = -x - 1` and `shr(-9, 1) = -5`. The results are
always finite integers. There are no new failures. A `shl` result of 2^32 bits or more, or one past a cells
budget, is host resource exhaustion, like a huge `*`.

- **Engine** (`axiom_vm2.c`, `axiom_num.c`): when both values are int64, the native operation is exact,
  because int64 is two's complement. Otherwise the values are converted to two's complement limbs with
  one spare sign limb, combined, and converted back. `shr` of a negative value rounds toward −∞.
- **Checker** (`compiler/axc.py`): the types are as in the table. Each call is its own linear atom with facts:
  `0 ≤ band(a, b) ≤ a` for a ≥ 0 (and ≤ b), and `0 ≤ shr(a, k) ≤ a`. So `xs[band(i, 7)]` on a table of
  length 8 is proven free of `!Oob`.
- **Tests** (`compiler/tests/native/bitwise_test.axc` in EXONOMS since 12-25, against a bit-by-bit reference; checker cases `core/native/self/checks/bitwise_*`). The earlier Python test had 16 checks. They compared against Python on about 4,000
  operand pairs and shift cases, covering zero, ±1, the int64 boundaries and big values of both signs.
  They also check identities over a grid inside AXIOM, the Nim condition for n ≤ 4096, the checker's
  types, facts and errors, huge shift counts, and a clean failure for `shl(1, 2^40)`. The tests pass
  under ASan+UBSan too.

## Independent verification (`verify_test.axc`, EXONOMS)

The oracle uses only the definition (the Nim sum of n, 2n, 3n for every n), not the adjacent-bits
structure. `axiom-test challenges/euler-301/verify_test.axc` compares `e301count` for every limit
0 … 4000, `e301lose` and `e301sparse` for every n ≤ 4000, `e301(e)` for every e ≤ 20 and seven uneven
limits up to 10^6 against the oracle walking every n, the brute force `e301brute`, the edge cases, and
that `e301(e)` for e ≤ 60 follows c(e) = c(e−1) + c(e−2). CI runs it (workflow challenges.yml). The
Python `verify.py` and `oracle.py` (with their C brute force) were removed on 12-24 (EXONOMS-only rule);
limits beyond 63 bits come back when axs has exact big integers.
