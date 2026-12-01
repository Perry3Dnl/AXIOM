"""Bitwise operation tests: band, bor, xor, shl, shr (opcodes 68-72, provisional). Headless, a few seconds.

Usage: python3 compiler/tests/test_bitwise.py path/to/axiom-host
Integers are unbounded, so the semantics are infinite two's complement, exactly Python's: a negative
value has infinitely many leading 1 bits (-1 is all ones). shl(a, k) = a * 2^k and shr(a, k) =
floor(a / 2^k) for k >= 0. Expected values come from Python's own &, |, ^, <<, >>. Operands cover
zero, +-1, the int64 boundaries (the engine's fast path) and big values on both sides of them.
"""
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"

OPS = {"band": lambda a, b: a & b, "bor": lambda a, b: a | b, "xor": lambda a, b: a ^ b,
       "shl": lambda a, k: a << k, "shr": lambda a, k: a >> k}


def operands(rng):
    edge = [0, 1, -1, 2, -2, 3, 255, -256, 2 ** 31 - 1, -2 ** 31, 2 ** 32, -2 ** 32 - 1,
            2 ** 62 - 1, -2 ** 62, 2 ** 63 - 1, -2 ** 63, 2 ** 63, -2 ** 63 - 1, 2 ** 64 - 1, -2 ** 64,
            2 ** 64, 2 ** 96 + 12345, -(2 ** 96) + 7, 2 ** 200 - 1, -(2 ** 200)]
    rand = []
    for bits in (5, 31, 33, 63, 64, 65, 100, 300):
        for _ in range(6):
            v = rng.getrandbits(bits)
            rand.append(v if rng.random() < 0.5 else -v)
    return edge + rand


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

    with tempfile.TemporaryDirectory(prefix="axiom-bitwise-") as tmp:
        work = Path(tmp)
        n = [0]

        def compile_(source):
            n[0] += 1
            src, out = work / f"p{n[0]}.axc", work / f"p{n[0]}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out)],
                               capture_output=True, text=True, timeout=120, check=False)
            return out, r

        def run(source):
            out, r = compile_(source)
            if r.returncode != 0:
                return None, r.stderr
            p = subprocess.run([str(host), str(out)], capture_output=True, text=True, timeout=120, check=False)
            return p.stdout, p.stderr

        def values(exprs):
            # One list per program, at most 150 expressions (a long ++ chain nests deeply in the parser).
            got, errs = [], ""
            for i in range(0, len(exprs), 150):
                body = ", ".join(exprs[i:i + 150])
                out, err = run(f'main = >Out enc(Json, [{body}]) ++ "\\n"\n')
                if out is None or not out.strip():
                    return None, err
                got += json.loads(out)
            return got, errs

        def lit(v):
            return f"({v})" if v >= 0 else f"(0 - {-v})"

        rng = random.Random(301)
        xs = operands(rng)
        # 1-3: and/or/xor over all pairs of a sample, both fast (int64) and big paths
        pairs = [(a, b) for a in xs for b in xs if rng.random() < 0.25]
        for op in ("band", "bor", "xor"):
            exprs = [f"{op}({lit(a)}, {lit(b)})" for a, b in pairs]
            got, err = values(exprs)
            want = [OPS[op](a, b) for a, b in pairs]
            bad = [] if got is None else [(p, g, w) for p, g, w in zip(pairs, got, want) if g != w]
            check(f"{op} on {len(pairs)} pairs (int64 and big, both signs)", got is not None and not bad,
                  err[-300:] if got is None else str(bad[:3]))
        # 4-5: shifts over a range of counts, including counts past 63/64 and past the value's width
        ks = [0, 1, 2, 31, 32, 33, 61, 62, 63, 64, 65, 95, 96, 97, 200, 301, 1000]
        for op in ("shl", "shr"):
            cases = [(a, k) for a in xs for k in ks if rng.random() < 0.3]
            exprs = [f"{op}({lit(a)}, {k})" for a, k in cases]
            got, err = values(exprs)
            want = [OPS[op](a, k) for a, k in cases]
            bad = [] if got is None else [(c, g, w) for c, g, w in zip(cases, got, want) if g != w]
            check(f"{op} on {len(cases)} cases (counts 0..1000, both signs)", got is not None and not bad,
                  err[-300:] if got is None else str(bad[:3]))
        # 6: identities in AXIOM itself over a range (xor is its own inverse, de Morgan, floor shift)
        src = ('main = >Out enc(Json, [xor(xor(a, b), b) == a and band(a, b) + bor(a, b) == a + b'
               ' and xor(a, b) == bor(a, b) - band(a, b) and xor(a, 0 - 1) == 0 - a - 1'
               ' and shr(shl(a, 7), 7) == a and shr(a, 3) == a // 8 | a <- (0 - 300)..300, b <- (0 - 40)..40])'
               ' ++ "\\n"\n')
        out, err = run(src)
        ok = bool(out) and all(json.loads(out))
        check("identities for a in -300..300, b in -40..40", ok, (err or out or "")[-300:])
        # 7: Euler 301's test is n & 2n == 0 (n xor 2n xor 3n == 0 iff no two adjacent 1 bits)
        src = 'main = >Out enc(Json, [xor(xor(n, 2 * n), 3 * n) == 0 | n <- 0..4096]) ++ "\\n"\n'
        out, err = run(src)
        want = [(n ^ 2 * n ^ 3 * n) == 0 for n in range(4097)]
        check("Nim condition for n in 0..4096", out is not None and json.loads(out) == want, (err or "")[-300:])
        # 8-12: types. band is N when either side is N; bor/xor need both; shifts follow a.
        for src, want_ok, name in [
            ("f(a:N, b:I) : N = band(a, b)\nmain = >Out enc(Dec, f(6, 0 - 3))\n", True, "band(N, I) : N"),
            ("f(a:N, b:I) : N = xor(a, b)\nmain = >Out enc(Dec, f(6, 0 - 3))\n", False, "xor(N, I) is not N"),
            ("f(a:N, b:N) : N = bor(a, b)\nmain = >Out enc(Dec, f(6, 3))\n", True, "bor(N, N) : N"),
            ("f(a:I, k:I) = shl(a, k)\nmain = >Out enc(Dec, f(1, 3))\n", False, "shift count must be N"),
            ("f(a:N, k:N) : N = shr(a, k)\nmain = >Out enc(Dec, f(100, 3))\n", True, "shr(N, N) : N"),
            ('main = >Out enc(Dec, xor(1, "a"))\n', False, "xor rejects text"),
        ]:
            out, r = compile_(src)
            check(f"checker: {name}", (r.returncode == 0) == want_ok, r.stderr[-200:])
        # 14: facts: band(i, m) <= m proves the index (no !Oob); band(i, 8) and shr(i, 1) do not
        src = ("f(xs:Seq[N], i:N) = need len(xs) == 8 !Range; xs[band(i, 7)]\n"
               "g(xs:Seq[N], i:N) = need len(xs) == 8 !Range; xs[band(i, 8)]\n"
               "main = >Out enc(Dec, f([10, 11, 12, 13, 14, 15, 16, 17], 21))\n")
        src_path = work / "facts.axc"
        src_path.write_text(src, encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", str(AXC), str(src_path), "-o", str(work / "facts.axiom"), "--review"],
                           capture_output=True, text=True, timeout=60, check=False)
        fl = {ln.strip()[0]: ln for ln in r.stdout.splitlines() if ln.strip()[:2] in ("f(", "g(")}
        check("facts: band(i, 7) indexes a table of 8 without !Oob; band(i, 8) keeps it",
              r.returncode == 0 and "Oob" not in fl.get("f", "Oob") and "Oob" in fl.get("g", ""), r.stdout[-300:] + r.stderr[-300:])
        out2, _ = run(src)
        check("facts: value of xs[band(21, 7)]", out2 == "15", repr(out2))
        # 15: shr on a huge count is 0 / -1; shl that would need >= 2^32 bits is resource exhaustion, not a crash
        out, err = values(["shr(12345, shl(1, 100))", "shr(0 - 5, shl(1, 100))", "shl(0, shl(1, 100))"])
        check("shr by a huge count; shl(0, huge)", out == [0, -1, 0], err[-200:] if out is None else str(out))
        p_out, p_err = run('main = >Out enc(Dec, shl(1, shl(1, 40)))\n')
        check("shl(1, 2^40) fails cleanly (resource exhaustion)", p_out is not None and p_out == "" and p_err != "", p_err[-200:])

    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
