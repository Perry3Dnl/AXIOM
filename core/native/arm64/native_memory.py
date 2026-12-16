"""Native ARM64 memory measurement (#152, roadmap memory.004 / memory.005).

Builds each workload with the direct ARM64 bytecode compiler in its measurement mode
(bytecode_native.STATS): the executable counts what its memory manager does and, at a normal exit,
writes a report to file descriptor 3. Nothing here models the allocator: every number is read from
the executable's own counters, its free lists and the kernel's residency answer (mincore).

    python3 core/native/arm64/native_memory.py            # NATIVE_MEMORY-samples.json + table
    python3 core/native/arm64/native_memory.py --policy   # also compare reclamation settings

Runs natively on ARM64 Linux, or under qemu-aarch64 elsewhere. A measurement, not a test runner:
the correctness checks of the same report live in test_bytecode_native.py.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import bytecode_native as B  # noqa: E402

# (name, what it shows, program). Every workload prints one integer, checked against the interpreter.
WORKLOADS = [
    ('mixed-churn', 'lists of 100..50,099 items made and dropped 2,000 times (many size classes)',
     'mk(n:N, g:I) : I = (t = [k + g | k <- 0..n]; t[n] + len(t))\n'
     'f(m:N) : I = fold(0, 0..m, (a, g) -> a + mk(100 + (g * 7919) % 50000, g) % 7)\n'
     'main = >Out enc(Dec, f(2000))'),
    ('repeat-x1', 'the mixed churn 200 times: compare with x10 for growth across repeats',
     'mk(n:N, g:I) : I = (t = [k + g | k <- 0..n]; t[n] + len(t))\n'
     'f(m:N) : I = fold(0, 0..m, (a, g) -> a + mk(100 + (g * 7919) % 50000, g) % 7)\n'
     'main = >Out enc(Dec, f(200))'),
    ('repeat-x10', 'the same churn 2,000 times',
     'mk(n:N, g:I) : I = (t = [k + g | k <- 0..n]; t[n] + len(t))\n'
     'f(m:N) : I = fold(0, 0..m, (a, g) -> a + mk(100 + ((g % 200) * 7919) % 50000, g) % 7)\n'
     'main = >Out enc(Dec, f(2000))'),
    ('large-churn', 'a 300,000-item list made and dropped 200 times',
     'mk(n:N, g:I) : I = (t = [k + g | k <- 0..n]; t[n] + len(t))\n'
     'f(m:N) : I = fold(0, 0..m, (a, g) -> a + mk(300000, g) % 7)\n'
     'main = >Out enc(Dec, f(200))'),
    ('peak-then-small', 'one 4,000,000-item list, dropped, then 20,000 small lists (retention after a peak)',
     'mk(n:N, g:I) : I = (t = [k + g | k <- 0..n]; t[n] + len(t))\n'
     'f(m:N) : I = (big = mk(4000000, 1); big + fold(0, 0..m, (a, g) -> a + mk(50, g) % 7))\n'
     'main = >Out enc(Dec, f(20000))'),
    ('growing-list', 'a list grown one item at a time to 30,000 (growth copies, spare capacity)',
     'g(n:N) : I = (xs = fold([0], 1..n, (o, k) -> o ++ [k]); xs[n] + len(xs))\n'
     'main = >Out enc(Dec, g(30000))'),
]

FIELDS = ('mapped', 'fresh', 'fresh_bytes', 'reused', 'freed', 'given', 'given_bytes', 'chunks',
          'tail', 'text_bytes', 'top', 'limit', 'resident', 'live', 'peak')


def runner():
    if platform.machine().lower() in ('aarch64', 'arm64'):
        return []
    q = shutil.which('qemu-aarch64')
    if not q:
        raise SystemExit('Use a native ARM64 runner, or install qemu-aarch64')
    return [q]


def parse(data):
    words = struct.unpack(f'<{len(data) // 8}q', data)
    if len(words) != B.STATS_WORDS or words[B.W_MAGIC] != B.STATS_MAGIC:
        raise ValueError('not a memory report')
    r = dict(zip(FIELDS, words[1:16]))
    r['free'] = {c: n for c, n in enumerate(words[B.W_FREE:B.W_FREE + 64]) if n}
    r['free_bytes'] = sum(n * (24 + 8 * (1 << c)) for c, n in r['free'].items())
    tables = words[B.W_TABLE:B.W_TABLE + 2 * B.STATS_TABLE]
    r['chunk_table'] = [(tables[2 * i], tables[2 * i + 1]) for i in range(min(r['chunks'], B.STATS_TABLE))]
    # bytes handed out from chunks: each chunk's start up to where it was left (its tail is unused),
    # the current one up to its top
    r['carved'] = r['mapped'] - r['tail'] - (r['limit'] - r['top'])
    return r


def build(src, work, **policy):
    p = work / 'w.axc'
    p.write_text(src + '\n', encoding='utf-8')
    prog = work / 'w.axiom'
    subprocess.run([sys.executable, str(ROOT / 'compiler' / 'axc.py'), str(p), '-o', str(prog)], check=True)
    saved = {k: getattr(B, k) for k in ('STATS', 'RECLAIM_CELLS', 'RECLAIM_KEEP_CELLS')}
    try:
        B.STATS = True
        for k, v in policy.items():
            setattr(B, k, v)
        image = B.compile_program(prog.read_bytes())
    finally:
        for k, v in saved.items():
            setattr(B, k, v)
    exe = work / 'w.elf'
    exe.write_bytes(image)
    exe.chmod(0o755)
    return prog, exe


def run(exe, work):
    rep = work / 'report.bin'
    rep.unlink(missing_ok=True)
    # the report's descriptor 3 is opened by the shell, so nothing of this process lands on it
    cmd = ['sh', '-c', 'exec "$@" 3>"$REPORT"', 'sh'] + runner() + [str(exe)]
    start = time.perf_counter()
    r = subprocess.run(cmd, capture_output=True, timeout=600, env={**os.environ, 'REPORT': str(rep)})
    seconds = time.perf_counter() - start
    if r.returncode:
        raise RuntimeError(f'{exe}: exit {r.returncode}: {r.stderr[:300]!r}')
    return r.stdout, parse(rep.read_bytes()), seconds


def measure(name, src, work, repeats, host, **policy):
    prog, exe = build(src, work, **policy)
    want = subprocess.run([host, str(prog)], capture_output=True, timeout=600).stdout
    times, report, out = [], None, None
    for _ in range(repeats):
        out, report, seconds = run(exe, work)
        times.append(seconds)
    if out != want:
        raise RuntimeError(f'{name}: native {out!r}, interpreter {want!r}')
    report['seconds'] = statistics.median(times)
    return report


def mib(n):
    return f'{n / (1 << 20):.2f}'


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--repeats', type=int, default=3)
    ap.add_argument('--policy', action='store_true', help='compare reclamation settings')
    ap.add_argument('--host', default=str(ROOT / 'axiom_adapter' / 'axiom-host'))
    ap.add_argument('--out', type=Path, default=HERE / 'NATIVE_MEMORY-samples.json')
    args = ap.parse_args(argv)
    policies = {'default': {}}
    if args.policy:
        policies = {
            'no reclamation': {'RECLAIM_CELLS': 1 << 62, 'RECLAIM_KEEP_CELLS': 1 << 62},
            'default': {},
            'keep none': {'RECLAIM_KEEP_CELLS': 0},
            'keep all newest': {'RECLAIM_KEEP_CELLS': 1 << 62},
        }
    samples = {'machine': platform.machine(), 'runner': ' '.join(runner()) or 'native',
               'reclaim_cells': B.RECLAIM_CELLS, 'reclaim_keep_cells': B.RECLAIM_KEEP_CELLS,
               'reclaim_align': B.RECLAIM_ALIGN, 'results': {}}
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        for pname, policy in policies.items():
            print(f'\n## {pname}\n')
            print('| workload | peak live MiB | live at exit | free-list MiB | carved MiB | resident MiB '
                  '| given back MiB | chunk tails MiB | fresh / reused / freed | seconds |')
            print('|---|---|---|---|---|---|---|---|---|---|')
            for name, what, src in WORKLOADS:
                r = measure(name, src, work, args.repeats, args.host, **policy)
                samples['results'].setdefault(pname, {})[name] = {k: v for k, v in r.items() if k != 'chunk_table'}
                print(f"| {name} | {mib(r['peak'])} | {mib(r['live'])} | {mib(r['free_bytes'])} | {mib(r['carved'])} "
                      f"| {mib(r['resident'])} | {mib(r['given_bytes'])} | {mib(r['tail'])} "
                      f"| {r['fresh']} / {r['reused']} / {r['freed']} | {r['seconds']:.3f} |")
    samples['workloads'] = {name: what for name, what, src in WORKLOADS}
    args.out.write_text(json.dumps(samples, indent=1) + '\n', encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
