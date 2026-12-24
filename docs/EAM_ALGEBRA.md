# EAM exact algebra: combinatorics, prime fields, Toeplitz operators, real roots

Four `axiom.*` modules, written in AXIOM, every result exact. Each public export has a complete
checked signature (`tools/test/build/axcheck --interface axiom.NAME`). Native ARM64 fixtures in
`core/exact/tests/*_test.axc` (run by `axiom-test`, workflow axiom-test.yml) compare every export with an independent reference written differently (tables
instead of identities, dense matrices instead of structure, brute force instead of algorithms).
Workflow: `.github/workflows/eam-algebra.yml`.

Hardware widths are realization constraints, not part of any contract. The native ARM64 realization
currently holds integers in int64; a value that leaves int64 stops the program with exit 3 ("beyond
this native realization"), never a wrapped or rounded answer. Where an algorithm's intermediates are
larger than its result, this is stated below.

## axiom.combinatorics (roadmap aam.reduction.006)

| Export | Meaning | Identity used instead of iteration |
|---|---|---|
| `binomial(n,k)` | C(n,k), 0 when k>n | multiplicative ratio with exact quotients, min(k,n-k) steps, no Pascal table |
| `binomial_row(n)` | C(n,0..n) | C(n,k+1) = C(n,k)(n-k)/(k+1): n steps instead of n(n+1)/2 additions |
| `multinomial(ks)` | (Σk)!/Πk! | product of binomials over prefix sums; factorials never formed |
| `catalan(n)` | C(2n,n)/(n+1) | closed form instead of the convolution recurrence |
| `stirling_second(n,k)` | S(n,k) | inclusion-exclusion (1/k!) Σ(-1)^j C(k,j)(k-j)^n: O(1) memory instead of an (n+1)(k+1) table; terms reach k^n |
| `bell(n)` | B(n) = Σ_k S(n,k) | sum of closed forms |
| `derangements(n)` | D(n) | D(n) = nD(n-1) + (-1)^n, one multiply per step |
| `binomial_mod_prime(n,k,p)` | C(n,k) mod p, p prime | Lucas' theorem: product of digit binomials in base p, so n, k far beyond where C(n,k) could be formed only need log_p(n) digit steps. p<2 is `!Range`; p must be prime (certify it with `field_prime`) |

Native fixture (7 entries): binomials and rows against Pascal's triangle for n ≤ 40 (all k ≤ n+2);
Catalan against its convolution recurrence (n ≤ 15); Stirling against the table recurrence (n ≤ 13,
the inclusion-exclusion terms k^n stay in int64 there); Bell against B(m+1) = Σ C(m,i)B(i); derangements
against D(n) = (n-1)(D(n-1)+D(n-2)) (n ≤ 18); multinomials against factorials; Lucas against the exact
binomial mod p for five primes and n ≤ 40, and for n = p^12·x+3 against the digit identity; p = 1 refused.

## axiom.finite_field (roadmap aam.types.008)

Integers modulo p, a field GF(p) when p is prime. Elements are canonical residues 0..p-1; every
integer argument is reduced with the Euclidean `%` first.

| Export | Contract |
|---|---|
| `field_prime(p)` | true iff p is prime. Deterministic Miller-Rabin with the first twelve prime bases, a proof for every p < 3317044064679887385961981 (Sorenson and Webster 2015); the contract certifies p < 2^81 and fails `!Range` above, never guessing |
| `field_add`, `field_sub`, `field_neg`, `field_mul` | ring operations, p ≥ 1 |
| `field_inverse(a,p)` | extended Euclid; `!Div0` exactly when gcd(a,p) ≠ 1 (a ≡ 0 in a field) |
| `field_divide(a,b,p)` | a·b^-1, `!Div0` as the inverse |
| `field_power(a,e,p)` | a^e for any integer e; negative e uses the inverse |
| `field_sqrt(a,p)` | all square roots, ascending: `[]`, `[r]` or `[r, p-r]`. p must be a certified prime (`!Range` otherwise). Euler's criterion decides existence, Tonelli-Shanks finds the root in O(log² p) products |

Realization: a residue product uses the direct product when p ≤ 3037000499 (p² < 2^63) and binary
doubling otherwise, whose partial sums stay below 2p; both give the same exact value, and the
doubling path keeps a 64-bit realization exact for every p < 2^62. Modular exponentiation is written
in AXIOM because the `powmod` builtin has no native lowering yet (NATIVE_GAPS).

Native fixture (6 entries): primality against trial division for all n ≤ 3000, Carmichael numbers and
strong pseudoprimes to small bases (561 ... 341550071728321) and known primes up to 2^61-1; ring
operations against their defining congruences for eight moduli; inverses against brute force for every
modulus 1..60, composites included; powers (negative too) against repeated multiplication; square roots
against brute force for 13 primes and for 998244353 (p-1 = 119·2^23, Tonelli-Shanks' longest shape);
2^61-1 products, inverses, Fermat's little theorem and square roots through the doubling path;
`field_sqrt(4,15)` refused.

## axiom.toeplitz (roadmap aam.reduction.014)

A rows×cols Toeplitz matrix has rows+cols-1 distinct entries. Its product with a vector is one slice
of a linear convolution, so the dense matrix never exists and `axiom.convolution`'s exact adaptive
product (direct, NTT, two-prime CRT or Karatsuba) does the work: O(n log n) instead of rows·cols.

| Export | Matrix |
|---|---|
| `toeplitz_apply(column,row,xs)` | T[i][j] = column[i-j] (i ≥ j), row[j-i] (j > i); column[0] = row[0] required (`!Range`) |
| `hankel_apply(h,rows,xs)` | H[i][j] = h[i+j], len(h) = rows+cols-1 |
| `circulant_apply(c,xs)` | C[i][j] = c[(i-j) mod n], the linear product folded once |
| `lower_toeplitz_compose(a,b)` | first column of L(a)·L(b), itself lower-triangular Toeplitz: composition in O(n) storage |

Native fixture (4 entries): every export against the dense matrix built entry by entry, for 30
Toeplitz and 30 Hankel shapes (1..40 rows, 1..33 columns), seven circulant sizes up to 100, and
L(a)(L(b)x) = L(compose(a,b))x for five sizes; a mismatched corner is refused.

## axiom.real_roots (roadmap aam.science.013)

Verified real root isolation for integer polynomials (coefficients constant first). All arithmetic
is integer: the polynomial is made square-free (p / gcd(p,p'), primitive), its Sturm chain is built
with sign-preserving pseudo-remainders (|lc|^k scaling keeps every sign), and signs at rational
points a/d come from homogeneous Horner sums Σ q_i a^i d^(m-i). Sturm's theorem then gives the exact
count of distinct roots in (a/d, b/d]. No floating point and no tolerance: a reported interval
contains the stated number of roots by proof, not by sampling.

| Export | Contract |
|---|---|
| `real_root_count(cs)` | number of distinct real roots; the zero polynomial is `!Range` |
| `root_count_between(cs,a,b,d)` | distinct roots x with a/d < x ≤ b/d; d ≥ 1 and a ≤ b required |
| `isolate_real_roots(cs,bits)` | flat triples [lo, hi, count]: count distinct roots in (lo/2^bits, hi/2^bits], ascending, each width one unit, inside the Cauchy bound 1 + max|c_i|/|c_n|. count > 1 only when distinct roots lie closer than 2^-bits |

Realization: pseudo-remainder coefficients and Horner sums grow with degree and with bits; under
int64 the native fixture uses degrees up to 5 and bits up to 10. Larger inputs stop with exit 3 until
native big integers exist.

Native fixture (4 entries): polynomials built from known rational roots with multiplicities (double
and triple roots, roots at interval endpoints such as 0, 1/2 and 3/4); every distinct root lies in
exactly one reported interval, intervals have width one unit and the counts match; 1/64 and 1/32
share one cell at 4 bits (count 2) and separate at 6; (x²-2)(x+1) gives three intervals with
lo² < 2·d² ≤ hi² for √2; x²+1 and constants have no roots; the zero polynomial is refused; for
(x-1)(x-2)(x-3) all 231 windows (a/4, b/4] with -4 ≤ a ≤ b ≤ 16 give the right count.

All 21 native entries passed on an ARM64 runner in [run 49668506382](https://github.com/Perry3Dnl/AXIOM/actions/runs/49668506382), tested revision 0c84b09, PR #214; every applicable workflow green.

Not claimed: time, memory or crossover measurements; native runs beyond int64.
