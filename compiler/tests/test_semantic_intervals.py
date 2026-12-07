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


if __name__ == '__main__':
    unittest.main()
