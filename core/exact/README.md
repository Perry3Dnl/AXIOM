# Exact √2 numbers for any AXIOM program (`core/exact/root2.axc`)

Numbers of the form a + b√2 (a, b whole numbers) and points turned in 45° steps, with no rounding.
Prefix it: `direct.py APP.axc --source-prefix core/exact/root2.axc`. The quantum demo
(`ui/apps/quantum`) is built on it.

| Call | Gives |
|---|---|
| `r2_sign(a, b)` | the exact sign of a + b√2 (1, 0, −1) |
| `r2_cmp(a, b, c, d)` | compares a + b√2 with c + d√2 exactly |
| `r2_mul_a/b(a, b, c, d)`, `r2_norm(a, b)` | product parts; a² − 2b² |
| `r2_floor(a, b, d)` | the exact whole number below (a + b√2) / d, for pixels, grid cells, bins |
| `r2_ceil(a, b, d)` | the exact whole number at or above (a + b√2) / d, for bounds and intervals |
| `w_rot(a, b, c, d, m, e)` | a point x + iy kept as a + bω + cω² + dω³ (ω = 45°), turned by m·45°: coefficient e |
| `w_x`, `w_y` | that point's exact pixel column and row |

What it buys over floats, with cases from `tests/root2_test.axc`:

- **Comparisons you can trust.** Floats call 131836323 and 93222358·√2 equal; the first is
  larger (131836323² − 2·93222358² = 1). `r2_cmp` says so. Geometry code that asks "is this point
  inside", "which path is shorter" or "which edge comes first" with diagonal (√2) lengths gets a
  guaranteed answer instead of an epsilon guess. Example: grid pathfinding with diagonal steps
  costs a + b√2 per path; ties and near-ties are decided correctly.
- **Turning without drift.** A 45° turn only moves four integers around, so eight turns return
  the very same numbers, however many times it is done; `w_x`/`w_y` give the exact pixels.
- **Safe.** Inputs up to 2^61; arithmetic is checked, so an overflow stops the program instead of
  wrapping. The square-compare uses 31-bit limbs internally.

Limit: only numbers built from whole numbers and √2 (and 45° turns). π and arbitrary angles are
not exact this way.

Floor and ceiling require a positive integer denominator. The rational case (`b = 0`) uses ordinary
native division directly, without searching for √2. Turn counts may be negative, including the minimum
native signed value; `m = -1` turns clockwise by 45°. Coefficient arithmetic remains checked and bounded.

The shared scalar compiler now implements AXIOM's Euclidean `//` and `%` for both signs on ARM64 and
x64: `a = b*q + r`, `0 <= r < abs(b)`. Zero divisors fail explicitly. In the current bounded native
realization, `MIN // -1` fails because the quotient does not fit, while `MIN % -1` correctly returns zero.
This does not implement arbitrary-precision native promotion. Existing `r2_div` is a compatibility
helper over the ordinary operator, rather than a separate signed arithmetic implementation.

Verification: `tests/root2_test.axc` (EXONOMS, run by axiom-test as a native ARM64 executable) runs the
AXIOM assertions in `tests/native_arithmetic.axc` and checks every function against independent exact
references: Euclidean division at the 64-bit edges, signs, Pell pairs, floors and ceilings, exact turns. Existing exact algebra checks and the
quantum suite remain independent regressions. The shared harness rejects instruction-budget exhaustion.

Local ARM64 instruction counts against main `05c0259`, optimized scalar lowering, including function
entry/return: `r2_floor(12345,0,7)` returns 1763 in 21 instructions instead of 4221. This is the rational
shortcut, not a general √2 or application speed claim. Plain nonnegative `a//b` and `a%b` wrappers at
`(12345,7)` use 16/18 instructions instead of 15/17: one added branch to retain the short path while
supporting signed operands. These are emulated instruction counts, not hardware timings.
