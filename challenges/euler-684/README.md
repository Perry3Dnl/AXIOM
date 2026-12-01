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

solver.axc computes powers by repeated squaring, reducing after each
multiplication. It generates Fibonacci numbers exactly in a fold and reduces
only the accumulated checksum. It never loops up to a Fibonacci value,
constructs a gigantic decimal integer, or uses a Python solver.

The power loop is explicitly bounded at 64 steps, accepting nonnegative
exponents below 2^64. prefix accepts indices 2..90. S accepts nonnegative
n with floor(n/9)<2^64. All challenge inputs fit: f_90 is
2,880,067,194,370,816,120. Complexity is O(sum(log(f_i))) modular operations,
with constant-size loop state; the 64-bit bound is explicit, not unbounded.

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
  all Fibonacci inputs, power boundaries including 2^64-1, and every prefix
  from index 2 to 90 (Fibonacci values come from fast doubling in the oracle).

One path-filtered GitHub Actions job builds the real C engine, compiles AXIOM
source with axc, and executes the resulting programs. Timeout: five minutes.
No self-hosted runner, schedule, external service, or secret is used.
Builds/tests must run on GitHub-hosted runners, not the owner's PC.
Validation status is reported by the PR's Actions check; derivation alone
does not count as executed evidence.
