"""Tests for compiler/examples/sudoku.axc (exact solution space, after Perry's SudokuSolver).

Usage: python3 compiler/tests/test_sudoku.py path/to/axiom-host   (headless; about 3 s)

Expected counts and shares come from an independent brute-force counter below.
"""
from fractions import Fraction
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"
EXAMPLE = HERE.parent / "examples" / "sudoku.axc"
SOLVED = "534678912672195348198342567859761423426853791713924856961537284287419635345286179"
PUZZLES = [
    SOLVED[:1].replace("5", ".") + SOLVED[1:],                                          # one blank
    "...6.891...21953..1.834...7....61.23...8.3.9171....8569.1.3..842.74..........6...",  # 45 blanks, 3 completions
    "...6.8.1...21.53..1.834...7.....1.23...8.3.9171....85.9.1.3..842..4..........6...",  # 50 blanks, 17 completions
]


def fits(g, i, d):
    r, c = divmod(i, 9)
    return all(g[j] != d for j in range(81)
               if j // 9 == r or j % 9 == c or (j // 27, j % 9 // 3) == (i // 27, c // 3))


def count(g):
    if 0 not in g:
        return 1
    i = g.index(0)
    return sum(count(g[:i] + [d] + g[i + 1:]) for d in range(1, 10) if fits(g, i, d))


def expected(p):
    g = [0 if ch == "." else int(ch) for ch in p]
    total = count(g)
    i = g.index(0)
    lines = [f"completions: {total}", f"cell r{i // 9 + 1}c{i % 9 + 1}:"]
    for d in range(1, 10):
        if fits(g, i, d):
            n = count(g[:i] + [d] + g[i + 1:])
            if n:
                q = Fraction(n, total)
                lines.append(f"  {d}: {q.numerator if q.denominator == 1 else f'{q.numerator}/{q.denominator}'}"
                             + (" (certain)" if n == total else ""))
    return "\n".join(lines) + "\n"


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = str(Path(sys.argv[1]).resolve())
    failures = []

    def check(name, cond, detail=""):
        print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    with tempfile.TemporaryDirectory(prefix="axiom-sudoku-") as tmp:
        prog = Path(tmp) / "sudoku.axiom"
        c = subprocess.run([sys.executable, "-I", str(AXC), str(EXAMPLE), "-o", str(prog)], capture_output=True, text=True)
        check("example compiles", c.returncode == 0, c.stderr)
        if c.returncode != 0:
            return 1

        def run(text):
            return subprocess.run([host, str(prog)], input=text + "\n", capture_output=True, text=True, timeout=120)

        for p in PUZZLES:
            r = run(p)
            want = expected(p)
            check(f"{p.count('.')} blanks: exact count and shares", r.returncode == 0 and r.stdout == want,
                  f"{r.stdout!r} vs {want!r} {r.stderr}")
        r = run("55" + SOLVED[2:].replace("4", ".", 1))
        check("clashing givens end with !Clash", r.returncode != 0 and "!Clash" in r.stdout + r.stderr, r.stdout + r.stderr)
        r = run(SOLVED[:80])
        check("a short line ends with !Parse", r.returncode != 0 and "!Parse" in r.stdout + r.stderr, r.stdout + r.stderr)
        r = run(SOLVED)
        check("a full grid has one completion and stops with !Done",
              r.stdout.startswith("completions: 1\n") and "!Done" in r.stdout + r.stderr, r.stdout + r.stderr)
    print(f"{len(failures)} failure(s)" if failures else "all sudoku tests passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
