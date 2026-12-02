"""Checks AXIOM Euler 99 against independent Python references. TEST CODE ONLY.

Run: python3 challenges/euler-99/verify.py [--data PATH] [--full] [--native] [--show]
  default  the fixed-point log2 intervals (e99log) contain 2^p * log2(b) for 400 (b, p) and are at most
           a few units wide; 3-way comparisons (e99cmp) against oracle.compare on random pairs, exact
           ties (perfect-power families such as 2^12, 4^6, 8^4, 16^3, 64^2, 4096^1), and near-ties from
           continued fractions of ln b2 / ln b1 that need far more than 32 bits; e99best on 60 random
           small files against Python's exact powers and AXIOM's own exact powers (e99exact), and on
           files whose greatest power occurs several times (first line wins); the parser on line
           layouts (LF, CRLF, no final newline, blank lines, spaces) and malformed files (!Parse,
           !Range, !Empty, !Io); and the real file against oracle.best.
  --data   the Project Euler file (https://projecteuler.net/resources/documents/0099_base_exp.txt).
           Default: base_exp.txt next to this script. It is not stored in the repository.
  --full   also every pair of adjacent lines of the real file through e99cmp against oracle.compare.
  --native also run the AXIOM calls with a native library (axiom-host --native) and compare.
  --show   print the answer. Off by default: Project Euler asks not to publish answers.
Every AXIOM value is computed by the engine: the solver reads each file itself with @File[path].
"""
from decimal import Decimal, localcontext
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

# Wrappers with plain parameters, so that every call of one has the same failure set F (an arm for a
# failure the checker proves impossible is a compile error). F as `axc --review` reports it.
WRAPPERS = """
v99log(b:N, p:N) = e99log(b, p)
v99cmp(x:{i:N, b:N, e:N}, y:{i:N, b:N, e:N}) = e99cmp(x, y)
v99best(ps:Seq[{i:N, b:N, e:N}]) = e99best(ps)
v99exact(ps:Seq[{i:N, b:N, e:N}]) = e99exact(ps)
v99pairs(path:Text) = e99pairs(@File[path])
v99file(path:Text) = e99file(path)
"""


def failure_sets(work):
    """{wrapper: its failure names}, read from `axc --review` (so the arms always match the checker)."""
    src = Path(work) / "review.axc"
    src.write_text((HERE / "solver.axc").read_text(encoding="utf-8") + WRAPPERS + '\nmain = >Out ""\n', encoding="utf-8")
    r = subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(src), "-o", str(Path(work) / "review.axiom"), "--review"],
                       check=True, capture_output=True, text=True, timeout=120)
    out = {}
    for line in (r.stdout + r.stderr).splitlines():
        line = line.strip()
        if line.startswith("v99") and " F {" in line:
            names = line.split(" F {", 1)[1].split("}", 1)[0]
            out[line.split("(", 1)[0]] = tuple(x.strip().lstrip("!").split(" ")[0] for x in names.split(",") if x.strip())
    return out


def run_axiom(exprs, work, native=False, timeout=900):
    """Each expression's value (or '!Failure') as parsed JSON, and the engine's run time."""
    fails = failure_sets(work)

    def wrap(x):   # the value as JSON, or a failure as the JSON string "!Name"
        arms = " | ".join(f'!{f} -> "\\"!{f}\\""' for f in fails[x.split("(")[0]])
        return f'(({x}) ? {arms} | v -> enc(Json, v))'
    calls = ", ".join(f'{wrap(x)} ++ "\\n#\\n"' for x in exprs)   # a list, not a deep chain of ++
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + WRAPPERS + f"\nmain = >Out join([{calls}], \"\")\n"
    axc, prog, lib = Path(work) / "run.axc", Path(work) / "run.axiom", Path(work) / "run.so"
    axc.write_text(src, encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(axc), "-o", str(prog)], check=True, timeout=120)
    cmd = [str(ROOT / "axiom_adapter/axiom-host"), str(prog)]
    if native:
        subprocess.run([sys.executable, str(ROOT / "compiler/axnative.py"), str(prog), "-o", str(lib)], check=True, timeout=300)
        cmd = [cmd[0], "--native", str(lib), cmd[1]]
    t0 = time.time()
    r = subprocess.run(cmd, cwd=work, check=False, capture_output=True, text=True, timeout=timeout)
    dt = time.time() - t0
    assert r.returncode == 0, (r.stdout[-300:], r.stderr[-500:])
    blocks = [b for b in r.stdout.split("#\n") if b.strip()]
    assert len(blocks) == len(exprs), r.stdout[-500:]
    return [json.loads(b) for b in blocks], dt


def rec(i, b, e):
    return f"{{i: {i}, b: {b}, e: {e}}}"


def seq(pairs):
    return "[" + ", ".join(rec(i, b, e) for i, (b, e) in enumerate(pairs)) + "]"


def log_ok(b, p, lo, hi):
    """lo <= 2^p * log2(b) <= hi, decided exactly where it is an integer (b a power of two)."""
    if b & (b - 1) == 0:
        x = (b.bit_length() - 1) << p
        return lo <= x <= hi
    with localcontext() as ctx:
        ctx.prec = p // 3 + 60
        x = Decimal(2) ** p * Decimal(b).ln() / Decimal(2).ln()
        return Decimal(lo) < x < Decimal(hi)


def main():
    full, show, native = "--full" in sys.argv, "--show" in sys.argv, "--native" in sys.argv
    data = HERE / "base_exp.txt"
    if "--data" in sys.argv:
        data = Path(sys.argv[sys.argv.index("--data") + 1]).resolve()
    failures = []

    def check(name, got, want):
        ok = got == want
        print(f"{'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f": AXIOM {got} expected {want}"))
        if not ok:
            failures.append(name)

    rng = random.Random(99)
    exprs, checks = [], []

    def ask(expr, fn):
        exprs.append(expr)
        checks.append(fn)

    # 1. log2 intervals.
    logs = [(b, p) for b in [1, 2, 3, 4, 5, 7, 8, 1023, 1024, 1025, 999999, 1000000, 2 ** 40 + 1, 3 ** 50]
            for p in (8, 32, 128)]
    logs += [(rng.randrange(1, 10 ** rng.randrange(1, 13)), rng.choice((4, 16, 32, 64, 256, 1024))) for _ in range(358)]
    widths = []

    def log_check(b, p):
        def f(g):
            if not (isinstance(g, dict) and log_ok(b, p, g["lo"], g["hi"])):
                return f"interval {g} misses 2^{p} log2 {b}"
            widths.append(g["hi"] - g["lo"])
            return None
        return f
    for b, p in logs:
        ask(f"v99log({b}, {p})", log_check(b, p))

    # 2. Three-way comparisons.
    cmps = []
    fam = [(2, 12), (4, 6), (8, 4), (16, 3), (64, 2), (4096, 1)]
    cmps += [(x, y) for x in fam for y in fam]
    cmps += [((1, 5), (1, 9)), ((1, 0), (7, 0)), ((5, 0), (1, 3)), ((2, 1), (1, 1000)), ((1, 1), (2, 0)),
             ((1000000, 1), (999999, 1)), ((10, 6), (1000, 2)), ((10, 6), (1000, 3)), ((36, 5), (6, 10)), ((216, 4), (36, 6))]
    cmps += [((632382, 518061), (519432, 525806))]   # the statement's example: the first is greater
    for _ in range(150):
        cmps.append(((rng.randrange(1, 10 ** 6), rng.randrange(0, 10 ** 6)), (rng.randrange(1, 10 ** 6), rng.randrange(0, 10 ** 6))))
    near = 0
    for b1, b2 in [(632382, 519432), (2, 3), (10, 7), (999983, 999979), (123456, 654321), (3, 5), (2, 1000003)]:
        for e1, e2 in oracle.near_ties(b1, b2, 10 ** 7):
            cmps += [((b1, e1), (b2, e2)), ((b2, e2), (b1, e1))]
            near += 1
    for x, y in cmps:
        want = oracle.compare(x, y)
        ask(f"v99cmp({rec(0, *x)}, {rec(1, *y)})", lambda g, x=x, y=y, w=want: None if g == w else f"cmp {x} {y}: {g} != {w}")

    # 3. e99best on small random files (exact powers affordable) and on files with repeated maxima.
    smalls = []
    for _ in range(60):
        n = rng.randrange(1, 25)
        smalls.append([(rng.randrange(1, 60), rng.randrange(0, 40)) for _ in range(n)])
    smalls.append([(2, 12), (3, 7), (4, 6), (64, 2), (8, 4)])       # 4096 four times, 2187 once
    smalls.append([(1, 5), (1, 0), (7, 0)])                          # all equal to 1
    smalls.append([(9, 3), (27, 2), (3, 6), (2, 9)])                 # 729, 729, 729, 512
    for ps in smalls:
        want = oracle.best_exact(ps)
        assert oracle.best(ps) == want
        ask(f"v99best({seq(ps)})", lambda g, w=want, ps=ps: None if g == w else f"best {ps}: {g} != {w}")
        ask(f"v99exact({seq(ps)})", lambda g, w=want, ps=ps: None if g == w else f"exact {ps}: {g} != {w}")
    # Larger files with near-tied maxima, against the Decimal oracle.
    for k in range(8):
        b1, b2 = rng.randrange(2, 10 ** 6), rng.randrange(2, 10 ** 6)
        ties = oracle.near_ties(b1, b2, 10 ** 7)
        if not ties:
            continue
        e1, e2 = ties[-1]
        ps = [(rng.randrange(2, 10 ** 6), rng.randrange(1, 10 ** 5)) for _ in range(30)]
        ps.insert(rng.randrange(len(ps) + 1), (b1, e1))
        ps.insert(rng.randrange(len(ps) + 1), (b2, e2))
        want = oracle.best(ps)
        ask(f"v99best({seq(ps)})", lambda g, w=want, ps=ps: None if g == w else f"best near-tie file: {g} != {w}")

    with tempfile.TemporaryDirectory(prefix="euler99-") as tmp:
        tmp = Path(tmp)
        # Failure tags: running out of the 8,192-bit precision budget is !Precision, kept apart from
        # !Range (bad input), so a caller can tell the two apart. Read from the checker's own summary.
        fs = failure_sets(tmp)
        check("precision exhaustion is its own failure (!Precision), separate from bad input (!Range)",
              ("Precision" in fs.get("v99cmp", ()), "Precision" in fs.get("v99file", ()), "Range" in fs.get("v99file", ())),
              (True, True, True))
        # 4. The parser.
        base = [(rng.randrange(1, 10 ** 6), rng.randrange(1, 10 ** 6)) for _ in range(12)]
        body = "\n".join(f"{b},{e}" for b, e in base)
        layouts = {"lf": body + "\n", "nofinal": body, "crlf": body.replace("\n", "\r\n") + "\r\n",
                   "blank": "\n" + body.replace("\n", "\n\n") + "\n\n", "spaces": body.replace(",", " , ")}
        bad = {"plus": "1,2\n+3,4\n", "three": "1,2\n3,4,5\n", "one": "1,2\n7\n", "letter": "1,2\na,3\n", "neg": "1,2\n-3,4\n",
               "zero": "5,2\n0,3\n", "empty": "", "blanks": "\n\r\n\n"}
        want_fail = {"plus": "!Parse", "three": "!Parse", "one": "!Parse", "letter": "!Parse", "neg": "!Range", "zero": "!Range",
                     "empty": "!Empty", "blanks": "!Empty", "missing": "!Io"}
        for name, text in {**layouts, **bad}.items():
            (tmp / f"{name}.txt").write_bytes(text.encode("ascii"))
        want_pairs = [{"i": i, "b": b, "e": e} for i, (b, e) in enumerate(base)]
        for name in layouts:
            ask(f'v99pairs("{name}.txt")', lambda g, n=name: None if g == want_pairs else f"layout {n}: {g}")
        for name in list(bad) + ["missing"]:
            ask(f'v99file("{name}.txt")', lambda g, n=name: None if g == want_fail[n] else f"malformed {n}: {g} != {want_fail[n]}")
        # 5. The real file.
        real = data.is_file()
        answer = None
        if real:
            (tmp / "base_exp.txt").write_bytes(data.read_bytes())
            pairs = oracle.parse(data.read_text(encoding="ascii"))
            answer = oracle.best(pairs) + 1
            ask('v99pairs("base_exp.txt")',
                lambda g: None if [(x["b"], x["e"]) for x in g] == pairs else "AXIOM parse differs from Python parse")
            ask('v99file("base_exp.txt")', lambda g: None if g == answer else f"real file: {g} != oracle")
            if full:
                for k in range(len(pairs) - 1):
                    x, y = pairs[k], pairs[k + 1]
                    want = oracle.compare(x, y)
                    ask(f"v99cmp({rec(0, *x)}, {rec(1, *y)})", lambda g, w=want, k=k: None if g == w else f"lines {k + 1}, {k + 2}: {g} != {w}")
        else:
            print(f"SKIP real file: {data} not found (pass --data PATH)")

        got, dt = run_axiom(exprs, tmp)
        print(f"AXIOM: {len(exprs)} expressions in {dt:.2f} s")
        errs = [m for m in (fn(g) for fn, g in zip(checks, got)) if m]
        check(f"{len(logs)} log2 intervals contain the true value (widest: {max(widths) if widths else '-'})",
              [m for m in errs if m.startswith("interval")][:3], [])
        groups = [("cmp", "3-way comparisons"), ("best", "greatest line"), ("exact", "AXIOM exact powers"),
                  ("layout", "parser layouts"), ("malformed", "malformed files"), ("real", "real file"), ("lines", "adjacent lines")]
        for key, label in groups:
            sub = [m for m in errs if m.startswith(key)]
            check(label, sub[:3], [])
        check("AXIOM parse equals Python parse", [m for m in errs if m.startswith("AXIOM parse")], [])
        check("widest interval is at most 4 units", max(widths) <= 4 if widths else False, True)
        known = ("interval", "cmp", "best", "exact", "layout", "malformed", "real", "lines", "AXIOM parse")
        check("every mismatch belongs to a group above", [m for m in errs if not m.startswith(known)][:3], [])
        print(f"  ({len(cmps)} comparisons, {near} near-tie pairs, {len(smalls)} small files)")
        if native:
            got2, dt2 = run_axiom(exprs, tmp, native=True)
            print(f"AXIOM native: {dt2:.2f} s")
            check("native run gives the same values", got2 == got, True)

    if show and real and not failures:
        print("answer:", answer)
    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
