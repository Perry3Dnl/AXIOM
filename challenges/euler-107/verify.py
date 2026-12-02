"""Checks native AXIOM Euler 107 against independent Python references. TEST CODE ONLY.

Run: python3 challenges/euler-107/verify.py [--network PATH] [--full] [--show]
  default   the problem statement's 7-vertex example, 60 random connected networks (1 to 60 vertices,
            sparse to complete, with ties) against oracle.saving (Prim), 40 networks of at most 7
            vertices against oracle.brute_force, disconnected networks (!Disconnected), file layouts (CRLF,
            spaces, blank lines) and malformed files (!Parse, !Range, !Shape, !Empty, !Io), and the real
            network against oracle.saving.
  --network the Project Euler file (https://projecteuler.net/resources/documents/0107_network.txt).
            Default: 0107_network.txt next to this script. It is not stored in the repository.
  --full    also AXIOM's own union-find-free Prim (e107primfile) must agree on every network.
  --show    print the final answer. Off by default: Project Euler asks not to publish answers.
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

FAILS = ("Io", "Parse", "Range", "Shape", "Disconnected", "Empty", "Deny", "Oob", "Bound")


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


def outcome(path, fn="e107file"):
    """AXIOM expression: the saving, or the failure's name."""
    arms = "".join(f' | !{f} → {{ok: false, saving: 0, fail: "{f}"}}' for f in FAILS)
    return f'({fn}("{path}") ? s → {{ok: true, saving: s, fail: ""}}{arms})'


def text(m, sep=",", nl="\n"):
    return nl.join(sep.join("-" if w is None else str(w) for w in r) for r in m) + nl


def network(rng, n, p, hi, connected=True):
    """A random symmetric matrix: a random spanning tree (if connected) plus each other pair with chance p."""
    m = [[None] * n for _ in range(n)]
    order = list(range(n))
    rng.shuffle(order)
    if connected:
        for k in range(1, n):
            a, b = order[k], order[rng.randrange(k)]
            m[a][b] = m[b][a] = rng.randint(1, hi)
    for i in range(n):
        for j in range(i + 1, n):
            if m[i][j] is None and rng.random() < p:
                m[i][j] = m[j][i] = rng.randint(1, hi)
    return m


def ok(v):
    return {"ok": True, "saving": v, "fail": ""}


def bad(f):
    return {"ok": False, "saving": 0, "fail": f}


def main():
    full, show = "--full" in sys.argv, "--show" in sys.argv
    path = HERE / "0107_network.txt"
    if "--network" in sys.argv:
        path = Path(sys.argv[sys.argv.index("--network") + 1]).resolve()
    failures = []

    def check(name, got, want):
        good = got == want
        print(f"{'PASS' if good else 'FAIL'} {name}" + ("" if good else f": AXIOM {got} expected {want}"))
        if not good:
            failures.append(name)

    rng = random.Random(107)
    with tempfile.TemporaryDirectory(prefix="euler107-") as tmp:
        tmp = Path(tmp)
        cases = []          # (name, file name, expected outcome)

        def add(name, content, want):
            f = f"c{len(cases)}.txt"
            (tmp / f).write_bytes(content.encode() if isinstance(content, str) else content)
            cases.append((name, f, want))

        # 1. The example from the problem statement (total 243, minimal network 93: saving 150, printed there).
        D = None
        example = [[D, 16, 12, 21, D, D, D], [16, D, D, 17, 20, D, D], [12, D, D, 28, D, 31, D],
                   [21, 17, 28, D, 18, 19, 23], [D, 20, D, 18, D, D, 11], [D, D, 31, 19, D, D, 27],
                   [D, D, D, 23, 11, 27, D]]
        assert oracle.saving(example) == 150 == oracle.brute_force(example)
        add("statement example, 7 vertices", text(example), ok(150))
        # 2. Random connected networks against Prim; small weights make many ties.
        for k in range(60):
            n = rng.randint(1, 60)
            p = rng.choice([0.0, 0.05, 0.3, 1.0])
            hi = rng.choice([3, 100, 999])
            m = network(rng, n, p, hi)
            add(f"random {n} vertices (p {p}, weights 1..{hi})", text(m), ok(oracle.saving(m)))
        # 3. Tiny networks against every spanning tree.
        for k in range(40):
            n = rng.randint(1, 6)
            while True:
                m = network(rng, n, rng.random(), rng.choice([2, 30]))
                if oracle.total(m) == 0 or sum(w is not None for r in m for w in r) // 2 <= 12:
                    break
            bf = oracle.brute_force(m)
            assert bf == oracle.saving(m)
            add(f"brute force {n} vertices", text(m), ok(bf))
        # 4. Not connected: !Disconnected.
        for k in range(5):
            n = rng.randint(2, 30)
            m = network(rng, n, rng.choice([0.0, 0.1]), 50, connected=False)
            if oracle.saving(m) is None:
                add(f"not connected, {n} vertices -> !Disconnected", text(m), bad("Disconnected"))
        # Exactly two pieces, each connected and dense: one edge short of a spanning tree is the case an
        # off-by-one in the edge count would miss (found by challenges/mutants.py).
        for k in range(4):
            a, b = rng.randint(1, 12), rng.randint(1, 12)
            m1, m2 = network(rng, a, 0.5, 60), network(rng, b, 0.5, 60)
            m = [r + [None] * b for r in m1] + [[None] * a + r for r in m2]
            assert oracle.saving(m) is None
            add(f"two pieces, {a} + {b} vertices -> !Disconnected", text(m), bad("Disconnected"))
        # 5. Layouts of the same network.
        m = network(rng, 9, 0.4, 99)
        want = ok(oracle.saving(m))
        add("layout LF", text(m), want)
        add("layout CRLF", text(m, nl="\r\n"), want)
        add("layout no final newline", text(m).rstrip("\n"), want)
        add("layout spaces and blank lines", "\n\n" + text(m, sep=" , ", nl="\n\n") + "\n", want)
        # 6. Malformed files.
        add("not square -> !Shape", "-,1\n1,-\n-,-\n", bad("Shape"))
        add("ragged rows -> !Shape", "-,1,2\n1,-\n2,-,-\n", bad("Shape"))
        add("not symmetric -> !Shape", "-,1\n2,-\n", bad("Shape"))
        add("edge on the diagonal -> !Shape", "5,1\n1,-\n", bad("Shape"))
        add("letter -> !Parse", "-,x\nx,-\n", bad("Parse"))
        add("empty field -> !Parse", "-,\n,-\n", bad("Parse"))
        add("negative -> !Parse or !Range", "-,-4\n-4,-\n", None)
        add("empty file -> !Empty", "", bad("Empty"))
        add("only blank lines -> !Empty", "\r\n\n", bad("Empty"))
        add("not UTF-8 -> !Parse", b"-,1\n1,\xff\n", bad("Parse"))
        exprs = [outcome(f) for _, f, _ in cases] + [outcome("missing.txt")]
        got, dt = run_axiom(exprs, tmp)
        for (name, _, want), g_ in zip(cases, got):
            if want is None:
                check(name, g_["fail"] in ("Parse", "Range") and not g_["ok"], True)
            else:
                check(name, g_, want)
        check("missing file -> !Io", got[-1], bad("Io"))
        print(f"     ({len(exprs)} files in {dt:.2f} s)")

        if full:
            fine = [(n, f, w) for n, f, w in cases if w and (w["ok"] or w["fail"] == "Disconnected")]
            got, dt = run_axiom([outcome(f, "e107primfile") for _, f, _ in fine], tmp)
            for (name, _, want), g_ in zip(fine, got):
                check(f"union-find-free AXIOM agrees: {name}", g_, want)

        # 7. The real network.
        if not path.exists():
            print(f"SKIP real network: {path} not found (download it, or pass --network PATH)")
        else:
            data = path.read_text(encoding="utf-8")
            m = oracle.parse(data)
            (tmp / "network.txt").write_text(data, encoding="utf-8")
            want = oracle.saving(m)
            got, dt = run_axiom([outcome("network.txt")], tmp)
            check(f"real network, {len(m)} vertices: Kruskal with amend = oracle ({dt:.2f} s)", got[0], ok(want))
            if full:
                got, dt = run_axiom([outcome("network.txt", "e107primfile")], tmp)
                check(f"real network: union-find-free AXIOM = oracle ({dt:.2f} s)", got[0], ok(want))
            if show and not failures:
                print(f"answer: {want}")

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
