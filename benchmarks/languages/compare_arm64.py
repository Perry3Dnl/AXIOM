"""EXONOMS (AXIOM native) against C, Rust, Go, Java, JavaScript and Python on one ARM64 worker.

Every language runs the same algorithm as the C references already used by
benchmarks/{segmented-sieve,nqueens,matrix-product}; see README.md here. AXIOM and EAM
programs are compiled straight to ARM64 executables (no C compiler in the AXIOM path).

Method: every executable runs once untimed, then R timed runs in rotating order.
Wall time per process, so start-up (JVM, Node, CPython) and output are included for all.
Every output is checked against the known answer. A language whose run passes the time
limit is recorded as over the limit and skipped for larger inputs of that workload.

Off ARM64 (output checks only): AXIOM_COMPARE_ANY_CPU=1 AXIOM_COMPARE_RUNNER=qemu-aarch64.
Usage: python3 benchmarks/languages/compare_arm64.py [--runs R] [--limit SECONDS] [--quick] OUT.json
"""
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'core' / 'native' / 'arm64'))
import bytecode_native  # noqa: E402

PRIMES = {10 ** 6: 78498, 10 ** 7: 664579, 10 ** 8: 5761455, 10 ** 10: 455052511}
QUEENS = {8: 92, 10: 724, 12: 14200, 14: 365596, 15: 2279184, 16: 14772512, 17: 95815104}
MATRIX_SEED, MATRIX_RANK = 3, 4

# Workload id -> (title, sizes, quick sizes)
WORKLOADS = {
    'sieve-bytes': ('Segmented prime count, 32 KiB byte window', [10 ** 6, 10 ** 7, 10 ** 8, 10 ** 10], [10 ** 6]),
    'sieve-bits': ('Segmented prime count, 4 KiB bit window', [10 ** 7, 10 ** 8, 10 ** 10], [10 ** 7]),
    'queens': ('N-Queens, eight-way symmetry, one thread', [8, 12, 14, 16, 17], [8, 12]),
    'matrix': ('Exact integer matrix product, rank 4 factors', [64, 128, 256, 512, 1024], [64]),
}


def run_checked(cmd, env, want, limit, queens_c=False):
    started = time.perf_counter_ns()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=limit)
    except subprocess.TimeoutExpired:
        return None
    elapsed = (time.perf_counter_ns() - started) / 1e6
    words = p.stdout.split()
    got = (words[1] if queens_c else words[0]) if words else ''
    assert p.returncode == 0 and got == str(want), (cmd, p.returncode, p.stdout[-200:], p.stderr[-500:], want)
    return elapsed


def main(argv):
    assert platform.machine().lower() in ('aarch64', 'arm64') or os.environ.get('AXIOM_COMPARE_ANY_CPU'), \
        'run on an ARM64 machine'
    args = list(argv[1:])
    runs, limit, quick = 3, 120.0, False
    if '--runs' in args:
        i = args.index('--runs'); runs = int(args[i + 1]); del args[i:i + 2]
    if '--limit' in args:
        i = args.index('--limit'); limit = float(args[i + 1]); del args[i:i + 2]
    if '--quick' in args:
        args.remove('--quick'); quick = True
    out_path = Path(args[0]) if args else None
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        build = root / 'build'
        build.mkdir()
        tools = {name: shutil.which(name) for name in ('cc', 'rustc', 'go', 'javac', 'java', 'node', 'python3')}
        missing = [k for k, v in tools.items() if not v]
        assert not missing, 'missing tools: ' + ', '.join(missing)
        # Child processes get only the directory of the runtime they need.
        empty = root / 'empty'; empty.mkdir()
        env = dict(os.environ, PATH=str(empty))
        # Reference builds. C flags as in the existing benchmark scripts.
        def cc(src, name, extra=()):
            exe = build / name
            subprocess.run([tools['cc'], '-O3', '-march=native', '-std=c11', *extra, str(src), '-o', str(exe)], check=True)
            return str(exe)
        c_sieve = cc(ROOT / 'benchmarks/segmented-sieve/reference.c', 'c_sieve')
        c_queens = cc(ROOT / 'benchmarks/nqueens/reference.c', 'c_queens', ('-pthread',))
        c_matrix = cc(ROOT / 'benchmarks/matrix-product/reference.c', 'c_matrix')
        rust = build / 'rust_ref'
        subprocess.run([tools['rustc'], '-C', 'opt-level=3', '-C', 'target-cpu=native', '-o', str(rust), str(HERE / 'reference.rs')], check=True)
        go = build / 'go_ref'
        subprocess.run([tools['go'], 'build', '-o', str(go), str(HERE / 'reference.go')], check=True,
                       env=dict(os.environ, GOFLAGS='-trimpath', CGO_ENABLED='0'))
        subprocess.run([tools['javac'], '-d', str(build), str(HERE / 'Reference.java')], check=True)
        java = [tools['java'], '-cp', str(build), 'Reference']
        node = [tools['node'], str(HERE / 'reference.mjs')]
        python = [tools['python3'], '-I', str(HERE / 'reference.py')]
        versions = {}
        for name, cmd in (('C', [tools['cc'], '--version']), ('Rust', [tools['rustc'], '--version']),
                          ('Go', [tools['go'], 'version']), ('Java', [tools['java'], '-version']),
                          ('JavaScript', [tools['node'], '--version']), ('Python', [tools['python3'], '--version'])):
            p = subprocess.run(cmd, capture_output=True, text=True)
            versions[name] = ((p.stdout or p.stderr).strip().splitlines() or [''])[0]

        sources = {
            'sieve': (ROOT / 'benchmarks/segmented-sieve/solver.axc').read_text(encoding='utf-8'),
            'queens': (ROOT / 'benchmarks/nqueens/nqueens.axc').read_text(encoding='utf-8'),
            'matrix': (ROOT / 'benchmarks/matrix-product/solver.axc').read_text(encoding='utf-8')
                      .replace('../../compiler/', str(ROOT / 'compiler') + '/'),
        }
        module = ROOT / 'compiler/modules/axiom/number_theory.axc'

        def axiom(name, program):
            src = build / (name + '.axc'); code = build / (name + '.axiom'); exe = build / name
            src.write_text(program, encoding='utf-8')
            subprocess.run([sys.executable, str(ROOT / 'compiler/axc.py'), str(src), '-o', str(code)], check=True)
            exe.write_bytes(bytecode_native.compile_program(code.read_bytes()))
            exe.chmod(0o755)
            # AXIOM_COMPARE_RUNNER=qemu-aarch64 checks outputs off ARM64; such timings mean nothing.
            return os.environ.get('AXIOM_COMPARE_RUNNER', '').split() + [str(exe)]

        results = []
        for workload, (title, sizes, quick_sizes) in WORKLOADS.items():
            skipped = set()
            for n in (quick_sizes if quick else sizes):
                if workload.startswith('sieve'):
                    kind, window = ('bytes', 32768) if workload == 'sieve-bytes' else ('bits', 512)
                    want = PRIMES[n]
                    args_ = [kind, str(n), str(window)]
                    fn = 'segbytes' if kind == 'bytes' else 'segbits'
                    commands = {
                        'EXONOMS': axiom('ax', sources['sieve'] + f'\nmain = >Out enc(Dec, {fn}({n}, {window}))\n'),
                        'EXONOMS + EAM': axiom('eam', f'use "{module}" (prime_count)\nmain = >Out enc(Dec, prime_count({n}))\n'),
                        'C': [c_sieve, *args_]}
                elif workload == 'queens':
                    want = QUEENS[n]
                    args_ = ['queens', str(n)]
                    commands = {
                        'EXONOMS': axiom('ax', sources['queens'] + f'\nmain = >Out enc(Dec, nqsym({n}))\n'),
                        'EXONOMS + EAM': axiom('eam', sources['queens'] + f'\nmain = >Out enc(Dec, nqsym_aam({n}))\n'),
                        'C': [c_queens, str(n), 'sym']}
                else:
                    want = int(subprocess.check_output([c_matrix, str(n), str(MATRIX_RANK), str(MATRIX_SEED), 'digest'], text=True))
                    args_ = ['matrix', str(n), str(MATRIX_RANK), str(MATRIX_SEED)]
                    commands = {
                        'EXONOMS': axiom('ax', sources['matrix'] + f'\nmain = >Out enc(Dec, ordinary_digest({n},{MATRIX_RANK},{MATRIX_SEED}))\n'),
                        'EXONOMS + EAM': axiom('eam', sources['matrix'] + f'\nmain = >Out enc(Dec, adaptive_digest({n},{MATRIX_RANK},{MATRIX_SEED}))\n'),
                        'C': [c_matrix, str(n), str(MATRIX_RANK), str(MATRIX_SEED), 'digest'],
                        'C (factored)': [c_matrix, str(n), str(MATRIX_RANK), str(MATRIX_SEED), 'digest', 'factored']}
                commands.update({'Rust': [str(rust), *args_], 'Go': [str(go), *args_], 'Java': [*java, *args_],
                                 'JavaScript': [*node, *args_], 'Python': [*python, *args_]})
                names = [k for k in commands if k not in skipped]
                samples = {k: [] for k in names}
                over = set()
                for i in range(-1, runs):
                    order = names[i % len(names):] + names[:i % len(names)] if i >= 0 else names
                    for name in order:
                        if name in over:
                            continue
                        ms = run_checked(commands[name], env, want, limit, queens_c=(workload == 'queens' and name == 'C'))
                        if ms is None:
                            over.add(name)
                        elif i >= 0:
                            samples[name].append(ms)
                skipped |= over
                record = {'workload': workload, 'title': title, 'n': n, 'result': want,
                          'best_ms': {k: min(v) for k, v in samples.items() if v and k not in over},
                          'median_ms': {k: statistics.median(v) for k, v in samples.items() if v and k not in over},
                          'over_limit': sorted(over), 'not_run': sorted(skipped - over),
                          'samples_ms': {k: v for k, v in samples.items() if v}}
                print(json.dumps(record), flush=True)
                results.append(record)
        summary = {'machine': platform.machine(), 'cpu': platform.processor() or platform.machine(),
                   'cores': os.cpu_count(), 'runs': runs, 'limit_s': limit, 'versions': versions,
                   'method': 'one untimed run, then rotating timed runs; wall time per process incl. start-up and output; best and median',
                   'results': results}
        try:
            cpu = Path('/proc/cpuinfo').read_text()
            for line in cpu.splitlines():
                if line.lower().startswith(('model name', 'cpu part')):
                    summary['cpu'] = line.split(':', 1)[1].strip(); break
        except OSError:
            pass
        if out_path:
            out_path.write_text(json.dumps(summary, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main(sys.argv)
