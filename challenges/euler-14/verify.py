"""Checks native AXIOM Euler 14 against independent references. TEST CODE ONLY.

Run: python3 challenges/euler-14/verify.py [--full] [--show]
  default  chain lengths of every start 0..3000 entry by entry against a plain Python walk
           (oracle.chain); the best start and its length for every limit 1..300 and for 20 larger
           limits up to 200,000 against a plain C walk without memo (oracle.table_c); the published
           example (13 has 10 terms); edge tables.
  --full   also the real question, starts below 1,000,000, and the whole table up to 10^6 entry by
           entry against the C walk.
  --show   print the final answer. Off by default: Project Euler asks not to publish answers,
           and this repository is public, so no answer is stored here.
The solver (solver.axc) is compiled with axc and executed on the C engine; Python never computes
the value that is reported as AXIOM's.
"""
import json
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
    with tempfile.TemporaryDirectory(prefix="euler14-") as tmp:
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
    return [json.loads(b) for b in blocks], dt


def main():
    full, show = "--full" in sys.argv, "--show" in sys.argv
    failures = []

    def check(name, got, want):
        ok = got == want
        print(f"{'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f": AXIOM {str(got)[:200]} expected {str(want)[:200]}"))
        if not ok:
            failures.append(name)

    # The references agree with each other and with the problem's example (13 -> ... -> 1: 10 terms).
    assert oracle.chain(13) == 10
    small = [oracle.chain(n) for n in range(3001)]
    big = oracle.table_c(200000)
    assert big[:3001] == small

    limits = [1000, 1001, 2047, 4095, 9999, 10 ** 4, 27720, 31337, 65535, 65536, 77031, 99999,
              10 ** 5, 106239, 131071, 142587, 156159, 177147, 199999, 200000]
    exprs = ["e14table(3000)", "[e14best(n) | n <- 1..300]", "e14table(0)", "e14table(1)", "e14table(2)"]
    exprs += [f"e14best({n})" for n in limits]
    got, dt = run_axiom(exprs, timeout=600)
    print(f"AXIOM: {len(exprs)} expressions in {dt:.1f} s")
    check("chain lengths of starts 0..3000 entry by entry (plain walk)", got[0], small)
    check("best start for every limit 1..300 (plain walk)", got[1], [oracle.best(small, n) for n in range(1, 301)])
    check("edge tables 0..0, 0..1, 0..2", [got[2], got[3], got[4]], [[0], [0, 1], [0, 1, 2]])
    for n, g in zip(limits, got[5:]):
        check(f"best start below {n + 1} (C walk without memo)", g, oracle.best(big, n))
    check("published example: 13 has 10 terms", got[0][13], 10)

    if full:
        n = 999999
        ref = oracle.table_c(n)
        got, dt = run_axiom([f"e14best({n})", f"e14table({n})"], timeout=3600)
        print(f"AXIOM: starts below 10^6 in {dt:.1f} s (best and the whole table)")
        check("chain lengths of every start below 10^6 entry by entry (C walk)", got[1] == ref, True)
        check("best start below 10^6 (C walk without memo)", got[0], oracle.best(ref, n))
        if show and not failures:
            print("answer:", got[0]["start"])

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
