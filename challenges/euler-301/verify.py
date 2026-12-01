"""Checks native AXIOM Euler 301 against independent references. TEST CODE ONLY.

Run: python3 challenges/euler-301/verify.py [--full] [--show]
  default  e301count(L) for every limit 0..4000 and e301lose(n) for n 0..4000 against plain Python
           (oracle.counts, oracle.lose: the Nim sum of n, 2n, 3n, nothing about adjacent bits);
           e301(e) for every e 0..30 and 40 other limits up to 2^30 against a plain C brute force over
           every n (oracle.counts_c); the AXIOM brute force e301brute (the definition) up to 2^20;
           e301free; limits far above int64 (e301(e) for e up to 200) against the C brute force's
           terms extended by the recurrence c(e) = c(e-1) + c(e-2) they are checked to satisfy.
  --full   also the AXIOM brute force from the definition over every n <= 2^30 (about 5 minutes):
           two independent computations of the real question inside AXIOM.
  --show   print the final answer. Off by default: Project Euler asks not to publish answers,
           and this repository is public, so no answer is stored here.
The solver (solver.axc) is compiled with axc and executed on the C engine; Python never computes
the value that is reported as AXIOM's.
"""
import json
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


def harness(exprs):
    """The AXIOM main appended to solver.axc: one Json value per expression, separated by '#' lines."""
    calls = " ++ ".join(f'enc(Json, {x}) ++ "\\n#\\n"' for x in exprs)
    return f"main = >Out {calls}\n"


def run_axiom(exprs, timeout):
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + "\n" + harness(exprs)
    with tempfile.TemporaryDirectory(prefix="euler301-") as tmp:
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

    # References. counts(L) counts 1 <= n <= L; e301count(L) counts 0 <= n <= L (n = 0 included).
    small = oracle.counts(range(4001))
    rng = random.Random(301)
    others = sorted({rng.randrange(1, 2 ** 30) for _ in range(30)} | {2 ** 30 - 1, 2 ** 29 + 2 ** 27, 0b1010101010101010101010101010,
                    0b110101010101010101010101010101, 10 ** 9, 999999999, 12345678, 2 ** 20 + 1, 3 * 2 ** 25, 715827882})
    powers = [2 ** e for e in range(31)]
    lims = sorted(set(powers) | set(others))
    big = dict(zip(lims, oracle.counts_c(lims)))
    assert [big[2 ** e] for e in range(12)] == [small[2 ** e] for e in range(12)]
    # Far above int64 the brute force can't run; its terms satisfy c(e) = c(e-1) + c(e-2) (the 0..30
    # brute-forced ones are checked to): extend from the brute-forced e = 0, 1.
    ext = [big[1], big[2]]
    while len(ext) <= 200:
        ext.append(ext[-1] + ext[-2])
    assert ext[:31] == [big[2 ** e] for e in range(31)]

    exprs = ["[e301count(n) | n <- 0..4000]", "[e301lose(n) | n <- 0..4000]", "[e301sparse(n) | n <- 0..4000]",
             "[e301(e) | e <- 0..30]", "[e301brute(n) | n <- 0..300]", "e301brute(1048576)", "e301free(12)",
             "e301count(0)", "e301width(0)", "[e301width(n) | n <- [1, 2, 3, 4, 1023, 1024]]",
             "[e301(e) | e <- [64, 100, 127, 128, 200]]"]
    exprs += [f"e301count({n})" for n in others]
    got, dt = run_axiom(exprs, timeout=600)
    print(f"AXIOM: {len(exprs)} expressions in {dt:.1f} s")
    check("e301count(L) for every limit 0..4000 (Python, the Nim sum)", got[0], [c + 1 for c in small])
    check("e301lose(n) for n 0..4000 (Python, the Nim sum)", got[1], [oracle.lose(n) for n in range(4001)])
    check("e301sparse(n) == e301lose(n) for n 0..4000", got[2], got[1])
    check("e301(e) for e 0..30 (C brute force over every n <= 2^30)", got[3], [big[2 ** e] for e in range(31)])
    check("AXIOM brute force e301brute(L), L 0..300 (Python)", got[4], small[:301])
    check("AXIOM brute force to 2^20 equals the C brute force", got[5], big[2 ** 20])
    check("e301free(12)", got[6], [1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 233, 377])
    check("edges: e301count(0) = 1 (n = 0), e301width(0) = 0", [got[7], got[8]], [1, 0])
    check("e301width", got[9], [1, 2, 2, 3, 10, 11])
    check("e301(e) for e = 64, 100, 127, 128, 200 (beyond int64)", got[10], [ext[e] for e in (64, 100, 127, 128, 200)])
    for n, g in zip(others, got[11:]):
        check(f"e301count({n}) (C brute force)", g - 1, big[n])

    if full:
        got, dt = run_axiom(["e301(30)", "e301brute(1073741824)"], timeout=3600)
        print(f"AXIOM: the real question by the bit DP and by brute force over every n <= 2^30 in {dt:.1f} s")
        check("question: bit DP (C brute force)", got[0], big[2 ** 30])
        check("question: AXIOM brute force from the definition (C brute force)", got[1], big[2 ** 30])
        if show and not failures:
            print("answer:", got[0])

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
