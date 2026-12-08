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

KNOWN = {10 ** 4: 1229, 10 ** 5: 9592, 10 ** 6: 78498, 10 ** 7: 664579, 10 ** 8: 5761455, 10 ** 10: 455052511, 0: 0, 1: 0, 2: 1, 3: 2, 4: 2, 9: 4, 25: 9, 49: 15}
WINDOW = {'bytes': ('segbytes', 32768), 'bits': ('segbits', 512)}    # span flags / 64-bit words


def main(argv):
    assert platform.machine().lower() in ('aarch64', 'arm64'), 'run on an ARM64 machine'
    args = list(argv[1:])
    runs = 5
    if '--runs' in args:
        i = args.index('--runs')
        runs = int(args[i + 1])
        del args[i:i + 2]
    matrix = '--matrix' in args
    if matrix:
        args.remove('--matrix')
    quotient = '--quotient' in args
    if quotient:
        args.remove('--quotient')
    sizes = [int(a) for a in args] or [10 ** 6, 10 ** 7, 10 ** 8]
    source = (HERE / 'solver.axc').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        empty = root / 'empty'
        empty.mkdir()
        ref = root / 'reference'
        subprocess.run(['cc', '-O3', '-march=native', '-std=c11', str(HERE / 'reference.c'), '-o', str(ref)], check=True)
        env = dict(os.environ, PATH=str(empty))
        if matrix:
            for n in sizes:
                module = ROOT / 'compiler/modules/axiom/number_theory.axc'
                programs = {'AXIOM': source + f'\nmain = >Out enc(Dec, segbytes({n}, 32768))\n',
                            'AAM': f'use "{module}" (prime_count)\nmain = >Out enc(Dec, prime_count({n}))\n'}
                commands = {'C': [str(ref), 'bytes', str(n), '32768']}
                for name, program in programs.items():
                    (root / 'p.axc').write_text(program, encoding='utf-8')
                    subprocess.run([sys.executable, str(ROOT / 'compiler/axc.py'), str(root / 'p.axc'), '-o', str(root / 'p.axiom')], check=True)
                    exe = root / name
                    exe.write_bytes(bytecode_native.compile_program((root / 'p.axiom').read_bytes()))
                    exe.chmod(0o755)
                    commands[name] = [str(exe)]
                samples = {name: [] for name in commands}
                names = ['AXIOM', 'C', 'AAM']
                for i in range(runs):
                    for name in names[i%3:] + names[:i%3]:
                        t = time.perf_counter_ns()
                        result = subprocess.run(commands[name], capture_output=True, text=True, env=env, timeout=600)
                        elapsed = (time.perf_counter_ns()-t)/1e6
                        assert result.returncode == 0 and result.stdout.strip() == str(KNOWN[n]), (n,name,result.stdout,result.stderr)
                        samples[name].append(elapsed)
                print(json.dumps({'workload':'prime_count','n':n,'result':KNOWN[n],'method':'best of three; native byte sieve vs C byte sieve vs explicit quotient calculator','best_ms':{k:min(v) for k,v in samples.items()},'median_ms':{k:statistics.median(v) for k,v in samples.items()},'samples_ms':samples}),flush=True)
            return
        for kind, n in [(k, n) for k in (['bytes'] if quotient else WINDOW) for n in sizes]:
            fn, w = WINDOW[kind]
            if quotient:
                module = ROOT / 'compiler/modules/axiom/number_theory.axc'
                program = f'use "{module}" (prime_count)\nmain = >Out enc(Dec, prime_count({n}))\n'
                fn = 'prime_count_quotient'
            else:
                program = source + f'\nmain = >Out enc(Dec, {fn}({n}, {w}))\n'
            (root / 'p.axc').write_text(program, encoding='utf-8')
            subprocess.run([sys.executable, str(ROOT / 'compiler' / 'axc.py'), str(root / 'p.axc'),
                            '-o', str(root / 'p.axiom')], check=True)
            t = time.perf_counter_ns()
            image = bytecode_native.compile_program((root / 'p.axiom').read_bytes())
            compile_ms = (time.perf_counter_ns() - t) / 1e6
            exe = root / 'direct'
            exe.write_bytes(image)
            exe.chmod(0o755)
            samples = {'direct': [], 'C': []}
            for i in range(runs):
                for mode in (('direct', 'C') if i % 2 == 0 else ('C', 'direct')):
                    cmd = [str(exe)] if mode == 'direct' else [str(ref), kind, str(n), str(w)]
                    t = time.perf_counter_ns()
                    p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=600)
                    samples[mode].append((time.perf_counter_ns() - t) / 1e6)
                    assert p.returncode == 0 and p.stdout.strip() == str(KNOWN[n]), (mode, kind, n, p.returncode, p.stdout, p.stderr)
            a, b = min(samples['direct']), min(samples['C'])
            print(json.dumps({'solver': fn, 'n': n, 'reference_window': w, 'primes': KNOWN[n], 'direct_ms': round(a, 2),
                              'c_ms': round(b, 2), 'direct_over_c': round(a / b, 3), 'compile_ms': round(compile_ms, 1),
                              'median_direct_ms': round(statistics.median(samples['direct']), 2),
                              'median_c_ms': round(statistics.median(samples['C']), 2)}), flush=True)


if __name__ == '__main__':
    main(sys.argv)
