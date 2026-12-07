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
        self.assertEqual(I(0, None).mul(I(1, 2)), I())
        self.assertEqual(I(0, 1).widen(I(0, 2)), I(0, None))
        self.assertEqual(I(0, 1).widen(I(-1, 1)), I(None, 1))
        self.assertEqual(I().join(I(1, 2)), I())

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
