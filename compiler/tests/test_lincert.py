"""Linear-fact certificates: axc.py --certs=FILE output must re-check with lincert_verify.py, and the
verifier must reject tampered certificates. Local and cheap (a few seconds, no engine needed):
    python3 compiler/tests/test_lincert.py"""
import copy, glob, json, os, subprocess, sys, tempfile, unittest
from fractions import Fraction
here = os.path.dirname(os.path.abspath(__file__)); comp = os.path.dirname(here)
AXC, VERIFY = os.path.join(comp, 'axc.py'), os.path.join(comp, 'lincert_verify.py')
SOURCES = sorted(glob.glob(os.path.join(comp, 'examples', '*.axc')) + glob.glob(os.path.join(here, '*.axc')) + glob.glob(os.path.join(comp, '*.axc')))
SOURCES = [s for s in SOURCES if not s.endswith(os.path.join('examples', 'step2.axc'))]   # does not compile (pre-existing)
work = tempfile.mkdtemp()

def compile_certs(src):
    base = os.path.join(work, os.path.basename(os.path.dirname(src)) + '_' + os.path.basename(src))
    r = subprocess.run([sys.executable, '-I', AXC, src, '-o', base + '.axiom', '--certs=' + base + '.json'], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    with open(base + '.json') as f: return base, json.load(f)

def verify(doc):
    p = os.path.join(work, 'case.json')
    with open(p, 'w') as f: json.dump(doc, f)
    return subprocess.run([sys.executable, '-I', VERIFY, p], capture_output=True, text=True)

def L(k=0, **c): return {'c': {a: str(v) for a, v in c.items()}, 'k': str(k)}
def doc(*obl): return {'format': 'axiom-lincert/1', 'source': 'hand', 'obligations': list(obl)}
def farkas(goal, hyps, gm, kind='ge', side=1):
    return {'kind': kind, 'goal': goal, 'method': 'farkas', 'side': side, 'goal_mult': str(gm),
            'hyps': [{'lin': h, 'mult': str(m), 'origin': 'test'} for h, m in hyps]}

class Generated(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.docs = {s: compile_certs(s) for s in SOURCES}

    def test_all_examples_verify(self):
        total = 0
        for src, (_, d) in self.docs.items():
            r = verify(d); self.assertEqual(r.returncode, 0, src + '\n' + r.stdout)
            total += len(d['obligations'])
        self.assertGreater(total, 100)

    def test_certs_do_not_change_the_program(self):
        src = os.path.join(comp, 'examples', 'manual.axc'); base, _ = compile_certs(src)
        plain = os.path.join(work, 'plain.axiom')
        subprocess.run([sys.executable, '-I', AXC, src, '-o', plain], check=True)
        with open(plain, 'rb') as a, open(base + '.axiom', 'rb') as b: self.assertEqual(a.read(), b.read())

    def farkas_cases(self):
        for _, d in self.docs.values():
            for i, o in enumerate(d['obligations']):
                if o['method'] == 'farkas' and Fraction(o['goal_mult']) > 0 and any(h['lin']['c'] for h in o['hyps']):
                    yield d, i

    def tampered(self, mutate, applies=lambda o: True):
        n = 0
        for d, i in self.farkas_cases():
            if not applies(d['obligations'][i]): continue
            t = copy.deepcopy(d); mutate(t['obligations'][i]); t['obligations'] = [t['obligations'][i]]
            self.assertEqual(verify(t).returncode, 1, json.dumps(t['obligations'][0])); n += 1
            if n >= 25: break
        self.assertGreater(n, 5)

    def test_reject_negative_multiplier(self):
        def m(o):
            h = next(h for h in o['hyps'] if h['lin']['c']); h['mult'] = str(-Fraction(h['mult']))
        self.tampered(m)

    def test_reject_dropped_hypothesis(self):
        def m(o):
            o['hyps'].remove(next(h for h in o['hyps'] if h['lin']['c']))
        self.tampered(m)

    def test_reject_altered_goal(self):
        def m(o):
            a = next(iter(o['goal']['c'])); o['goal']['c'][a] = str(Fraction(o['goal']['c'][a]) * 2)
        self.tampered(m)

    def test_reject_altered_hypothesis(self):
        def m(o):
            h = next(h for h in o['hyps'] if h['lin']['c']); a = next(iter(h['lin']['c'])); h['lin']['c'][a] = str(Fraction(h['lin']['c'][a]) + 1)
        self.tampered(m)

    def test_reject_scaled_multiplier(self):            # a positive but wrong multiplier leaves atoms
        def m(o):
            h = next(h for h in o['hyps'] if h['lin']['c']); h['mult'] = str(Fraction(h['mult']) * 2)
        self.tampered(m)

    def test_reject_scaled_goal_multiplier(self):
        def m(o):
            o['goal_mult'] = str(Fraction(o['goal_mult']) * 2)
        self.tampered(m, lambda o: bool(o['goal']['c']))

    def test_reject_tightened_bound(self):
        # Move the goal's constant far in the direction that claims more (goal >= B instead of goal >= 0,
        # or for != the side the certificate argues from). Every real slack is far below 10^30.
        def m(o):
            o['goal']['k'] = str(Fraction(o['goal']['k']) - o['side'] * 10 ** 30)
        self.tampered(m)

    def test_honest_certificates_still_verify_one_by_one(self):
        # the tamper tests above isolate one obligation each; make sure an untouched one passes that way
        n = 0
        for d, i in self.farkas_cases():
            t = copy.deepcopy(d); t['obligations'] = [t['obligations'][i]]
            self.assertEqual(verify(t).returncode, 0, json.dumps(t['obligations'][0])); n += 1
            if n >= 10: break
        self.assertGreater(n, 5)

class Hand(unittest.TestCase):
    def ok(self, *o): r = verify(doc(*o)); self.assertEqual(r.returncode, 0, r.stdout); return r.stdout
    def no(self, *o): r = verify(doc(*o)); self.assertEqual(r.returncode, 1, r.stdout); return r.stdout

    def test_rational_step(self):                        # x >= 3 |- x - 1 >= 0
        self.assertIn('rational=1', self.ok(farkas(L(-1, x=1), [(L(-3, x=1), 1)], 1)))

    def test_overclaim_rejected(self):                   # x >= 3 does not give x - 4 >= 0
        self.no(farkas(L(-4, x=1), [(L(-3, x=1), 1)], 1))

    def test_integrality_reported(self):                 # 2x + 1 >= 0 |- x >= 0 only for integer x
        self.assertIn('integrality=1', self.ok(farkas(L(0, x=1), [(L(1, x=2), 1)], 2)))

    def test_integrality_needs_integer_target(self):
        self.assertIn('rational=1', self.ok(farkas(L('-1/2', x=1), [(L(-1, x=2), 1)], 2)))   # 2x >= 1 |- x - 1/2 >= 0
        self.no(farkas(L('-1/2', x=1), [(L(0, x=1), 1)], 1))   # x >= 0 does not give x - 1/2 >= 0 (x = 0): rounding refused

    def test_vacuous_reported(self):                     # x >= 1 and -x >= 0 contradict
        self.assertIn('vacuous=1', self.ok(farkas(L(0, y=1), [(L(-1, x=1), 1), (L(0, x=-1), 1)], 0)))

    def test_ne_sides(self):                             # x >= 2 |- x != 0 ; x <= -1 |- x != 0
        self.ok(farkas(L(0, x=1), [(L(-2, x=1), 1)], 1, 'ne', 1), farkas(L(0, x=1), [(L(-1, x=-1), 1)], 1, 'ne', -1))
        self.no(farkas(L(0, x=1), [(L(-2, x=1), 1)], 1, 'ne', -1))
        self.no(farkas(L(0, x=1), [(L(-2, x=1), 1)], 1, 'ne', True))
        self.no(farkas(L(0, x=1), [(L(-2, x=1), 1)], 1, 'ne', 1.0))
        # a float side would turn exact arithmetic into binary floating point: at x = 1 the hypothesis
        # holds and the goal is 0, yet float rounding made the combination look valid (found in review)
        self.no(farkas(L(-9007199254740993, x=9007199254740993), [(L(-9007199254740992, x=9007199254740992), 1)], 1, 'ne', 1.0))

    def test_const_and_hyp(self):
        self.ok({'kind': 'ge', 'goal': L(0), 'method': 'const'}, {'kind': 'ne', 'goal': L(-2), 'method': 'const'},
                {'kind': 'ne', 'goal': L(1, x=-1), 'method': 'hyp', 'hyp': L(-1, x=1)})
        self.no({'kind': 'ge', 'goal': L(-1), 'method': 'const'})
        self.no({'kind': 'ne', 'goal': L(0), 'method': 'const'})
        self.no({'kind': 'ne', 'goal': L(1, x=-1), 'method': 'hyp', 'hyp': L(2, x=1)})
        self.no({'kind': 'ge', 'goal': L(0, x=1), 'method': 'hyp', 'hyp': L(0, x=1)})

    def test_malformed(self):
        self.no({'kind': 'ge', 'goal': {'c': {'x': 1.5}, 'k': '0'}, 'method': 'const'})   # floats are not exact
        self.no({'kind': 'ge', 'goal': L(0), 'method': 'trust-me'})
        self.no('not an object')
        r = verify({'format': 'other', 'obligations': []}); self.assertEqual(r.returncode, 2)

class Independence(unittest.TestCase):
    def test_verifier_imports_only_stdlib(self):
        with open(VERIFY) as f: imports = [l for l in f if l.startswith(('import ', 'from '))]
        self.assertEqual(imports, ['import json, sys\n', 'from fractions import Fraction\n'])

    def test_checker_certificate_matches_its_verdict(self):
        sys.path.insert(0, comp)
        import axc
        cons = [axc.atom('x') - axc.const(3), axc.const(2) - axc.atom('x')]     # x >= 3, x <= 2
        m = axc.fm_certificate(cons); self.assertEqual(m, [1, 1]); self.assertTrue(axc.fm_infeasible(cons))
        self.assertIsNone(axc.fm_certificate([axc.atom('x') - axc.const(3)]))

if __name__ == '__main__':
    unittest.main()
