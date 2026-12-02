"""N-Queens: AXIOM (native realization) against C, same algorithms, counts checked against the known values.

Usage: python3 benchmarks/nqueens/benchmark.py [N ...] [--runs R] [--threads T] [--interp]
Needs a C compiler and axiom_adapter/axiom-host (make -C axiom_adapter). Prints a Markdown table of the
best wall time of R runs (default 3) per cell. Every AXIOM time includes starting the host and loading the
program; every count must equal the known count or the script fails.
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HOST = ROOT / 'axiom_adapter' / 'axiom-host'
KNOWN = {4: 2, 5: 10, 6: 4, 7: 40, 8: 92, 9: 352, 10: 724, 11: 2680, 12: 14200, 13: 73712, 14: 365596,
         15: 2279184, 16: 14772512, 17: 95815104, 18: 666090624, 19: 4968057848, 20: 39029188884}


def timed(cmd, env=None):
    t = time.perf_counter()
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, env=env, timeout=3600)
    dt = time.perf_counter() - t
    if p.returncode != 0:
        raise RuntimeError(f'{cmd}: {p.stderr}')
    return p.stdout, dt


def best(cmd, n, runs, env=None, parse=lambda out: int(out.split()[0])):
    times = []
    for _ in range(runs):
        out, dt = timed(cmd, env)
        got = parse(out)
        if got != KNOWN[n]:
            raise SystemExit(f'{cmd}: N={n} gave {got}, expected {KNOWN[n]}')
        times.append(dt)
    return min(times)


def main(argv):
    args = list(argv[1:])

    def opt(name, default):
        if name in args:
            i = args.index(name)
            v = args[i + 1]
            del args[i:i + 2]
            return v
        return default
    runs = int(opt('--runs', '3'))
    threads = int(opt('--threads', str(os.cpu_count() or 1)))
    interp = '--interp' in args
    args = [a for a in args if a != '--interp']
    ns = [int(a) for a in args] or [12, 14, 15, 16]
    cc = os.environ.get('CC', 'cc')
    with tempfile.TemporaryDirectory(prefix='nq-bench-') as tmp:
        tmp = Path(tmp)
        ref = tmp / 'nq-ref'
        subprocess.run([cc, '-O3', '-march=native', '-pthread', str(HERE / 'reference.c'), '-o', str(ref)], check=True)
        source = (HERE / 'nqueens.axc').read_text(encoding='utf-8')
        progs = {}
        for n in ns:
            for solver in ('nqmirror', 'nqsym'):
                src = tmp / f'{solver}{n}.axc'
                src.write_text(source + f'\nmain = >Out enc(Dec, {solver}({n}))\n', encoding='utf-8')
                bc, lib = tmp / f'{solver}{n}.axiom', tmp / f'{solver}{n}.so'
                subprocess.run([sys.executable, str(ROOT / 'compiler' / 'axc.py'), str(src), '-o', str(bc)],
                               check=True, capture_output=True)
                subprocess.run([sys.executable, str(ROOT / 'compiler' / 'axnative.py'), str(bc), '-o', str(lib)],
                               check=True)
                progs[solver, n] = (bc, lib)
        one = dict(os.environ, AXIOM_THREADS='1')
        many = dict(os.environ, AXIOM_THREADS=str(threads))
        cpar = lambda out: int(out.split()[1])
        cols = ['N', 'solutions', 'C mirror', 'AXIOM mirror', 'C sym', 'AXIOM sym', f'C sym {threads}T',
                f'AXIOM sym {threads}T'] + (['AXIOM sym interpreted'] if interp else [])
        print('| ' + ' | '.join(cols) + ' |')
        print('|' + '---:|' * len(cols))
        for n in ns:
            row = [str(n), f'{KNOWN[n]:,}']
            row.append(best([ref, n, 'mirror'], n, runs, parse=cpar))
            bc, lib = progs['nqmirror', n]
            row.append(best([HOST, '--native', lib, bc], n, runs, env=one))
            row.append(best([ref, n, 'sym'], n, runs, parse=cpar))
            bc, lib = progs['nqsym', n]
            row.append(best([HOST, '--native', lib, bc], n, runs, env=one))
            row.append(best([ref, n, 'sym-mt', threads], n, runs, parse=cpar))
            row.append(best([HOST, '--native', lib, bc], n, runs, env=many))
            if interp:
                row.append(best([HOST, bc], n, 1))
            print('| ' + ' | '.join(c if isinstance(c, str) else f'{c:.3f} s' for c in row) + ' |', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
