# Project Euler 99: Largest exponential

Problem: https://projecteuler.net/problem=99

Comparing 2^11 with 3^7 is easy, but 632382^518061 against 519432^525806 is not: each has about three
million digits. The file holds one thousand lines `base,exponent`. Find the line number of the greatest
value.

The answer is not stored in this public repository (Project Euler asks that answers not be published),
and neither is the data file. Download it from
https://projecteuler.net/resources/documents/0099_base_exp.txt into this folder as `base_exp.txt`.
`e99file("challenges/euler-99/base_exp.txt")` in a one-line `main` prints the answer.

## Method (`solver.axc`)

Everything runs in AXIOM on the engine, from reading the file to the line number. No power is ever built.

- **Reading:** `e99pairs` reads the file with `@File[path]`, drops CR, tabs and spaces, skips blank lines,
  and splits each line at its comma. A line without exactly one comma or with a non-digit field is
  `!Parse`, a negative field `!Range`, a missing file `!Io`, a file without lines `!Empty`.
- **An interval for 2^p · log2(b)** (`e99log`), with integers only:
  - the integer part from **`bitlen`** (new, below): with n = bitlen(b), 2^(n−1) ≤ b < 2^n;
  - the fraction from a fixed-point mantissa x = b · 2^(p+1) / 2^n, between 2^p and 2^(p+1), one bit per
    squaring: if x² ≥ 2 · 2^(2p) the bit is 1 and the square is halved;
  - every square is rounded **down** on one path and **up** on the other. Each step satisfies
    log2(x) = (bit + log2(next)) / 2 exactly; rounding the next state down turns it into ≥, rounding it up
    into ≤. Unrolled over p steps, and with the state kept in [1, 2] (so its log2 is in [0, 1]), the down
    path gives a lower bound v and the up path an upper bound v′ + 1 (in units of 2^−p). The mantissa
    itself is also rounded down for the lower path and up for the upper one. The interval is a proof, not an estimate; it is at most 4 units wide
    in every test.
- **The greatest line** (`e99best`): multiply each interval by the exponent; a line whose upper end is
  below the best lower end cannot be greatest and is dropped. The precision starts at 32 bits and
  doubles until one line is left. On the real file one round at 32 bits leaves one line (the two largest
  logs differ by 1.35 in log2 units).
- **Exact ties** can never be separated by intervals (2^12 = 4^6 = 8^4 = 16^3 = 64^2). So the candidates
  are also compared exactly: b = r^j with r not a perfect power gives b^e = r^(j·e), and two powers are
  equal iff their (r, j·e) are (`e99canon`, integer roots by bisection). When all remaining candidates are
  equal, the first line wins. Distinct powers whose logs still agree at 8,192 bits would be `!Precision` (the precision budget ran out, as opposed to `!Range` for bad input); no
  such pair occurs here, and the closest constructed near-ties need about 48 bits.
- `e99cmp(x, y)` is the three-way comparison with the same machinery, for testing.
- `e99exact` is the cross-check for small exponents: it builds the powers and takes the largest.

Measured (this container, interpreted): `e99file` on the 1,000-line file in about **0.1 s**, including
the read. The native backend does not help here: the work is in big-integer squarings, which it leaves to
the interpreter.

## Capability added for this challenge: `bitlen(n)` (opcode 76, provisional)

- **Meaning:** the number of binary digits of n (Python's `int.bit_length`), `bitlen(0) = 0`; for n ≥ 1,
  2^(r−1) ≤ n < 2^r. The argument must be N (checked); no failures, no floating point.
- **Facts:** `0 ≤ r ≤ n`, and `r ≥ 1` when n ≥ 1 is proven, so `bitlen(n) - 1` is N there and a result
  indexes a table of n + 1 entries.
- **Engine:** int64 fast path, exact big path (`axb_bit_length`). One step, like any instruction.
- **Native backend:** translated directly (`axn_bitlen`); it bails only on n < 0, which the checker rejects.
- Before this, the bit length of a big integer took a loop of `shr` (one big shift per bit) or a search.

Tests: `compiler/tests/native/bitlen_test.axc` in EXONOMS since 12-25 (checker cases `core/native/self/checks/bitlen_*`). Before that the Python test (10 checks: 662 values including every 2^k − 1, 2^k, 2^k + 1 up to
2^200 and random values to 10,000 bits, a 2^20-bit value, the identity 2^(r−1) ≤ n < 2^r in AXIOM, checker
rules, facts, native agreement), also under ASan+UBSan. `test_native.py` has a bitlen case and this solver.

## Independent verification (`verify_test.axc`, EXONOMS)

The oracle computes b^e exactly with AXIOM's big integers (exponents up to 60, bases up to 10^6, so up
to about 1200 bits) and compares the integers; it uses no logarithms. `axiom-test
challenges/euler-99/verify_test.axc` checks:
- `e99best` on 60 lists of 1 to 40 pairs, and `e99exact`, against the exact powers;
- `e99cmp` on 200 random pairs, on equal values written differently and on adjacent values;
- near ties from the continued fractions of log2 3 and log2 5 (up to 3^665 against 2^1054), both orders,
  with `e99cmp` and `e99best`;
- log2 intervals: 2^lo <= b^(2^p) <= 2^hi exactly, at most 4 units apart, for b 1..300 and p 1..7;
- `e99iroot`, four file layouts and five malformed files (failure arms tell `!Parse`, `!Empty` and
  `!Range` apart).

With the up path's `+ 1` removed the interval check fails. CI runs it (workflow challenges.yml). The
Python `verify.py` and `oracle.py` were removed on 12-24 (EXONOMS-only rule); the real file is not
checked in (see above).
