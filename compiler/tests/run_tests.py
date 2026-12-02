"""Compile AXIOM-C examples and run them on the actual engine.

Usage: python3 run_tests.py path/to/axiom-host
Set AXIOM_TEST_TIMEOUT (seconds per subprocess, default 30) if needed.
Screen test requires DISPLAY showing the paint.c pattern.
"""
import collections
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"


def run_suite(host, work, timeout):
    def invoke(args):
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)

    def build(name):
        out = work / (name + ".axiom")
        r = invoke([sys.executable, "-I", str(AXC), str(HERE / (name + ".axc")), "-o", str(out)])
        if r.returncode != 0 or not out.is_file():
            raise RuntimeError(f"compile {name}: exit {r.returncode}\n{r.stdout}\n{r.stderr}")
        return out

    def run(program):
        return invoke([str(host), str(program)])

    def report(name, passed, detail=""):
        print(f"{name}: {'PASS' if passed else 'FAIL'}{detail}", flush=True)
        return passed

    ok = True
    for name in ("step1", "step2"):
        r = run(build(name))
        expected = (HERE / (name + ".expected")).read_text(encoding="utf-8")
        passed = r.returncode == 0 and r.stdout == expected
        ok &= report(name, passed)
        if not passed:
            print(f"exit={r.returncode}; stdout={r.stdout!r}; stderr={r.stderr!r}")

    r = run(build("deep"))
    deep_ok = r.stdout.startswith("1000 ") and "F_RESOURCE_LIMIT" in r.stdout + r.stderr
    # Resource exhaustion is expected here; a signal is not a typed failure.
    deep_ok &= r.returncode >= 0
    ok &= report("deep recursion ends cleanly", deep_ok)
    if not deep_ok:
        print(f"exit={r.returncode}; stdout={r.stdout[:200]!r}; stderr={r.stderr[-400:]!r}")

    p = build("rnd")
    bad = 0
    digits = collections.Counter()
    upper = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    lower = "abcdefghijklmnopqrstuvwxyz"
    decimal = "0123456789"
    special = "!@#$%^&*()-_=+"
    alphabet = upper + lower + decimal + special
    for _ in range(100):
        r = run(p)
        lines = r.stdout.splitlines()
        if r.returncode != 0 or len(lines) != 2:
            bad += 1
            continue
        pw, d = lines
        valid_pw = (len(pw) == 32 and all(c in alphabet for c in pw)
                    and all(sum(c in group for c in pw) >= 2
                            for group in (upper, lower, decimal, special)))
        valid_digits = len(d) == 2000 and all(c in decimal for c in d)
        bad += not (valid_pw and valid_digits)
        if valid_digits:
            digits.update(d)
    n = sum(digits.values())
    chi = (sum((digits[c] - n / 10) ** 2 / (n / 10) for c in decimal)
           if n else math.nan)
    ok &= report("password and digit output rules", bad == 0, f" ({bad}/100 violations)")
    # Statistical observation only: not evidence of uniformity or a flaky CI gate.
    print(f"digit chi-square (9 df, n={n}): {chi:.1f} "
          f"({'PASS' if n and chi < 27.9 else 'CHECK'}; informational)")

    if os.environ.get("DISPLAY"):
        r = run(build("step3"))
        lines = r.stdout.split("\n")[2:6]
        expected = (HERE / "step3_screen.expected").read_text(encoding="utf-8").split("\n")[:4]
        ok &= report("screen (64x48 paint.c pattern)", r.returncode == 0 and lines == expected)
    else:
        print("screen: SKIPPED (no DISPLAY)")
    return ok


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = Path(sys.argv[1]).resolve()
    try:
        timeout = float(os.environ.get("AXIOM_TEST_TIMEOUT", "30"))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("AXIOM_TEST_TIMEOUT must be finite and positive")
        with tempfile.TemporaryDirectory(prefix="axiom-tests-") as work:
            return 0 if run_suite(host, Path(work), timeout) else 1
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
