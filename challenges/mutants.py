"""Do the challenge verifiers catch a wrong solver? TEST CODE ONLY.

Run: python3 challenges/mutants.py [NAME ...]      (needs axiom_adapter/axiom-host; about two minutes)

Each verify.py here checks an AXIOM solver against independent references. A verifier that passes the
honest solver proves little unless it also fails a solver that is slightly wrong. For each challenge this
runs verify.py once on the solver as it is (it must pass) and once per mutant below (it must fail). A
mutant is one small edit of the kind a real bug would be: a bound off by one, a dropped `+ 1`, a
comparison one step too loose. The edit is made in a temporary copy; the repository is not touched.

Add a mutant when a solver gains a new proof obligation or bound. A mutant the verifier does not catch is
reported as SURVIVED: either the verifier has a gap, or the edit does not change any answer (an
equivalent mutant), and then it should be replaced by one that does.
"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

# challenge -> [(what the mutant gets wrong, text in solver.axc, replacement)]
MUTANTS = {
    "euler-14": [("every chain one term too long", "{x: n, k: 0}", "{x: n, k: 1}")],
    "euler-301": [("the count misses n = 2^e itself", "| false -> s.acc + 1", "| false -> s.acc")],
    "euler-72": [("phi(2) left out of the sum", "sum([t[d] | d <- 2..n])", "sum([t[d] | d <- 3..n])")],
    "euler-78": [("the last pentagonal term dropped", "g1 <= n,", "g1 < n,")],
    "euler-639": [("prime powers start at p, not p^2", "[p * p], 64)", "[p], 64)")],
    "euler-59": [("the last byte left out of the sum", "[xor(cs[i], key[i % len(key)]) | i <- 0..len(cs) - 1]",
                  "[xor(cs[i], key[i % len(key)]) | i <- 0..len(cs) - 2]")],
    "euler-60": [("the Miller-Rabin proof limit one too high", "need n < 2152302898747 !Unproven", "need n < 2152302898748 !Unproven"),
                 ("a strong-probable-prime test accepts n - 2", "y == n - 1 ? true -> true", "y == n - 2 ? true -> true")],
    "euler-83": [("no moves left from column 1", "c >= 1 and i >= 1", "c >= 2 and i >= 1")],
    "euler-99": [("the upper end of the log2 interval loses its + 1 (no longer contains the true value)",
                  "e99frac(e99half(t, n, true), p, true) + 1}", "e99frac(e99half(t, n, true), p, true)}")],
    "euler-107": [("a network in two pieces accepted", "need r.s.k + 1 == g.n", "need r.s.k + 2 >= g.n")],
    "euler-684": [("S(n) with the wrong digit-sum series", "(6+r*(r+3)//2)", "(6+r*(r+2)//2)")],
}


def run(tree, name, edit=None):
    """verify.py of one challenge, in a copy of the tree whose solver may be edited. True when it passes."""
    case = tree / "challenges" / name
    if case.exists():
        shutil.rmtree(case)
    shutil.copytree(HERE / name, case)
    if edit is not None:
        solver = case / "solver.axc"
        src = solver.read_text(encoding="utf-8")
        if src.count(edit[0]) != 1:
            raise SystemExit(f"{name}: the mutant text must occur exactly once in solver.axc: {edit[0]!r}")
        solver.write_text(src.replace(edit[0], edit[1]), encoding="utf-8")
    try:
        r = subprocess.run([sys.executable, str(case / "verify.py")], capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return False, "timed out"
    tail = (r.stdout + r.stderr).strip().splitlines()[-1:] or [""]
    return r.returncode == 0, tail[0]


def main():
    names = sys.argv[1:] or sorted(MUTANTS)
    unknown = [n for n in names if n not in MUTANTS]
    if unknown:
        print(f"no mutants for {', '.join(unknown)}; known: {', '.join(sorted(MUTANTS))}", file=sys.stderr)
        return 2
    bad = 0
    with tempfile.TemporaryDirectory(prefix="axiom-mutants-") as tmp:
        tree = Path(tmp)
        for entry in ROOT.iterdir():                 # the rest of the repository, shared read-only
            if entry.name not in ("challenges", ".git"):
                (tree / entry.name).symlink_to(entry, target_is_directory=entry.is_dir())
        (tree / "challenges").mkdir()
        for name in names:
            ok, tail = run(tree, name)
            print(f"{name}: honest solver {'passes' if ok else 'FAILS'}" + ("" if ok else f" ({tail})"))
            if not ok:
                bad += 1
                continue
            for what, old, new in MUTANTS[name]:
                ok, tail = run(tree, name, (old, new))
                print(f"  {'caught  ' if not ok else 'SURVIVED'} {what}" + (f"  [{tail}]" if not ok else ""))
                bad += ok
    print("every mutant was caught" if not bad else f"{bad} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
