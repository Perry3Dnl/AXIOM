"""axs (the AXIOM-written compiler, core/native/self/axs.axc) against the interpreter.

axs itself is AXIOM: compiler/axc.py turns it into engine bytecode once, and the engine (axiom-host)
runs it. For every test program, axs writes an AArch64 Linux executable, which runs natively on
ARM64 or under qemu-aarch64 elsewhere. The interpreter runs the same program as the reference. Rule:
- native exit 0: the interpreter succeeded with exactly the same output;
- native exit 1 (an AXIOM failure): the interpreter failed too, with the same output before it;
- native exit 3 (exact result beyond 64 bits, or the native stack): allowed, never a wrong number;
- axs refuses the program (a message with line:column): allowed only where the test says so.
Usage: python3 core/native/self/test_axs.py [axiom-host] [--fuzz N] [--seed S]
This harness only drives processes and compares; no Python or C takes part in compiling.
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
AXC = ROOT / 'compiler' / 'axc.py'
failures = []


def check(name, ok, detail=''):
    print(f"{'PASS' if ok else 'FAIL'} {name}" + ('' if ok else f': {detail}'))
    if not ok:
        failures.append(name)


def runner():
    if platform.machine() in ('aarch64', 'arm64'):
        return []
    q = shutil.which('qemu-aarch64')
    if not q:
        sys.exit('needs ARM64 or qemu-aarch64 (apt install qemu-user)')
    return [q]


def axc(src, out):
    r = subprocess.run([sys.executable, str(AXC), str(src), '-o', str(out)], capture_output=True, text=True)
    return r.returncode == 0, r.stderr


def axs(host, axs_prog, src, out):
    r = subprocess.run([host, str(axs_prog)], input=f'{src}\n{out}\n', capture_output=True, text=True, timeout=600)
    return r.returncode == 0 and out.exists(), r.stdout + r.stderr


SUPPORT = '''
gcd(a:N, b:N) = b ? 0 -> a | m -> gcd(m, a % m)
fact(n:N) : N = n ? 0 -> 1 | k -> k * fact(k - 1)
fib(n:N) : N = n < 2 ? true -> n | false -> fib(n - 1) + fib(n - 2)
sign(x:I) = x < 0 ? true -> 0 - 1 | false -> (x == 0 ? true -> 0 | false -> 1)
ev(n:N) : B = n ? 0 -> true | k -> od(k - 1)
od(n:N) : B = n ? 0 -> false | k -> ev(k - 1)
collatz(n:N, steps:N) : N = n <= 1 or steps == 0 ? true -> 0 | false -> 1 + collatz((n % 2 == 0 ? true -> n // 2 | false -> 3 * n + 1), steps - 1)
small(x:U8) = x + 1
lim(x:I) = (need x >= 0 !Range; need x < 100 !Range; x * x)
depth(n:N) : N = n ? 0 -> 0 | k -> 1 + depth(k - 1)
blk(a:I) = (b = a * 2; c = (d = b + 1; d * d); c - b)
'''

# (name, main body, expected native outcome: 0 ok, 1 failure, 3 beyond, 'reject', or None = as the interpreter)
TARGETED = [
    ('gcd', '>Out enc(Dec, gcd(48, 18)) ++ "\\n"', 0),
    ('fact-20', '>Out enc(Dec, fact(20)) ++ "\\n"', 0),
    ('fact-21-beyond', '>Out enc(Dec, fact(21)) ++ "\\n"', 3),
    ('fib', '>Out enc(Dec, fib(20)) ++ "\\n"', 0),
    ('euclid', '>Out enc(Dec, -7 // 2) ++ " " ++ enc(Dec, -7 % 2) ++ " " ++ enc(Dec, 7 // -2) ++ " " ++ enc(Dec, 7 % -2) ++ " " ++ enc(Dec, -7 // -2) ++ " " ++ enc(Dec, -7 % -2) ++ "\\n"', 0),
    ('div0', '>Out "a\\n"; >Out enc(Dec, 7 // (3 - 3)) ++ "\\n"', 1),
    ('min-div-minus-one', '>Out enc(Dec, (-9223372036854775807 - 1) // -1) ++ "\\n"', 3),
    ('min-literal', '>Out enc(Dec, -9223372036854775807 - 1) ++ " " ++ enc(Dec, -9223372036854775808) ++ "\\n"', 0),
    ('max-plus-one', '>Out enc(Dec, 9223372036854775807 + 1) ++ "\\n"', 3),
    ('neg-min', '>Out enc(Dec, 0 - (-9223372036854775807 - 1)) ++ "\\n"', 3),
    ('mul-overflow', '>Out enc(Dec, 3037000500 * 3037000500) ++ "\\n"', 3),
    ('mul-edge', '>Out enc(Dec, 3037000499 * 3037000499) ++ " " ++ enc(Dec, -4611686018427387904 * 2) ++ "\\n"', 0),
    ('bools', '>Out enc(BoolText, 3 < 4 and not (2 > 5)) ++ " " ++ enc(BoolText, false or 1 == 2) ++ " " ++ enc(BoolText, ev(10)) ++ enc(BoolText, od(7)) ++ "\\n"', 0),
    ('short-circuit', '>Out enc(BoolText, false and 1 // 0 == 1) ++ " " ++ enc(BoolText, true or 1 // 0 == 1) ++ "\\n"', 0),
    ('bitwise', '>Out enc(Dec, band(12, 10)) ++ " " ++ enc(Dec, bor(12, 10)) ++ " " ++ enc(Dec, xor(12, 10)) ++ " " ++ enc(Dec, band(-1, 77)) ++ " " ++ enc(Dec, xor(5, -1)) ++ "\\n"', 0),
    ('match-literals', '>Out enc(Dec, sign(-9)) ++ enc(Dec, sign(0)) ++ enc(Dec, sign(12)) ++ "\\n"', 0),
    ('need-fails', '>Out enc(Dec, lim(9)) ++ "\\n"; >Out enc(Dec, lim(100)) ++ "\\n"', 1),
    ('as-n-fails', '>Out enc(Dec, (3 - 5) as N) ++ "\\n"', None),
    ('u8-param', '>Out enc(Dec, small(255 as U8)) ++ "\\n"', 0),
    ('collatz', '>Out enc(Dec, collatz(27, 1000)) ++ "\\n"', 0),
    ('deep-recursion', '>Out enc(Dec, depth(2000)) ++ "\\n"', 0),
    ('blocks', '>Out enc(Dec, blk(5)) ++ "\\n"', 0),
    ('bindings', 'a = 6; b = a * 7; >Out enc(Dec, b) ++ "\\n"; c = b - 2; >Out enc(Dec, c) ++ "\\n"', 0),
    ('text-only', '>Out "plain \\"quoted\\" \\\\ tab\\tend\\n"', 0),
    ('reject-sequence', '>Out enc(Dec, len([1, 2, 3])) ++ "\\n"', 'reject'),
    ('reject-lambda', '>Out enc(Dec, fold(0, 1..3, (a, x) -> a + x)) ++ "\\n"', 'reject'),
]


def gen_expr(rng, depth, names, callables):
    if depth <= 0 or rng.random() < 0.2:
        r = rng.random()
        if r < 0.45:
            return rng.choice(names)
        if r < 0.8:
            return str(rng.choice([0, 1, 2, 3, 7, 100, -1, -5, 255, 65536]))
        v = rng.choice([1 << 31, 1 << 32, (1 << 62) - 1, 1 << 62, (1 << 63) - 1, 3037000499])
        return str(v) if rng.random() < 0.6 else f'(0 - {v})'
    sub = lambda: gen_expr(rng, depth - 1, names, callables)
    r = rng.random()
    if r < 0.40:
        return f'({sub()} {rng.choice(["+", "-", "*", "//", "%"])} {sub()})'
    if r < 0.52:
        return f'{rng.choice(["band", "bor", "xor"])}({sub()}, {sub()})'
    if r < 0.70:
        c = f'{sub()} {rng.choice(["<", "<=", "==", "!=", ">", ">="])} {sub()}'
        return f'({c} ? true -> {sub()} | false -> {sub()})'
    if r < 0.80 and callables:
        name, k = rng.choice(callables)
        return f'{name}(' + ', '.join(sub() for _ in range(k)) + ')'
    if r < 0.86:
        return f'(need {sub()} >= 0 - 1000 !Range; {sub()})'
    if r < 0.92:
        return f'(t = {sub()}; t * 2 - {sub()})'
    if r < 0.96:
        return f'({sub()} ? 0 -> {sub()} | 1 -> {sub()} | v -> v + {sub()})'
    return f'(0 - {sub()})'


def gen_program(rng):
    defs, callables = [], []
    for k in range(rng.randrange(2, 6)):
        n = rng.randrange(1, 4)
        names = [f'p{i}' for i in range(n)]
        defs.append(f'f{k}(' + ', '.join(f'{p}:I' for p in names) + ') = ' + gen_expr(rng, 4, names, callables))
        callables.append((f'f{k}', n))
    outs = []
    for _ in range(3):
        name, n = rng.choice(callables)
        args = ', '.join(str(rng.choice([0, 1, 2, 5, -3, 100, 65536, -(1 << 40)])) for _ in range(n))
        outs.append(f'>Out enc(Dec, {name}({args})) ++ "\\n"')
    return '\n'.join(defs) + '\nmain =\n  ' + ';\n  '.join(outs) + '\n'


def main():
    args = sys.argv[1:]
    host = str(ROOT / 'axiom_adapter' / 'axiom-host')
    fuzz, seed = 60, 1
    i = 0
    while i < len(args):
        if args[i] == '--fuzz':
            fuzz = int(args[i + 1]); i += 2
        elif args[i] == '--seed':
            seed = int(args[i + 1]); i += 2
        else:
            host = args[i]; i += 1
    run = runner()
    work = Path(tempfile.mkdtemp(prefix='axs-'))
    prog = work / 'axs.axiom'
    ok, err = axc(HERE / 'axs.axc', prog)
    if not ok:
        sys.exit(f'axs.axc does not compile: {err}')

    def one(name, src, expect):
        s = work / f'{name}.axc'
        s.write_text(src, encoding='utf-8')
        ref = work / f'{name}.axiom'
        ok, err = axc(s, ref)
        if not ok:
            check(name, False, f'interpreter compiler refused it: {err.strip()}')
            return 'error'
        r = subprocess.run([host, str(ref)], capture_output=True, timeout=600)
        elf = work / f'{name}.elf'
        built, msg = axs(host, prog, s, elf)
        if not built:
            check(name, expect == 'reject' or expect == 'fuzz', f'axs refused it: {msg.strip()}')
            return 'reject'
        if expect == 'reject':
            check(name, False, 'axs compiled a program it should refuse')
            return 'error'
        elf.chmod(0o755)
        n = subprocess.run(run + [str(elf)], capture_output=True, timeout=600)
        code = n.returncode
        if code == 0:
            good = r.returncode == 0 and n.stdout == r.stdout
        elif code == 1:
            good = r.returncode != 0 and r.stdout.startswith(n.stdout)
        elif code == 3:
            good = r.stdout.startswith(n.stdout)
        else:
            good = False
        if expect not in (None, 'fuzz') and code != expect:
            good = False
        check(name, good, f'native exit {code} stdout {n.stdout[:200]!r}; interpreter exit {r.returncode} stdout {r.stdout[:200]!r}')
        return code

    for name, body, expect in TARGETED:
        one(name, SUPPORT + 'main =\n  ' + body + '\n', expect)
    rng = random.Random(seed)
    counts = {}
    for k in range(fuzz):
        out = one(f'fuzz-{seed}-{k}', gen_program(rng), 'fuzz')
        counts[out] = counts.get(out, 0) + 1
    print(f'fuzz outcomes (native exit code or reject): {counts}')
    print(f'{len(failures)} failure(s)' if failures else 'all passed')
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
