"""settle(t0, q0, g, m) tests (manual §11b). Headless, a few seconds.

Usage: python3 compiler/tests/test_settle.py path/to/axiom-host
settle is a priority-queue loop that owns its table and its heap. An offer {k, i} is taken only if
k < t[i]: then t[i] = k and (k, i) is queued. The seeds q0 are offered in order; then, while the queue
is not empty, the entry with the smallest key is popped (equal keys first in, first out), an entry whose
key is no longer t[i] is skipped, and otherwise every candidate of g(t, k, i) is offered in order. At most
m calls of g, else !Bound; an index outside the table is !Oob. Expected values are computed here in Python
from that definition with heapq, an implementation the compiler does not share.
"""
from pathlib import Path
import heapq
import random
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"


class Fail(Exception):
    pass


def ref(t0, q0, g, m):
    """The definition, step by step. Returns the table or raises Fail('Oob' | 'Bound')."""
    t, heap, order, calls = list(t0), [], [0], [0]

    def offer(k, i):
        if not 0 <= i < len(t):
            raise Fail("Oob")
        if k < t[i]:
            t[i] = k
            heapq.heappush(heap, (k, order[0], i))
            order[0] += 1

    for k, i in q0:
        offer(k, i)
    while heap:
        k, _, i = heapq.heappop(heap)
        if t[i] < k:
            continue
        if calls[0] == m:
            raise Fail("Bound")
        calls[0] += 1
        for ck, ci in list(g(t, k, i)):     # g only reads t; its list is a value
            offer(ck, ci)
    return t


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

    with tempfile.TemporaryDirectory(prefix="axiom-settle-") as tmp:
        work = Path(tmp)
        n = [0]

        def compile_(source):
            n[0] += 1
            src, out = work / f"p{n[0]}.axc", work / f"p{n[0]}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out)],
                               capture_output=True, text=True, timeout=60, check=False)
            return out, r

        def run(source, timeout=60):
            out, r = compile_(source)
            if r.returncode != 0:
                return None, r.stderr
            p = subprocess.run([str(host), str(out)], capture_output=True, text=True, timeout=timeout, check=False)
            return p.stdout, p.stderr

        def csv(xs):
            return ",".join(str(x) for x in xs) + "\n"

        show = '>Out join([enc(Dec, v) | v <- {}], ",") ++ "\\n"'
        def guarded(expr, fails=("Oob", "Bound")):
            """Print the table, or the name of the failure (only arms the checker can reach)."""
            arms = " | ".join(f'!{f} -> "{f}"' for f in fails)
            return f'>Out ({expr} ? {arms} | t -> join([enc(Dec, v) | v <- t], ",")) ++ "\\n"'

        def expect(t0, q0, g, m):
            try:
                return csv(ref(t0, q0, g, m))
            except Fail as f:
                return f"{f}\n"

        def seeds(q):
            return "[" + ", ".join(f"{{k: {k}, i: {i}}}" for k, i in q) + "]" if q else "[] : Seq[{k: I, i: N}]"

        # 1. Dijkstra on random weighted digraphs (weights 0..9, so ties are common) against heapq.
        rng = random.Random(83)
        progs, wants = [], []
        for case in range(40):
            nv = rng.randint(1, 30)
            adj = [[(rng.randrange(nv), rng.randint(0, 9)) for _ in range(rng.randint(1, 4))] for _ in range(nv)]
            src = rng.randrange(nv)
            big = 10 ** 6
            want = ref([big] * nv, [(0, src)], lambda t, k, i: [(k + w, j) for j, w in adj[i]], nv)
            adj_ax = "[" + ", ".join("[" + ", ".join(f"{{j: {j}, w: {w}}}" for j, w in a) + "]" if a else "[] : Seq[{j: N, w: N}]"
                                    for a in adj) + "]"
            progs.append(f"d{case}() = adj = {adj_ax}; settle([{big} | x <- 1..{nv}], [{{k: 0, i: {src}}}], "
                         f"(t, k, i) -> [{{k: k + e.w, i: e.j}} | e <- adj[i]], {nv})")
            wants.append(want)
        body = "\n".join(progs)
        body += "\nmain = >Out " + " ++ ".join(f'join([enc(Dec, v) | v <- d{c}()], ",") ++ "\\n"' for c in range(len(progs))) + "\n"
        out, err = run(body)
        check("Dijkstra on 40 random digraphs (heapq reference)", out == "".join(csv(w) for w in wants), (out or err)[:400])

        # 2. Order is observable: candidates whose keys depend on the table as written so far (sum of t),
        # many equal keys. Any other pop order or tie rule gives another table.
        def g2(t, k, i):
            s = sum(t)
            return [(k + (s + i * j) % 3, (i * 7 + j) % 12) for j in range(3)]
        t0 = [50] * 12
        q = [(5, 3), (5, 1), (2, 7), (5, 3), (4, 0)]
        out, err = run("main = " + show.format(f"settle({t0}, {seeds(q)}, (t, k, i) -> (s = sum(t); "
                       f"[{{k: k + (s + i * j) % 3, i: (i * 7 + j) % 12}} | j <- 0..2]), 100)") + "\n")
        check("pop order: smallest key, ties first in first out; g sees the table", out == expect(t0, q, g2, 100), out or err)

        # 3. Seeds: offered in order, only improvements; equal seed is not queued twice; empty seeds.
        out, err = run("main = " + guarded("settle([9, 9, 9], [{k: 5, i: 1}, {k: 7, i: 1}, {k: 3, i: 1}, {k: 3, i: 1}], "
                                                   "(t, k, i) -> [] : Seq[{k: I, i: N}], 0)") + "\n")
        check("m = 0 and a live seed: !Bound at the first call of g", out == "Bound\n", out or err)
        out, err = run("main = " + guarded("settle([9, 9, 9], [{k: 5, i: 1}, {k: 3, i: 1}], "
                                                   "(t, k, i) -> [] : Seq[{k: I, i: N}], 1)") + "\n")
        check("seeds: improvement replaces, the stale seed is skipped (one call of g)", out == "9,3,9\n", out or err)
        out, err = run("main = " + show.format("settle([4, 5], [] : Seq[{k: I, i: N}], (t, k, i) -> [{k: k // 0, i: 0}], 0)") + "\n")
        check("no seeds: t0 unchanged, g never called", out == "4,5\n", out or err)
        out, err = run("main = " + show.format("settle([4, 5], [{k: 7, i: 0}], (t, k, i) -> [{k: k // 0, i: 0}], 0)") + "\n")
        check("seed not better than t0: nothing queued", out == "4,5\n", out or err)

        # 4. Failures: index outside the table (seed or candidate, also negative), !Bound, g's own failures.
        for src_, name in (("settle([9, 9], [{k: 1, i: 2}], (t, k, i) -> [] : Seq[{k: I, i: N}], 5)", "seed index 2 -> !Oob"),
                           ("settle([9, 9], [{k: 1, i: 0}], (t, k, i) -> [{k: 2, i: i - 1}], 5)", "candidate index -1 -> !Oob"),
                           ("settle([9, 9], [{k: 1, i: 0}], (t, k, i) -> [{k: 2, i: i + 2}], 5)", "candidate index 2 -> !Oob")):
            out, err = run("main = " + guarded(src_) + "\n")
            check(name, out == "Oob\n", out or err)
        chain = "settle([99 | x <- 1..10], [{{k: 0, i: 0}}], (t, k, i) -> [{{k: k + 1, i: (i + 1) % 10}}], {m})"
        out, err = run("main = " + guarded(chain.format(m=10)) + "\n")
        check("m = calls needed: completes", out == "0,1,2,3,4,5,6,7,8,9\n", out or err)
        out, err = run("main = " + guarded(chain.format(m=9)) + "\n")
        check("m one short: !Bound", out == "Bound\n", out or err)
        neg = "settle([9, 9, 9], [{k: 0, i: 0}], (t, k, i) -> [{k: k - 1, i: (i + 1) % 3}], 50)"
        out, err = run("main = " + guarded(neg) + "\n")
        check("negative cycle: !Bound instead of running forever", out == "Bound\n", out or err)
        out, err = run("main = " + guarded("settle([9, 9], [{k: 1, i: 0}], (t, k, i) -> [{k: k // 0, i: 1}], 5)", ("Oob", "Bound", "Div0")) + "\n")
        check("failure of g propagates", out == "Div0\n", out or err)
        out, err = run('main = >Out enc(Dec, len(budget({steps: 100}, () -> '
                       + chain.format(m=10).replace("1..10", "1..1000").replace("% 10", "% 1000").replace(", 10)", ", 1000)")
                       + ')) ? !Budget -> 0 - 1 | v -> v) ++ "\\n"\n')
        check("budget charges settle's work (!Budget)", out == "-1\n", out or err)

        # 5. Value semantics: the caller's t0 is unchanged; negative keys and big integers are keys too.
        out, err = run('main = t = [5, 5, 5]; u = settle(t, [{k: 1, i: 2}], (s, k, i) -> [{k: 0 - 9, i: 0}], 3); '
                       '>Out join([enc(Dec, v) | v <- t ++ u], ",") ++ "\\n"\n')
        check("t0 shared by the caller is not modified; I keys", out == "5,5,5,-9,5,1\n", out or err)
        b = 10 ** 30
        out, err = run("main = " + show.format(f"settle([{b}, {b}, {b}], [{{k: {b - 7}, i: 0}}], "
                                                f"(t, k, i) -> [{{k: k + i + 1, i: (i + 1) % 3}}], 3)") + "\n")
        check("big integer keys", out == csv([b - 7, b - 6, b - 4]), out or err)

        # 6. Scale: a 300 x 300 grid (90,000 cells, about 360,000 offers), four-way moves, in O(n log n).
        side = 300
        cells = [(i * 7919 + i * i % 1009) % 9999 + 1 for i in range(side * side)]
        prog = (f"grid = [(i * 7919 + i * i % 1009) % 9999 + 1 | i <- 0..{side * side - 1}]\n"
                f"nb(i:N) = r = i // {side}; c = i % {side}; "
                f"[(r - 1) * {side} + c | x <- [0], r >= 1] ++ [(r + 1) * {side} + c | x <- [0], r < {side - 1}] ++ "
                f"[r * {side} + c - 1 | x <- [0], c >= 1] ++ [r * {side} + c + 1 | x <- [0], c < {side - 1}]\n"
                f"main = g = grid(); t = settle([{10 ** 12} | x <- g], [{{k: g[0], i: 0}}], "
                f"(t, k, i) -> [{{k: k + g[j], i: j}} | j <- nb(i)], len(g)); "
                f'>Out enc(Dec, t[{side * side - 1}]) ++ "," ++ enc(Dec, sum(t)) ++ "\\n"\n')

        def nbp(i):
            r, c = divmod(i, side)
            return ([i - side] if r > 0 else []) + ([i + side] if r < side - 1 else []) + \
                   ([i - 1] if c > 0 else []) + ([i + 1] if c < side - 1 else [])
        want = ref([10 ** 12] * len(cells), [(cells[0], 0)], lambda t, k, i: [(k + cells[j], j) for j in nbp(i)], len(cells))
        t1 = time.time()
        out, err = run(prog, timeout=120)
        dt = time.time() - t1
        check(f"300 x 300 grid Dijkstra (compile + run {dt:.1f}s, under 30s)",
              out == f"{want[-1]},{sum(want)}\n" and dt < 30, (out or err)[:300])

        # 7. Checker.
        _, r = compile_('main = >Out enc(Dec, len(settle(5, [{k: 1, i: 0}], (t, k, i) -> [{k: 1, i: 0}], 1))) ++ "\\n"\n')
        check("non-sequence table rejected", r.returncode != 0 and "Seq[I]" in r.stderr, r.stderr)
        _, r = compile_('main = >Out enc(Dec, len(settle([1], [{key: 1, i: 0}], (t, k, i) -> [{k: 1, i: 0}], 1))) ++ "\\n"\n')
        check("seed records must be {k, i}", r.returncode != 0 and "seeds must be" in r.stderr, r.stderr)
        _, r = compile_('main = >Out enc(Dec, len(settle([1], [{k: 1, i: 0}], (t, k, i) -> [i], 1))) ++ "\\n"\n')
        check("candidates must be {k, i} records", r.returncode != 0 and "candidates must be" in r.stderr, r.stderr)
        _, r = compile_('main = >Out enc(Dec, len(settle(["a"], [{k: 1, i: 0}], (t, k, i) -> [{k: 1, i: 0}], 1))) ++ "\\n"\n')
        check("Text table rejected", r.returncode != 0 and "Seq[I]" in r.stderr, r.stderr)
        _, r = compile_('main = >Out enc(Dec, len(settle([1], [{k: 1, i: 0}], (t, k, i) -> [{k: 1, i: 0}], 0 - 1))) ++ "\\n"\n')
        check("maximum must be N", r.returncode != 0 and "maximum must be N" in r.stderr, r.stderr)

    print(f"{'ALL PASS' if not failures else 'FAILURES: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
