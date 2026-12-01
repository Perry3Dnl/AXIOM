"""Independent references for Project Euler 72. TEST CODE ONLY.

Deliberately not the totient sieve the AXIOM solver uses:
- farey(n): walks the Farey sequence F_n with the next-term rule (a/b, c/d) -> (c/d, e/f),
  k = (n + b) // d, e = k*c - a, f = k*d - b, and counts the terms strictly between 0 and 1.
  Every reduced fraction with denominator <= n appears exactly once. O(|F_n|); n <= a few thousand.
- by_gcd(n): phi(d) for d <= n by counting numerators with math.gcd(a, d) == 1. O(n^2).
- pairs(n): the count of coprime pairs 1 <= a < b <= n without any per-number function:
  every pair with gcd g is g times a coprime pair with b <= n // g, so
      C(n) = sum_{g=1}^{n} P(n // g),  C(n) = n(n-1)/2,
  hence P(n) = C(n) - sum_{g=2}^{n} P(n // g), memoised over the O(sqrt n) distinct values n // g,
  with g grouped into blocks of equal n // g. About n^(3/4) work: 10^6 in well under a second.
"""
from functools import lru_cache
from math import gcd


def farey(n):
    if n < 2:
        return 0
    a, b, c, d = 0, 1, 1, n
    count = 0
    while c < d:            # (c, d) is the next term after (a, b); stop when it reaches 1/1
        count += 1
        k = (n + b) // d
        a, b, c, d = c, d, k * c - a, k * d - b
    return count


def by_gcd(n):
    return [sum(1 for a in range(1, d + 1) if gcd(a, d) == 1) if d else 0 for d in range(n + 1)]


@lru_cache(maxsize=None)
def pairs(n):
    total = n * (n - 1) // 2
    g = 2
    while g <= n:
        q = n // g
        g2 = n // q                      # largest g with the same n // g
        total -= (g2 - g + 1) * pairs(q)
        g = g2 + 1
    return total
