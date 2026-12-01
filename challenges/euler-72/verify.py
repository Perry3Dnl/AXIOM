"""Checks native AXIOM Euler 72 against independent Python references. TEST CODE ONLY.

Run: python3 challenges/euler-72/verify.py [--full] [--show]
  default  phi(0..2000) entry by entry against gcd counting (oracle.by_gcd); the count for every
           d <= 300 against a walk of the Farey sequence (oracle.farey); the count for 20 larger
           limits up to 200,000 against the coprime-pair recursion (oracle.pairs).
  --full   also the real question, d <= 1,000,000, against oracle.pairs, and phi at a few large
           points against gcd counting.
  --show   print the final answer. Off by default: Project Euler asks not to publish answers,
           and this repository is public, so no answer is stored here.
The solver (solver.axc) is compiled with axc and executed on the C engine; Python never computes
the value that is reported as AXIOM's.
"""
from math import gcd
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import oracle  # noqa: E402


def harness(exprs):
    """The AXIOM main appended to solver.axc: one Json value per expression, separated by '#' lines."""
    calls = " ++ ".join(f'enc(Json, {x}) ++ "\\n#\\n"' for x in exprs)
    return f"main = >Out {calls}\n"


def run_axiom(exprs, timeout):
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + "\n" + harness(exprs)
    with tempfile.TemporaryDirectory(prefix="euler72-") as tmp:
        axc, binary = Path(tmp) / "run.axc", Path(tmp) / "run.axiom"
        axc.write_text(src, encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(axc), "-o", str(binary)],
                       check=True, timeout=120)
        t0 = time.time()
        r = subprocess.run([str(ROOT / "axiom_adapter/axiom-host"), str(binary)],
                           check=True, capture_output=True, text=True, timeout=timeout)
        dt = time.time() - t0
    blocks = [b for b in r.stdout.split("#\n") if b.strip()]
    assert len(blocks) == len(exprs), r.stdout[-500:]
    return [[int(t) for t in b.replace("[", " ").replace("]", " ").replace(",", " ").split()] for b in blocks], dt


def main():
    full, show = "--full" in sys.argv, "--show" in sys.argv
    failures = []

    def check(name, got, want):
        ok = got == want
        print(f"{'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f": AXIOM {got[:20]} expected {want[:20]}"))
        if not ok:
            failures.append(name)

    # The references agree with each other, and with the problem's example (21 fractions for d <= 8).
    phis = oracle.by_gcd(2000)
    assert oracle.farey(8) == 21 == oracle.pairs(8)
    assert all(oracle.farey(n) == sum(phis[2:n + 1]) == oracle.pairs(n) for n in range(0, 400))

    limits = [1000, 1001, 2310, 9973, 10 ** 4, 30030, 65536, 99991, 10 ** 5, 123456,
              131071, 150000, 177147, 180180, 196418, 199999, 200000, 510510 // 3, 46656, 2]
    exprs = ["e72phi(2000)", "[e72count(n) | n <- 0..300]", "e72phi(0)", "e72phi(1)"]
    exprs += [f"e72count({n})" for n in limits]
    got, dt = run_axiom(exprs, timeout=600)
    print(f"AXIOM: {len(exprs)} expressions in {dt:.1f} s")
    check("phi(0..2000) entry by entry", got[0], phis)
    check("count for every limit 0..300 (Farey walk)", got[1], [oracle.farey(n) for n in range(301)])
    check("edge tables phi(0..0), phi(0..1)", got[2] + got[3], [0, 0, 1])
    for n, g in zip(limits, got[4:]):
        check(f"count for d <= {n} (coprime-pair recursion)", g, [oracle.pairs(n)])
    check("published example: 21 for d <= 8", got[1][8:9], [21])

    if full:
        n = 10 ** 6
        points = [999983, 720720, 997920, 2 ** 19, 3 ** 12, 1000000]
        got, dt = run_axiom([f"e72count({n})", f"(t = e72phi({n}); [t[i] | i <- {points}])"], timeout=3600)
        print(f"AXIOM: d <= 10^6 in {dt:.1f} s")
        check("count for d <= 10^6 (coprime-pair recursion)", got[0], [oracle.pairs(n)])
        check("phi at large points (gcd counting)", got[1], [sum(1 for a in range(1, d + 1) if gcd(a, d) == 1) for d in points])
        if show and not failures:
            print("answer:", got[0][0])

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
