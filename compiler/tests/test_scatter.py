"""scatter(t0, xs, g, f) tests (manual §11b). Headless, a few seconds.

Usage: python3 compiler/tests/test_scatter.py path/to/axiom-host
scatter is a table that later steps write into: starting from t0, for each x in xs in order, every
index i in g(t, x) gets t[i] = f(t[i], x), in the order g lists them; g sees the table as written so
far. An index outside the table is !Oob. Expected values are computed here in Python from that definition.
"""
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"


def ref(t0, xs, g, f):
    t = list(t0)
    for x in xs:
        for i in list(g(t, x)):          # g's list is a value: later writes don't change it
            t[i] = f(t[i], x)
    return t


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

    with tempfile.TemporaryDirectory(prefix="axiom-scatter-") as tmp:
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

        def csv(xs):
            return ",".join(str(x) for x in xs) + "\n"

        show = '>Out join([enc(Dec, v) | v <- {}], ",") ++ "\\n"'
        sieve = 'scatter(0..{n}, 2..{n}, (t, p) -> need p >= 1 !Range; t[p] == p ? true -> p..{n} by p | false -> [], (v, p) -> v - v // p)'

        # 1. Totient sieve: g reads the table as written by earlier steps (t[p] == p only for primes).
        want = ref(range(61), range(2, 61), lambda t, p: range(p, 61, p) if t[p] == p else [], lambda v, p: v - v // p)
        out, err = run("main = " + show.format(sieve.format(n=60)) + "\n")
        check("totient sieve to 60 (writes visible to later g)", out == csv(want), out or err)

        # 2. Histogram: one index per x, repeated indices accumulate.
        data = [2, 0, 2, 2, 1, 4, 4, 2]
        out, err = run("main = " + show.format(f"scatter([0, 0, 0, 0, 0], {data}, (t, x) -> [x], (c, x) -> c + 1)") + "\n")
        check("histogram", out == csv(ref([0] * 5, data, lambda t, x: [x], lambda c, x: c + 1)), out or err)

        # 3. Order: indices of one step in g's order, steps in xs order (f is not commutative).
        out, err = run("main = " + show.format("scatter([0, 0], [1, 2, 3], (t, x) -> [0, 1, 0], (v, x) -> v * 10 + x)") + "\n")
        check("order of writes", out == csv(ref([0, 0], [1, 2, 3], lambda t, x: [0, 1, 0], lambda v, x: v * 10 + x)), out or err)

        # 4. Nothing to do: empty xs, or g always empty -> t0 unchanged, f never called.
        out, err = run("main = " + show.format("scatter([4, 5], [] : Seq[N], (t, x) -> [0], (v, x) -> v // 0)") + "\n")
        check("empty xs -> t0", out == "4,5\n", out or err)
        out, err = run("main = " + show.format("scatter([4, 5], [1, 2], (t, x) -> [] : Seq[N], (v, x) -> v // 0)") + "\n")
        check("g empty -> t0, f not called", out == "4,5\n", out or err)

        # 5. Index outside the table is !Oob (matchable), negative too; the partial table is discarded.
        for idx in ("3", "0 - 1"):
            out, err = run(f'main = >Out enc(Dec, len(scatter([0, 0, 0], [1, 2], (t, x) -> [0, {idx}], (v, x) -> v + x)) ? !Oob -> 0 - 1 | v -> v) ++ "\\n"\n')
            check(f"index {idx} -> !Oob", out == "-1\n", out or err)

        # 6. Value semantics: the caller's t0 is unchanged; g may return the table itself (an alias).
        out, err = run('main = t = [1, 2, 3]; u = scatter(t, [1], (s, x) -> [0], (v, x) -> 9); '
                       '>Out join([enc(Dec, v) | v <- t ++ u], ",") ++ "\\n"\n')
        check("t0 shared by the caller is not modified", out == "1,2,3,9,2,3\n", out or err)
        out, err = run("main = " + show.format("scatter([0, 1, 2, 1], [1, 2], (t, x) -> t, (v, x) -> (v + x) % 4)") + "\n")
        want = ref([0, 1, 2, 1], [1, 2], lambda t, x: list(t), lambda v, x: (v + x) % 4)
        check("g returns the table itself (index list is a snapshot)", out == csv(want), out or err)

        # 7. Failures of g or f propagate; a budget charges scatter's work.
        out, err = run('main = >Out enc(Dec, len(scatter([0, 0], [1, 0], (t, x) -> [10 // x], (v, x) -> v)) ? !Div0 -> 0 - 1 | !Oob -> 0 - 2 | v -> v) ++ "\\n"\n')
        check("failure of g propagates (!Oob for the first x, before !Div0)", out == "-2\n", out or err)
        out, err = run('main = >Out enc(Dec, len(scatter([0, 0], [1, 0], (t, x) -> [0], (v, x) -> v + 10 // x)) ? !Div0 -> 0 - 1 | v -> v) ++ "\\n"\n')
        check("failure of f propagates", out == "-1\n", out or err)
        out, err = run('main = >Out enc(Dec, len(budget({steps: 50}, () -> ' + sieve.format(n=1000) + ')) ? !Budget -> 0 - 1 | v -> v) ++ "\\n"\n')
        check("budget charges scatter's iterations (!Budget)", out == "-1\n", out or err)

        # 8. Linear: totient sieve to 10^6 (about 2.9 million writes).
        big = 10 ** 6
        phi = list(range(big + 1))
        for p in range(2, big + 1):
            if phi[p] == p:
                for m in range(p, big + 1, p):
                    phi[m] -= phi[m] // p
        t0 = time.time()
        out, err = run(f'main = t = {sieve.format(n=big)}; >Out enc(Dec, sum(t)) ++ " " ++ enc(Dec, t[999983]) ++ " " ++ enc(Dec, t[720720]) ++ "\\n"\n')
        dt = time.time() - t0
        check("totient sieve to 10^6, linear", out == f"{sum(phi)} {phi[999983]} {phi[720720]}\n" and dt < 15, f"{out or err} in {dt:.1f}s")

        # 8b. A table built in the call is owned by the loop: the first write is in place, no copy.
        #     A named table is still shared with its binding, so its first write copies once.
        body = "sum(scatter({t0}, [3], (t, x) -> [x], (v, x) -> 0))"
        out1, err1 = run('main = c = cost(() -> ' + body.format(t0="[1 | i <- 0..9999]") + '); >Out enc(Dec, c.cells) ++ "\\n"\n')
        out2, err2 = run('main = c = cost(() -> (u = [1 | i <- 0..9999]; ' + body.format(t0="u") + ')); >Out enc(Dec, c.cells) ++ "\\n"\n')
        ok = out1.strip().isdigit() and out2.strip().isdigit() and int(out2) - int(out1) >= 10000
        check("fresh table: first write in place (no copy of 10,000 cells)", ok, f"fresh {out1 or err1} named {out2 or err2}")

        # 9. Checker.
        _, r = compile_('main = >Out enc(Dec, len(scatter(5, [1], (t, x) -> [0], (v, x) -> v))) ++ "\\n"\n')
        check("non-sequence table rejected", r.returncode != 0 and "must be a sequence" in r.stderr, r.stderr)
        _, r = compile_('main = >Out enc(Dec, len(scatter([1], [1], (t, x) -> [true], (v, x) -> v))) ++ "\\n"\n')
        check("indices must be integers", r.returncode != 0 and "sequence of integers" in r.stderr, r.stderr)
        out, err = run("main = " + show.format("scatter([1, 2, 3], [5], (t, x) -> [1], (v, x) -> v - x)") + "\n")
        check("table domain joins N to I", out == "1,-3,3\n", out or err)

    print(f"{'ALL PASS' if not failures else 'FAILURES: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
