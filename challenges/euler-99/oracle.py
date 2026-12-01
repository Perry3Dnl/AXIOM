"""Independent references for Project Euler 99 (largest exponential). TEST CODE ONLY, plain Python.

PROVISIONAL: written by the solver's author, so it is independent in method, not in authorship. The
oracle GPT offered on PR #15 (primitive perfect-power normalization, high-precision Decimal intervals,
adversarial near-ties) can replace or extend it.

Deliberately different from solver.axc:
- parsing with str.splitlines/str.split/int;
- logarithms: Decimal natural logs (ln is correctly rounded, so a margin of a few units in the last
  place bounds the error), not a fixed-point log2 from squarings;
- exact equality by prime factorization (b^e = prod p^(a*e)), not by integer roots;
- small inputs: Python's exact integer powers.
"""
from decimal import Decimal, localcontext


def parse(text):
    """[(b, e)] from 'b,e' lines; blank lines and spaces/CR ignored. Raises ValueError otherwise."""
    out = []
    for line in text.splitlines():
        line = "".join(line.split())
        if not line:
            continue
        fs = line.split(",")
        if len(fs) != 2 or not all(f.isascii() and f.isdigit() for f in fs):
            raise ValueError(f"bad line: {line!r}")
        out.append((int(fs[0]), int(fs[1])))
    return out


def factor(n):
    """{prime: multiplicity} by trial division (n >= 1)."""
    f, d = {}, 2
    while d * d <= n:
        while n % d == 0:
            f[d] = f.get(d, 0) + 1
            n //= d
        d += 1 if d == 2 else 2
    if n > 1:
        f[n] = f.get(n, 0) + 1
    return f


def signature(b, e):
    """b^e as a prime-exponent map; the value 1 (b == 1 or e == 0) is the empty map."""
    if b == 1 or e == 0:
        return ()
    return tuple(sorted((p, a * e) for p, a in factor(b).items()))


def compare(x, y):
    """-1, 0, 1 for x[0]^x[1] against y[0]^y[1] (bases >= 1)."""
    if signature(*x) == signature(*y):
        return 0
    prec = 30
    while True:
        with localcontext() as ctx:
            ctx.prec = prec
            a = Decimal(x[1]) * Decimal(x[0]).ln()
            b = Decimal(y[1]) * Decimal(y[0]).ln()
            # ln is within 1 ulp of the true value, the product with an exact integer adds 1/2 ulp more:
            # a margin of 4 ulps of the larger magnitude is safe.
            margin = (abs(a) + abs(b) + 1) * Decimal(10) ** (-prec + 1) * 4
            if a + margin < b:
                return -1
            if a > b + margin:
                return 1
        prec *= 2
        if prec > 20000:
            raise ArithmeticError(f"cannot separate {x} and {y}")


def best(pairs):
    """Index (from 0) of the greatest power, the first on a tie."""
    k = 0
    for i in range(1, len(pairs)):
        if compare(pairs[i], pairs[k]) > 0:
            k = i
    return k


def best_exact(pairs):
    """The same with exact integer powers (small exponents only)."""
    vs = [b ** e for b, e in pairs]
    return vs.index(max(vs))


def near_ties(b1, b2, emax):
    """Exponent pairs (e1, e2) with e1 * ln b1 close to e2 * ln b2: the continued-fraction convergents of
    ln b2 / ln b1 with both exponents at most emax."""
    with localcontext() as ctx:
        ctx.prec = 80
        x = Decimal(b2).ln() / Decimal(b1).ln()
        out, h0, h1, k0, k1 = [], 0, 1, 1, 0
        for _ in range(60):
            a = int(x)
            h0, h1 = h1, a * h1 + h0
            k0, k1 = k1, a * k1 + k0
            if h1 > emax or k1 > emax:
                break
            if k1 >= 1:
                out.append((h1, k1))   # b1^h1 ~ b2^k1
            frac = x - a
            if frac == 0:
                break
            x = 1 / frac
    return out
