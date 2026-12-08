import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from axrepresentation import integer_shape, constant_reduction


class RepresentationTests(unittest.TestCase):
    def test_boundaries(self):
        for width in (1, 8, 16, 32, 64, 128, 257, 1024):
            self.assertTrue(integer_shape(0, (1 << width) - 1).fits(width, False))
            self.assertFalse(integer_shape(0, 1 << width).fits(width, False))
            self.assertTrue(integer_shape(-(1 << (width - 1)),
                                          (1 << (width - 1)) - 1).fits(width, True))
            self.assertFalse(integer_shape(-(1 << (width - 1)) - 1, 0).fits(width, True))

    def test_small_intervals(self):
        for lo in range(-32, 33):
            for hi in range(lo, 33):
                for width in range(1, 9):
                    for signed in (False, True):
                        lower = -(1 << (width - 1)) if signed else 0
                        upper = (1 << (width - int(signed))) - 1
                        self.assertEqual(integer_shape(lo, hi).fits(width, signed),
                                         lower <= lo <= hi <= upper)

    def test_unknown(self):
        for lo, hi in ((None, None), (0, None), (None, 42)):
            self.assertIsNone(integer_shape(lo, hi).bits)
            self.assertFalse(integer_shape(lo, hi).fits(4096, True))

    def test_constant_reduction(self):
        for count in (0, 1, 17, 1 << 200):
            for value in (-100, 0, 255, 1 << 300):
                self.assertEqual(constant_reduction("len", count, value), count)
                self.assertEqual(constant_reduction("sum", count, value), count * value)
        with self.assertRaises(ValueError):
            constant_reduction("sum", -1, 1)
        with self.assertRaises(ValueError):
            constant_reduction("unknown", 1, 1)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            integer_shape(2, 1)
        self.assertFalse(integer_shape(0, 0).fits(0, False))


if __name__ == "__main__":
    unittest.main()
