"""Local arm64 bit-exact tier: every direct ARM64 correctness test, one command, no Actions run.

python3 core/native/arm64/check_tier.py            # full tier (about 1 minute under qemu)
python3 core/native/arm64/check_tier.py --quick    # smaller fuzz
python3 core/native/arm64/check_tier.py --require  # missing qemu/binutils is a failure, not a skip

Runs the same scripts as .github/workflows/direct-arm64*.yml, under qemu-aarch64 on x86-64 hosts
(or natively on ARM64 with AXIOM_NATIVE_HOST=1). Each script starts from an empty out/ directory,
because direct.py never overwrites an executable and the scripts share file names there.
Timing scripts (native_speed.py, native_scale.py, the benchmark runners) are left out on purpose:
speed claims come from the hosted ARM64 runner, never from emulation.
Exit status: 0 pass or skip, 1 a test failed, 2 tools missing with --require.
"""
import argparse
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
HOST = ROOT / "axiom_adapter/axiom-host"


def tools():
    native = platform.machine().lower() in ("aarch64", "arm64")
    missing = []
    if not native and not shutil.which("qemu-aarch64"):
        missing.append("qemu-aarch64 (apt: qemu-user)")
    if not native and not shutil.which("aarch64-linux-gnu-objdump"):
        missing.append("aarch64-linux-gnu-objdump (apt: binutils-aarch64-linux-gnu)")
    return native, missing


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--quick", action="store_true", help="fuzz 10 programs instead of 60")
    p.add_argument("--require", action="store_true", help="fail when qemu/binutils are missing")
    o = p.parse_args()
    native, missing = tools()
    if missing:
        print("SKIP arm64 tier: missing " + ", ".join(missing))
        return 2 if o.require else 0
    if not HOST.exists():
        subprocess.run(["make", "-s", "-C", str(ROOT / "axiom_adapter"), "axiom-host"], check=True)
    env = dict(os.environ, AXIOM_ARM64_LOCAL="1")
    if native:
        env["AXIOM_NATIVE_HOST"] = "1"
    fuzz = "10" if o.quick else "60"
    steps = [
        ("assembler oracle, ELF, syscalls", ["test_direct.py"], 120),
        ("rational JSON against exact oracle", ["test_rational.py"], 300),
        ("single-point physics", ["test_single_point.py"], 300),
        ("counted loops, U8 memory, bounds", ["test_native_collections.py"], 120),
        ("bytecode backend, targeted + fuzz " + fuzz, ["test_bytecode_native.py", "--fuzz", fuzz], 900),
        ("benchmark coverage (results only)", ["benchmark_coverage.py"], 300),
    ]
    failed, t0 = [], time.perf_counter()
    for label, cmd, limit in steps:
        shutil.rmtree(HERE / "out", ignore_errors=True)
        s = time.perf_counter()
        try:
            r = subprocess.run([sys.executable, str(HERE / cmd[0]), *cmd[1:]], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=limit)
            ok, tail = r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-12:]
        except subprocess.TimeoutExpired:
            ok, tail = False, [f"timed out after {limit} s"]
        print(f"{'PASS' if ok else 'FAIL'} {cmd[0]:28} {time.perf_counter() - s:6.1f} s  {label}", flush=True)
        if not ok:
            failed.append(cmd[0])
            print("\n".join("    " + line for line in tail))
    shutil.rmtree(HERE / "out", ignore_errors=True)
    how = "native ARM64" if native else "qemu-aarch64"
    print(f"{'FAIL' if failed else 'PASS'} arm64 tier ({how}): {len(steps) - len(failed)}/{len(steps)} scripts, "
          f"{time.perf_counter() - t0:.0f} s" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
