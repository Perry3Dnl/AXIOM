"""AXIOM executables that call the GPU from their own machine code, checked against the C engine.

    python3 core/gpu/test_native_gpu.py

Each program is compiled by compiler/axc.py and core/native/arm64/bytecode_native.py into an ARM64
executable with a GPU host (core/gpu/host_arm64.py). It runs three ways:
1. the C engine (axiom_adapter/axiom-host), the reference;
2. the executable with Vulkan, here Mesa's software driver (lavapipe), which needs no GPU or phone.
   The host writes 'G' to stderr each time the GPU answers. The test build sets the break-even to 1
   item, so every site tries the GPU;
3. the same executable with no Vulkan driver (VK_ICD_FILENAMES points nowhere). Every site must
   then run on the CPU.

Rules: the output and exit code are the same in 2 and 3, and equal the engine's whenever the
native program finishes (exit 0). Exit 3 (a result beyond int64, which the engine computes as a big
integer) and exit 1 (an AXIOM failure) must match between 2 and 3. 'G' appears in 2 exactly when
the case says the GPU can answer, and never in 3.

Not on ARM64? It runs under qemu-aarch64, using the system's ARM64 libraries
(apt: qemu-user libvulkan1:arm64 mesa-vulkan-drivers:arm64; .github/workflows/gpu.yml shows the setup).
"""
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'core' / 'native' / 'arm64'))
import bytecode_native as B  # noqa: E402

AXC = ROOT / 'compiler' / 'axc.py'
ENGINE = ROOT / 'axiom_adapter' / 'axiom-host'

POLY = 'h(x:I) : I = x * x - 3 * x + 7\npoly(a:I, b:I) : I = fold(0, a..b, (s, x) -> s + h(x))\n'
MAP64 = ('emod(n:N, m:I) : I =\n  need n <= 100000 !Bound;\n  t = [ (x * 7 - 3) % m | x <- -n..n ];\n'
         '  fold(0, 0..len(t)-1, (s, i) -> (s * 31 + t[i]) % 1000000007)\n')
MAP32 = ('lin(n:N) : I =\n  need n <= 100000 !Bound;\n  t = [ x * 3 - 7 | x <- -n..n ];\n'
         '  fold(0, 0..len(t)-1, (s, i) -> (s * 31 + t[i] + 1000) % 1000000007)\n')

# (name, source, main expression, the GPU answers?)
CASES = [
    ('xor-fold', 'hashx(n:N) : I =\n  need n <= 1000000 !Bound;\n'
                 '  fold(0, 0..n, (s, x) -> xor(s, (x * 2654435761) % 4294967296))\n', 'hashx(200000)', True),
    ('sum-inlined', POLY, 'poly(-25000, 25000)', True),
    ('sum-negative-range', POLY, 'poly(-3000000, -2990000)', True),
    ('sum-overflow', POLY, 'poly(3037000000, 3037001000)', False),      # h(x) passes int64: the CPU, exit 3
    ('map-64-euclid', MAP64, 'emod(5000, -17)', True),
    ('map-64-zero-divisor', MAP64, 'emod(50, 0)', False),               # !Div0 on the CPU, exit 1
    ('map-32-negative', MAP32, 'lin(20000)', True),
    ('map-empty-range', 'e(a:I, b:I) : I = (t = [ x * 2 | x <- a..b ]; len(t))\n', 'e(5, 4)', False),
    ('choice-collatz', 'collatz(a:I, b:I) : I =\n  fold(0, a..b, (s, x) -> s + (even(x) ? true -> x // 2 | false -> 3 * x + 1))\n',
     'collatz(-30000, 30000)', True),
    ('choice-safe-division', 'sd(a:I, b:I, k:I) : I =\n  fold(0, a..b, (s, x) -> s + (x == 0 ? true -> k | false -> k // x))\n',
     'sd(-3000, 3000, 1000003)', True),
    ('need-in-callee', 'g(x:I) : I = (need x != 7 !Bad; x * 3)\nga(a:I, b:I) : I = fold(0, a..b, (s, x) -> s + g(x))\n',
     'ga(8, 50000)', True),
    ('need-fails', 'g(x:I) : I = (need x != 7 !Bad; x * 3)\nga(a:I, b:I) : I = fold(0, a..b, (s, x) -> s + g(x))\n',
     'ga(-1000, 50)', False),                                         # !Bad at x = 7 on the CPU, exit 1
    ('max-fold', 'mx(a:I, b:I, m:I) : I =\n  fold(0 - 1000000000000, a..b, (s, x) -> (v = (x * 37) % m; s < v ? true -> v | false -> s))\n',
     'mx(-9000, 9000, 1009)', True),
    ('min-fold', 'mn(a:I, b:I) : I =\n  fold(1000000000000, a..b, (s, x) -> (v = x * x - 50 * x; v <= s ? true -> v | false -> s))\n',
     'mn(-9000, 9000)', True),
    ('list-map', 'mk(n:N) : Seq[I] = [ (k * 7919) % 10007 - 5000 | k <- 0..n ]\n'
                 'lm(n:N) : I = (t = mk(n); u = [ x * x - 3 * x | x <- t ]; fold(0, 0..len(u)-1, (s, i) -> (s * 31 + u[i]) % 1000000007))\n',
     'lm(20000)', True),
    ('list-fold', 'mk(n:N) : Seq[I] = [ (k * 7919) % 10007 - 5000 | k <- 0..n ]\n'
                  'lf(n:N) : I = (t = mk(n); fold(0, t, (s, x) -> s + x * x))\n', 'lf(30000)', True),
    ('particles-move', 'mk(n:N, a:I) : Seq[I] = [ (k * 7919 + a) % 10007 - 5000 | k <- 0..n ]\n'
                       'move(ps:Seq[I], vs:Seq[I], g:I) : Seq[I] =\n'
                       '  [ (p = ps[i] + vs[i] - g; p < 0 ? true -> 0 - p | false -> p) | i <- 0..len(ps)-1 ]\n'
                       'pm(n:N) : I = (u = move(mk(n, 0), mk(n, 33), 7); fold(0, 0..len(u)-1, (s, i) -> (s * 31 + u[i]) % 1000000007))\n',
     'pm(20000)', True),
    ('particles-smooth', 'mk(n:N) : Seq[I] = [ (k * 7919) % 10007 - 5000 | k <- 0..n ]\n'
                         'smooth(ps:Seq[I]) : Seq[I] =\n'
                         '  [ (ps[i] * 2 + (0 < i ? true -> ps[i - 1] | false -> ps[i])\n'
                         '     + (i + 1 < len(ps) ? true -> ps[i + 1] | false -> ps[i])) // 4 | i <- 0..len(ps)-1 ]\n'
                         'sm(n:N) : I = (u = smooth(smooth(mk(n))); fold(0, 0..len(u)-1, (s, i) -> (s * 31 + u[i]) % 1000000007))\n',
     'sm(20000)', True),
    ('particles-out-of-range', 'mk(n:N) : Seq[I] = [ (k * 7919) % 10007 | k <- 0..n ]\n'
                               'shifted(ps:Seq[I], d:N) : I = fold(0, 0..len(ps)-1, (s, i) -> s + ps[i + d] * i)\n'
                               'po(n:N, d:N) : I = shifted(mk(n), d)\n',
     'po(5000, 2)', True),       # mk's map answers on the GPU; shifted reads past the end: !Oob on the CPU
    ('particles-in-range', 'mk(n:N) : Seq[I] = [ (k * 7919) % 10007 | k <- 0..n ]\n'
                           'shifted(ps:Seq[I], d:N) : I = fold(0, 0..len(ps)-1-d, (s, i) -> s + ps[i + d] * i)\n'
                           'po(n:N, d:N) : I = shifted(mk(n), d)\n',
     'po(5000, 2)', True),
    ('grid-2d', 'mk(n:N) : Seq[I] = [ (k * 7919) % 10007 - 5000 | k <- 0..n ]\n'
                 'cell(g:Seq[I], w:N, i:N) : I =\n'
                 '  c = g[i];\n'
                 '  up = (w <= i ? true -> g[i - w] | false -> c);\n'
                 '  dn = (i + w < len(g) ? true -> g[i + w] | false -> c);\n'
                 '  lf = (i % w == 0 or i == 0 ? true -> c | false -> g[i - 1]);\n'
                 '  rt = ((i + 1) % w == 0 ? true -> c | false -> g[i + 1]);\n'
                 '  (up + dn + lf + rt + 4 * c) // 8\n'
                 'diffuse(g:Seq[I], w:N) : Seq[I] =\n  need w >= 1 !Bad;\n  [ cell(g, w, i) | i <- 0..len(g)-1 ]\n'
                 'gd(n:N, w:N) : I = (u = diffuse(diffuse(mk(n), w), w); fold(0, 0..len(u)-1, (s, i) -> (s * 31 + u[i]) % 1000000007))\n',
     'gd(19999, 160)', True),
    ('filter-range', 'fr(n:N, m:I) : I =\n  need n <= 1000000 !Bound;\n'
                     '  u = [ x * 3 - 1 | x <- 0..n, (x * 7) % m < 3 ];\n'
                     '  fold(0, 0..len(u)-1, (s, i) -> (s * 31 + u[i]) % 1000000007)\n', 'fr(40000, 11)', True),
    ('filter-list', 'mk(n:N) : Seq[I] = [ (k * 7919) % 10007 - 5000 | k <- 0..n ]\n'
                    'fl(n:N) : I = (u = [ x * x | x <- mk(n), x < 0 and even(x) ]; fold(0, 0..len(u)-1, (s, i) -> (s * 31 + u[i]) % 1000000007))\n',
     'fl(30000)', True),
    ('filter-keeps-none', 'fn(n:N) : I = (u = [ x | x <- 0..n, x < 0 ]; len(u))\n', 'fn(5000)', True),
    ('repeat-steps', 'mk(n:N) : Seq[I] = [ (k * 7919) % 10007 - 5000 | k <- 0..n ]\n'
           'step(ps:Seq[I], k:I) : Seq[I] =\n'
           '  [ (ps[i] * 2 + (0 < i ? true -> ps[i - 1] | false -> ps[i])\n'
           '     + (i + 1 < len(ps) ? true -> ps[i + 1] | false -> ps[i])) // 4 + k | i <- 0..len(ps)-1 ]\n'
           'heat(n:N, s:N, k:I) : I =\n'
           '  u = fold(mk(n), 1..s, (qs, t) -> step(qs, k));\n'
           '  fold(0, 0..len(u)-1, (a, i) -> (a * 31 + u[i]) % 1000000007)\n', 'heat(19999, 30, -3)', True),
    ('repeat-zero-steps', 'mk(n:N) : Seq[I] = [ (k * 7919) % 10007 - 5000 | k <- 0..n ]\n'
           'step(ps:Seq[I], k:I) : Seq[I] =\n'
           '  [ (ps[i] * 2 + (0 < i ? true -> ps[i - 1] | false -> ps[i])\n'
           '     + (i + 1 < len(ps) ? true -> ps[i + 1] | false -> ps[i])) // 4 + k | i <- 0..len(ps)-1 ]\n'
           'heat(n:N, s:N, k:I) : I =\n'
           '  u = fold(mk(n), 1..s, (qs, t) -> step(qs, k));\n'
           '  fold(0, 0..len(u)-1, (a, i) -> (a * 31 + u[i]) % 1000000007)\n', 'heat(500, 0, 1)', True),          # no steps; mk's map (inlined into heat) still runs on the GPU
    ('repeat-overflow', 'mk(n:N) : Seq[I] = [ (k * 7919) % 10007 - 5000 | k <- 0..n ]\n'
           'step(ps:Seq[I], k:I) : Seq[I] =\n'
           '  [ (ps[i] * 2 + (0 < i ? true -> ps[i - 1] | false -> ps[i])\n'
           '     + (i + 1 < len(ps) ? true -> ps[i + 1] | false -> ps[i])) * 3 + k | i <- 0..len(ps)-1 ]\n'
           'heat(n:N, s:N, k:I) : I =\n'
           '  u = fold(mk(n), 1..s, (qs, t) -> step(qs, k));\n'
           '  fold(0, 0..len(u)-1, (a, i) -> (a * 31 + u[i]) % 1000000007)\n', 'heat(2000, 60, 1)', True),     # mk's map answers; the steps overflow: exit 3 both ways
    ('captured', 'cap(a:I, k:I, m:I) : I = fold(0, a..a+5000, (s, x) -> s + (x * k) % m)\n',
     'cap(-777, 12345, -97)', True),
]


def run(cmd, env=None):
    r = subprocess.run(cmd, capture_output=True, timeout=600, env=env)
    return r.returncode, r.stdout.decode(errors='replace').strip(), r.stderr.decode(errors='replace')


def main():
    if not ENGINE.exists():
        subprocess.run(['make', '-s', '-C', str(ROOT / 'axiom_adapter'), 'axiom-host'], check=True)
    runner = [] if platform.machine() in ('aarch64', 'arm64') else [shutil.which('qemu-aarch64') or 'qemu-aarch64']
    B.GPU_MIN, B.GPU_TRACE = 1, True
    fails = 0
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        for name, src, expr, gpu in CASES:
            if len(sys.argv) > 1 and not any(w in name for w in sys.argv[1:]):
                continue
            p = tmp / (name + '.axc')
            p.write_text(src + '\nmain =\n  >Out enc(Dec, %s)\n' % expr)
            prog = tmp / (name + '.axiom')
            subprocess.run([sys.executable, str(AXC), str(p), '-o', str(prog)], check=True)
            exe = tmp / name
            exe.write_bytes(B.compile_program(prog.read_bytes()))
            exe.chmod(0o755)
            sites = B.Compiler(prog.read_bytes())
            n_sites = len(sites.host.sites) if sites.host else 0
            ref = run([str(ENGINE), str(prog)])
            with_gpu = run(runner + [str(exe)])
            no_gpu = run(runner + [str(exe)], env=dict(os.environ, VK_ICD_FILENAMES='/nonexistent/icd.json'))
            problems = []
            if n_sites == 0:
                problems.append('no GPU site found')
            if with_gpu[:2] != no_gpu[:2]:
                problems.append('GPU %s vs CPU %s' % (with_gpu[:2], no_gpu[:2]))
            if with_gpu[0] == 0 and with_gpu[1] != ref[1]:
                problems.append('engine says %r, native %r' % (ref[1][:60], with_gpu[1][:60]))
            if with_gpu[0] not in (0, 1, 3) or (with_gpu[0] == 1) != (ref[0] != 0):
                problems.append('exit %d, engine exit %d' % (with_gpu[0], ref[0]))
            if ('G' in with_gpu[2]) != gpu:
                problems.append('GPU answered: %s, expected %s' % ('G' in with_gpu[2], gpu))
            if 'G' in no_gpu[2]:
                problems.append('GPU answered without a driver')
            fails += bool(problems)
            print('%-4s %-20s %d site(s), exit %d, %s%s' % ('FAIL' if problems else 'ok', name, n_sites, with_gpu[0],
                                                     'GPU' if 'G' in with_gpu[2] else 'CPU',
                                                     ': ' + '; '.join(problems) if problems else ''))
    print('FAILED: %d' % fails if fails else 'all native GPU checks passed')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
