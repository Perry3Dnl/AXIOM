"""Checker diagnostics a program author (often a model) can act on, and runtime failure sites.

Usage: python3 compiler/tests/test_diagnostics.py path/to/axiom-host   (headless; no network)

- An exported signature that leaves out a failure names each unproven need: its text and position, the
  facts the checker had there, and values those facts allow that break it. Declared and inferred
  failures and effects are both listed, and each effect names the call that brings it in.
- A linear fact the checker cannot prove (an I index, a range step, a shift count, `e : N`) says what it
  needed, what it knew, and a counterexample.
- At run time the host reports the function and byte offset of the instruction that raised an unhandled
  failure; `axc --where=F:OFFSET` names the source check. A failure that was handled does not leave a
  stale site behind.
- Counterexamples are checked: every value shown satisfies the facts shown and breaks the goal.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"
sys.path.insert(0, str(HERE.parent))
import axc  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def compile_err(w, name, src):
    p = w / f"{name}.axc"
    p.write_text(src, encoding="utf-8")
    r = subprocess.run([sys.executable, "-I", str(AXC), str(p), "-o", str(w / f"{name}.axiom")], capture_output=True, text=True)
    return r.returncode, r.stderr


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = str(Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory(prefix="axiom-diag-") as tmp:
        w = Path(tmp)

        rc, err = compile_err(w, "need", "export f(n:N, k:N) : I =\n  m = n - k;\n  need m >= 2 !Range;\n  m\nmain = >Out enc(Dec, f(5, 1))\n")
        check("undeclared failure: compile error", rc == 1, err)
        check("  lists declared and inferred failures", "(declared: none; inferred: !Range)" in err, err)
        check("  names the need, its text and position", "`need m >= 2 !Range` at line 3:3 is not proven" in err, err)
        check("  states the goal and the facts it had", "needs m >= 2; known: n >= 0, k >= 0, n == k + m" in err, err)
        check("  gives values those facts allow", "not ruled out: k = 0, m = 0, n = 0" in err, err)
        check("  suggests the ways out", "fix: add !Range to the signature" in err, err)

        rc, err = compile_err(w, "pre", "export f(n:N) : N = need n >= 2 !Range; n\nmain = >Out enc(Dec, f(5))\n")
        check("a leading need is named as a precondition", rc == 1 and "is a precondition: a caller that cannot prove it gets !Range" in err, err)

        rc, err = compile_err(w, "eff", "export g(h:N) : B !Deny !Io !Range !Empty !Parse = dhmp_close(h)\nmain = >Out enc(BoolText, g(1))\n")
        check("undeclared effect: declared vs inferred", rc == 1 and "(declared: none; inferred: @Net)" in err, err)
        check("  names the call that brings it in", "@Net: from a call to dhmp_close at line 1:52" in err, err)

        rc, err = compile_err(w, "idx", "g(xs:Seq[N], i:I) = xs[i]\nmain = >Out enc(Dec, g([1, 2], 0 - 1))\n")
        check("I index: goal, facts and counterexample", rc == 1 and "needs i >= 0; known: nothing about these names; not ruled out: i = -1" in err, err)

        rc, err = compile_err(w, "step", "g(a:I, k:I) = [x | x <- 0..9 by k]\nmain = >Out enc(Dec, len(g(1, 2)))\n")
        check("range step: needs k >= 1 with a counterexample", rc == 1 and "needs k >= 1" in err and "not ruled out: k = 0" in err, err)

        rc, err = compile_err(w, "asn", "g(a:N, b:N) = (need a >= b !Range; (a - b) : N)\nh(a:N, b:N) = (a - b) : N\nmain = >Out enc(Dec, g(3, 1) + h(3, 1))\n")
        check("assertion on I: the fact it needed", rc == 1 and "assertion failed: I is not provably N" in err and "needs a >= b" in err
              and "not ruled out: a = 0, b = 1" in err, err)

        # Runtime failure sites.
        src = w / "site.axc"
        src.write_text("f(n:N) = need n <= 9 !Range; n + 1\n"
                       "h(a:N, b:N) = a // b\n"
                       "safe(x:N) = h(x, 0) ? !Div0 -> 0 | v -> v\n"
                       "main = >Out enc(Dec, safe(3) + f(dec(Dec, @In.line) as N))\n", encoding="utf-8")
        prog = w / "site.axiom"
        subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(prog)], check=True)
        r = subprocess.run([host, str(prog)], input="12\n", capture_output=True, text=True)
        e = json.loads(r.stderr.strip().splitlines()[-1])
        check("the host reports the failing function and offset", r.returncode == 1 and e.get("issue") == "!Range" and "function" in e and "at" in e, r.stderr)
        r2 = subprocess.run([sys.executable, "-I", str(AXC), str(src), f"--where={e.get('function')}:{e.get('at')}", f"--program={prog}"],
                            capture_output=True, text=True)
        wh = json.loads(r2.stdout) if r2.returncode == 0 else {}
        check("--where names the need, after a handled !Div0 elsewhere", wh.get("kind") == "need" and wh.get("check") == "need n <= 9 !Range"
              and wh.get("function") == "f" and wh.get("line") == 1, r2.stdout + r2.stderr)
        r = subprocess.run([host, str(prog)], input="0\n", capture_output=True, text=True)
        check("no failure, nothing reported", r.returncode == 0 and r.stdout == "1", (r.stdout, r.stderr))
        b = bytearray(prog.read_bytes()); b[len(b) // 2] ^= 1; prog.write_bytes(bytes(b))
        r2 = subprocess.run([sys.executable, "-I", str(AXC), str(src), "--where=0:0", f"--program={prog}"], capture_output=True, text=True)
        check("--where refuses a program not built from this source", r2.returncode == 1 and "recompile" in r2.stderr, r2.stderr)
        r = subprocess.run([host, str(w / "nope.axiom")], capture_output=True, text=True)
        check("format errors keep the old report", "function" not in r.stderr, r.stderr)

    # Counterexamples are right whenever they are given, and absent when the facts prove the goal.
    L, C = axc.atom, axc.const
    x, y = L("x"), L("y")
    cases = [
        ([x - C(3)], x - C(5), True),                 # x >= 3 does not give x >= 5: x = 3
        ([x - C(3)], x - C(2), False),                # proven: no witness
        ([x, y, C(10) - x - y], x - y - C(1), True),   # 0 <= x, y, x + y <= 10: x = y = 0 breaks x > y
        ([x.scale(2) - C(1), C(1) - x], x - C(2), True),   # 1/2 <= x <= 1 over the integers: x = 1
    ]
    for facts, goal, has in cases:
        wv = axc.integer_witness(facts + [goal.scale(-1) + C(-1)])
        if not has:
            check("no counterexample for a provable goal", wv is None, wv)
            continue
        ok = wv is not None and all(f.k + sum(v * wv.get(a, 0) for a, v in f.c.items()) >= 0 for f in facts) \
            and goal.k + sum(v * wv.get(a, 0) for a, v in goal.c.items()) < 0
        check(f"counterexample satisfies the facts and breaks the goal ({wv})", ok, wv)
    check("an integer-infeasible system has no witness", axc.integer_witness([x.scale(2) - C(1), C(1) - x.scale(2)]) is None)

    print("all diagnostics tests passed" if not failures else f"{len(failures)} diagnostics test(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
