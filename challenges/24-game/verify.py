"""Verify AXIOM's emitted witnesses; never search for solutions."""
import ast
from collections import Counter
from fractions import Fraction
import sys

def evaluate(node, leaves):
    if isinstance(node, ast.Constant) and type(node.value) is int:
        leaves.append(node.value)
        return Fraction(node.value)
    if not isinstance(node, ast.BinOp):
        raise ValueError("unexpected expression")
    a, b = evaluate(node.left, leaves), evaluate(node.right, leaves)
    if isinstance(node.op, ast.Add): return a + b
    if isinstance(node.op, ast.Sub): return a - b
    if isinstance(node.op, ast.Mult): return a * b
    if isinstance(node.op, ast.Div): return a / b
    raise ValueError("unexpected operator")

lines = open(sys.argv[1], encoding="utf-8").read().splitlines()
assert len(lines) == 3, lines
for line, digits in [(lines[0], [3,3,8,8]), (lines[2], [1,3,4,6])]:
    leaves = []
    assert evaluate(ast.parse(line, mode="eval").body, leaves) == 24
    assert Counter(leaves) == Counter(digits)
    print("PASS", digits, line)
assert lines[1] == "No solution", lines[1]
print("PASS known unsolvable case [1,1,1,1]")
