"""bitlen tests (opcode 76, provisional). Headless, a few seconds.

Usage: python3 compiler/tests/test_bitlen.py path/to/axiom-host
bitlen(n) is the number of binary digits of n >= 0, with bitlen(0) = 0: exactly Python's int.bit_length.
Values cover 0, 1, every power of two and its neighbours up to 2^200 (both sides of the int64 fast path),
random values up to 10,000 bits, and a value of 2^20 bits. Also: the identity 2^(r-1) <= n < 2^r written
in AXIOM itself, checker rules (the argument must be N; text and wrong arity are rejected), the facts
0 <= r <= n (so a result indexes a table) and r >= 1 for n >= 1, and the native backend.
"""
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"
AXNATIVE = HERE.parent / "axnative.py"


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

    with tempfile.TemporaryDirectory(prefix="axiom-bitlen-") as tmp:
        work = Path(tmp)
        n = [0]

        def compile_(source, *flags):
            n[0] += 1
            src, out = work / f"p{n[0]}.axc", work / f"p{n[0]}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out), *flags],
                               capture_output=True, text=True, timeout=120, check=False)
            return out, r

        def run(source, native=False):
            out, r = compile_(source)
            if r.returncode != 0:
                return None, r.stderr
            cmd = [str(host), str(out)]
            if native:
                lib = out.with_suffix(".so")
                q = subprocess.run([sys.executable, "-I", str(AXNATIVE), str(out), "-o", str(lib)],
                                   capture_output=True, text=True, timeout=300, check=False)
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

        rng = random.Random(99)
        vals = [0, 1] + [v for k in range(1, 201) for v in (2 ** k - 1, 2 ** k, 2 ** k + 1)]
        vals += [rng.getrandbits(rng.randrange(1, 10000)) for _ in range(60)]
        # 1: values, as literals (both the int64 and the big path)
        got, err = values([f"bitlen({v})" for v in vals])
        want = [v.bit_length() for v in vals]
        bad = [] if got is None else [(v, g, w) for v, g, w in zip(vals, got, want) if g != w]
        check(f"{len(vals)} values: 0, 2^k - 1, 2^k, 2^k + 1 for k <= 200, random up to 10,000 bits",
              got is not None and not bad, err[-300:] if got is None else str(bad[:3]))
        # 2: computed values through a function (registers, not literals), and 2^20 bits
        out, err = run("f(n:N) : N = bitlen(n)\n"
                       "main = >Out enc(Json, [f(shl(1, 1048576)), f(shl(3, 1048574)), f(9223372036854775807), f(9223372036854775807 + 1)]) ++ \"\\n\"\n")
        check("computed: 2^20 bits, 3 * 2^1048574, int64 max and max + 1",
              out is not None and json.loads(out or "null") == [1048577, 1048576, 63, 64], (err or out or "")[-300:])
        # 3: the defining identity in AXIOM: 2^(r-1) <= n < 2^r for n >= 1, and bitlen(0) = 0
        out, err = run("ok(n:N) : B = (r = bitlen(n); n == 0 ? true -> r == 0 | false -> shl(1, r) > n and shl(1, r) <= 2 * n)\n"
                       "main = >Out enc(Json, [ok(n) | n <- 0..5000]) ++ \"\\n\"\n")
        check("2^(r-1) <= n < 2^r for n in 1..5000; bitlen(0) = 0",
              out is not None and all(json.loads(out or "[false]")), (err or out or "")[-300:])
        # 4-7: checker rules
        for src, want_ok, name in [
            ("f(n:I) = bitlen(n)\nmain = >Out enc(Dec, f(3))\n", False, "argument must be N"),
            ("f(n:N) : N = bitlen(n)\nmain = >Out enc(Dec, f(3))\n", True, "result is N"),
            ('main = >Out enc(Dec, bitlen("a"))\n', False, "rejects text"),
            ("main = >Out enc(Dec, bitlen(1, 2))\n", False, "needs one argument"),
        ]:
            _, r = compile_(src)
            check(f"checker: {name}", (r.returncode == 0) == want_ok, r.stderr[-200:])
        # 8: no failures; facts r <= n index a table of n + 1 entries without !Oob, and r >= 1 for n >= 1
        src = ("f(n:N) = (t = [10 * i | i <- 0..n]; t[bitlen(n)])\n"
               "g(n:N) : N = n >= 1 ? true -> bitlen(n) - 1 | false -> 0\n"
               "main = >Out enc(Json, [f(0), f(1), f(5), f(100), g(8)]) ++ \"\\n\"\n")
        _, r = compile_(src, "--review")
        lines = {ln.strip()[0]: ln for ln in r.stdout.splitlines() if ln.strip()[:2] in ("f(", "g(")}
        check("facts: t[bitlen(n)] over 0..n has no !Oob; bitlen(n) - 1 is N for n >= 1",
              r.returncode == 0 and "Oob" not in lines.get("f", "Oob") and ": N" in lines.get("g", ""),
              r.stdout[-300:] + r.stderr[-300:])
        out, err = run(src)
        check("facts: values", out is not None and json.loads(out or "null") == [0, 10, 30, 70, 3], (err or out or "")[-300:])
        # 9: native backend gives the same values (int64), and a big argument is interpreted
        src = "f(n:N) : N = bitlen(n) + bitlen(n // 3)\n"
        exprs = [f"f({v})" for v in [0, 1, 2, 3, 7, 8, 2 ** 31, 2 ** 62, 2 ** 63 - 1, 2 ** 63, 2 ** 100 + 7]]
        a, e1 = values(exprs, src)
        body = ", ".join(exprs)
        b, e2 = run(f'{src}main = >Out enc(Json, [{body}]) ++ "\\n"\n', native=True)
        check("native backend agrees with the interpreter", a is not None and b is not None and json.loads(b) == a,
              (e1 + e2)[-300:])

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
