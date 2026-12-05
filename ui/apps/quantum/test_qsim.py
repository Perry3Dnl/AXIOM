"""Checks the quantum demo's simulator (qsim.axc) as ARM64 machine code (Unicorn) against an independent
floating-point model (numpy) and against exact facts: H H = I, T^8 = I, a circuit followed by
its inverse returns the very same integers, Grover's exact 1 and 121/128, exact QFT phases.
Run: python3 -m unittest ui/apps/quantum/test_qsim.py  (needs unicorn==2.1.2, numpy)."""
import math, random, unittest, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools'))
import numpy as np
import unicorn_run as harness

R = 64                       # region start in the buffer
W = np.exp(1j * math.pi / 4)
M = harness.Machine(words=40000)

def amps(r=R):
    n = M.load(r); dim = 1 << n; base = r + 32
    v = np.array([sum(M.load(base + 4 * x + e) * W ** e for e in range(4)) for x in range(dim)])
    return v / np.linalg.norm(v)

def raw(r=R):
    return [M.load(r + 32 + i) for i in range(4 * (1 << M.load(r)))]

class Model:
    """Plain complex state vector (the textbook way, with rounding)."""
    def __init__(self, n): self.n = n; self.v = np.zeros(1 << n, complex); self.v[0] = 1
    def op(self, kind, t, a, cm):
        n, v = self.n, self.v
        mats = {1: np.array([[1, 1], [1, -1]]) / math.sqrt(2), 2: np.array([[0, 1], [1, 0]]),
                3: np.array([[0, -1j], [1j, 0]]), 4: np.array([[1, 0], [0, W ** a]])}
        if kind in mats:
            g = mats[kind]; s = 1 << t
            for i in range(1 << n):
                if i & s == 0 and i & cm == cm:
                    x, y = v[i], v[i | s]; v[i], v[i | s] = g[0, 0] * x + g[0, 1] * y, g[1, 0] * x + g[1, 1] * y
        elif kind == 5:
            for i in range(1 << n):
                if (i >> t) & 1 and not (i >> a) & 1 and i & cm == cm:
                    j = i - (1 << t) + (1 << a); v[i], v[j] = v[j], v[i]

def random_op(rng, n, gates=(1, 2, 3, 4, 5)):
    kind = rng.choice(gates if n > 1 else [g for g in gates if g != 5]); t = rng.randrange(n)
    a = rng.randrange(8) if kind == 4 else 0
    if kind == 5: a = rng.choice([q for q in range(n) if q != t])
    free = [q for q in range(n) if q != t and not (kind == 5 and q == a)]
    cm = sum(1 << q for q in free if rng.random() < 0.25)
    return kind, t, a, cm

def write_prog(at, ops):
    for k, op in enumerate(ops):
        for i, v in enumerate(op): M.store(at + 4 * k + i, v)

PROG = 30000

class Engine(unittest.TestCase):
    def init(self, n, r=R):
        self.assertEqual(M.call('q_init', r, n, 20000), 1)

    def test_random_circuits_match_model(self):
        rng = random.Random(7)
        for trial in range(40):
            n = rng.randint(1, 5); self.init(n); model = Model(n)
            for _ in range(rng.randint(1, 25)):
                op = random_op(rng, n)
                ok = M.call('q_swap', R, op[1], op[2], op[3]) if op[0] == 5 else M.call('q_gate', R, op[0], op[1], op[2], op[3])
                self.assertEqual(ok, 1); model.op(*op)
            self.assertLess(np.abs(amps() - model.v).max(), 1e-9, (trial, n))
            for x in range(1 << n):
                self.assertLessEqual(abs(M.call('q_ppm', R, x) - abs(model.v[x]) ** 2 * 1e6), 2)
            # the norm is the exact sum of the exact probabilities
            self.assertEqual(sum(M.call('q_prob_p', R, x) for x in range(1 << n)), M.load(R + 4))
            self.assertEqual(sum(M.call('q_prob_q', R, x) for x in range(1 << n)), M.load(R + 5))

    def test_h_twice_and_t_eight_times_are_exactly_identity(self):
        self.init(3)
        M.call('q_gate', R, 1, 0, 0, 0); M.call('q_gate', R, 4, 0, 1, 0); M.call('q_gate', R, 1, 2, 0, 1)
        before = raw()
        for _ in range(500): M.call('q_gate', R, 1, 1, 0, 0)          # 500 H on qubit 1
        self.assertEqual(raw(), before)
        for _ in range(8): M.call('q_gate', R, 4, 0, 1, 0)            # T^8
        self.assertEqual(raw(), before)

    def test_program_then_inverse_returns_the_same_integers(self):
        rng = random.Random(3)
        for n in (2, 4, 6):
            self.init(n); ops = [random_op(rng, n) for _ in range(30)]; write_prog(PROG, ops)
            self.assertEqual(M.call('q_run', R, PROG, len(ops)), len(ops))
            self.assertEqual(M.call('q_reversible', PROG, len(ops)), 1)
            for _ in range(5):
                self.assertEqual(M.call('q_run_inverse', R, PROG, len(ops)), len(ops))
                self.assertEqual(raw()[:4], [1, 0, 0, 0]); self.assertEqual(set(raw()[4:]), {0})
                M.call('q_run', R, PROG, len(ops))

    def grover(self, n, marked, rounds):
        self.init(n); allq = (1 << n) - 1; ops = [(1, t, 0, 0) for t in range(n)]
        for _ in range(rounds):
            ops += [(2, t, 0, 0) for t in range(n) if not (marked >> t) & 1]
            ops += [(4, n - 1, 4, allq ^ (1 << (n - 1)))]
            ops += [(2, t, 0, 0) for t in range(n) if not (marked >> t) & 1]
            ops += [(1, t, 0, 0) for t in range(n)] + [(2, t, 0, 0) for t in range(n)]
            ops += [(4, n - 1, 4, allq ^ (1 << (n - 1)))]
            ops += [(2, t, 0, 0) for t in range(n)] + [(1, t, 0, 0) for t in range(n)]
        write_prog(PROG, ops); self.assertEqual(M.call('q_run', R, PROG, len(ops)), len(ops))
        return [M.call('q_exact', R, marked, k) for k in range(4)]

    def test_grover_exact(self):
        self.assertEqual(self.grover(2, 2, 1), [1, 0, 1, 1])           # probability exactly 1
        self.assertEqual(self.grover(3, 5, 2), [121, 0, 128, 1])       # exactly 121/128

    def test_qft_phases_are_exact(self):
        self.init(3)
        ops = [(2, 0, 0, 0), (1, 2, 0, 0), (4, 2, 2, 2), (4, 2, 1, 1), (1, 1, 0, 0), (4, 1, 2, 1), (1, 0, 0, 0), (5, 0, 2, 0)]
        write_prog(PROG, ops); M.call('q_run', R, PROG, len(ops))
        for x in range(8): self.assertEqual([M.call('q_exact', R, x, k) for k in range(3)], [1, 0, 8])
        # every amplitude is a pure power of w (one nonzero coefficient, all equal size)
        coefs = raw(); self.assertEqual(sorted({abs(c) for c in coefs}), [0, 1])
        self.assertEqual(sum(1 for c in coefs if c), 8)

    def test_exact_fraction_with_sqrt2(self):
        self.init(1); M.call('q_gate', R, 1, 0, 0, 0); M.call('q_gate', R, 4, 0, 1, 0); M.call('q_gate', R, 1, 0, 0, 0)
        # H T H |0>: P(0) = (2 + sqrt2) / 4
        self.assertEqual([M.call('q_exact', R, 0, k) for k in range(4)], [2, 1, 4, 1])
        self.assertEqual([M.call('q_exact', R, 1, k) for k in range(4)], [2, -1, 4, 1])

    def test_sign_and_square_compare(self):
        rng = random.Random(1)
        for _ in range(400):
            a = rng.randrange(1 << rng.randint(1, 62)); b = rng.randrange(1 << rng.randint(1, 61))
            want = (a * a > 2 * b * b) - (a * a < 2 * b * b)
            self.assertEqual(M.call('r2_sqcmp', a, b), want)
            sa, sb = a * rng.choice([1, -1]), b * rng.choice([1, -1])
            s = sa * sa - 2 * sb * sb
            exact = 0 if sa == sb == 0 else (1 if (sa >= 0 and sb >= 0) else -1 if (sa <= 0 and sb <= 0) else
                                            (1 if (sa > 0) == (s > 0) else -1))
            self.assertEqual(M.call('r2_sign', sa, sb), exact, (sa, sb))

    def test_sampling_follows_exact_probabilities(self):
        self.init(2); M.call('q_seed', R, 12345)
        M.call('q_gate', R, 1, 0, 0, 0); M.call('q_gate', R, 4, 0, 1, 0); M.call('q_gate', R, 1, 0, 0, 0)
        M.call('q_gate', R, 1, 1, 0, 0)
        counts = [0] * 4; shots = 3000
        for _ in range(shots): counts[M.call('q_sample', R)] += 1
        p = [(2 + math.sqrt(2)) / 8, (2 - math.sqrt(2)) / 8] * 2
        p = [p[0], p[1], p[0], p[1]]
        for x in range(4): self.assertLess(abs(counts[x] / shots - p[x]), 0.03, counts)

    def test_measurement_collapses_exactly(self):
        for seed in range(1, 30):
            self.init(3); M.call('q_seed', R, seed)
            M.call('q_gate', R, 1, 0, 0, 0); M.call('q_gate', R, 2, 1, 0, 1); M.call('q_gate', R, 2, 2, 0, 1)  # GHZ
            o = M.call('q_measure', R, 1)
            self.assertIn(o, (0, 1)); self.assertEqual(M.load(R + 8 + 1), o)
            want = 7 if o else 0
            self.assertEqual(M.call('q_exact', R, want, 0), 1); self.assertEqual(M.call('q_exact', R, want, 2), 1)
            self.assertEqual(M.call('q_measure_all', R), want)

    def test_teleportation_with_mid_circuit_measurement(self):
        # send H T|0> from qubit 0 to qubit 2; measured qubits then control the corrections
        for seed in range(1, 20):
            self.init(3); M.call('q_seed', R, seed * 7919)
            ops = [(1, 0, 0, 0), (4, 0, 1, 0), (1, 1, 0, 0), (2, 2, 0, 2), (2, 1, 0, 1), (1, 0, 0, 0),
                   (6, 0, 0, 0), (6, 1, 0, 0), (2, 2, 0, 2), (4, 2, 4, 1)]
            write_prog(PROG, ops); self.assertEqual(M.call('q_run', R, PROG, len(ops)), len(ops))
            v = amps(); m = M.load(R + 8) | (M.load(R + 9) << 1)
            got = np.array([v[m], v[m | 4]]); want = np.array([1, W]) / math.sqrt(2)
            self.assertAlmostEqual(abs(np.vdot(got, want)), 1.0, places=12)

    def test_refusals_leave_the_state_alone(self):
        self.init(2); before = raw()
        self.assertEqual(M.call('q_gate', R, 1, 2, 0, 0), 0); self.assertEqual(M.load(R + 7), 1)
        self.assertEqual(M.call('q_gate', R, 2, 0, 0, 1), 0)       # control on its own target
        self.assertEqual(M.call('q_swap', R, 1, 1, 0), 0)
        self.assertEqual(raw(), before)
        self.assertEqual(M.call('q_init', R, 16, 10 ** 6), 0)
        self.assertEqual(M.call('q_init', R, 4, 50), 0)            # region too small
        # growth past 2^50 is refused, not wrapped: alternate H and T on many qubits
        self.init(12); rng = random.Random(5); refused = False
        for _ in range(4000):
            t = rng.randrange(12); snap = (M.load(R + 4), M.load(R + 5))
            if M.call('q_gate', R, 1, t, 0, 0) == 0:
                refused = True; self.assertEqual((M.load(R + 4), M.load(R + 5)), snap); break
            M.call('q_gate', R, 4, t, 1, 0)
            if rng.random() < 0.5: M.call('q_gate', R, 2, (t + 1) % 12, 0, 1 << t)
        self.assertTrue(refused)

    def test_regions_anywhere(self):
        for r in (0, 777, 20001):
            self.init(2, r); M.call('q_gate', r, 1, 0, 0, 0); M.call('q_gate', r, 2, 1, 0, 1)
            self.assertEqual([M.call('q_exact', r, 3, k) for k in range(3)], [1, 0, 2])
        self.init(2, 100); M.call('q_init', 5000, 2, 100)
        M.call('q_gate', 100, 1, 0, 0, 0); self.assertEqual(M.call('q_copy', 100, 5000), 1)
        self.assertEqual(M.call('q_same', 100, 5000), 1); M.call('q_gate', 5000, 4, 0, 1, 0)
        self.assertEqual(M.call('q_same', 100, 5000), 0)

if __name__ == '__main__':
    unittest.main()
