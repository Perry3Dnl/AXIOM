"""amend(t0, s0, xs, f) tests (manual §11b). Headless, a few seconds.

Usage: python3 compiler/tests/test_amend.py path/to/axiom-host
amend is a fold that owns a table. For each x in xs in order, r = f(t, s, x) where f borrows the table as
written so far; then s = r.s, and each write {i, v} of r.w, in order, sets t[i] = v. Returns {s, t}. An
index outside the table is !Oob. The meaning is the plain fold over {t, s}; only the cost differs (each
write is in place). Expected values are computed here in Python from that definition.
"""
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"


class Fail(Exception):
    pass


def ref(t0, s0, xs, f):
    """The definition, step by step. Returns (s, t) or raises Fail('Oob')."""
    t, s = list(t0), s0
    for x in xs:
        s, ws = f(list(t), s, x)          # f sees a value: writes of this step don't change what it read
        for i, v in ws:
            if not 0 <= i < len(t):
                raise Fail("Oob")
            t[i] = v
    return s, t


def components(n, edges):
    """Number of connected components and union steps taken, by depth-first search (no union-find)."""
    adj = [[] for _ in range(n)]
    for a, b in edges:
        adj[a].append(b)
        adj[b].append(a)
    seen, comps = [False] * n, 0
    for v in range(n):
        if not seen[v]:
            comps += 1
            stack, seen[v] = [v], True
            while stack:
                u = stack.pop()
                for w in adj[u]:
                    if not seen[w]:
                        seen[w] = True
                        stack.append(w)
    return comps


# Union-find in AXIOM: t[x] < 0 is a root of -t[x] elements, else t[x] is x's parent. One step joins the
# pair {a, b}: path compression writes for both paths, then union by size; s counts the unions made.
UF = """
ufroot(p:Seq[N]) = need len(p) >= 1 !Empty; p[len(p) - 1]
ufpath(t:Seq[I], x:N) = grow(p -> t[ufroot(p)] < 0, p -> t[ufroot(p)] as N, [x], len(t))
ufjoin(t:Seq[I], s:N, e) =
  pa = ufpath(t, e.a); pb = ufpath(t, e.b); ra = ufroot(pa); rb = ufroot(pb);
  flat = [{i: y, v: ra} | y <- pa, y != ra] ++ [{i: y, v: rb} | y <- pb, y != rb];
  ra == rb ? true -> {s: s, w: flat}
           | false -> (sa = 0 - t[ra]; sb = 0 - t[rb];
                       sa >= sb ? true -> {s: s + 1, w: flat ++ [{i: rb, v: ra}, {i: ra, v: 0 - sa - sb}]}
                                | false -> {s: s + 1, w: flat ++ [{i: ra, v: rb}, {i: rb, v: 0 - sa - sb}]})
uf(n:N, es) = amend([0 - 1 | v <- 1..n], 0, es, (t, s, e) -> ufjoin(t, s, e))
"""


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

    with tempfile.TemporaryDirectory(prefix="axiom-amend-") as tmp:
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

        def line(s, t):
            return f"{s}|{','.join(str(v) for v in t)}\n"
        show = '>Out ({} ? {} r -> enc(Dec, r.s) ++ "|" ++ join([enc(Dec, v) | v <- r.t], ",")) ++ "\\n"'

        def prog(expr, fails=("Oob",)):
            arms = "".join(f'!{f} -> "{f}" | ' for f in fails)
            return "main = " + show.format(expr, arms) + "\n"

        def expect(t0, s0, xs, f):
            try:
                return line(*ref(t0, s0, xs, f))
            except Fail as e:
                return f"{e}\n"

        # 1. Order is observable: f reads the table as written so far and the threaded state; two writes per
        # step, sometimes to the same index (the later one wins), values depend on both.
        rng = random.Random(107)
        progs, wants = [], []
        for case in range(40):
            nt = rng.randint(1, 12)
            t0 = [rng.randint(-5, 20) for _ in range(nt)]
            xs = [rng.randint(0, 30) for _ in range(rng.randint(0, 25))]
            a, b, c = rng.randint(1, 7), rng.randint(0, 7), rng.randint(1, 5)

            def f(t, s, x, a=a, b=b, c=c, nt=nt):
                j = x % nt
                return s + t[j], [((x * a + b) % nt, t[j] + x), ((x * c) % nt, s - x)]
            progs.append(f"c{case}() = amend({t0}, 0, {xs if xs else '[] : Seq[N]'}, (t, s, x) -> (j = x % {nt}; "
                         f"{{s: s + t[j], w: [{{i: (x * {a} + {b}) % {nt}, v: t[j] + x}}, {{i: (x * {c}) % {nt}, v: s - x}}]}}))")
            wants.append(line(*ref(t0, 0, xs, f)))
        body = "\n".join(progs) + "\nmain = >Out " + " ++ ".join(
            f'(r = c{k}(); enc(Dec, r.s) ++ "|" ++ join([enc(Dec, v) | v <- r.t], ",") ++ "\\n")' for k in range(len(progs))) + "\n"
        out, err = run(body)
        check("40 random programs: f sees the table so far, writes in order, later write wins", out == "".join(wants), (out or err)[:400])

        # 2. Union-find (path compression + union by size) on random graphs: unions made = n - components.
        progs, wants = [], []
        for case in range(30):
            nv = rng.randint(1, 60)
            es = [(rng.randrange(nv), rng.randrange(nv)) for _ in range(rng.randint(0, 2 * nv))]
            es_ax = "[" + ", ".join(f"{{a: {a}, b: {b}}}" for a, b in es) + "]" if es else "[] : Seq[{a: N, b: N}]"
            progs.append(f"u{case}() = r = uf({nv}, {es_ax}); {{k: r.s, roots: len([v | v <- r.t, v < 0]), "
                         f"size: sum([0 - v | v <- r.t, v < 0])}}")
            c = components(nv, es)
            wants.append(f"{nv - c},{c},{nv}\n")
        body = UF + "\n".join(progs) + "\nmain = >Out " + " ++ ".join(
            f'(r = u{k}(); enc(Dec, r.k) ++ "," ++ enc(Dec, r.roots) ++ "," ++ enc(Dec, r.size) ++ "\\n")'
            for k in range(len(progs))) + "\n"
        out, err = run(body)
        check("union-find on 30 random graphs: unions, roots and set sizes match a DFS", out == "".join(wants), (out or err)[:400])

        # 3. Edge cases: no steps, no writes, generic table values (Text), records as state.
        out, err = run(prog("amend([3, 4], 7, [] : Seq[N], (t, s, x) -> {s: s // 0, w: [{i: 9, v: 0}]})"))
        check("no steps: {s0, t0}, f never called", out == "7|3,4\n", out or err)
        out, err = run(prog("amend([3, 4], 0, [1, 2, 3], (t, s, x) -> {s: s + x + t[1], w: ([] : Seq[{i: N, v: I}])})"))
        check("no writes: the table is unchanged, the state still threads", out == "18|3,4\n", out or err)
        out, err = run('main = >Out (amend(["a", "b", "c"], "", [2, 0, 2], (t, s, x) -> {s: s ++ t[x], w: [{i: x, v: t[x] ++ t[x]}]}) '
                       '? !Oob -> "Oob" | r -> r.s ++ "|" ++ join(r.t, ",")) ++ "\\n"\n')
        check("Text table and Text state", out == "cacc|aa,b,cccc\n", out or err)

        # 4. Failures: index outside the table (also negative), f's own failures, budgets.
        for src_, name in (("amend([1, 2], 0, [5], (t, s, x) -> {s: s, w: [{i: 2, v: 0}]})", "write index 2 -> !Oob"),
                           ("amend([1, 2], 0, [5], (t, s, x) -> {s: s, w: [{i: 0, v: 9}, {i: 0 - 1, v: 0}]})", "write index -1 -> !Oob")):
            out, err = run(prog(src_))
            check(name, out == "Oob\n", out or err)
        out, err = run(prog("amend([1, 2], 0, [5, 0], (t, s, x) -> {s: s, w: [{i: 0, v: 10 // x}]})", ("Oob", "Div0")))
        check("failure of f propagates", out == "Div0\n", out or err)
        out, err = run('main = >Out enc(Dec, (budget({steps: 200}, () -> amend([0 | v <- 1..1000], 0, 0..999, '
                       '(t, s, x) -> {s: s + 1, w: [{i: x, v: s}]}).s) ? !Budget -> 0 - 1 | !Oob -> 0 - 2 | v -> v)) ++ "\\n"\n')
        check("budget charges amend's work (!Budget)", out == "-1\n", out or err)

        # 5. Value semantics: the caller's t0 is unchanged; a state holding the table itself is a snapshot.
        out, err = run('main = t = [5, 5, 5]; r = amend(t, 0, [0, 2], (u, s, x) -> {s: s + 1, w: [{i: x, v: 9}]}); '
                       '>Out join([enc(Dec, v) | v <- t ++ r.t], ",") ++ "\\n"\n')
        check("t0 shared by the caller is not modified", out == "5,5,5,9,5,9\n", out or err)
        out, err = run('main = >Out (amend([0, 0, 0], [] : Seq[N], [0, 1, 2], (t, s, x) -> {s: t, w: [{i: x, v: x + 1}]}) '
                       '? !Oob -> "Oob" | r -> join([enc(Dec, v) | v <- r.s ++ r.t], ",")) ++ "\\n"\n')
        check("state that holds the table is a value (snapshot before the last step's writes)", out == "1,2,0,1,2,3\n", out or err)
        b = 10 ** 30
        out, err = run(prog(f"amend([{b}, 0], {b}, [1, 2], (t, s, x) -> {{s: s * x, w: [{{i: x % 2, v: t[0] + x}}]}})"))
        check("big integers in table and state", out == line(2 * b, [b + 2, b + 1]), out or err)

        # 6. Scale: 200,000 elements, 300,000 random unions, in place; and the plain fold that copies the
        # table each step, for comparison on 3,000.
        nv, ne = 200_000, 300_000
        src = (UF + f"es() = [{{a: (k * 7919 + 13) % {nv}, b: (k * k * 31 + k * 104729 + 7) % {nv}}} | k <- 0..{ne - 1}]\n"
               f"main = >Out (uf({nv}, es()) ? !Oob -> \"Oob\" | !Empty -> \"Empty\" | !Bound -> \"Bound\" | !Range -> \"Range\" "
               f"| r -> enc(Dec, r.s)) ++ \"\\n\"\n")
        es = [((k * 7919 + 13) % nv, (k * k * 31 + k * 104729 + 7) % nv) for k in range(ne)]
        t1 = time.time()
        out, err = run(src, timeout=300)
        dt = time.time() - t1
        check(f"200,000 elements, 300,000 unions (compile + run {dt:.1f}s, under 60s)",
              out == f"{nv - components(nv, es)}\n" and dt < 60, (out or err)[:300])
        # the fold has no in-place write: rebuild the table from the writes each step
        fold_src = (UF + "put(t:Seq[I], ws) = fold(t, ws, (u, w) -> [k == w.i ? true -> w.v | false -> u[k] | k <- 0..len(u) - 1])\n"
                    "uff(n:N, es) = fold({s: 0, t: [0 - 1 | v <- 1..n]}, es, (st, e) -> (r = ufjoin(st.t, st.s, e); {s: r.s, t: put(st.t, r.w)}))\n")
        small = 3000
        es_s = f"[{{a: (k * 7919 + 13) % {small}, b: (k * k * 31 + k * 104729 + 7) % {small}}} | k <- 0..{small - 1}]"
        t1 = time.time()
        out_a, err_a = run(fold_src + f"main = >Out enc(Dec, (uf({small}, {es_s}) ? !Oob -> 0 | r -> r.s)) ++ \"\\n\"\n", timeout=300)
        da = time.time() - t1
        t1 = time.time()
        out_f, err_f = run(fold_src + f"main = >Out enc(Dec, (uff({small}, {es_s}) ? !Oob -> 0 | r -> r.s)) ++ \"\\n\"\n", timeout=300)
        df = time.time() - t1
        print(f"  3,000 elements, 3,000 unions: amend {da:.2f}s, fold rebuilding the table {df:.2f}s")
        check("amend agrees with the plain fold it stands for", out_a is not None and out_a == out_f, (out_a or err_a or "") + (out_f or err_f or ""))

        # 7. Checker.
        def rejects(source, needle, name):
            _, r = compile_(source)
            check(name, r.returncode != 0 and needle in r.stderr, r.stderr.strip()[-200:])
        rejects('main = >Out enc(Dec, amend(5, 0, [1], (t, s, x) -> {s: s, w: [{i: 0, v: 1}]}).s) ++ "\\n"\n',
                "initial value must be a sequence", "non-sequence table rejected")
        rejects('main = >Out enc(Dec, amend([1], 0, 3, (t, s, x) -> {s: s, w: [{i: 0, v: 1}]}).s) ++ "\\n"\n',
                "runs over a sequence", "non-sequence steps rejected")
        rejects('main = >Out enc(Dec, amend([1], 0, [1], (t, s, x) -> {s: s, writes: [{i: 0, v: 1}]}).s) ++ "\\n"\n',
                "must return a record", "step must return {s, w}")
        rejects('main = >Out enc(Dec, amend([1], 0, [1], (t, s, x) -> {s: s, w: [{k: 0, v: 1}]}).s) ++ "\\n"\n',
                "writes must be", "writes must be {i, v} records")
        rejects('main = >Out enc(Dec, amend([1], 0, [1], (t, s, x) -> {s: s, w: [{i: "a", v: 1}]}).s) ++ "\\n"\n',
                "writes must be", "write index must be an integer")
        rejects('main = >Out enc(Dec, amend([1], 0, [1], (t, s, x) -> {s: s, w: [{i: 0, v: "a"}]}).s) ++ "\\n"\n',
                "one domain each", "write of another domain into the table rejected")

    print(f"{'ALL PASS' if not failures else 'FAILURES: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
