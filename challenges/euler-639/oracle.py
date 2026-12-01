"""Independent Python reference for Project Euler 639. TEST CODE ONLY: never part of the AXIOM solver.

It shares only the identity f_k = id^k * h_k with the solver. Everything else is done differently:
- powerful numbers are enumerated as a^2 * b^3 with b squarefree (unique form), not by prime layers;
- h_k(a^2 b^3) = phi_k(a) * phi_k(b / gcd(a, b)) with phi_k(n) = prod over p | n of (p^k - p^2k),
  from a distinct-prime table (numpy), not from a parent chain;
- G_k(x) = 1^k + ... + x^k by numpy cumulative sums for x <= 10^6 and by Lagrange interpolation on exact
  Python integers above that, not by the binomial recurrence modulo M.
Usage: python3 oracle.py N KMAX   prints S_1(N) .. S_KMAX(N) mod 1000000007, one per line.
"""
from math import gcd, isqrt
import sys

import numpy as np

M = 1_000_000_007


def icbrt(n):
    r = round(n ** (1 / 3))
    while r ** 3 > n:
        r -= 1
    while (r + 1) ** 3 <= n:
        r += 1
    return r


def rad_brute(n):
    r, p = 1, 2
    while p * p <= n:
        if n % p == 0:
            r *= p
            while n % p == 0:
                n //= p
        p += 1
    return r * n if n > 1 else r


def brute(n, kmax):
    rads = [rad_brute(i) for i in range(1, n + 1)]
    return [sum(pow(r, k, M) for r in rads) % M for k in range(1, kmax + 1)]


def lagrange_power_sum(k, x):
    """sum_{i=1..x} i^k exactly (as an integer, then reduced), from k+2 sample points."""
    pts = k + 2
    if x < pts:
        return sum(i ** k for i in range(1, x + 1)) % M
    ys, s = [], 0
    for i in range(pts):
        s += i ** k if i else 0
        ys.append(s)
    # L(x) = sum_j ys[j] * prod_{i != j} (x - i) / prod_{i != j} (j - i), and
    # prod_{i != j} (j - i) = (-1)^(d-j) j! (d-j)!  with d = pts - 1. Scale by d! to stay in integers.
    d = pts - 1
    pre, suf = [1] * (pts + 1), [1] * (pts + 1)
    for i in range(pts):
        pre[i + 1] = pre[i] * (x - i)
    for i in range(pts - 1, -1, -1):
        suf[i] = suf[i + 1] * (x - i)
    binom, total = 1, 0
    for j in range(pts):
        term = ys[j] * pre[j] * suf[j + 1] * binom
        total += -term if (d - j) % 2 else term
        binom = binom * (d - j) // (j + 1)
    fact = 1
    for i in range(2, d + 1):
        fact *= i
    q, r = divmod(total, fact)
    assert r == 0
    return q % M


def solve(n, kmax):
    amax = isqrt(n)
    # Distinct prime factors of every a <= amax: smallest-prime-factor sieve, then peel.
    spf = np.zeros(amax + 1, dtype=np.int64)
    for p in range(2, isqrt(amax) + 1):
        if spf[p] == 0:
            block = spf[p * p::p]
            block[block == 0] = p
    idx = np.arange(amax + 1, dtype=np.int64)
    spf[spf == 0] = idx[spf == 0]
    cols, rest = [], idx.copy()
    rest[0] = 1
    while (rest > 1).any():
        p = np.where(rest > 1, spf[rest], 1)      # next distinct prime, or 1 when done
        cols.append(p)
        while True:
            d = (p > 1) & (rest % p == 0)
            if not d.any():
                break
            rest[d] //= p[d]
    # Pairs (a, b): b squarefree, a^2 b^3 <= n.
    ms, aa, bb = [], [], []
    for b in range(1, icbrt(n) + 1):
        if any(b % (q * q) == 0 for q in range(2, isqrt(b) + 1)):
            continue
        top = isqrt(n // b ** 3)
        a = np.arange(1, top + 1, dtype=np.int64)
        ms.append(a * a * b ** 3); aa.append(a)
        g = np.gcd(a, b)
        bb.append(b // g)
    m = np.concatenate(ms); a = np.concatenate(aa); bq = np.concatenate(bb)
    x = n // m
    x0 = min(10 ** 6, n)
    small = x <= x0
    big_pos = np.nonzero(~small)[0]
    i_small = np.arange(x0 + 1, dtype=np.int64)
    out = []
    for k in range(1, kmax + 1):
        # phi_k on 0..amax from the distinct-prime columns (prime 1 contributes factor 1).
        pk = np.ones(amax + 1, dtype=np.int64)
        base = np.arange(amax + 1, dtype=np.int64) % M
        for _ in range(k):
            pk = pk * base % M
        v = (pk - pk * pk % M) % M
        v[1] = 1
        phi = np.ones(amax + 1, dtype=np.int64)
        for c in cols:
            phi = phi * v[c] % M
        h = phi[a] * phi[bq] % M
        powk = np.ones(x0 + 1, dtype=np.int64)
        for _ in range(k):
            powk = powk * (i_small % M) % M
        powk[0] = 0
        table = np.cumsum(powk) % M       # each term < M, at most 10^6 terms: fits in int64
        s = int((h[small] * table[x[small]] % M).sum() % M)
        for j in big_pos:
            s = (s + int(h[j]) * lagrange_power_sum(k, int(x[j]))) % M
        out.append(s)
    return out


if __name__ == "__main__":
    n, kmax = int(sys.argv[1]), int(sys.argv[2])
    for v in solve(n, kmax):
        print(v)
