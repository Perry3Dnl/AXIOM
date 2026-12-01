"""scan(s0, xs, f) tests (manual §11b). Headless, a few seconds.

Usage: python3 compiler/tests/test_scan.py path/to/axiom-host
Expected values are computed here in Python from the definition
[s0, f(s0,x0), f(f(s0,x0),x1), ...]; step counts follow the §8a rule.
"""
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"
M = 1000000007


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = Path(sys.argv[1]).resolve()
    failures = []

    def check(name, cond, detail=""):
        print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    with tempfile.TemporaryDirectory(prefix="axiom-scan-") as tmp:
        work = Path(tmp)
        n = [0]

        def compile_(source):
            n[0] += 1
            src, out = work / f"p{n[0]}.axc", work / f"p{n[0]}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out)],
                               capture_output=True, text=True, timeout=60, check=False)
            return out, r

        def run(source):
            out, r = compile_(source)
            if r.returncode != 0:
                return None, r.stderr
            p = subprocess.run([str(host), str(out)], capture_output=True, text=True, timeout=60, check=False)
            return p.stdout, p.stderr

        def lines(xs):
            return "".join(f"{x}\n" for x in xs)

        # 1. Definition on a small case, including the initial state.
        out, err = run('main = >Out join([enc(Dec, v) | v <- scan(10, [1, 2, 3, -4], (s, x) -> s + x)], ",") ++ "\\n"\n')
        check("prefix sums incl. s0", out == "10,11,13,16,12\n", out or err)

        # 2. Empty input gives [s0].
        out, err = run('main = >Out enc(Dec, len(scan(7, [] : Seq[N], (s, x) -> s + x))) ++ "\\n"\n')
        check("empty xs -> [s0]", out == "1\n", out or err)

        # 3. Record state and a non-commutative step: agrees with fold on every prefix.
        src = ('St = {a:I, b:I}\n'
               'step(s:St, x:I) : St = {a:s.b, b:(s.a*3 + x) % 1000}\n'
               'main =\n'
               '  xs = [(i*i*7 + 5) % 91 | i <- 0..60];\n'
               '  s0 = {a:1, b:2} : St;\n'
               '  ys = scan(s0, xs, (s, x) -> step(s, x));\n'
               '  ok = [k | k <- 0..len(xs), fold(s0, [xs[j as N] | j <- 0..k-1], (s, x) -> step(s, x)) == ys[k as N]];\n'
               '  >Out enc(Dec, len(ok)) ++ " " ++ enc(Dec, ys[61].b) ++ "\\n"\n')
        a, b = 1, 2
        for i in range(61):
            a, b = b, (a*3 + (i*i*7 + 5) % 91) % 1000
        out, err = run(src)
        check("record state agrees with fold on every prefix", out == f"62 {b}\n", out or err)

        # 4. Steps: like fold, two per element (one call, one loop iteration), plus the budgeted call.
        out, err = run('main = c = cost(() -> scan(0, [5, 6, 7], (s, x) -> s + x)); >Out enc(Dec, c.steps) ++ "\\n"\n')
        check("steps = 2*len(xs) + 1", out == "7\n", out or err)

        # 5. Linear: 300,000 prefix sums mod M. A fold that appends to its own state is quadratic (about 100 s for 200,000).
        k = 300000
        exp, s = 0, 0
        for i in range(1, k+1):
            s = (s + i*i) % M
        t0 = time.time()
        out, err = run(f'main = t = scan(0, [i*i % {M} | i <- 1..{k}], (s, x) -> (s + x) % {M}); >Out enc(Dec, t[{k}]) ++ " " ++ enc(Dec, len(t)) ++ "\\n"\n')
        dt = time.time() - t0
        check("300,000 prefix sums, linear", out == f"{s} {k+1}\n" and dt < 10, f"{out or err} in {dt:.1f}s")

        # 6. Checker: xs must be a sequence; domain grows N -> I like fold.
        _, r = compile_('main = >Out enc(Dec, len(scan(0, 5, (s, x) -> s + x))) ++ "\\n"\n')
        check("non-sequence rejected", r.returncode != 0 and "scan runs over a sequence" in r.stderr, r.stderr)
        out, err = run('main = >Out join([enc(Dec, v) | v <- scan(0, [3, 4], (s, x) -> s - x)], ",") ++ "\\n"\n')
        check("state domain joins N to I", out == "0,-3,-7\n", out or err)

        # 7. Stride warning (manual §9) only when even() tests the range variable itself.
        _, r = compile_('main = >Out enc(Dec, len([i | i <- 0..9, even(i)])) ++ "\\n"\n')
        check("stride warning on even(i) over the range", "is a stride" in r.stderr, r.stderr)
        _, r = compile_('main = >Out enc(Dec, len([t | i <- 0..9, t <- [i * 3 + 1], even(t)])) ++ "\\n"\n')
        check("no stride warning on even() of another value", r.returncode == 0 and "is a stride" not in r.stderr, r.stderr)

    print(f"{'ALL PASS' if not failures else 'FAILURES: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
