"""Independent references for Project Euler 60 (prime pair sets). TEST CODE ONLY.

Shares no code and no method with solver.axc:
- is_prime: Miller-Rabin with the seven bases 2, 325, 9375, 28178, 450775, 9780504, 1795265022, which
  is exact for every n < 2^64 (Jim Sinclair's set), on Python's built-in pow(b, e, m). The solver uses
  bases 2, 3, 5, 7, 11 and its own powmod.
- trial_prime: plain trial division, for small numbers.
- min_clique: every prime below lim; the pair graph as adjacency sets, all pairs tested; then cliques
  are grown by intersecting neighbour sets in increasing order, with no sum pruning: every k-clique is
  listed and the least sum taken.
- brute_force: every k-subset of the primes below a small lim, checked pair by pair with trial division.
"""
from itertools import combinations

BASES = (2, 325, 9375, 28178, 450775, 9780504, 1795265022)


def trial_prime(n):
    if n < 2:
        return False
    d = 2
    while d * d <= n:
        if n % d == 0:
            return False
        d += 1
    return True


def is_prime(n):
    if n < 2:
        return False
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        if n % p == 0:
            return n == p
    assert n < 1 << 64
    d, s = n - 1, 0
    while d % 2 == 0:
        d //= 2
        s += 1
    for a in BASES:
        a %= n
        if a == 0:
            continue
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(s - 1):
            x = x * x % n
            if x == n - 1:
                break
        else:
            return False
    return True


def primes_below(lim):
    return [p for p in range(2, lim) if trial_prime(p)] if lim < 5000 else _sieve(lim)


def _sieve(lim):
    flags = bytearray([1]) * lim
    flags[0:2] = b"\0\0"
    for i in range(2, int(lim ** 0.5) + 1):
        if flags[i]:
            flags[i * i::i] = bytearray(len(range(i * i, lim, i)))
    return [i for i in range(lim) if flags[i]]


def pair(p, q, prime=is_prime):
    return prime(int(f"{p}{q}")) and prime(int(f"{q}{p}"))


def min_clique(k, lim):
    """Least sum of k primes below lim that are pairwise pairs, or None."""
    ps = primes_below(lim)
    nb = {p: {q for q in ps if q > p and pair(p, q)} for p in ps}
    best = None

    def grow(clique, cand):
        nonlocal best
        if len(clique) == k:
            s = sum(clique)
            best = s if best is None else min(best, s)
            return
        for q in sorted(cand):
            grow(clique + [q], cand & nb[q])

    for p in ps:
        grow([p], nb[p])
    return best


def brute_force(k, lim):
    ps = primes_below(lim)
    sums = [sum(c) for c in combinations(ps, k) if all(pair(a, b, trial_prime) for a, b in combinations(c, 2))]
    return min(sums) if sums else None
