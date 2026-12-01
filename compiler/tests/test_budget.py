"""Budget tests (axiom_adapter/BUDGETS.md, manual §8a). Headless, no network, a few seconds.

Usage: python3 compiler/tests/test_budget.py path/to/axiom-host
Step counts asserted here are derived by reading, from the step rule in the manual, not measured.
"""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"

COUNT = "count(n:N) = until(s -> s == n, s -> s + 1, 0, n)\n"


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

    with tempfile.TemporaryDirectory(prefix="axiom-budget-") as tmp:
        work = Path(tmp)
        n = [0]

        def compile_(source, *extra):
            n[0] += 1
            src, out = work / f"p{n[0]}.axc", work / f"p{n[0]}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out), *extra],
                               capture_output=True, timeout=60, check=False)
            return out, r

        def build(source):
            out, r = compile_(source)
            if r.returncode != 0:
                raise SystemExit(f"compile failed:\n{source}\n{r.stderr.decode()}")
            return out

        def run(*args):
            return subprocess.run([str(host), *map(str, args)], cwd=work, capture_output=True, timeout=60, check=False)

        def out_of(source):
            r = run(build(source))
            return r.stdout.decode(), r

        def issue(r):
            try:
                return json.loads(r.stderr.decode().strip().splitlines()[-1]).get("issue")
            except (ValueError, IndexError):
                return None

        def caught(limits, body, defs=COUNT):
            return defs + f"main() = >Out enc(Dec, budget({limits}, () -> {body}) ? !Budget → 0 - 1 | v → v)\n"

        # Steps, derived by reading: the budgeted call 1 + count 1 + 10 iterations of until
        # (condition call, step call, loop) 30 + final condition 1 = 33.
        check("until: 33 steps suffice", out_of(caught("{steps: 33}", "count(10)"))[0] == "10")
        check("until: 32 steps run out (!Budget)", out_of(caught("{steps: 32}", "count(10)"))[0] == "-1")
        # sum(xs) = fold: budgeted call 1 + sum 1 + per element (function call + loop) 2·5 = 12.
        check("fold: 12 steps suffice", out_of(caught("{steps: 12}", "sum([1, 2, 3, 4, 5])", ""))[0] == "15")
        check("fold: 11 steps run out", out_of(caught("{steps: 11}", "sum([1, 2, 3, 4, 5])", ""))[0] == "-1")
        # A comprehension: budgeted call 1 + one per element 10 = 11.
        check("comprehension: 11 steps suffice", out_of(caught("{steps: 11}", "len([x | x <- 1..10])", ""))[0] == "10")
        check("comprehension: 10 steps run out", out_of(caught("{steps: 10}", "len([x | x <- 1..10])", ""))[0] == "-1")
        manual = "until(s -> s == 10, s -> s + 1, 0, 10)"      # manual §8a example
        check("manual example: 32 steps suffice", out_of(caught("{steps: 32}", manual, ""))[0] == "10")
        check("manual example: 31 steps run out", out_of(caught("{steps: 31}", manual, ""))[0] == "-1")
        check("steps 0: even the call does not fit", out_of(caught("{steps: 0}", "1", ""))[0] == "-1")
        big = out_of(caught("{steps: 100000000000000000000000}", "count(10)"))[0]
        check("a limit beyond 64 bits is no limit", big == "10", big)
        computed = out_of(COUNT + "lim(k:N) = k * 3 + 3\n"
                          "main() = >Out enc(Dec, budget({steps: lim(10)}, () -> count(10)) ? !Budget → 0 - 1 | v → v)\n")[0]
        check("limits are computed values", computed == "10", computed)

        # Unhandled: reported as the semantic failure !Budget, not as a resource issue.
        s, r = out_of(COUNT + "main() = >Out enc(Dec, budget({steps: 5}, () -> count(10)))\n")
        check("unhandled !Budget ends main as a semantic failure", r.returncode != 0 and issue(r) == "!Budget", r.stderr)

        # Scoping. An exhausted outer budget is not caught by handlers inside it, even !_ ...
        nested = COUNT + (
            "inner(n:N) = budget({steps: 1000000}, () -> count(n)) ? !_ → 0 | v → v\n"
            "main() = >Out enc(Dec, budget({steps: 50}, () -> inner(100)) ? !Budget → 0 - 1 | v → v)\n")
        check("outer !Budget passes through inner handlers", out_of(nested)[0] == "-1")
        # ... and an exhausted inner budget is the inner expression's failure; the outer one goes on.
        nested2 = COUNT + (
            "inner(n:N) = budget({steps: 10}, () -> count(n)) ? !Budget → 7 | v → v\n"
            "main() = >Out enc(Dec, budget({steps: 1000}, () -> inner(100) + count(5)) ? !Budget → 0 - 1 | v → v)\n")
        check("inner !Budget is handled inside, outer continues", out_of(nested2)[0] == "12")
        # Steps used inside an inner budget also count for the outer one.
        nested3 = COUNT + (
            "main() = >Out enc(Dec, budget({steps: 40}, () -> budget({steps: 1000}, () -> count(10)) + count(10)) "
            "? !Budget → 0 - 1 | !Bound → 0 - 2 | v → v)\n")
        check("inner steps count for the outer budget", out_of(nested3)[0] == "-1")
        # A semantic failure inside stays that failure.
        s, r = out_of(COUNT + "main() = >Out enc(Dec, budget({steps: 1000}, () -> 1 // 0) ? !Budget → 0 - 1 | !Div0 → 0 - 2 | v → v)\n")
        check("inner failures pass through unchanged", s == "-2", s)

        # Cells: live memory created inside the budget.
        check("cells: a 100,000-element range does not fit 1,000 cells",
              out_of(caught("{cells: 1000}", "len(1..100000)", ""))[0] == "-1")
        check("cells: a 1,000-element range fits 1,100,000 cells",
              out_of(caught("{cells: 1100000}", "len(1..1000)", ""))[0] == "1000")
        temp = out_of(caught("{cells: 2000}", "fold(0, 1..100, (s, x) -> s + len(1..x * 3))", ""))[0]
        check("cells: memory freed inside the budget is available again", temp == str(sum(3 * x for x in range(1, 101))), temp)
        s, r = out_of("main() = >Out enc(Dec, len(1..1000000000))\n")
        check("without a budget a huge range is the environmental limit", issue(r) == "F_RESOURCE_LIMIT", r.stderr)
        check("inside a cells budget the same range is !Budget",
              out_of(caught("{cells: 1000000}", "len(1..1000000000)", ""))[0] == "-1")

        # Types: !Budget always; !Deny and @Clock only for time.
        _, r = compile_(COUNT + "main() = >Out enc(Dec, budget({steps: 5, cells: 9}, () -> count(3)))\n", "--review")
        rv = r.stdout.decode()
        check("steps/cells: F has !Budget, E has no @Clock", re.search(r"main\(\) : Unit +F \{!Bound, !Budget, !Io\} +E \{>Out\}", rv) is not None, rv)
        _, r = compile_(COUNT + "main() = >Out enc(Dec, budget({ms: 5}, () -> count(3)))\n", "--review")
        rv = r.stdout.decode()
        check("ms: F has !Budget and !Deny, E has @Clock", re.search(r"F \{!Bound, !Budget, !Deny, !Io\} +E \{>Out, @Clock\}", rv) is not None, rv)
        for name, src, msg in [
            ("unknown limit", "main() = >Out enc(Dec, budget({fuel: 5}, () -> 1))\n", "unknown budget limit 'fuel'"),
            ("limit must be N", "main() = >Out enc(Dec, budget({steps: 0 - 5}, () -> 1))\n", "must be N"),
            ("limits must be a record", "main() = >Out enc(Dec, budget(5, () -> 1))\n", "must be a record"),
            ("function value has no arguments", "main() = >Out enc(Dec, budget({steps: 5}, x -> 1))\n", "without arguments"),
            ("no !Budget arm without a budget", "main() = >Out enc(Dec, 1 + 1 ? !Budget → 0 | v → v)\n", "unreachable arm"),
        ]:
            _, r = compile_(src)
            check(f"compile error: {name}", r.returncode != 0 and msg in r.stderr.decode(), r.stderr.decode())

        # Time: wall clock, so @Clock; record/replay makes a run exact again.
        timed = build(COUNT + (
            "main() =\n"
            "  t = budget({ms: 30}, () -> count(1000000000)) ? !Budget → 0 - 1 | v → v;\n"
            "  >Out enc(Dec, t) ++ \"\\n\";\n"
            "  u = budget({ms: 600000}, () -> count(1000)) ? !Budget → 0 - 1 | v → v;\n"
            "  >Out enc(Dec, u) ++ \"\\n\"\n"))
        r = run("--record", "t.tr", timed)
        check("time: a long loop runs out, a short one completes", r.returncode == 0 and r.stdout == b"-1\n1000\n", r.stdout + r.stderr)
        trace = (work / "t.tr").read_text()
        clk = [l for l in trace.splitlines() if l.startswith("clk ")]
        check("time: clock readings are recorded", len(clk) >= 3, len(clk))
        rp = run("--replay", "t.tr", timed)
        check("time: replay reproduces the run exactly", rp.returncode == 0 and rp.stdout == r.stdout and rp.stderr == b"", rp.stderr)
        # A recording whose clock never advances: the program keeps asking for the clock after the
        # recorded readings: divergence, never a different silent result.
        frozen = re.sub(r"(?m)^clk 1 \d+$", "clk 1 5", trace)
        (work / "f.tr").write_text(frozen)
        rp = run("--replay", "f.tr", timed)
        check("time: a changed clock reading is reported as divergence", rp.returncode != 0 and issue(rp) == "F_REPLAY_DIVERGED", rp.stderr)
        # No clock: the time budget fails !Deny at entry, like any device.
        deny = build("main() = >Out enc(Dec, budget({ms: 10}, () -> 1) ? !Deny → 7 | !Budget → 8 | v → v)\n")
        r = run("--record", "d.tr", deny)
        check("time: with a clock the computation runs", r.stdout == b"1", r.stdout)
        t = (work / "d.tr").read_text().splitlines()
        t = [("clk 0 0" if l.startswith("clk ") else "out 1 37" if l.startswith("out ") else l) for l in t]
        (work / "d2.tr").write_text("\n".join(t) + "\n")
        rp = run("--replay", "d2.tr", deny)
        check("time: without a clock the budget fails !Deny", rp.returncode == 0 and rp.stdout == b"7", rp.stdout + rp.stderr)

        # Determinism: a step/cells budget gives the same answer every run (no clock read at all).
        det = build(caught("{steps: 500, cells: 100000}", "count(1000)"))
        outs = {run(det).stdout for _ in range(3)}
        r = run("--record", "s.tr", det)
        check("steps: same result every run", len(outs) == 1 and outs == {b"-1"}, outs)
        check("steps: no clock is read", "clk " not in (work / "s.tr").read_text())

        # cost(() -> e): the measured steps and peak cells are exactly the smallest budgets that suffice.
        r = out_of(COUNT + "main() = r = cost(() -> count(10)); >Out enc(Dec, r.value) ++ \" \" ++ enc(Dec, r.steps)\n")[0]
        check("cost: value and steps of count(10) (33, as derived above)", r == "10 33", r)
        _, r = compile_(COUNT + "main() = >Out enc(Dec, cost(() -> count(3)).steps)\n", "--review")
        check("cost: no effect or failure of its own", re.search(r"main\(\) : Unit +F \{!Bound, !Io\} +E \{>Out\}", r.stdout.decode()) is not None, r.stdout)
        BODIES = [
            "count(25)", "sum(1..40)", "len([x * y | x <- 1..20, y <- 1..x, even(x + y)])",
            "len(sort(x -> 0 - x, [x * 7 % 13 | x <- 1..60]))", "len(join([enc(Dec, x) | x <- 1..50], \",\"))",
            "gcd(1071, 462)", "len(fold([], 1..30, (s, x) -> s ++ [x, x]))", "len(split(\"a,bb,,ccc,d\", ','))",
            "until(s -> s.k == 0, s -> {k: s.k - 1, acc: s.acc ++ [s.k]}, {k: 12, acc: [0]}, 20).k",
            "len(1..5000)", "(fold(1, 1..60, (p, x) -> p * x) ? v → 1 | !_ → 0)", "1",
        ]
        GCD = "gcd(a:N, b:N) = b ? 0 → a | m → gcd(m, a % m)\n"
        for i, body in enumerate(BODIES):
            prog = COUNT + GCD + (
                f"f() = {body}\n"
                "probe(k:N, c:N) = (budget({steps: k}, () -> f()) ? !Budget → \"x\" | _ → \"o\") ++ "
                "(budget({cells: c}, () -> f()) ? !Budget → \"x\" | _ → \"o\")\n"
                "main() =\n  r = cost(() -> f());\n"
                "  >Out enc(Dec, r.steps) ++ \" \" ++ enc(Dec, r.cells) ++ \" \" ++ probe(r.steps, r.cells) ++ \" \";\n"
                "  need r.steps > 0 !Empty; need r.cells > 0 !Empty;\n"
                "  >Out probe((r.steps - 1) as N, r.cells) ++ \" \" ++ probe(r.steps, (r.cells - 1) as N)\n")
            s_, r = out_of(prog)
            parts = s_.split()
            ok = len(parts) == 5 and parts[2] == "oo" and parts[3] == "xo" and parts[4] == "ox"
            if len(parts) == 3 and parts[1] == "0":      # allocates nothing: no cells budget can fail
                ok = parts[2] == "oo"
            check(f"cost = tightest budget: {body[:40]}", ok, s_ + r.stderr.decode())
        # Regression: a cells limit just below what a single allocation needs is !Budget, not host memory.
        check("cells: one cell short of a sequence is !Budget",
              out_of(caught("{cells: 1000}", "len(1..1000)", ""))[0] == "-1")

        # Budgets in a module's exported signature (needs the module system, PR #5; skipped without it).
        if (AXC.parent / "axc_modules.py").exists():
            (work / "bmod.axc").write_text(COUNT + (
                "export bounded(n:N, k:N) : N !Bound !Budget = budget({steps: k}, () -> count(n))\n"
                "export timed(n:N) : N !Bound !Budget !Deny @Clock = budget({ms: 60000}, () -> count(n))\n"), encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), "--interface", str(work / "bmod.axc")],
                               capture_output=True, timeout=60, check=False)
            check("modules: exported signatures carry !Budget and @Clock", r.returncode == 0
                  and "export timed(n:N) : N !Bound !Budget !Deny @Clock" in r.stdout.decode(), r.stdout + r.stderr)
            s, r = out_of('use "bmod.axc" (bounded, timed)\n'
                          'main = >Out enc(Dec, bounded(10, 100)) ++ " " ++ enc(Dec, bounded(10, 3) ? !Budget → 0 | v → v)'
                          ' ++ " " ++ enc(Dec, timed(5) ? !Budget → 0 | !Deny → 1 | v → v)\n')
            check("modules: !Budget from an imported definition is matched by the caller", s == "10 0 5", s + r.stderr.decode())
            (work / "bad.axc").write_text(COUNT + "export quiet(n:N) : N !Bound = budget({steps: 5}, () -> count(n))\n", encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), "--interface", str(work / "bad.axc")],
                               capture_output=True, timeout=60, check=False)
            check("modules: a signature without !Budget is rejected", r.returncode != 0
                  and "!Budget, which its signature does not declare" in r.stderr.decode(), r.stderr)
        else:
            print("modules: SKIPPED (module system not on this branch)")

    print("all budget tests passed" if not failures else f"{len(failures)} budget test(s) failed: {', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
