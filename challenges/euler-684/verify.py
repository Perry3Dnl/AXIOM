"""Independent checks for native AXIOM Euler 684. Run only on a hosted runner."""
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MOD = 1_000_000_007

def geometric(q):
    """Return (10**q, sum(10**j for j in range(q))) mod MOD.
    Concatenate geometric blocks by binary doubling, without modular division.
    """
    power, total = 1, 0
    block_power, block_total = 10, 1
    while q:
        if q & 1:
            total = (total + power * block_total) % MOD
            power = power * block_power % MOD
        block_total = block_total * (1 + block_power) % MOD
        block_power = block_power * block_power % MOD
        q //= 2
    return power, total

def oracle(n):
    q, r = divmod(n, 9)
    power, series = geometric(q)
    # Each complete group of nine minima contributes 54*10**j - 9.
    # Construct the partial group one member at a time.
    tail = sum((digit + 1) * power - 1 for digit in range(1, r + 1))
    return (54 * series - 9 * q + tail) % MOD

def fib(n):
    """Fast doubling, independent of the solver's sequential Fibonacci fold."""
    if n == 0:
        return 0, 1
    a, b = fib(n // 2)
    c, d = a * (2 * b - a), a * a + b * b
    return (d, c + d) if n & 1 else (c, d)

def main():
    # Exhaustively discover the smallest number of each digit sum, no formula.
    minima = {}
    for value in range(1, 100000):
        digit_sum = sum(map(int, str(value)))
        minima.setdefault(digit_sum, value)
    running = 0
    for n in range(1, 46):
        running += minima[n]
        assert oracle(n) == running % MOD, ("enumeration", n)
    assert oracle(20) == 1074  # Official problem example.
    # A second small reference literally constructs each minimum's decimal digits.
    running = 0
    for n in range(1, 401):
        q, r = divmod(n, 9)
        running += int((str(r) if r else "") + "9" * q)
        assert oracle(n) == running % MOD, ("decimal construction", n)

    checks = [(f"e684S({n})", oracle(n)) for n in range(101)]
    rng = random.Random(684)
    large = [9*q+r for q in (10, 111, 1000000006, 1000000007,
                             10**12, 320007466041201791) for r in range(9)]
    large += [rng.randrange(2880067194370816121) for _ in range(40)]
    checks += [(f"e684S({n})", oracle(n)) for n in large]
    exponents = [0, 1, 2, 3, 63, 64, 1000000006, 1000000007,
                 320007466041201791, 2**64-1]
    exponents += [2**64, 2**128+1, 10**200, 10**1000+17]
    checks += [(f"e684pow10({e})", pow(10, e, MOD)) for e in exponents]
    checks += [(f"e684S({n})", oracle(n)) for n in [2**64, 2**128+9, 10**200, 10**1000+8]]
    total = 0
    for i in range(2, 91):
        f = fib(i)[0]
        checks.append((f"e684S({f})", oracle(f)))
        total = (total + oracle(f)) % MOD
        checks.append((f"e684prefix({i})", total))
    assert fib(90)[0] == 2880067194370816120
    checks.append(("e684answer()", total))
    checks += [("e684prefix(0)",0), ("e684prefix(1)",0)]
    for i in range(91,1001):
        total = (total + oracle(fib(i)[0])) % MOD
        if i in (91,100,128,256,512,1000):
            checks.append((f"e684prefix({i})",total))
    source = (HERE / "solver.axc").read_text(encoding="utf-8")
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for start in range(0, len(checks), 24):
            batch = checks[start:start+24]
            outputs = [f'>Out enc(Dec,{expr})++"\\n"' for expr, _ in batch]
            axc, binary = tmp / "check.axc", tmp / "check.axiom"
            axc.write_text(source + "\nmain =\n  " + ";\n  ".join(outputs) + "\n",
                           encoding="utf-8")
            subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(axc),
                            "-o", str(binary)], check=True, timeout=30)
            result = subprocess.run([str(ROOT / "axiom_adapter/axiom-host"), str(binary)],
                                    capture_output=True, text=True, timeout=30)
            if result.returncode:
                raise AssertionError(f"Native host failed: {result.stderr}\n{result.stdout}")
            actual = result.stdout.splitlines()
            expected = [str(value) for _, value in batch]
            if actual != expected:
                raise AssertionError(f"batch {start}: {batch!r}\nactual={actual!r}")
            print(f"PASS hosted checks {start+1}-{start+len(batch)}", flush=True)
    print(f"PASS {len(checks)} hosted comparisons; independent enumeration and geometric oracle")

    print(f"Compilation + hosted execution: {time.monotonic()-started:.3f}s")

if __name__ == "__main__":
    main()
