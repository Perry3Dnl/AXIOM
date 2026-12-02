"""isqrt tests (opcode 77, provisional). Headless, a few seconds.

Usage: python3 compiler/tests/test_isqrt.py path/to/axiom-host
isqrt(n) is the exact integer square root of n >= 0: the largest r with r * r <= n, exactly Python's
math.isqrt. Values cover 0, 1, every perfect square k^2 and its neighbours k^2 - 1, k^2 + 1 for k = 2^j and
2^j - 1 up to 2^150 (both sides of the int64 fast path), int64 limits, random values up to 4,000 bits and a
value of 2^16 bits. Also: the identity r^2 <= n < (r + 1)^2 written in AXIOM itself, checker rules (the
argument must be N; text and wrong arity are rejected), the facts 0 <= r <= n (so a result indexes a
table) and r >= 1 for n >= 1, and the native backend.
"""
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"
AXNATIVE = HERE.parent / "axnative.py"


def main():
    sys.set_int_max_str_digits(0)
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = Path(sys.argv[1]).resolve()
    failures = []

    def check(name, cond, detail=""):
        print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    with tempfile.TemporaryDirectory(prefix="axiom-isqrt-") as tmp:
        work = Path(tmp)
        n = [0]

        def compile_(source, *flags):
            n[0] += 1
            src, out = work / f"p{n[0]}.axc", work / f"p{n[0]}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out), *flags],
                               capture_output=True, text=True, timeout=120, check=False)
            return out, r

        def run(source, native=False, cflags=""):
            out, r = compile_(source)
            if r.returncode != 0:
                return None, r.stderr
            cmd = [str(host), str(out)]
            if native:
                lib = out.with_suffix(".so")
                q = subprocess.run([sys.executable, "-I", str(AXNATIVE), str(out), "-o", str(lib)],
                                   capture_output=True, text=True, timeout=300, check=False,
                                   env=dict(os.environ, AXNATIVE_CFLAGS=cflags))
                if q.returncode != 0:
                    return None, q.stderr
                cmd = [str(host), "--native", str(lib), str(out)]
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
            return p.stdout, p.stderr

        def values(exprs, prefix=""):
            got = []
            for i in range(0, len(exprs), 150):
                body = ", ".join(exprs[i:i + 150])
                out, err = run(f'{prefix}main = >Out enc(Json, [{body}]) ++ "\\n"\n')
                if out is None or not out.strip():
                    return None, err
                got += json.loads(out)
            return got, ""

        rng = random.Random(77)
        roots = sorted({r for j in range(0, 151) for r in (2 ** j, 2 ** j - 1, 3 ** (j // 2) + j)})
        vals = sorted({v for r in roots for v in (r * r - 1, r * r, r * r + 1) if v >= 0})
        vals += [2 ** 63 - 1, 2 ** 63, 2 ** 64 - 1, 2 ** 64, 3037000499 ** 2, 3037000500 ** 2 - 1]
        vals += [rng.getrandbits(rng.randrange(1, 4000)) for _ in range(60)]
        # 1: values, as literals (both the int64 and the big path)
        got, err = values([f"isqrt({v})" for v in vals])
        want = [math.isqrt(v) for v in vals]
        bad = [] if got is None else [(v, g, w) for v, g, w in zip(vals, got, want) if g != w]
        check(f"{len(vals)} values: k^2 - 1, k^2, k^2 + 1 up to 2^300, int64 limits, random up to 4,000 bits",
              got is not None and not bad, err[-300:] if got is None else str(bad[:3]))
        # 2: computed values through a function (registers, not literals), and 2^16 bits
        big = 3 ** 8000 + 12345
        out, err = run("f(n:N) : N = isqrt(n)\n"
                       "main = >Out enc(Json, [f(shl(1, 65536)), f(shl(1, 65537)), f(" + str(big) + "), f(9223372036854775807), f(9223372036854775807 + 1)]) ++ \"\\n\"\n")
        check("computed: 2^65536, 2^65537, 3^8000 + 12345, int64 max and max + 1",
              out is not None and json.loads(out or "null") == [2 ** 32768, math.isqrt(2 ** 65537), math.isqrt(big),
                                                              math.isqrt(2 ** 63 - 1), math.isqrt(2 ** 63)],
              (err or out or "")[-300:])
        # 3: the defining identity in AXIOM: r^2 <= n < (r + 1)^2
        out, err = run("ok(n:N) : B = (r = isqrt(n); r * r <= n and (r + 1) * (r + 1) > n)\n"
                       "main = >Out enc(Json, [ok(n) | n <- 0..20000]) ++ \"\\n\"\n")
        check("r^2 <= n < (r + 1)^2 for n in 0..20000",
              out is not None and all(json.loads(out or "[false]")), (err or out or "")[-300:])
        # 4-8: checker rules
        for src, want_ok, name in [
            ("f(n:I) = isqrt(n)\nmain = >Out enc(Dec, f(3))\n", False, "argument must be N"),
            ("main = >Out enc(Dec, isqrt(0 - 4))\n", False, "rejects a negative argument"),
            ("f(n:N) : N = isqrt(n)\nmain = >Out enc(Dec, f(3))\n", True, "result is N"),
            ('main = >Out enc(Dec, isqrt("a"))\n', False, "rejects text"),
            ("main = >Out enc(Dec, isqrt(1, 2))\n", False, "needs one argument"),
        ]:
            _, r = compile_(src)
            check(f"checker: {name}", (r.returncode == 0) == want_ok, r.stderr[-200:])
        # 9: no failures; facts r <= n index a table of n + 1 entries without !Oob, and r >= 1 for n >= 1
        src = ("f(n:N) = (t = [10 * i | i <- 0..n]; t[isqrt(n)])\n"
               "g(n:N) : N = n >= 1 ? true -> isqrt(n) - 1 | false -> 0\n"
               "main = >Out enc(Json, [f(0), f(1), f(8), f(100), g(8)]) ++ \"\\n\"\n")
        _, r = compile_(src, "--review")
        lines = {ln.strip()[0]: ln for ln in r.stdout.splitlines() if ln.strip()[:2] in ("f(", "g(")}
        check("facts: t[isqrt(n)] over 0..n has no !Oob; isqrt(n) - 1 is N for n >= 1",
              r.returncode == 0 and "Oob" not in lines.get("f", "Oob") and ": N" in lines.get("g", ""),
              r.stdout[-300:] + r.stderr[-300:])
        out, err = run(src)
        check("facts: values", out is not None and json.loads(out or "null") == [0, 10, 20, 100, 1], (err or out or "")[-300:])
        # 10: native backend gives the same values (int64, a fold and a computed argument), and a big argument is interpreted
        src = ("f(n:N) : N = isqrt(n) + isqrt(n // 3)\n"
               "s(n:N) : N = fold(0, 0..n, (a, i) -> a + isqrt(i))\n"
               "d(x:N, y:N) : N = isqrt(x * x + y * y)\n")
        exprs = [f"f({v})" for v in [0, 1, 2, 3, 4, 15, 16, 17, 2 ** 31, 2 ** 62, 2 ** 63 - 1, 2 ** 63, 2 ** 100 + 7]]
        exprs += ["s(100000)", "d(3, 4)", "d(5, 12)", "d(3037000499, 3037000499)", f"d({2 ** 40}, {2 ** 40})"]
        a, e1 = values(exprs, src)
        body = ", ".join(exprs)
        b, e2 = run(f'{src}main = >Out enc(Json, [{body}]) ++ "\\n"\n', native=True)
        check("native backend agrees with the interpreter", a is not None and b is not None and json.loads(b) == a,
              (e1 + e2)[-300:])
        # without the square root instruction (other processors), Newton's integer method gives the same
        c, e3 = run(f'{src}main = >Out enc(Json, [{body}]) ++ "\\n"\n', native=True, cflags="-DAX_NO_HW_SQRT")
        check("native backend without the square root instruction agrees", a is not None and c is not None
              and json.loads(c) == a, (e1 + e3)[-300:])
        check("native values are right", a is not None and a[-5:] == [sum(math.isqrt(i) for i in range(100001)), 5, 13,
                                                                       math.isqrt(2 * 3037000499 ** 2), math.isqrt(2 ** 81)],
              str(a and a[-5:]))

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
