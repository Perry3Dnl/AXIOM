"""Checks core/exact/root2.axc as real ARM64 code (direct.py output, run in Unicorn) against Python's
exact big integers, and shows cases where floats get the answer wrong.
Run: python3 -m unittest core/exact/test_root2.py  (needs unicorn==2.1.2)."""
import math, random, sys, unittest
from math import isqrt
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import unicorn_run as harness

M = harness.Machine(harness.ROOT2 + '\n' + harness.STUB, words=64)

def sign(a, b):   # exact sign of a + b sqrt2 with Python big integers
    if a >= 0 and b >= 0: return 0 if a == b == 0 else 1
    if a <= 0 and b <= 0: return -1
    s = a * a - 2 * b * b
    return (1 if s > 0 else -1) if a > 0 else (-1 if s > 0 else 1)

def floor_root2(b): return isqrt(2 * b * b) if b >= 0 else -isqrt(2 * b * b) - 1

def pell(limit):
    x, y = 1, 1                      # x^2 - 2 y^2 = -1, then +1, alternating
    while x < limit:
        yield x, y
        x, y = x + 2 * y, x + y

class Root2(unittest.TestCase):
    def test_sign_matches_big_integers(self):
        rng = random.Random(2)
        for _ in range(500):
            a = rng.randrange(-(1 << rng.randint(1, 61)), 1 << rng.randint(1, 61))
            b = rng.randrange(-(1 << rng.randint(1, 60)), 1 << rng.randint(1, 60))
            self.assertEqual(M.call('r2_sign', a, b), sign(a, b), (a, b))

    def test_floats_get_these_wrong_and_root2_does_not(self):
        wrong = 0
        for x, y in pell(1 << 61):
            truth = sign(x, -y)                          # is x > y sqrt2 ?
            self.assertEqual(M.call('r2_cmp', x, 0, 0, y), truth)
            by_float = (x > y * math.sqrt(2)) - (x < y * math.sqrt(2))
            wrong += by_float != truth
        self.assertGreater(wrong, 5)                     # doubles say "equal" or the wrong side
        # one to quote: floats call 131836323 and 93222358 sqrt2 equal; x^2 - 2y^2 = 1, so x is larger
        self.assertEqual(131836323 == 93222358 * math.sqrt(2), True)
        self.assertEqual(M.call('r2_cmp', 131836323, 0, 0, 93222358), 1)

    def test_floor(self):
        rng = random.Random(5)
        for _ in range(300):
            a = rng.randrange(-(1 << 40), 1 << 40); b = rng.randrange(-(1 << 40), 1 << 40); d = rng.randrange(1, 1 << 20)
            want = (a + floor_root2(b)) // d
            self.assertEqual(M.call('r2_floor', a, b, d), want, (a, b, d))
        for b in list(range(0, 2000)) + [(1 << 60) - 1, 3037000499, 1 << 59]:
            self.assertEqual(M.call('r2_floor_root2', b), isqrt(2 * b * b))

    def test_multiply_and_norm(self):
        self.assertEqual([M.call('r2_mul_a', 1, 1, 1, 1), M.call('r2_mul_b', 1, 1, 1, 1)], [3, 2])   # (1+sqrt2)^2
        self.assertEqual(M.call('r2_norm', 3, 2), 1)

    def test_rotation_is_exact(self):
        rng = random.Random(9)
        for _ in range(50):
            z = [rng.randrange(-1000, 1000) for _ in range(4)]; w = list(z)
            for turn in range(8):
                w = [M.call('w_rot', *w, 1, e) for e in range(4)]
                ang = math.pi / 4 * (turn + 1)
                x0 = z[0] + (z[1] - z[3]) / math.sqrt(2); y0 = z[2] + (z[1] + z[3]) / math.sqrt(2)
                fx = x0 * math.cos(ang) - y0 * math.sin(ang); fy = x0 * math.sin(ang) + y0 * math.cos(ang)
                self.assertLessEqual(abs(M.call('w_x', *w) - math.floor(fx)), 1)
                self.assertLessEqual(abs(M.call('w_y', *w) - math.floor(fy)), 1)
                # exact pixel: floor of (2a + (b-d) sqrt2) / 2 with big integers
                self.assertEqual(M.call('w_x', *w), (2 * w[0] + floor_root2(w[1] - w[3])) // 2)
            self.assertEqual(w, z)                       # eight turns: the very same integers
        self.assertEqual([M.call('w_rot', 5, 0, 0, 0, 2, e) for e in range(4)], [0, 0, 5, 0])  # 5 turned 90 degrees = 5i

if __name__ == '__main__':
    unittest.main()
