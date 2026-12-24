# Project Euler 684: Inverse Digit Sum

Problem: https://projecteuler.net/problem=684

Compute sum(S(f_i), i=2..90) modulo 1,000,000,007, with f_0=0,
f_1=1, s(n) the smallest nonnegative integer with digit sum n, and
S(n)=sum(s(k), k=1..n). We extend S(0)=0 for testing.

## Derivation

For n=9q+r, 0<=r<9, the smallest decimal integer consists of a leading
r (omitted if zero) and q trailing nines:
s(n)=(r+1)*10^q-1. Packing the digits this way gives the fewest digits,
and the smallest possible leading digit.

Group the terms into complete blocks s(9j+1)..s(9j+9).
Each block totals 54*10^j-9. Thus q full blocks total
6*(10^q-1)-9q. The remaining r terms total
r*(r+3)/2*10^q-r. Combining gives:

S(n)=(6+r*(r+3)/2)*10^q-n-6.

The division by 2 is exact integer division BEFORE reducing modulo M.
There is no modular inverse and no assumption that a divisor is invertible.
Modulo uses AXIOM's Euclidean remainder so the answer is nonnegative.

## Native implementation

The single-value function S uses core powmod with Fermat exponent reduction. For a Fibonacci prefix, keep only F mod M, F mod 9, and 10^floor(F/9) mod M. When adding two Fibonacci terms, the new power is the product of the previous powers, multiplied by 10 if their residues modulo 9 sum to at least 9. This follows from quotient/remainder addition; it requires no exponentiation or exact Fibonacci integer construction in the prefix loop. The fold accepts any natural upper index, with 0 and 1 returning zero. The requested answer is index 90. The algorithm takes O(last) bounded-size modular operations, without an application storage-width restriction.

Append this entry point to execute the answer:
```
main = >Out enc(Dec,e684answer())++"\n"
```

## Independent verification (`verify_test.axc`, EXONOMS)

`axiom-test challenges/euler-684/verify_test.axc` (11 checks):
- the oracle against an exhaustive search for the smallest number of each digit sum 1..45 (every number
  below 100,000) and against minima built digit by digit for sums through 400, and the official
  S(20) = 1074;
- the oracle joins geometric blocks by binary doubling (no closed-form division, no `powmod`), sums
  partial blocks term by term, and gets Fibonacci numbers by fast doubling (F(90) checked);
- native `e684S` at 0..100, every remainder of large and random inputs, inputs up to 10^1000 + 8 and all
  Fibonacci inputs; `e684pow10` up to 10^1000 + 17; every prefix from 2 to 90, the answer, and prefixes
  at 0, 1, 91, 100, 128, 256, 512 and 1000.

Changing `r*(r+3)` to `r*(r+2)` in `e684S` makes four checks fail. CI runs it on GitHub-hosted ARM64
runners (workflow challenges.yml). The Python `verify.py` was removed on 12-24 (EXONOMS-only rule);
`benchmark.py` (a timing comparison with `baseline.c`, workflow e684-performance.yml, manual only)
remains benchmark debt.
