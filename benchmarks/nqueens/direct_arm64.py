"""N-Queens (mirror symmetry and all 8 symmetries, single thread) as a direct ARM64 executable from AXIOM bytecode, against C on the same
ARM64 worker. C is a reference only (gcc -O3 -march=native). Times include process start and output.
Usage: python3 benchmarks/nqueens/direct_arm64.py [N ...] [--runs R]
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

KNOWN = {1: 1, 4: 2, 8: 92, 10: 724, 11: 2680, 12: 14200, 13: 73712, 14: 365596, 15: 2279184, 16: 14772512, 17: 95815104}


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
    sizes = [int(a) for a in args] or [8, 12, 13, 14]
    source = (HERE / 'nqueens.axc').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        empty = root / 'empty'
        empty.mkdir()
        ref = root / 'reference'
        subprocess.run(['cc', '-O3', '-march=native', '-std=c11', '-pthread', str(HERE / 'reference.c'),
                        '-o', str(ref)], check=True)
        env = dict(os.environ, PATH=str(empty))
        if matrix:
            for n in sizes:
                commands = {'C': [str(ref), str(n), 'sym']}
                for name, fn in [('AXIOM','nqsym'),('AAM','nqsym_aam')]:
                    (root / 'p.axc').write_text(source + f'\nmain = >Out enc(Dec, {fn}({n}))\n', encoding='utf-8')
                    subprocess.run([sys.executable, str(ROOT / 'compiler/axc.py'), str(root / 'p.axc'), '-o', str(root / 'p.axiom')], check=True)
                    exe = root / name
                    exe.write_bytes(bytecode_native.compile_program((root / 'p.axiom').read_bytes()))
                    exe.chmod(0o755)
                    commands[name] = [str(exe)]
                samples = {name: [] for name in commands}
                names = ['AXIOM','C','AAM']
                for i in range(runs):
                    for name in names[i%3:] + names[:i%3]:
                        t = time.perf_counter_ns()
                        result = subprocess.run(commands[name], capture_output=True, text=True, env=env, timeout=600)
                        elapsed = (time.perf_counter_ns()-t)/1e6
                        words = result.stdout.split()
                        got = (words[1] if name == 'C' else words[0]) if words else ''
                        assert result.returncode == 0 and got == str(KNOWN[n]), (n,name,result.stdout,result.stderr)
                        samples[name].append(elapsed)
                print(json.dumps({'workload':'nqueens','n':n,'result':KNOWN[n],'method':'single thread eight-way symmetry; explicit compact base-32 board representation','best_ms':{k:min(v) for k,v in samples.items()},'median_ms':{k:statistics.median(v) for k,v in samples.items()},'samples_ms':samples}),flush=True)
            return
        for solver, n in [(s, n) for s in ('mirror', 'sym') for n in sizes]:
            (root / 'p.axc').write_text(source + f'\nmain = >Out enc(Dec, nq{solver}({n}))\n', encoding='utf-8')
            subprocess.run([sys.executable, str(ROOT / 'compiler' / 'axc.py'), str(root / 'p.axc'),
                            '-o', str(root / 'p.axiom')], check=True, capture_output=True)
            t = time.perf_counter_ns()
            image = bytecode_native.compile_program((root / 'p.axiom').read_bytes())
            compile_ms = (time.perf_counter_ns() - t) / 1e6
            exe = root / 'direct'
            exe.write_bytes(image)
            exe.chmod(0o755)
            samples = {'direct': [], 'C': []}
            for i in range(runs):
                for mode in (('direct', 'C') if i % 2 == 0 else ('C', 'direct')):
                    cmd = [str(exe)] if mode == 'direct' else [str(ref), str(n), solver]
                    t = time.perf_counter_ns()
                    p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=600)
                    samples[mode].append((time.perf_counter_ns() - t) / 1e6)
                    words = p.stdout.split()
                    got = (words[1] if mode == 'C' else words[0]) if words else ''   # C prints "N count secs"
                    assert p.returncode == 0 and got == str(KNOWN[n]), (mode, n, p.returncode, p.stdout, p.stderr)
            a, b = min(samples['direct']), min(samples['C'])
            print(json.dumps({'solver': solver, 'n': n, 'solutions': KNOWN[n], 'direct_ms': round(a, 2), 'c_ms': round(b, 2),
                              'direct_over_c': round(a / b, 3), 'compile_ms': round(compile_ms, 1),
                              'median_direct_ms': round(statistics.median(samples['direct']), 2),
                              'median_c_ms': round(statistics.median(samples['C']), 2)}), flush=True)


if __name__ == '__main__':
    main(sys.argv)
