"""powmod tests (opcode 75, provisional). Headless, a few seconds.

Usage: python3 compiler/tests/test_powmod.py path/to/axiom-host
powmod(b, e, m) is b^e mod m with AXIOM's Euclidean '%': 0 <= r < |m|, for any integer b and m != 0 and
e : N; 0^0 = 1, so powmod(b, 0, m) = 1 % |m|. Expected values come from Python's pow(b, e, abs(m)),
which is the same Euclidean residue. Operands cover zero, +-1, the int64 boundaries (the engine's fast
path uses 128-bit products) and big values on both sides of them, for b, e and m. Also: m = 0 is !Div0,
checker rules (e must be N, Div0 unless m is proven != 0), the fact r < m that lets a result index a
table, a big exponent with a small modulus, and agreement with b^e % m where that is still affordable.
"""
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"


def lit(v):
    return f"({v})" if v >= 0 else f"(0 - {-v})"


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

    with tempfile.TemporaryDirectory(prefix="axiom-powmod-") as tmp:
        work = Path(tmp)
        n = [0]

        def compile_(source, *flags):
            n[0] += 1
            src, out = work / f"p{n[0]}.axc", work / f"p{n[0]}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out), *flags],
                               capture_output=True, text=True, timeout=120, check=False)
            return out, r

        def run(source):
            out, r = compile_(source)
            if r.returncode != 0:
                return None, r.stderr
            p = subprocess.run([str(host), str(out)], capture_output=True, text=True, timeout=120, check=False)
            return p.stdout, p.stderr

        def values(exprs):
            got = []
            for i in range(0, len(exprs), 150):
                body = ", ".join(exprs[i:i + 150])
                out, err = run(f'main = >Out enc(Json, [{body}]) ++ "\\n"\n')
                if out is None or not out.strip():
                    return None, err
                got += json.loads(out)
            return got, ""

        rng = random.Random(60)
        edge = [0, 1, -1, 2, -2, 3, 7, -7, 255, 2 ** 31 - 1, -2 ** 31, 2 ** 32 + 15, 2 ** 62 - 57,
                2 ** 63 - 25, 2 ** 63 - 1, -2 ** 63, 2 ** 63, -2 ** 63 - 1, 2 ** 64 - 59, 2 ** 89 - 1,
                -(2 ** 100) + 3, 10 ** 30 + 57]
        rand = [rng.getrandbits(b) * rng.choice((1, -1)) for b in (8, 31, 40, 62, 63, 64, 65, 100, 200) for _ in range(4)]
        vals = edge + rand
        exps = [0, 1, 2, 3, 63, 64, 65, 1000, 2 ** 31 + 11, 2 ** 63 - 1, 2 ** 64 + 1, 10 ** 40 + 3]

        # 1: int64 fast path: every b, e, m fits int64 (m != 0)
        small = [v for v in vals if -2 ** 63 <= v < 2 ** 63]
        cases = [(b, e, m) for b in small for e in exps if e < 2 ** 63 for m in small if m != 0 and rng.random() < 0.08]
        got, err = values([f"powmod({lit(b)}, {e}, {lit(m)})" for b, e, m in cases])
        want = [pow(b, e, abs(m)) for b, e, m in cases]
        bad = [] if got is None else [(c, g, w) for c, g, w in zip(cases, got, want) if g != w]
        check(f"int64 path: {len(cases)} cases, both signs of b and m, m up to +-2^63", got is not None and not bad,
              err[-300:] if got is None else str(bad[:3]))
        # 2: big path: any of b, e, m beyond int64
        cases = [(b, e, m) for b in vals for e in exps for m in vals
                 if m != 0 and (abs(b) >= 2 ** 63 or e >= 2 ** 63 or abs(m) >= 2 ** 63 or m == -2 ** 63)
                 and rng.random() < 0.06]
        got, err = values([f"powmod({lit(b)}, {e}, {lit(m)})" for b, e, m in cases])
        want = [pow(b, e, abs(m)) for b, e, m in cases]
        bad = [] if got is None else [(c, g, w) for c, g, w in zip(cases, got, want) if g != w]
        check(f"big path: {len(cases)} cases (b, e or m beyond int64)", got is not None and not bad,
              err[-300:] if got is None else str(bad[:3]))
        # 3: edge identities: 0^0 = 1, modulus +-1 gives 0, b^0 = 1 % |m|
        exprs = ["powmod(0, 0, 7)", "powmod(0, 0, 1)", "powmod(5, 0, 0 - 1)", "powmod(0, 5, 7)",
                 "powmod(0 - 1, 3, 10)", "powmod(0 - 1, 4, 10)", "powmod(12345678901234567890123, 0, 1000)",
                 "powmod(2, 10, 0 - 1000)", "powmod(0 - 2, 3, 0 - 5)"]
        got, err = values(exprs)
        check("edges: 0^0, modulus +-1, e = 0, negative b and m",
              got == [1, 0, 0, 0, 9, 1, 1, 24, 2], err[-200:] if got is None else str(got))
        # 4: agreement with the definition b^e % m where b^e is affordable, written in AXIOM itself
        src = ('main = >Out enc(Json, [powmod(b, e, m) == fold(1, 1..e, (a, i) -> a * b) % m'
               ' | b <- (0 - 12)..12, e <- 0..20, m <- [1, 2, 3, 10, 97, 1000003, 0 - 7]]) ++ "\\n"\n')
        out, err = run(src)
        check("powmod(b, e, m) == b^e % m for b in -12..12, e in 0..20, seven moduli",
              bool(out) and all(json.loads(out)), (err or out or "")[-300:])
        # 5: Fermat: a^(p-1) = 1 mod p for a big prime p; a strong pseudoprime to base 2 is caught by base 3
        p = 2 ** 127 - 1
        got, err = values([f"powmod({a}, {p - 1}, {p})" for a in (2, 3, 10 ** 20 + 1)] + ["powmod(3, 2046, 2047)"])
        check("Fermat on 2^127 - 1; 2047 = 23 * 89 fails base 3", got == [1, 1, 1, pow(3, 2046, 2047)],
              err[-200:] if got is None else str(got))
        # 6: m = 0 is !Div0 (in both paths), and can be matched
        out, err = run('f(m:I) = powmod(3, 5, m)\n'
                       'main = >Out enc(Json, [f(0) ? !Div0 -> 0 - 1 | v -> v, f(7), '
                       '(powmod(123456789012345678901234567890, 3, 0 * 5) ? !Div0 -> 0 - 2 | v -> v)]) ++ "\\n"\n')
        check("m = 0 is !Div0", out is not None and json.loads(out or "null") == [-1, 5, -2], (err or out or "")[-300:])
        # 7-11: checker rules
        for src, want_ok, name in [
            ("f(b:I, e:I, m:N) = powmod(b, e, m + 1)\nmain = >Out enc(Dec, f(2, 3, 4))\n", False, "exponent must be N"),
            ("f(b:I, e:N, m:N) : N = powmod(b, e, m + 1)\nmain = >Out enc(Dec, f(0 - 2, 3, 4))\n", True, "result is N"),
            ('main = >Out enc(Dec, powmod(2, 3, "a"))\n', False, "rejects text"),
            ("main = >Out enc(Dec, powmod(2, 3))\n", False, "needs three arguments"),
        ]:
            out, r = compile_(src)
            check(f"checker: {name}", (r.returncode == 0) == want_ok, r.stderr[-200:])
        # !Div0 is in F unless the modulus is proven != 0
        _, r = compile_("f(b:I, e:N, m:I) : N = powmod(b, e, m)\ng(b:I, e:N, m:N) : N = powmod(b, e, m + 1)\n"
                        "main = >Out enc(Dec, f(2, 3, 5) + g(2, 3, 4))\n", "--review")
        fl = {ln.strip()[0]: ln for ln in r.stdout.splitlines() if ln.strip()[:2] in ("f(", "g(")}
        check("checker: F has !Div0 for m : I, not for m + 1 with m : N",
              "Div0" in fl.get("f", "") and "Div0" not in fl.get("g", "Div0"), r.stdout[-300:] + r.stderr[-200:])
        # 12: facts: m >= 1 proves 0 <= powmod(b, e, m) < m, so it indexes a table of m entries without !Oob
        src = ("f(xs:Seq[N], b:N, e:N) = need len(xs) == 8 !Range; xs[powmod(b, e, 8)]\n"
               "main = >Out enc(Dec, f([10, 11, 12, 13, 14, 15, 16, 17], 3, 3))\n")
        _, r = compile_(src, "--review")
        line = next((ln for ln in r.stdout.splitlines() if ln.strip().startswith("f(")), "")
        check("facts: powmod(b, e, 8) indexes a table of 8 without !Oob", r.returncode == 0 and line and "Oob" not in line,
              r.stdout[-300:] + r.stderr[-300:])
        out, err = run(src)
        check("facts: value xs[3^3 mod 8]", out == "13", repr(out) + err[-200:])
        # 13: a huge exponent with a small modulus is fast (never builds b^e)
        out, err = run(f"main = >Out enc(Dec, powmod(7, {10 ** 200}, 1000000007))\n")
        check("powmod(7, 10^200, 10^9 + 7)", out == str(pow(7, 10 ** 200, 10 ** 9 + 7)), (err or out or "")[-200:])
        # 14: a quotient by a constant is a decreasing measure (a // 2 < a for a >= 1), used by Euler 60
        out, err = run("twos(m:N) : N = m > 0 and even(m) ? true -> 1 + twos(m // 2) | false -> 0\n"
                       "main = >Out enc(Json, [twos(m) | m <- [1, 2, 12, 1024, 0]]) ++ \"\\n\"\n")
        check("recursion on m // 2 is accepted (strictly decreasing for m >= 1)", out is not None and json.loads(out or "null") == [0, 1, 2, 10, 0],
              (err or out or "")[-300:])

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
