"""Segmented sieve (segbytes: byte window, segbits: bit window) as a direct ARM64 executable from AXIOM
bytecode, against the independent C reference on the same ARM64 worker. C is a reference only
(cc -O3 -march=native). Times include process start and output.
Usage: python3 benchmarks/segmented-sieve/direct_arm64.py [N ...] [--runs R]
"""
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'core' / 'native' / 'arm64'))
import bytecode_native  # noqa: E402

KNOWN = {10 ** 4: 1229, 10 ** 5: 9592, 10 ** 6: 78498, 10 ** 7: 664579, 10 ** 8: 5761455, 10 ** 10: 455052511}
WINDOW = {'bytes': ('segbytes', 32768), 'bits': ('segbits', 65536)}    # span flags / 64-bit words


def main(argv):
    assert platform.machine().lower() in ('aarch64', 'arm64'), 'run on an ARM64 machine'
    args = list(argv[1:])
    runs = 5
    if '--runs' in args:
        i = args.index('--runs')
        runs = int(args[i + 1])
        del args[i:i + 2]
    sizes = [int(a) for a in args] or [10 ** 6, 10 ** 7, 10 ** 8]
    source = (HERE / 'solver.axc').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        empty = root / 'empty'
        empty.mkdir()
        ref = root / 'reference'
        subprocess.run(['cc', '-O3', '-march=native', '-std=c11', str(HERE / 'reference.c'), '-o', str(ref)], check=True)
        env = dict(os.environ, PATH=str(empty))
        for kind, n in [(k, n) for k in WINDOW for n in sizes]:
            fn, w = WINDOW[kind]
            (root / 'p.axc').write_text(source + f'\nmain = >Out enc(Dec, {fn}({n}, {w}))\n', encoding='utf-8')
            subprocess.run([sys.executable, str(ROOT / 'compiler' / 'axc.py'), str(root / 'p.axc'),
                            '-o', str(root / 'p.axiom')], check=True, capture_output=True)
            t = time.perf_counter_ns()
            data = (root / 'p.axiom').read_bytes()
            compiler = bytecode_native.Compiler(data)
            image = compiler.compile()
            selected = sum(len(f.compact_tables) for f in compiler.funcs.values())
            compile_ms = (time.perf_counter_ns() - t) / 1e6
            exe = root / 'direct'
            exe.write_bytes(image)
            exe.chmod(0o755)
            baseline = root / 'baseline'
            baseline.write_bytes(bytecode_native.compile_program(data, compact_tables=False))
            baseline.chmod(0o755)
            samples = {'direct': [], 'baseline': [], 'C': []}
            for i in range(runs):
                for mode in (('direct', 'baseline', 'C') if i % 2 == 0 else ('C', 'baseline', 'direct')):
                    cmd = [str(exe)] if mode == 'direct' else [str(baseline)] if mode == 'baseline' else [str(ref), kind, str(n), str(w)]
                    t = time.perf_counter_ns()
                    p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=600)
                    samples[mode].append((time.perf_counter_ns() - t) / 1e6)
                    assert p.returncode == 0 and p.stdout.strip() == str(KNOWN[n]), (mode, kind, n, p.returncode, p.stdout, p.stderr)
            a, b = min(samples['direct']), min(samples['C'])
            print(json.dumps({'solver': fn, 'n': n, 'window': w, 'primes': KNOWN[n], 'direct_ms': round(a, 2),
                              'c_ms': round(b, 2), 'direct_over_c': round(a / b, 3), 'compile_ms': round(compile_ms, 1),
                              'compact_registers': selected, 'baseline_ms': round(min(samples['baseline']), 2),
                              'median_baseline_ms': round(statistics.median(samples['baseline']), 2),
                              'samples_ms': samples, 'median_direct_ms': round(statistics.median(samples['direct']), 2),
                              'median_c_ms': round(statistics.median(samples['C']), 2)}), flush=True)


if __name__ == '__main__':
    main(sys.argv)
