"""Independent references for Project Euler 78. TEST CODE ONLY.

Deliberately not the pentagonal recurrence the AXIOM solver uses:
- brute(n): exact p(0..n-1) by the coin-change DP over largest part (big integers, no modulus).
- table(n, d): p(0..n-1) mod d by the same coin-change DP, vectorised in numpy: for every part
  size k, dp_new[j] = dp[j] + dp_new[j - k] is a cumulative sum along each residue class mod k.
  O(n^2) element operations, done in numpy; n = 60,000 takes seconds.
- first(d, n): least i >= 1 below n with p(i) = 0 mod d, from table().
"""
import numpy as np


def brute(n):
    dp = [1] + [0] * (n - 1)
    for k in range(1, n):
        for j in range(k, n):
            dp[j] += dp[j - k]
    return dp


def table(n, d):
    dp = np.zeros(n, dtype=np.int64)
    dp[0] = 1 % d
    for k in range(1, n):
        rows = -(-n // k)
        pad = np.zeros(rows * k, dtype=np.int64)
        pad[:n] = dp
        # Column r holds dp[r], dp[r+k], ...; values < d <= 10^6 and at most n rows: no int64 overflow.
        pad = np.cumsum(pad.reshape(rows, k), axis=0) % d
        dp = pad.reshape(-1)[:n].copy()
    return [int(v) for v in dp]


def first(d, n):
    t = table(n, d)
    return next((i for i in range(1, n) if t[i] == 0), None)
