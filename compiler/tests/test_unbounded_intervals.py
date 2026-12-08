import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from axrepresentation import IntegerInterval as I


class Intervals(unittest.TestCase):
    def test_large(self):
        for bits in (32, 64, 128, 257, 1024):
            n = 1 << bits
            self.assertEqual(I(n, n).mul(I(n, n)), I(n*n, n*n))
            self.assertEqual(I(-n, n).add(I(n, n)), I(0, 2*n))
            self.assertFalse(I(n, n).shape.fits(bits, False))

    def test_unknown(self):
        self.assertEqual(I().mul(I(0, 0)), I(0, 0))
        self.assertEqual(I(0, None).add(I(1, 2)), I(1, None))
        self.assertEqual(I(None, 3).neg(), I(-3, None))
        self.assertEqual(I(0, None).mul(I(1, 2)), I(0, None))
        self.assertEqual(I(0, 1).widen(I(0, 2)), I(0, None))
        self.assertEqual(I(0, 1).widen(I(-1, 1)), I(None, 1))
        self.assertEqual(I().join(I(1, 2)), I())

    def test_partial_products(self):
        self.assertEqual(I(2, None).mul(I(3, None)), I(6, None))
        self.assertEqual(I(None, -2).mul(I(None, -3)), I(6, None))
        self.assertEqual(I(None, -2).mul(I(3, None)), I(None, -6))
        self.assertEqual(I(None, 0).mul(I(0, None)), I(None, 0))
        self.assertEqual(I(None, 0).mul(I(None, 0)), I(0, None))
        self.assertEqual(I().mul(I(-1, 1)), I())
        endpoints = [None, -4, -1, 0, 1, 4]
        intervals = [I(a, b) for a in endpoints for b in endpoints
                     if a is None or b is None or a <= b]
        for x in intervals:
            for y in intervals:
                result = x.mul(y)
                xs = [a for a in range(-12, 13)
                      if (x.lo is None or a >= x.lo) and (x.hi is None or a <= x.hi)]
                ys = [b for b in range(-12, 13)
                      if (y.lo is None or b >= y.lo) and (y.hi is None or b <= y.hi)]
                for a in xs:
                    for b in ys:
                        self.assertTrue(result.lo is None or result.lo <= a*b, (x, y, a, b))
                        self.assertTrue(result.hi is None or a*b <= result.hi, (x, y, a, b))

    def test_quotient_remainder_and_roots(self):
        from math import isqrt
        for lo in range(-12, 13):
            for hi in range(lo, 13):
                for d in range(1, 9):
                    values = list(range(lo, hi+1))
                    self.assertEqual(I(lo, hi).floor_div(d), I(min(v//d for v in values), max(v//d for v in values)))
                    self.assertEqual(I(lo, hi).mod(d), I(min(v%d for v in values), max(v%d for v in values)))
        self.assertEqual(I(None, -1).floor_div(3), I(None, -1))
        self.assertEqual(I().mod(1), I(0, 0))
        self.assertEqual(I(1, None).floor_div(2), I(0, None))
        n = 1 << 1024
        self.assertEqual(I(n, n*n).isqrt(), I(isqrt(n), n))
        self.assertEqual(I(0, None).isqrt(), I(0, None))
        for bad in (0, -1):
            with self.assertRaises(ValueError):
                I().floor_div(bad)
            with self.assertRaises(ValueError):
                I().mod(bad)
        for bad in (I(), I(-1, 4)):
            with self.assertRaises(ValueError):
                bad.isqrt()

    def test_exhaustive(self):
        intervals = [I(a, b) for a in range(-4, 5) for b in range(a, 5)]
        for x in intervals:
            for y in intervals:
                for method, operation in (("add", lambda a,b:a+b),
                                          ("sub", lambda a,b:a-b),
                                          ("mul", lambda a,b:a*b)):
                    values = [operation(a,b) for a in range(x.lo,x.hi+1)
                              for b in range(y.lo,y.hi+1)]
                    self.assertEqual(getattr(x,method)(y), I(min(values),max(values)))

if __name__ == "__main__":
    unittest.main()
