"""Checks native AXIOM Euler 78 against independent Python references. TEST CODE ONLY.

Run: python3 challenges/euler-78/verify.py [--full] [--show]
  default  p(0..1999) mod several d against exact big-integer coin-change DP (oracle.brute),
           and the least n with d | p(n) for small d against oracle.table (coin-change DP, numpy).
  --full   also the real question, d = 10^6: AXIOM's whole table up to 60,000 entries compared with
           oracle.table, and e78first(10^6) compared with oracle.first.
  --show   print the final answer. Off by default: Project Euler asks not to publish answers,
           and this repository is public, so no answer is stored here.
The solver (solver.axc) is compiled with axc and executed on the C engine; Python never computes
the value that is reported as AXIOM's.
"""
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import oracle  # noqa: E402


def run_axiom(exprs, timeout):
    """exprs: AXIOM expressions; returns each one's value as parsed Json-ish integers."""
    calls = " ++ ".join(f'enc(Json, {x}) ++ "\\n#\\n"' for x in exprs)
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + f"\nmain = >Out {calls}\n"
    with tempfile.TemporaryDirectory(prefix="euler78-") as tmp:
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

    exact = oracle.brute(2000)
    # The problem's own example: p(5) = 7. And the references agree with each other.
    assert exact[5] == 7 and exact[100] == 190569292
    assert oracle.table(2000, 10 ** 6) == [v % 10 ** 6 for v in exact]

    mods = [10 ** 9 + 7, 10 ** 6, 1000, 7, 2, 1]
    firsts = [2, 3, 5, 7, 11, 13, 100, 1000, 10 ** 4]
    exprs = [f"e78table({d}, 2000)" for d in mods] + [f"e78table(1000, {n})" for n in (1, 2, 3)]
    exprs += [f"e78first({d}, 100000)" for d in firsts]
    got, dt = run_axiom(exprs, timeout=600)
    print(f"AXIOM: {len(exprs)} expressions in {dt:.1f} s")
    for d, g in zip(mods, got):
        check(f"p(0..1999) mod {d}", g, [v % d for v in exact])
    for n, g in zip((1, 2, 3), got[len(mods):]):
        check(f"table length {n}", g, [v % 1000 for v in exact[:n]])
    for d, g in zip(firsts, got[len(mods) + 3:]):
        # Exact values first; the numpy DP only when the answer lies beyond them.
        want = next((n for n in range(1, 2000) if exact[n] % d == 0), None) or oracle.first(d, 20000)
        check(f"least n >= 1 with {d} | p(n)", g, [want])
    check("published example: p(5) = 7", got[0][5:6], [7])

    if full:
        got, dt = run_axiom(["e78table(1000000, 60000)", "e78first(1000000, 1000000)"], timeout=3600)
        print(f"AXIOM: table and search for d = 10^6 in {dt:.1f} s")
        want = oracle.table(60000, 10 ** 6)
        check("p(0..59999) mod 10^6 entry by entry", got[0], want)
        ans = next(i for i in range(1, 60000) if want[i] == 0)
        check("least n with 10^6 | p(n)", got[1], [ans])
        if show and not failures:
            print("answer:", got[1][0])

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
