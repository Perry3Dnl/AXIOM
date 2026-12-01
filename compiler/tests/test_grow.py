"""grow(p, f, xs0, m) tests (manual §11b). Headless, a few seconds.

Usage: python3 compiler/tests/test_grow.py path/to/axiom-host
grow is until for lists: while p(xs) is false, append f(xs), at most m times, else !Bound.
Expected values are computed here in Python from that definition; step counts follow until's.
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

    with tempfile.TemporaryDirectory(prefix="axiom-grow-") as tmp:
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

        # 1. Definition: append f(xs) while p(xs) is false; f reads earlier entries by index.
        out, err = run('main = fib = grow(xs -> len(xs) == 12, xs -> xs[(len(xs) - 1) as N] + xs[(len(xs) - 2) as N], [0, 1], 100); '
                       '>Out join([enc(Dec, v) | v <- fib], ",") ++ "\\n"\n')
        check("Fibonacci from the prefix", out == "0,1,1,2,3,5,8,13,21,34,55,89\n", out or err)

        # 2. p true at the start: xs0 unchanged, f never called, even with m = 0.
        out, err = run('main = >Out enc(Json, grow(xs -> true, xs -> 1 // 0, [4, 5] : Seq[N], 0)) ++ "\\n"\n')
        check("p true at once -> xs0, f not called", out is not None and out.split() == ["[", "4,", "5", "]"], out or err)

        # 3. Empty start, entry i reads every earlier entry (sum of all previous + 1 = 2^i).
        out, err = run('main = >Out join([enc(Dec, v) | v <- grow(xs -> len(xs) == 10, xs -> sum(xs) + 1, [] : Seq[N], 10)], ",") ++ "\\n"\n')
        check("whole prefix visible", out == "1,2,4,8,16,32,64,128,256,512\n", out or err)

        # 4. At most m appends, else !Bound (matchable).
        out, err = run('main = >Out enc(Dec, len(grow(xs -> len(xs) == 10, xs -> 0, [] : Seq[N], 9)) ? !Bound -> 0 - 1 | v -> v) ++ " "'
                       ' ++ enc(Dec, len(grow(xs -> len(xs) == 10, xs -> 0, [] : Seq[N], 10)) ? !Bound -> 0 - 1 | v -> v) ++ "\\n"\n')
        check("m appends allowed, m+1 needed is !Bound", out == "-1 10\n", out or err)

        # 5. Steps like until: one per call of p or f, one per iteration, plus the budgeted call.
        out, err = run('main = c = cost(() -> grow(xs -> len(xs) == 3, xs -> 7, [] : Seq[N], 5)); >Out enc(Dec, c.steps) ++ "\\n"\n')
        ref, err2 = run('main = c = cost(() -> until(s -> s == 3, s -> s + 1, 0, 5)); >Out enc(Dec, c.steps) ++ "\\n"\n')
        check("steps equal until's for the same number of iterations", out is not None and out == ref, f"{out} vs {ref} {err or err2}")

        # 6. Linear: 300,000 entries, each reading two earlier ones (a(i) = a(i-1) + a(i-2)^2 mod M).
        k = 300000
        a = [1, 2]
        while len(a) < k:
            a.append((a[-1] + a[-2] * a[-2]) % M)
        t0 = time.time()
        out, err = run(f'main = t = grow(xs -> len(xs) == {k}, xs -> (n = len(xs); (xs[(n - 1) as N] + xs[(n - 2) as N] * xs[(n - 2) as N]) % {M}), [1, 2], {k}); '
                       f'>Out enc(Dec, t[{k - 1}]) ++ " " ++ enc(Dec, t[1234]) ++ "\\n"\n')
        dt = time.time() - t0
        check("300,000 entries, linear", out == f"{a[-1]} {a[1234]}\n" and dt < 10, f"{out or err} in {dt:.1f}s")

        # 6b. Failures of p or f propagate, with the list built so far discarded; budget charges the callbacks.
        out, err = run('main = >Out enc(Dec, len(grow(xs -> len(xs) == 5, xs -> 10 // (3 - len(xs)), [] : Seq[N], 5)) ? !Div0 -> 0 - 1 | !Bound -> 0 - 2 | v -> v) ++ "\\n"\n')
        check("failure of f propagates (!Div0 at the 4th entry)", out == "-1\n", out or err)
        out, err = run('main = >Out enc(Dec, len(grow(xs -> 10 // (2 - len(xs)) == 0, xs -> 1, [] : Seq[N], 5)) ? !Div0 -> 0 - 1 | !Bound -> 0 - 2 | v -> v) ++ "\\n"\n')
        check("failure of p propagates", out == "-1\n", out or err)
        out, err = run('main = >Out enc(Dec, len(budget({steps: 20}, () -> grow(xs -> len(xs) == 1000, xs -> len(xs), [] : Seq[N], 1000))) ? !Budget -> 0 - 1 | !Bound -> 0 - 2 | v -> v) ++ "\\n"\n')
        check("budget charges grow's iterations (!Budget)", out == "-1\n", out or err)

        # 7. Checker.
        _, r = compile_('main = >Out enc(Dec, len(grow(xs -> true, xs -> 1, 5, 3))) ++ "\\n"\n')
        check("non-sequence start rejected", r.returncode != 0 and "grow builds a sequence" in r.stderr, r.stderr)
        _, r = compile_('main = >Out enc(Dec, len(grow(xs -> 1, xs -> 1, [] : Seq[N], 3))) ++ "\\n"\n')
        check("condition must return B", r.returncode != 0 and "condition must return B" in r.stderr, r.stderr)
        out, err = run('main = >Out join([enc(Dec, v) | v <- grow(xs -> len(xs) == 3, xs -> 0 - len(xs), [] : Seq[N], 3)], ",") ++ "\\n"\n')
        check("element domain joins N to I", out == "0,-1,-2\n", out or err)

    print(f"{'ALL PASS' if not failures else 'FAILURES: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
