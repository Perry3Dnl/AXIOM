"""Range facts for lambda parameters of fold, scan and scatter (manual §3 facts). Headless, seconds.

Usage: python3 compiler/tests/test_rangefacts.py path/to/axiom-host
When the sequence argument is literally a range a..b (with or without `by`), the element parameter of
the lambda gets a <= x <= b, and is N when a >= 0 is proven, as a comprehension generator already did.
Checked through axc --review (the inferred failure set) and compile errors, and by running programs.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"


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

    with tempfile.TemporaryDirectory(prefix="axiom-rangefacts-") as tmp:
        work = Path(tmp)
        n = [0]

        def compile_(source):
            n[0] += 1
            src, out = work / f"p{n[0]}.axc", work / f"p{n[0]}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out), "--review"],
                               capture_output=True, text=True, timeout=60, check=False)
            return out, r

        def review(source, name):
            """The failure set axc infers for definition `name`, or the compile error."""
            _, r = compile_(source)
            if r.returncode != 0:
                return None, r.stderr.strip()
            for line in r.stdout.splitlines():
                if line.strip().startswith(name + "("):
                    return line.split(" F ")[1].split("}")[0].strip(" {"), ""
            return None, r.stdout

        def run(source):
            out, r = compile_(source)
            if r.returncode != 0:
                return None, r.stderr
            p = subprocess.run([str(host), str(out)], capture_output=True, text=True, timeout=60, check=False)
            return p.stdout, p.stderr

        main_ = '\nmain = >Out enc(Json, f([5, 7, 11]))\n'

        # fold over 0..len(xs) - 1: index proven >= 0 (no `as N`) and < len(xs) (no !Oob).
        F, err = review('f(xs:Seq[N]) = fold(0, 0..len(xs) - 1, (s, i) -> s + xs[i])' + main_, 'f')
        check("fold: index from 0..len-1 is proven in range (no !Oob)", F == "", err or F)
        out, err = run('f(xs:Seq[N]) = fold(0, 0..len(xs) - 1, (s, i) -> s + xs[i])' + main_)
        check("fold: runs, 5 + 7 + 11", out.strip() == "23", err or out)

        # Upper bound one too far: still compiles (i >= 0), but !Oob stays possible.
        F, err = review('f(xs:Seq[N]) = fold(0, 0..len(xs), (s, i) -> s + xs[i])' + main_, 'f')
        check("fold: index from 0..len keeps !Oob", F == "!Oob", err or F)
        out, err = run('f(xs:Seq[N]) = fold(0, 0..len(xs), (s, i) -> s + xs[i])' + main_)
        check("fold: 0..len fails with !Oob at run time", out == "" and "Oob" in err, out + err)

        # Lower bound not proven >= 0: the parameter stays I, indexing is rejected as before.
        F, err = review('f(xs:Seq[N], k:I) = fold(0, k..2, (s, i) -> s + xs[i])\nmain = >Out enc(Json, f([1], 0))\n', 'f')
        check("fold: k..2 with k : I still needs a fact for indexing", F is None and "not proven >= 0" in err, err or F)

        # A sequence that is not literally a range gives no facts (unchanged behaviour).
        F, err = review('f(xs:Seq[N]) = r = 0..len(xs) - 1; fold(0, r, (s, i) -> s + xs[i])' + main_, 'f')
        check("fold: a range bound to a name first gives no facts", F is None and "not proven >= 0" in err, err or F)

        # A named definition passed to fold is specialised by domain only: no facts, as before.
        F, err = review('g(s:I, i:I) = s + i\nf(xs:Seq[N]) = fold(0, 1..len(xs), g)' + main_, 'f')
        check("fold: named definition still compiles (domain only)", F == "", err or F)

        # A step range: lower bound from `a..b by k` too; need on the bound is proven, so no !Range.
        F, err = review('f(xs:Seq[N]) = fold(0, 2..10 by 2, (s, i) -> need i >= 2 !Range; s + i)' + main_, 'f')
        check("fold: need i >= 2 over 2..10 by 2 is proven (no !Range)", F == "", err or F)
        F, err = review('f(xs:Seq[N]) = fold(0, 2..10 by 2, (s, i) -> need i <= 9 !Range; s + i)' + main_, 'f')
        check("fold: need i <= 9 over 2..10 by 2 is not proven (!Range kept)", F == "!Range", err or F)

        # The fact is about the element parameter only, not the state parameter.
        F, err = review('f(xs:Seq[N]) = fold(0 - 1, 0..len(xs) - 1, (s, i) -> s + xs[i] + xs[(s + 1) as N])' + main_, 'f')
        check("fold: the state parameter gets no range facts", F is not None and "!Oob" in F, err or F)

        # scan: same facts.
        F, err = review('f(xs:Seq[N]) = scan(0, 0..len(xs) - 1, (s, i) -> s + xs[i])' + main_, 'f')
        check("scan: index from 0..len-1 proven in range", F == "", err or F)
        out, err = run('f(xs:Seq[N]) = scan(0, 0..len(xs) - 1, (s, i) -> s + xs[i])' + main_)
        check("scan: runs, prefix sums", out.split() == "[ 0, 5, 12, 23 ]".split(), err or out)

        # scatter: both g and f get the facts; the totient sieve needs no `need p >= 1` any more.
        sieve = 'f(xs:Seq[N]) = scatter(0..30, 2..30, (t, p) -> t[p] == p ? true -> p..30 by p | false -> [], (v, p) -> v - v // p)'
        F, err = review(sieve + main_, 'f')
        check("scatter: sieve without need compiles; only !Oob from the writes", F == "!Oob", err or F)
        out, err = run(sieve.replace('f(xs:Seq[N])', 'phi(xs:Seq[N])') + '\nmain = >Out enc(Json, phi([0]))\n')
        want = [0, 1, 1, 2, 2, 4, 2, 6, 4, 6, 4, 10, 4, 12, 6, 8, 8, 16, 6, 18, 8, 12, 10, 22, 8, 20, 12, 18, 12, 28, 8]
        check("scatter: phi(0..30)", out.split() and [int(t) for t in out.replace("[", " ").replace("]", " ").replace(",", " ").split()] == want, err or out)
        F, err = review('f(xs:Seq[N]) = scatter([0, 0, 0], 0..2, (t, x) -> [x], (v, x) -> v + xs[0] * 0 + x)' + main_, 'f')
        check("scatter: f's element parameter is N from 0..2 (state type stays N)", F is not None and "!Oob" in F, err or F)

        # Negative lower bounds: facts hold but the parameter stays I (no false N).
        F, err = review('f(xs:Seq[N]) = fold(0, 0 - 3..3, (s, i) -> s + xs[i])' + main_, 'f')
        check("fold: -3..3 is not N", F is None and "not proven >= 0" in err, err or F)
        out, err = run('f(xs:Seq[N]) = fold(0, 0 - 3..3, (s, i) -> s + i * i)' + main_)
        check("fold: -3..3 sums squares to 28", out.strip() == "28", err or out)

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
