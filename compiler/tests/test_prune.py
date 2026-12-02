"""Unreferenced lifted functions are not emitted.

A definition's body is generated again until its summary is stable, and fold/until/scan retry their
callback while the state domain widens; each attempt lifts its lambdas into new functions. Only the
functions a specialised definition (transitively) refers to may appear in the program.

Usage: python3 compiler/tests/test_prune.py path/to/axiom-host
"""
import subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import flow  # noqa: E402

failures = []


def check(name, ok, detail=''):
    print(f"{'PASS' if ok else 'FAIL'} {name}" + ('' if ok else f': {detail}'))
    if not ok:
        failures.append(name)


def compile_run(host, src, work, name):
    s, p = work / f'{name}.axc', work / f'{name}.axiom'
    s.write_text(src + '\n', encoding='utf-8')
    c = subprocess.run([sys.executable, str(ROOT / 'compiler' / 'axc.py'), str(s), '-o', str(p)],
                       capture_output=True, text=True)
    if c.returncode:
        return None, c.stderr
    funcs = flow.decode(p.read_bytes(), flow.load_ops())[0]
    r = subprocess.run([host, str(p)], capture_output=True, text=True)
    return len(funcs), r.stdout


def main(argv):
    host = argv[1]
    work = Path(tempfile.mkdtemp())
    cases = [
        ('fold, stable state', 'main = >Out enc(Dec, fold(0, [1, 2, 3], (s, x) -> s + x))', 2, '6'),
        ('fold, state widens N -> I', 'main = t = fold(0, [1, 2, 3], (s, x) -> s - x); >Out enc(Dec, t)', 2, '-6'),
        ('nested lambdas', 'main = >Out enc(Dec, fold(0, [1, 2], (s, x) -> s + fold(x, [3, 4], (u, y) -> u * y)))', 3, '36'),
        ('unused typed definition is kept', 'f(n:N) : N = fold(n, [1], (s, x) -> s + x)\nmain = >Out "ok"', 3, 'ok'),
    ]
    for name, src, want, out in cases:
        n, got = compile_run(host, src, work, name.split(',')[0].replace(' ', '_'))
        check(f'{name}: {want} functions, output {out}', n == want and got == out, f'{n} functions, output {got!r}')
    print('ALL PASS' if not failures else f'{len(failures)} FAILED')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
