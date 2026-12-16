import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from axfacts import I, semantic_integer_intervals
from axrepresentation import IntegerInterval as Interval


def analyze(*instructions):
    f = SimpleNamespace(regkind={0: I, 1: I, 2: I},
                        ins=[(k, {'name': name}, args)
                             for k, (name, args) in enumerate(instructions)])
    return semantic_integer_intervals(f)


class SemanticIntervals(unittest.TestCase):
    def test_wide_product(self):
        n = 1 << 100
        facts = analyze(('LINT', [0, n]), ('MUL', [1, 0, 0]), ('RET', [1]))
        self.assertEqual(facts[2][1], Interval(n*n, n*n))

    def test_unknown_parameter(self):
        facts = analyze(('LINT', [1, 1]), ('ADD', [2, 0, 1]), ('RET', [2]))
        self.assertEqual(facts[2][2], Interval())

    def test_branch_join(self):
        facts = analyze(('JT', [0, 3]), ('LINT', [1, -8]), ('JMP', [4]),
                        ('LINT', [1, 1 << 128]), ('RET', [1]))
        self.assertEqual(facts[4][1], Interval(-8, 1 << 128))

    def test_loop(self):
        facts = analyze(('LINT', [0, 0]), ('LINT', [1, 1]),
                        ('ADD', [0, 0, 1]), ('JT', [2, 2]), ('RET', [0]))
        self.assertEqual(facts[2][0], Interval(0, None))
        self.assertEqual(facts[4][0], Interval(1, None))

    def test_unknown_write(self):
        facts = analyze(('LINT', [0, 42]), ('CALLF', [0, 1, []]), ('RET', [0]))
        self.assertEqual(facts[2][0], Interval())

    def test_loop_sign_survives_multiplication(self):
        facts = analyze(('LINT', [0, 0]), ('LINT', [1, 1]),
                        ('ADD', [0, 0, 1]), ('JT', [2, 2]),
                        ('MUL', [2, 0, 1]), ('RET', [2]))
        self.assertEqual(facts[5][2], Interval(1, None))

    def test_euclidean_division_and_roots(self):
        for a in (-((1 << 200)+3), -7, 0, 7, (1 << 200)+3):
            for b in (-11, -1, 1, 11):
                r = a % abs(b)
                q = (a-r)//b
                for op, want in (('IDIV', q), ('MOD', r)):
                    facts = analyze(('LINT', [0, a]), ('LINT', [1, b]),
                                    (op, [2, 0, 1]), ('RET', [2]))
                    self.assertEqual(facts[3][2], Interval(want, want))
        for op in ('IDIV', 'MOD'):
            facts = analyze(('LINT', [0, 7]), ('LINT', [1, 0]),
                            (op, [2, 0, 1]), ('RET', [2]))
            self.assertEqual(facts[3][2], Interval())
        for n in (0, 1, (1 << 512)-1, 1 << 512):
            from math import isqrt
            facts = analyze(('LINT', [0, n]), ('ISQRT', [1, 0]), ('RET', [1]))
            self.assertEqual(facts[2][1], Interval(isqrt(n), isqrt(n)))

    def test_real_compiler_exports_unbounded_facts(self):
        import axfacts
        import subprocess
        import tempfile
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temp:
            source, output = Path(temp)/'wide.axc', Path(temp)/'wide.axiom'
            source.write_text('wide() = (1' + '0'*100 + '+1)//3\nmain = >Out enc(Dec, wide())\n')
            subprocess.run([sys.executable, str(root/'compiler/axc.py'), str(source), '-o', str(output)],
                           check=True, capture_output=True)
            facts = axfacts.facts(output.read_bytes())
        want = (10**100+1)//3
        intervals = [v for f in facts for st in f['semantic_integer_intervals_before'].values() for v in st.values()]
        self.assertIn([want, want], intervals)


class ExactDependencyReuse(unittest.TestCase):
    def test_commutative_and_ordered(self):
        from axc import FnCode
        f = FnCode(2)
        f.emit_exact('MUL', 2, 0, 1)
        f.emit_exact('MUL', 3, 1, 0)
        f.emit_exact('SUB', 4, 0, 1)
        f.emit_exact('SUB', 5, 1, 0)
        f.emit_exact('NEG', 6, 4)
        f.emit_exact('NEG', 7, 4)
        self.assertEqual(f.ins, [
            ('MUL', (2, 0, 1)), ('MOVE', (3, 2)),
            ('SUB', (4, 0, 1)), ('SUB', (5, 1, 0)),
            ('NEG', (6, 4)), ('MOVE', (7, 6))])

    def test_barriers_and_overwrites(self):
        from axc import FnCode
        for barrier in ('label', 'write', 'effect', 'inplace', 'result'):
            f = FnCode(2)
            f.emit_exact('MUL', 2, 0, 1)
            if barrier == 'label':
                f.place(f.label())
            elif barrier == 'write':
                f.emit('LINT', 0, 9)
            elif barrier == 'effect':
                f.emit('OUT', 2)
            elif barrier == 'inplace':
                f.emit_exact('ADD', 0, 0, 1)
            else:
                f.emit_exact('NEG', 2, 1)
            f.emit_exact('MUL', 3, 0, 1)
            self.assertEqual(f.ins[-1], ('MUL', (3, 0, 1)), barrier)

    def test_truncate_forgets_removed_definitions(self):
        from axc import FnCode
        f = FnCode(2)
        mark = len(f.ins)
        f.emit_exact('MUL', 2, 0, 1)
        f.truncate(mark)
        f.emit_exact('MUL', 3, 0, 1)
        self.assertEqual(f.ins, [('MUL', (3, 0, 1))])

    def test_actual_compiler_reuses_product(self):
        import subprocess
        import tempfile
        import axfacts
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temp:
            src, dst = Path(temp)/'reuse.axc', Path(temp)/'reuse.axiom'
            src.write_text('product(a:I,b:I) = a*b+b*a\nmain = >Out enc(Dec, product(123,456))\n')
            subprocess.run([sys.executable, str(root/'compiler/axc.py'), str(src),
                            '-o', str(dst)], check=True, capture_output=True)
            funcs, _, _ = axfacts.decode(dst.read_bytes())
            self.assertTrue(any(
                [e['name'] for _, e, _ in f.ins].count('MUL') == 1
                and any(e['name'] == 'MOVE' for _, e, _ in f.ins)
                and any(e['name'] == 'ADD' for _, e, _ in f.ins)
                for f in funcs))


if __name__ == '__main__':
    unittest.main()
