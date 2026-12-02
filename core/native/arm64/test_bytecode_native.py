"""bytecode_native.py against the interpreter: targeted programs and random integer programs.

Every program is compiled by compiler/axc.py, run by the interpreter (axiom-host) and, as a direct
ARM64 executable, natively (on ARM64, or under qemu-aarch64 elsewhere). The rule, for each run:
- native exit 0: the interpreter succeeded with exactly the same output;
- native exit 1 (AXIOM failure): the interpreter failed too;
- native exit 3 (exact result beyond int64 or the native stack): allowed, never a wrong number;
  targeted programs say when they expect it.
Usage: python3 core/native/arm64/test_bytecode_native.py [axiom-host] [--fuzz N] [--seed S]
"""
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'compiler' / 'tests'))
import bytecode_native  # noqa: E402
import direct  # noqa: E402
from test_native import gen_expr, NQUEENS, NQUEENS_UNTIL  # noqa: E402

NQ = (ROOT / 'benchmarks' / 'nqueens' / 'nqueens.axc').read_text(encoding='utf-8')
BIG = (1 << 63) - 1

# (name, source without main, expression, expected native exit or None for "as the interpreter")
TARGETED = [
    ('nqmirror', NQ, 'nqmirror(9)', None),
    ('nqmirror-1', NQ, 'nqmirror(1)', None),
    ('nqmirror-0', NQ, 'nqmirror(0)', None),
    ('nqueens-recursive', NQUEENS, 'nqueens(8)', None),
    ('nqueens-until', NQUEENS_UNTIL, 'nqu(7)', None),
    ('add-edge', 'f(a:I, b:I) : I = a + b', f'f({BIG - 1}, 1)', None),
    ('add-over', 'f(a:I, b:I) : I = a + b', f'f({BIG}, 1)', 3),
    ('sub-min', 'f(a:I, b:I) : I = a - b', f'f(0 - {BIG}, 1)', None),
    ('sub-over', 'f(a:I, b:I) : I = a - b', f'f(0 - {BIG}, 2)', 3),
    ('mul-over', 'f(a:I, b:I) : I = a * b', 'f(4294967296, 4294967296)', 3),
    ('mul-neg', 'f(a:I, b:I) : I = a * b', 'f(0 - 4294967296, 2147483648)', None),
    ('neg-min', 'f(a:I) : I = 0 - a', f'f(0 - {BIG} - 1)', 3),
    ('div-euclid', 'f(a:I, b:I) : I = a // b * 1000 + a % b', 'f(0 - 7, 2)', None),
    ('div-euclid-negb', 'f(a:I, b:I) : I = a // b * 1000 + a % b', 'f(0 - 7, 0 - 2)', None),
    ('div-zero', 'f(a:I, b:I) : I = a // b', 'f(7, 0)', 1),
    ('div-min', 'f(a:I, b:I) : I = a // b', f'f(0 - {BIG} - 1, 0 - 1)', 3),
    ('mod-min', 'f(a:I, b:I) : I = a % b', f'f(0 - {BIG} - 1, 0 - 1)', None),
    ('shl-edge', 'f(a:I, k:N) : I = shl(a, k)', 'f(1, 62)', None),
    ('shl-over', 'f(a:I, k:N) : I = shl(a, k)', 'f(1, 63)', 3),
    ('shl-negone', 'f(a:I, k:N) : I = shl(a, k)', 'f(0 - 1, 63)', 3),
    ('shl-zero', 'f(a:I, k:N) : I = shl(a, k)', 'f(0, 1000)', None),
    ('shr-far', 'f(a:I, k:N) : I = shr(a, k)', 'f(0 - 5, 1000)', None),
    ('shr-neg', 'f(a:I, k:N) : I = shr(a, k)', 'f(0 - 5, 1)', None),
    ('need-fails', 'f(a:I) : I = (need a > 3 !Range; a)', 'f(2)', 1),
    ('bitlen', 'f(a:N) : N = bitlen(a)', f'f({BIG})', None),
    ('deep-recursion', 'f(n:N, acc:N) : N = n == 0 ? true -> acc | false -> f(n - 1, acc + 1)', 'f(100000, 0)', 0),
    ('records', 'g(r:{a: I, b: I}) : I = r.a * 10 + r.b\nf(x:I) : I = g({a: x, b: x + 1}) + g({b: 1, a: 2})', 'f(4)', None),
    ('many-params', 'g(a:I,b:I,c:I,d:I,e:I,u:I,v:I,h:I,i:I,j:I,k:I) : I = a+2*b+3*c+4*d+5*e+6*u+7*v+8*h+9*i+10*j+11*k\n'
                    'f(x:I) : I = g(x,x+1,x+2,x+3,x+4,x+5,x+6,x+7,x+8,x+9,x+10)', 'f(1)', None),
]


def runner():
    if platform.machine().lower() in ('aarch64', 'arm64'):
        return []
    q = shutil.which('qemu-aarch64')
    if not q:
        raise SystemExit('Use a native ARM64 runner, or install qemu-aarch64')
    return [q]


class Checker:
    def __init__(self, host, work):
        self.host, self.work, self.q = host, Path(work), runner()
        self.fails = 0
        self.count = {'pass': 0, 'beyond': 0, 'failure': 0, 'rejected': 0}

    def run(self, name, src, expr, want=None, reject_ok=False):
        p = self.work / 'p.axc'
        p.write_text(src + f'\nmain = >Out enc(Dec, {expr})\n', encoding='utf-8')
        prog = self.work / 'p.axiom'
        r = subprocess.run([sys.executable, str(ROOT / 'compiler' / 'axc.py'), str(p), '-o', str(prog)],
                           capture_output=True, text=True)
        if r.returncode:
            return self.bad(name, 'axc: ' + r.stderr.strip()[:300])
        try:
            image = bytecode_native.compile_program(prog.read_bytes())
        except direct.CompileError as e:
            if reject_ok:
                self.count['rejected'] += 1
                return True
            return self.bad(name, f'rejected: {e}')
        exe = self.work / 'p.elf'
        exe.write_bytes(image)
        exe.chmod(0o755)
        a = subprocess.run([self.host, str(prog)], capture_output=True, timeout=120)
        b = subprocess.run(self.q + [str(exe)], capture_output=True, timeout=120,
                           env=dict(os.environ, PATH=str(self.work / 'empty')))
        if b'F_RESOURCE_LIMIT' in a.stderr and want in (None, b.returncode):
            # the interpreter's own environmental limit (its measured C stack): not compared
            self.count['env-limit'] = self.count.get('env-limit', 0) + 1
            return True
        if b.returncode == 0:
            ok = a.returncode == 0 and a.stdout == b.stdout
            self.count['pass'] += ok
        elif b.returncode == 1:
            ok = a.returncode != 0 and b'failure' in b.stderr
            self.count['failure'] += ok
        elif b.returncode == 3:
            ok = b'beyond' in b.stderr
            self.count['beyond'] += ok
        else:
            ok = False
        if want is not None and b.returncode != want:
            ok = False
        if not ok:
            return self.bad(name, f'{expr}\n      interpreted {(a.returncode, a.stdout, a.stderr[:200])!r}\n'
                                  f'      native {(b.returncode, b.stdout, b.stderr[:200])!r}')
        return True

    def bad(self, name, why):
        self.fails += 1
        print(f'FAIL {name}: {why}')
        return False


def gen_program(rng):
    """Random integer functions (plain, recursive-free calls, until with a record state) and one call."""
    defs, callables = [], []
    for k in range(rng.randrange(2, 6)):
        n = rng.randrange(1, 4)
        params = ', '.join(f'p{i}:I' for i in range(n))
        if rng.random() < 0.7 or not callables:
            body = gen_expr(rng, 4, n, callables)
        else:
            upd = gen_expr(rng, 3, ['s.a', 's.k'] + [f'p{j}' for j in range(n)], callables)
            body = (f'(st = until(s -> s.k >= 12 or s.a > 1000000, s -> {{a: {upd}, k: s.k + 1}}, '
                    f'{{a: {gen_expr(rng, 1, n, [])}, k: 0}}, 13); st.a + st.k)')
        defs.append(f'f{k}({params}) : I = {body}')
        callables.append((f'f{k}', n))
    vals = [0, 1, -1, 2, 7, -13, 1000, 1 << 40, -(1 << 40), (1 << 62), BIG, -BIG - 1]
    name, n = rng.choice(callables)
    args = ', '.join(lit(rng.choice(vals) if rng.random() < 0.8 else rng.randrange(-50, 50)) for _ in range(n))
    return '\n'.join(defs), f'{name}({args})'


def lit(v):
    return str(v) if v >= 0 else f'(0 - {-v})' if v > -BIG - 1 else f'(0 - {BIG} - 1)'


def main(argv):
    args = list(argv[1:])

    def opt(name, default):
        if name in args:
            i = args.index(name)
            v = args[i + 1]
            del args[i:i + 2]
            return int(v)
        return default
    fuzz, seed = opt('--fuzz', 40), opt('--seed', 20261202)
    host = args[0] if args else str(ROOT / 'axiom_adapter' / 'axiom-host')
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / 'empty').mkdir()
        ch = Checker(host, d)
        for name, src, expr, want in TARGETED:
            if ch.run(name, src, expr, want):
                print(f'PASS {name}')
        rng = random.Random(seed)
        for i in range(fuzz):
            src, expr = gen_program(rng)
            ch.run(f'fuzz-{i}', src, expr, reject_ok=True)
        print(f'fuzz {fuzz} programs (seed {seed}): {ch.count}')
        if ch.fails:
            print(f'FAILED: {ch.fails}')
            return 1
    print('ALL PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
