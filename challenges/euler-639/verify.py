"""Checks native AXIOM Euler 639 against independent Python references. TEST CODE ONLY.

Run: python3 challenges/euler-639/verify.py [--full] [--show]
  default  brute force (rad by trial division) up to n = 10^5, the problem's published examples,
           and oracle.py (a different algorithm, see its docstring) up to n = 10^10.
  --full   also the real question, n = 10^12, k = 1..50, compared with oracle.py.
  --show   print the final answer. Off by default: Project Euler asks not to publish answers,
           and this repository is public, so no answer is stored here.
The solver itself (solver.axc) is compiled with axc and executed on the C engine; Python never
computes the value that is reported as AXIOM's.
"""
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import oracle  # noqa: E402

M = oracle.M


def run_axiom(cases, timeout):
    """cases: list of (n, kmax). Returns, per case, the list AXIOM computes for e639S(n, kmax)."""
    calls = " ++ ".join(f'enc(Json, e639S({n}, {k})) ++ "\\n#\\n"' for n, k in cases)
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + f"\nmain = >Out {calls}\n"
    with tempfile.TemporaryDirectory(prefix="euler639-") as tmp:
        axc, binary = Path(tmp) / "run.axc", Path(tmp) / "run.axiom"
        axc.write_text(src, encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(axc), "-o", str(binary)],
                       check=True, timeout=120)
        t0 = time.time()
        r = subprocess.run([str(ROOT / "axiom_adapter/axiom-host"), str(binary)],
                           check=True, capture_output=True, text=True, timeout=timeout)
        dt = time.time() - t0
    blocks = [b for b in r.stdout.split("#\n") if b.strip()]
    assert len(blocks) == len(cases), r.stdout[-500:]
    return [[int(t) for t in b.replace("[", " ").replace("]", " ").replace(",", " ").split()] for b in blocks], dt


def main():
    full, show = "--full" in sys.argv, "--show" in sys.argv
    failures = []

    def check(name, got, want):
        ok = got == want
        print(f"{'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f": AXIOM {got} expected {want}"))
        if not ok:
            failures.append(name)

    # The problem's own examples, checked on the references first.
    assert oracle.brute(10, 1) == [41] and oracle.brute(100, 2)[1] == 208090
    assert oracle.brute(100, 1) == [3512] and oracle.brute(10000, 1) == [35252550]
    assert sum(oracle.solve(10 ** 8, 3)) % M == 338787512

    rng = random.Random(639)
    brute_cases = [(n, 6) for n in [1, 2, 3, 4, 5, 7, 8, 9, 10, 12, 16, 24, 25, 27, 32, 36, 49, 64, 72, 100,
                                    128, 1000, 1024, 4096, 10000]]
    brute_cases += [(rng.randrange(1, 100001), rng.randrange(1, 9)) for _ in range(12)]
    brute_cases += [(99999, 3), (100000, 3)]
    # 10^5 is the solver's table bound: cross it from both sides.
    oracle_cases = [(100001, 4), (100002, 2), (199999, 3), (10 ** 6, 5), (123456789, 4), (10 ** 8, 3),
                    (rng.randrange(10 ** 9, 10 ** 10), 7), (10 ** 10, 12)]
    cases = brute_cases + oracle_cases
    got, dt = run_axiom(cases, timeout=600)
    print(f"AXIOM: {len(cases)} cases in {dt:.1f} s")
    for (n, k), g in zip(cases, got):
        want = oracle.brute(n, k) if (n, k) in brute_cases else oracle.solve(n, k)
        check(f"S_1..S_{k}({n})", g, want)
    s = sum(got[cases.index((10 ** 8, 3))]) % M
    check("published example: sum_{k=1..3} S_k(10^8) mod M", s, 338787512)
    check("published examples: S_1(10), S_2(100), S_1(10^4)",
          [got[cases.index((10, 6))][0], got[cases.index((100, 6))][1], got[cases.index((10000, 6))][0]],
          [41, 208090, 35252550])

    if full:
        got, dt = run_axiom([(10 ** 12, 50)], timeout=3600)
        print(f"AXIOM: n = 10^12, k = 1..50 in {dt:.1f} s")
        want = oracle.solve(10 ** 12, 50)
        check("S_1..S_50(10^12) term by term", got[0], want)
        if show and not failures:
            print("answer:", sum(got[0]) % M)

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
