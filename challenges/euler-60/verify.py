"""Checks AXIOM Euler 60 against independent Python references. TEST CODE ONLY.

Run: python3 challenges/euler-60/verify.py [--full] [--native] [--show]
  default   primality of every n <= 5,000 and of 300 random n below 2.15 * 10^12 plus strong
            pseudoprimes and Carmichael numbers, against oracle.is_prime (Miller-Rabin with a different,
            64-bit base set on Python's pow); !Unproven at the proof limit; 300 random prime pairs against
            oracle.pair; the least sum for k = 2, 3, 4 over several limits against oracle.min_clique and
            (small cases) oracle.brute_force, including the statement's four primes 3, 7, 109, 673
            (sum 792) and !NotFound when the limit is below the least sum; the powmod-free search
            (e60tdsolve, trial division) on the small cases; and the answer, e60solve(5, 30000),
            against oracle.min_clique(5, 30000).
  --full    also the powmod-free AXIOM search on k = 4, lim 1,000 and every limit used above.
  --native  also run every AXIOM call with its native library (axiom-host --native) and compare.
  --show    print the answer. Off by default: Project Euler asks not to publish answers.
Every AXIOM value is computed by the engine.
"""
from pathlib import Path
import json
import os
import random
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import oracle  # noqa: E402

LIMIT = 2152302898747


def run_axiom(exprs, work, native=False, timeout=600):
    """Each expression's value (or failure name) as parsed JSON, and the run time of the engine."""
    # A call whose need the checker proves cannot fail, and matching that failure would be an error.
    # So only calls written as (expression, value of the same type for the failure, failure names) are
    # matched, each against the failures it can actually produce.
    def wrap(x):
        if isinstance(x, str):
            return f'{{ok: true, v: {x}, fail: ""}}'
        arms = "".join(f' !{f} -> {{ok: false, v: {x[1]}, fail: "{f}"}} |' for f in x[2])
        return f'(({x[0]}) ?{arms} v -> {{ok: true, v: v, fail: ""}})'
    calls = " ++ ".join(f'enc(Json, {wrap(x)}) ++ "\\n#\\n"' for x in exprs)
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + f"\nmain = >Out {calls}\n"
    axc, prog, lib = Path(work) / "run.axc", Path(work) / "run.axiom", Path(work) / "run.so"
    axc.write_text(src, encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(axc), "-o", str(prog)], check=True, timeout=120)
    cmd = [str(ROOT / "axiom_adapter/axiom-host"), str(prog)]
    if native:
        subprocess.run([sys.executable, str(ROOT / "compiler/axnative.py"), str(prog), "-o", str(lib)], check=True, timeout=300)
        cmd = [cmd[0], "--native", str(lib), cmd[1]]
    t0 = time.time()
    r = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=timeout,
                       env=dict(os.environ, AXIOM_NATIVE_STATS="1") if native else None)
    dt = time.time() - t0
    assert r.returncode == 0, (r.stdout[-300:], r.stderr[-500:])
    blocks = [b for b in r.stdout.split("#\n") if b.strip()]
    assert len(blocks) == len(exprs), r.stdout[-500:]
    return [(b["v"] if b["ok"] else "!" + b["fail"]) for b in map(json.loads, blocks)], dt, r.stderr.strip()


UNPROVEN, NOTFOUND = "!Unproven", "!NotFound"


def main():
    full, native, show = "--full" in sys.argv, "--native" in sys.argv, "--show" in sys.argv
    failures = []
    rng = random.Random(60)

    def check(name, got, want):
        good = got == want
        print(f"{'PASS' if good else 'FAIL'} {name}" + ("" if good else f": AXIOM {str(got)[:300]} expected {str(want)[:300]}"))
        if not good:
            failures.append(name)

    with tempfile.TemporaryDirectory(prefix="euler60-") as work:
        modes = [False, True] if native else [False]
        for nat in modes:
            tag = " (native)" if nat else ""
            # 1. Primality.
            small = list(range(0, 5001))
            big = [rng.randrange(10 ** 6, LIMIT) for _ in range(200)] + [rng.randrange(10 ** 6, LIMIT - 2) | 1 for _ in range(100)]
            spsp = [2047, 1373653, 25326001, 3215031751, 2152302898747 - 2,
                    561, 1105, 1729, 2465, 41041, 825265, 321197185, 5394826801, 232250619601]
            semis = [p * q for p, q in [(99991, 99989), (999983, 999979), (1000003, 1000033)]]
            nums = big + spsp + semis + [LIMIT - 1, 2147483647, 1000000007, 999999999989]
            exprs = (["[" + ", ".join(f"e60prime({n})" for n in small[i:i + 500]) + "]" for i in range(0, len(small), 500)]
                     + ["[" + ", ".join(f"e60prime({n})" for n in nums) + "]",
                        (f"e60prime({LIMIT})", "false", ["Unproven"]), (f"e60prime({LIMIT * 10 + 7})", "false", ["Unproven"])])
            got, dt, _ = run_axiom(exprs, work, nat)
            flat = [x for g in got[:len(small) // 500 + 1] for x in g]
            check(f"e60prime(n) for n = 0..5000 = trial division{tag}", flat, [oracle.trial_prime(n) for n in small])
            check(f"e60prime on {len(nums)} large n (random, strong pseudoprimes, Carmichael, semiprimes){tag}",
                  got[-3], [oracle.is_prime(n) for n in nums])
            check(f"e60prime at and past the proof limit 2,152,302,898,747 -> !Unproven{tag}", got[-2:], [UNPROVEN, UNPROVEN])
            # 2. The pair relation.
            ps = oracle.primes_below(30000)
            pairs = [(rng.choice(ps), rng.choice(ps)) for _ in range(280)] + [(3, 7), (7, 109), (109, 673), (3, 3), (2, 3), (11, 23)]
            got, dt, _ = run_axiom([("[" + ", ".join(f"e60pair({p}, {q})" for p, q in pairs) + "]", "([] : Seq[B])", ["Unproven"])], work, nat)
            want = [oracle.pair(p, q) for p, q in pairs]
            check(f"e60pair on {len(pairs)} prime pairs ({sum(want)} are pairs){tag}", got[0], want)
            # 3. Least sums for small k and limits.
            cases = [(2, 10), (2, 100), (3, 50), (3, 120), (3, 500), (3, 2000), (4, 700), (4, 1000), (4, 3000), (2, 5000)]
            wants = []
            for k, lim in cases:
                m = oracle.min_clique(k, lim)
                wants.append(m if m is not None and m <= lim else NOTFOUND)
                if lim <= 120:
                    assert oracle.brute_force(k, lim) == m
            assert oracle.min_clique(4, 1000) == 792
            exprs = [(f"e60solve({k}, {lim})", "0", ["Unproven", "NotFound"]) for k, lim in cases]
            exprs += [(f"e60tdsolve({k}, {lim})", "0", ["NotFound"]) for k, lim in cases if full or lim <= 500]
            got, dt, _ = run_axiom(exprs, work, nat)
            for (k, lim), g, w in zip(cases, got, wants):
                check(f"least sum of {k} pairwise primes below {lim}{tag}", g, w)
            for (k, lim), g, w in zip([c for c in cases if full or c[1] <= 500], got[len(cases):], [w for c, w in zip(cases, wants) if full or c[1] <= 500]):
                check(f"powmod-free AXIOM search agrees: k {k}, lim {lim}{tag}", g, w)
            check(f"statement: 3, 7, 109, 673 give 792{tag}", got[cases.index((4, 1000))], 792)
            # 4. The problem.
            want = oracle.min_clique(5, 30000) if not nat else want5
            want5 = want
            got, dt, st = run_axiom([("e60solve(5, 30000)", "0", ["Unproven", "NotFound"])], work, nat)
            check(f"the problem: five primes, searched below 30,000 = oracle ({dt:.2f} s{tag}{', ' + st if st else ''})", got[0], want)
            if show and not failures and not nat:
                print(f"answer: {want}")

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
