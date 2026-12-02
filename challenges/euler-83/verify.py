"""Checks native AXIOM Euler 83 against independent Python references. TEST CODE ONLY.

Run: python3 challenges/euler-83/verify.py [--matrix PATH] [--full] [--show]
  default  the problem statement's 5 x 5 example, 60 random grids (1 x 1 up to 30 x 30, rectangular,
           with ties) against oracle.min_path, 40 grids of at most 12 cells against oracle.brute_force,
           file layouts (CRLF, spaces, blank lines) and malformed files (!Parse, !Range, !Shape, !Empty, !Io),
           and the real matrix against oracle.min_path.
  --matrix the Project Euler file (https://projecteuler.net/resources/documents/0083_matrix.txt).
           Default: 0083_matrix.txt next to this script. It is not stored in the repository.
  --full   also AXIOM's own queue-free Bellman-Ford (e83sweeps, about 2 s) must agree on every grid.
  --show   print the final answer. Off by default: Project Euler asks not to publish answers.
Every AXIOM value is computed by the engine: the solver reads each file itself with @File[path].
"""
from pathlib import Path
import json
import random
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import oracle  # noqa: E402

FAILS = ("Io", "Parse", "Range", "Shape", "Empty", "Deny", "Oob", "Bound")


def run_axiom(exprs, cwd, timeout=600):
    """Each expression's value as parsed JSON. Files are read by AXIOM relative to cwd."""
    calls = " ++ ".join(f'enc(Json, {x}) ++ "\\n#\\n"' for x in exprs)
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + f"\nmain = >Out {calls}\n"
    axc, binary = Path(cwd) / "run.axc", Path(cwd) / "run.axiom"
    axc.write_text(src, encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(axc), "-o", str(binary)],
                   check=True, timeout=120)
    t0 = time.time()
    r = subprocess.run([str(ROOT / "axiom_adapter/axiom-host"), str(binary)], cwd=cwd,
                       check=True, capture_output=True, text=True, timeout=timeout)
    dt = time.time() - t0
    blocks = [b for b in r.stdout.split("#\n") if b.strip()]
    assert len(blocks) == len(exprs), r.stdout[-500:]
    return [json.loads(b) for b in blocks], dt


def outcome(path, fn="e83file"):
    """AXIOM expression: the minimal sum, or the failure's name."""
    arms = "".join(f' | !{f} → {{ok: false, sum: 0, fail: "{f}"}}' for f in FAILS)
    return f'({fn}("{path}") ? s → {{ok: true, sum: s, fail: ""}}{arms})'


def text(grid, sep=",", nl="\n"):
    return nl.join(sep.join(map(str, r)) for r in grid) + nl


def main():
    full, show = "--full" in sys.argv, "--show" in sys.argv
    matrix = HERE / "0083_matrix.txt"
    if "--matrix" in sys.argv:
        matrix = Path(sys.argv[sys.argv.index("--matrix") + 1]).resolve()
    failures = []

    def check(name, got, want):
        ok = got == want
        print(f"{'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f": AXIOM {got} expected {want}"))
        if not ok:
            failures.append(name)

    rng = random.Random(83)
    with tempfile.TemporaryDirectory(prefix="euler83-") as tmp:
        tmp = Path(tmp)
        cases = []          # (name, file name, expected outcome)

        def add(name, content, want):
            f = f"c{len(cases)}.txt"
            (tmp / f).write_bytes(content.encode() if isinstance(content, str) else content)
            cases.append((name, f, want))

        # 1. The example from the problem statement (its answer is printed there).
        example = [[131, 673, 234, 103, 18], [201, 96, 342, 965, 150], [630, 803, 746, 422, 111],
                   [537, 699, 497, 121, 956], [805, 732, 524, 37, 331]]
        add("statement example 5 x 5", text(example), {"ok": True, "sum": 2297, "fail": ""})
        # 2. Random grids against the directional-sweep oracle; small values make many ties.
        for k in range(60):
            h, w = rng.randint(1, 30), rng.randint(1, 30)
            hi = rng.choice([3, 50, 9999])
            g = [[rng.randint(1, hi) for _ in range(w)] for _ in range(h)]
            add(f"random {h} x {w} (cells 1..{hi})", text(g), {"ok": True, "sum": oracle.min_path(g), "fail": ""})
        # 3. Tiny grids against every simple path.
        for k in range(40):
            h = rng.randint(1, 4)
            w = rng.randint(1, 12 // h)
            g = [[rng.randint(1, 20) for _ in range(w)] for _ in range(h)]
            bf = oracle.brute_force(g)
            assert bf == oracle.min_path(g)
            add(f"brute force {h} x {w}", text(g), {"ok": True, "sum": bf, "fail": ""})
        # 4. Layouts of the same grid.
        g = [[rng.randint(1, 99) for _ in range(7)] for _ in range(6)]
        want = {"ok": True, "sum": oracle.min_path(g), "fail": ""}
        add("layout LF", text(g), want)
        add("layout CRLF", text(g, nl="\r\n"), want)
        add("layout no final newline", text(g).rstrip("\n"), want)
        add("layout spaces and blank lines", "\n\n" + text(g, sep=" , ", nl="\n\n") + "\n", want)
        # 5. Malformed files.
        add("ragged rows -> !Shape", "1,2,3\n4,5\n", {"ok": False, "sum": 0, "fail": "Shape"})
        add("letter -> !Parse", "1,2\n3,x\n", {"ok": False, "sum": 0, "fail": "Parse"})
        add("empty field -> !Parse", "1,,2\n3,4,5\n", {"ok": False, "sum": 0, "fail": "Parse"})
        add("negative -> !Parse or !Range", "1,2\n3,-4\n", None)
        add("empty file -> !Empty", "", {"ok": False, "sum": 0, "fail": "Empty"})
        add("only blank lines -> !Empty", "\r\n\n", {"ok": False, "sum": 0, "fail": "Empty"})
        add("not UTF-8 -> !Parse", b"1,2\n3,\xff\n", {"ok": False, "sum": 0, "fail": "Parse"})
        exprs = [outcome(f) for _, f, _ in cases] + [outcome("missing.txt")]
        got, dt = run_axiom(exprs, tmp)
        for (name, _, want), g_ in zip(cases, got):
            if want is None:
                check(name, g_["fail"] in ("Parse", "Range") and not g_["ok"], True)
            else:
                check(name, g_, want)
        check("missing file -> !Io", got[-1], {"ok": False, "sum": 0, "fail": "Io"})
        print(f"     ({len(exprs)} files in {dt:.2f} s)")

        if full:
            good = [(n, f, w) for n, f, w in cases if w and w["ok"]]
            got, dt = run_axiom([outcome(f, "e83sweepsfile") for _, f, _ in good], tmp)
            for (name, _, want), g_ in zip(good, got):
                check(f"queue-free AXIOM agrees: {name}", g_, want)

        # 6. The real matrix.
        if not matrix.exists():
            print(f"SKIP real matrix: {matrix} not found (download it, or pass --matrix PATH)")
        else:
            data = matrix.read_text(encoding="utf-8")
            grid = oracle.parse(data)
            (tmp / "matrix.txt").write_text(data, encoding="utf-8")
            want = oracle.min_path(grid)
            exprs = [outcome("matrix.txt")]
            got, dt = run_axiom(exprs, tmp)
            check(f"real matrix {len(grid)} x {len(grid[0])}: settle = oracle ({dt:.2f} s)", got[0]["sum"], want)
            if full:
                got, dt = run_axiom([outcome("matrix.txt", "e83sweepsfile")], tmp)
                check(f"real matrix: queue-free AXIOM = oracle ({dt:.2f} s)", got[0]["sum"], want)
            if show and not failures:
                print(f"answer: {want}")

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
