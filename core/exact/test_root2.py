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
    def test_native_scalar_arithmetic_and_fixture(self):
        # AXIOM assertions plus an independent Euclidean oracle. Both native
        # targets, optimized and reference lowering; no hosted engine.
        sys.path.insert(0, str(harness.ROOT / 'core/native/x64'))
        from test_parity import X64Machine, MASK
        keep = (harness.direct.OPTIMIZE, harness.direct.BUFFER_WORDS)
        fixture = (harness.ROOT / 'core/exact/tests/native_arithmetic.axc').read_text()
        source = harness.ROOT2 + '\n' + fixture
        low, high = -(1 << 63), (1 << 63)-1
        edges = (low, low+1, -high, -7, -1, 0, 1, 7, high-1, high)
        cases = [(a, b) for a in edges for b in edges if b]
        rng = random.Random(127)
        cases += [(rng.randrange(low, high+1), rng.choice((-1, 1))*rng.randrange(1, high+1)) for _ in range(300)]
        try:
            for optimize in (False, True):
                harness.direct.OPTIMIZE = optimize
                arm = harness.Machine(source+'\n'+harness.STUB, words=64, engine=False)
                x64 = X64Machine(source, optimize, 64)
                self.assertEqual(arm.call('native_test'), 0)
                self.assertEqual(x64.call('axiom:native_test'), 0)
                self.assertFalse(x64.fault)
                for a, b in cases:
                    remainder = a % abs(b)
                    quotient = (a-remainder)//b
                    for name, want in (('test_mod', remainder), ('r2_div', quotient)):
                        if want > high:  # MIN/-1 quotient: explicit native overflow
                            with self.assertRaisesRegex(AssertionError, 'native fault'):
                                arm.call(name, a, b)
                            x64.call('axiom:'+name, a, b)
                            self.assertTrue(x64.fault)
                        else:
                            self.assertEqual(arm.call(name, a, b), want, (name,a,b,optimize))
                            self.assertEqual(x64.call('axiom:'+name, a, b), want & MASK, (name,a,b,optimize))
                            self.assertFalse(x64.fault)
                    if b > 0:
                        want = -((-a)//b)
                        self.assertEqual(arm.call('r2_ceil',a,0,b),want)
                        self.assertEqual(x64.call('axiom:r2_ceil',a,0,b),want & MASK)
                        self.assertFalse(x64.fault)
                for name in ('r2_div', 'test_mod'):
                    with self.assertRaisesRegex(AssertionError, 'native fault'):
                        arm.call(name, 1, 0)
                    x64.call('axiom:'+name,1,0)
                    self.assertTrue(x64.fault)
                # The harness must refuse incomplete calls, then permit a new
                # independent call after either a fault or budget exhaustion.
                with self.assertRaisesRegex(AssertionError, 'instruction budget exhausted'):
                    arm.call('r2_floor_root2',100,limit=1)
                self.assertEqual(arm.call('r2_div',7,3),2)
                self.assertEqual(arm.call('r2_floor',12345,0,7,limit=100),1763)
        finally:
            harness.direct.OPTIMIZE, harness.direct.BUFFER_WORDS = keep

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
            self.assertEqual(M.call('r2_ceil', a, b, d), want+(b!=0 or a%d!=0), (a,b,d))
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
