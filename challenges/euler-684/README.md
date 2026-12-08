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

## Independent verification and execution policy

verify.py is TEST CODE ONLY. It:
- enumerates all positive integers below 100000 to find minima for sums 1..45;
- constructs decimal minima literally for sums through 400;
- checks the official S(20)=1074 example;
- uses a separate binary geometric-block concatenation oracle (no closed-form
  division), with partial blocks summed term by term;
- compares native S at small values, every remainder, large/random inputs and
  all Fibonacci inputs, power boundaries including values beyond 64 bits and 1000-digit inputs, and every prefix
  from index 2 to 90 (Fibonacci values come from fast doubling in the oracle).

One path-filtered GitHub Actions job builds the real C engine, compiles AXIOM
source with axc, and executes the resulting programs. Timeout: five minutes.
No self-hosted runner, schedule, external service, or secret is used.
Builds/tests must run on GitHub-hosted runners, not the owner's PC.
Validation status is reported by the PR's Actions check; derivation alone
does not count as executed evidence.
