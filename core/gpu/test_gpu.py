"""Evidence for AXIOM's GPU path: kernels AXIOM writes, run on a real Vulkan driver, checked exactly.

    python3 core/gpu/test_gpu.py            # everything (needs libvulkan + a driver, e.g. lavapipe)
    python3 core/gpu/test_gpu.py --no-gpu   # only site finding, widths, SPIR-V validity, rejections

What it checks:
1. sites: the loops found and the ones refused (with the reason), on small AXIOM programs;
2. every kernel passes spirv-val (Vulkan 1.1 rules) when spirv-val is installed;
3. differential: random and edge-case inputs (signs, int32/int64 limits, zero divisors). The GPU
   result must equal Python's exact integers. When the GPU hands the site back to the CPU, the exact
   computation must indeed overflow the kernel's width or fail;
4. the same kernels with no 64-bit integers on the device (checked 32-bit), as on older phone GPUs;
5. end to end: the C engine (axiom_adapter/axiom-host, built by `make -C axiom_adapter axiom-host`) runs the program and its printed answer must
   equal the GPU's;
6. mutations: a kernel writer with its overflow checks or its Euclidean correction removed, or with
   checks that ignore which arm of a choice runs, must be caught by the tests above.
"""
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import kernel  # noqa: E402

AXC = ROOT / 'compiler' / 'axc.py'
ENGINE = ROOT / 'axiom_adapter' / 'axiom-host'      # built from source: knows every current opcode

PROGRAMS = {
    'emod': """
emod(n:N, m:I) : Seq[I] =
  need n <= 1000000 !Bound;
  [ (x * 7 - 3) % m | x <- -n..n ]
""",
    'mix': """
mix(a:I, b:I, d:I) : Seq[I] =
  [ x // d + shr(x, 3) - shl(band(x, 15), 2) | x <- a..b ]
""",
    'hashx': """
hashx(n:N) : I =
  need n <= 1000000 !Bound;
  fold(0, 0..n, (s, x) -> xor(s, (x * 2654435761) % 4294967296))
""",
    'poly': """
h(x:I) : I = x * x - 3 * x + 7

poly(a:I, b:I) : I =
  fold(0, a..b, (s, x) -> s + h(x))
""",
    'scale': """
scale(xs:Seq[I], k:I) : Seq[I] =
  [ x * k + 1 | x <- xs ]
""",
    'small': """
small(n:N) : N =
  need n <= 10000 !Bound;
  fold(0, 0..n, (s, x) -> s + band(x, 7))
""",
    # choices inside an item, as GPU selects
    'collatz': """
collatz(a:I, b:I) : I =
  fold(0, a..b, (s, x) -> s + (even(x) ? true -> x // 2 | false -> 3 * x + 1))
""",
    'tent': """
tent(n:N, m:I) : Seq[I] =
  need n <= 100000 !Bound;
  [ x < m ? true -> x | false -> 2 * m - x | x <- -n..n ]
""",
    'safediv': """
safediv(a:I, b:I, k:I) : I =
  fold(0, a..b, (s, x) -> s + (x == 0 ? true -> k | false -> k // x))
""",
    'guarded': """
g(x:I) : I = (need x != 7 !Bad; x * 3)

guarded(a:I, b:I) : I =
  fold(0, a..b, (s, x) -> s + g(x))
""",
    'biggest': """
biggest(a:I, b:I, m:I) : I =
  fold(0 - 1000000000000, a..b, (s, x) -> (v = (x * 37) % m; s < v ? true -> v | false -> s))
""",
    'smallest': """
smallest(a:I, b:I) : I =
  fold(1000000000000, a..b, (s, x) -> (v = x * x - 50 * x; v <= s ? true -> v | false -> s))
""",
    # particle steps: each item reads other items of captured lists, by index
    'move': """
move(ps:Seq[I], vs:Seq[I], g:I) : Seq[I] =
  [ (p = ps[i] + vs[i] - g; p < 0 ? true -> 0 - p | false -> p) | i <- 0..len(ps)-1 ]
""",
    'smooth': """
smooth(ps:Seq[I]) : Seq[I] =
  [ (ps[i] * 2 + (0 < i ? true -> ps[i - 1] | false -> ps[i])
     + (i + 1 < len(ps) ? true -> ps[i + 1] | false -> ps[i])) // 4 | i <- 0..len(ps)-1 ]
""",
    'shifted': """
shifted(ps:Seq[I], d:N) : I =
  fold(0, 0..len(ps)-1, (s, i) -> s + ps[i + d] * i)
""",
    # a 2-D grid, row by row: each cell reads its four neighbours (edges keep the cell's own value)
    'grid': """
cell(g:Seq[I], w:N, i:N) : I =
  c = g[i];
  up = (w <= i ? true -> g[i - w] | false -> c);
  dn = (i + w < len(g) ? true -> g[i + w] | false -> c);
  lf = (i % w == 0 or i == 0 ? true -> c | false -> g[i - 1]);
  rt = ((i + 1) % w == 0 ? true -> c | false -> g[i + 1]);
  (up + dn + lf + rt + 4 * c) // 8

grid(g:Seq[I], w:N) : Seq[I] =
  need w >= 1 !Bad;
  [ cell(g, w, i) | i <- 0..len(g)-1 ]
""",
    # filters: each item says whether it is kept; the CPU places the kept ones, in order
    'filtered': """
filtered(n:N) : Seq[N] =
  need n <= 1000000 !Bound;
  [ x * 3 | x <- 0..n, (x * 7) % 11 < 3 ]
""",
    'evens': """
evens(xs:Seq[I], k:I) : Seq[I] =
  [ x // k | x <- xs, x < 0 and even(x) ]
""",
    # refused: an order-dependent fold
    'ordered': """
ordered(n:N) : I =
  need n <= 1000 !Bound;
  fold(0, 0..n, (s, x) -> s * 3 + x)
""",
}

EXPECT = {   # program -> (kind, op, width) of its GPU site, or None when refused
    'emod': ('map', None, 64), 'mix': ('map', None, 64), 'hashx': ('fold', 'BXOR', 64),
    'poly': ('fold', 'ADD', 64), 'scale': ('map', None, 64), 'small': ('fold', 'ADD', 32),
    'filtered': ('map', None, 32), 'ordered': None, 'evens': ('map', None, 64), 'grid': ('map', None, 64),
    'collatz': ('fold', 'ADD', 64), 'tent': ('map', None, 64), 'safediv': ('fold', 'ADD', 64),
    'guarded': ('fold', 'ADD', 64), 'biggest': ('fold', 'MAX', 64), 'smallest': ('fold', 'MIN', 64),
    'move': ('map', None, 64), 'smooth': ('map', None, 64), 'shifted': ('fold', 'ADD', 64),
}

FAILS = []


def check(ok, what):
    if not ok:
        FAILS.append(what)
        print('FAIL', what)


def compile_program(name, src, tmp, main=''):
    p = tmp / (name + '.axc')
    p.write_text(src + (main or '\nmain =\n  >Out "-\\n"\n'))
    out = tmp / (name + '.axiom')
    r = subprocess.run([sys.executable, str(AXC), str(p), '-o', str(out)], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit('axc failed on %s:\n%s%s' % (name, r.stdout, r.stderr))
    return out.read_bytes()


def gpu_sites(rows):
    return [r for r in rows if 'site' in r]


def test_sites(tmp):
    plans = {}
    for name, src in PROGRAMS.items():
        rows = kernel.plan(compile_program(name, src, tmp))
        found = gpu_sites(rows)
        want = EXPECT[name]
        if want is None:
            check(not found, '%s: should be refused, got %s' % (name, [r['what'] for r in found]))
            check(any(not r['gpu'] for r in rows), '%s: no reason given' % name)
            print('  %-8s refused: %s' % (name, '; '.join(r['why'] for r in rows)))
            continue
        check(len(found) == 1, '%s: expected one site, got %d (%s)' % (name, len(found), [r['why'] for r in rows]))
        if not found:
            continue
        r = found[0]
        s = r['site']
        check((s.kind, s.fold_op, s.width) == want, '%s: got %s' % (name, (s.kind, s.fold_op, s.width)))
        print('  %-8s %s, %d-bit, %d checks, %s' % (name, r['what'], s.width, s.checks, r['why']))
        plans[name] = r
    # the facts cap `small` at 10001 items: below the break-even, so it stays on the CPU
    if 'small' in plans:
        check(not plans['small']['gpu'], 'small: should stay on the CPU (%s)' % plans['small']['why'])
    return plans


def test_spirv_val(plans, tmp):
    tool = shutil.which('spirv-val')
    if not tool:
        print('  spirv-val not installed: skipped')
        return
    for name, r in plans.items():
        for int64 in (True, False):
            try:
                spv = kernel.lower(r['site'], int64)
            except kernel.Reject as why:      # this site stays on the CPU on such a device
                print('  %s without 64-bit integers: CPU (%s)' % (name, why))
                continue
            f = tmp / ('%s_%d.spv' % (name, int64))
            f.write_bytes(spv)
            v = subprocess.run([tool, '--target-env', 'vulkan1.1', str(f)], capture_output=True, text=True)
            check(v.returncode == 0, '%s (int64=%s): spirv-val: %s' % (name, int64, v.stderr.strip()))


def cases(name, rng):
    """(caps, source) or (caps, source, tables) for a site: source ('range', lo, step, count) or
    ('list', items); tables: the captured lists the items read, in the site's order."""
    I32, I64 = 1 << 31, 1 << 63
    whole = lambda ps: ('range', 0, 1, len(ps))
    rand = lambda n, b: [rng.randrange(-b, b) for _ in range(n)]
    if name == 'emod':
        for n, m in [(0, 5), (5, -3), (1000, 13), (1000, -13), (100000, 1), (300, 0), (50, I32 + 5),
                     (2000, -(I64 // 2)), (10, 1 - I64)]:
            yield [m], ('range', -n, 1, 2 * n + 1)
    elif name == 'mix':
        for a, b, d in [(-1000, 1000, 7), (-1000, 1000, -7), (-5, 5, 0), (I32 - 100, I32 + 100, 3),
                        (-I64, -I64 + 50, -1), (-I64, -I64 + 50, 2), (I64 - 60, I64 - 1, 5),
                        (rng.randrange(-I64, I64 - 70000), None, rng.choice([-1, 1]) * rng.randrange(1, 1 << 40))]:
            if b is None:
                b = a + 70000
            yield [d], ('range', a, 1, b - a + 1)
    elif name == 'hashx':
        for n in (0, 1, 777, 1000000):
            yield [], ('range', 0, 1, n + 1)
    elif name == 'poly':
        for a, b in [(0, 100000), (-3000, 3000), (3037000400, 3037000600), (-(1 << 40), -(1 << 40) + 2000),
                     (-I64, -I64 + 10)]:
            yield [], ('range', a, 1, b - a + 1)
    elif name == 'scale':
        for items, k in [([], 3), ([1, -2, 3], -5), ([rng.randrange(-I32, I32) for _ in range(5000)], 12345),
                         ([I64 - 1], 1), ([I64 // 3], 3), ([rng.randrange(-I64, I64) for _ in range(100)], 0)]:
            yield [k], ('list', items)
    elif name == 'collatz':
        for a, b in [(-5000, 5000), (1, 100000), (I64 // 4 - 100, I64 // 4 + 100), (I64 // 3 - 10, I64 // 3 + 10)]:
            yield [], ('range', a, 1, b - a + 1)
    elif name == 'tent':
        for n, m in [(1000, 0), (5000, 1234), (100, -40), (10, I64 // 2 + 3), (10, -(I64 // 2))]:
            yield [m], ('range', -n, 1, 2 * n + 1)
    elif name == 'safediv':
        for a, b, k in [(-3000, 3000, 1000003), (-10, 10, -7), (5, 20000, I64 - 1), (-20000, -1, -I64)]:
            yield [k], ('range', a, 1, b - a + 1)
    elif name == 'guarded':
        for a, b in [(-1000, 6), (8, 50000), (0, 10), (7, 7), (I64 // 3 - 5, I64 // 3 + 5)]:
            yield [], ('range', a, 1, b - a + 1)
    elif name == 'biggest':
        for a, b, m in [(0, 100000, 1001), (-5000, 5000, -97), (1, 10, 0), (I64 // 40, I64 // 40 + 1000, 1 << 40)]:
            yield [m], ('range', a, 1, b - a + 1)
    elif name == 'smallest':
        for a, b in [(-1000, 1000), (25, 25), (100, 90000), (-3037000500, -3037000400)]:
            yield [], ('range', a, 1, b - a + 1)
    elif name == 'move':
        for n, b, g in [(0, 10, 1), (1, 10, 3), (5000, 1000, 7), (20000, I32, -5), (300, I64 // 2, 1),
                        (300, I64 // 4, I64 // 2)]:
            ps, vs = rand(n, b), rand(n, b)
            yield [g], whole(ps), [ps, vs]
        yield [0], ('range', 0, 1, 10), [list(range(10)), list(range(9))]      # vs too short: !Oob
    elif name == 'smooth':
        for n, b in [(0, 5), (1, 5), (2, 5), (30000, 1 << 40), (500, I64 // 2), (500, I64 // 8)]:
            ps = rand(n, b)
            yield [], whole(ps), [ps]
    elif name == 'shifted':
        for n, d in [(1000, 0), (1000, 1), (0, 3), (1, 0), (40000, 0)]:
            ps = rand(n, 1 << 30)
            yield [d], ('range', 0, 1, max(0, len(ps) - d)) if d else whole(ps), [ps]
        ps = rand(1000, 1 << 30)
        yield [5], whole(ps), [ps]                                              # reads past the end: !Oob
    elif name == 'grid':
        for w, h, b in [(1, 1, 5), (7, 5, 1000), (160, 125, 1 << 20), (3, 4, I64 // 4), (64, 64, I64 // 16)]:
            g = rand(w * h, b)
            yield [w], whole(g), [g]
    elif name == 'filtered':
        for n in (0, 10, 100000):
            yield [], ('range', 0, 1, n + 1)
    elif name == 'evens':
        for items, k in [([], 3), ([1, -2, 3, -4], -5), (rand(5000, I64), 7), (rand(100, 1000), 0),
                         ([2, 4, 6], 0), (rand(3000, I32), -1), ([-I64, 2], -1)]:
            yield [k], ('list', items)
    elif name == 'small':
        for n in (0, 10, 10000):
            yield [], ('range', 0, 1, n + 1)


def run_site(gpu, s, caps, src, tabs=()):
    spv = s.spirv_cache
    if src[0] == 'range':
        _, lo, step, count = src
        return gpu.run(s, spv, caps, lo=lo, step=step, count=count, tables=tabs)
    return gpu.run(s, spv, caps, items=src[1], tables=tabs)


def exact(s, caps, src, tabs=()):
    xs = range(src[1], src[1] + src[2] * src[3], src[2]) if src[0] == 'range' else src[1]
    try:
        return 'ok', kernel.reference(s, caps, xs, tables=tabs)
    except kernel.Failure as f:
        return 'fail', str(f)


def needs_cpu(s, caps, src, tabs=()):
    """True when the exact computation fails or leaves the kernel's width somewhere: the only reasons
    the GPU may hand a site back."""
    xs = list(range(src[1], src[1] + src[2] * src[3], src[2])) if src[0] == 'range' else src[1]
    try:
        res = kernel.reference(s, caps, xs, width=s.width, tables=tabs)
    except (kernel.Failure, kernel.Beyond):
        return True
    if s.kind == 'fold' and s.fold_op == 'ADD':      # running partial sums in the accumulator's width
        return not kernel.fits((res, res), s.acc_width) or any(
            not kernel.fits((p, p), s.acc_width) for p in partial_sums(s, caps, xs, tabs))
    return False


def partial_sums(s, caps, xs, tabs=()):
    acc, out = 0, []
    for i, x in enumerate(xs):
        acc += kernel.item(s, caps, x, i, tables=tabs)
        out.append(acc)
    return out


def test_differential(gpu, plans, rng, label):
    n_gpu = n_cpu = 0
    for name, r in plans.items():
        s = r['site']
        for case in cases(name, rng):
            caps, src, tabs = (tuple(case) + ((),))[:3]
            how, got = run_site(gpu, s, caps, src, tabs)
            st, want = exact(s, caps, src, tabs)
            if how == 'gpu':
                n_gpu += 1
                check(st == 'ok' and got == want, '%s %s caps=%s src=%s: GPU %s, exact %s %s' % (
                    label, name, caps, str(src)[:60], str(got)[:80], st, str(want)[:80]))
            else:
                n_cpu += 1
                check(needs_cpu(s, caps, src, tabs), '%s %s caps=%s src=%s: handed to the CPU without cause (%s)' % (
                    label, name, caps, str(src)[:60], got))
    print('  %s: %d runs answered on the GPU, %d handed back to the CPU (all justified)' % (label, n_gpu, n_cpu))


def test_engine(gpu, tmp):
    """The C engine's printed answer against the GPU's, for whole programs."""
    runs = [
        ('poly', 'main =\n  >Out enc(Dec, poly(-25000, 25000)) ++ "\\n"\n', [], ('range', -25000, 1, 50001), None),
        ('hashx', 'main =\n  >Out enc(Dec, hashx(200000)) ++ "\\n"\n', [], ('range', 0, 1, 200001), None),
        ('emod', 'main =\n  >Out join([enc(Dec, v) | v <- emod(3000, -17)], ",") ++ "\\n"\n', [-17],
         ('range', -3000, 1, 6001), None),
        ('mix', 'main =\n  >Out join([enc(Dec, v) | v <- mix(-4000, 4000, -9)], ",") ++ "\\n"\n', [-9],
         ('range', -4000, 1, 8001), None),
        ('collatz', 'main =\n  >Out enc(Dec, collatz(-30000, 30000)) ++ "\\n"\n', [], ('range', -30000, 1, 60001), None),
        ('biggest', 'main =\n  >Out enc(Dec, biggest(-9000, 9000, 1009)) ++ "\\n"\n', [1009],
         ('range', -9000, 1, 18001), -1000000000000),
        ('smallest', 'main =\n  >Out enc(Dec, smallest(-9000, 9000)) ++ "\\n"\n', [], ('range', -9000, 1, 18001),
         1000000000000),
    ]
    if not ENGINE.exists():
        subprocess.run(['make', '-s', '-C', str(ROOT / 'axiom_adapter'), 'axiom-host'], check=True)
    for name, main, caps, src, s0 in runs:
        prog = compile_program(name + '_main', PROGRAMS[name] + '\n', tmp, main)
        out = subprocess.run([str(ENGINE), str(tmp / (name + '_main.axiom'))], capture_output=True, text=True,
                             timeout=120).stdout.strip()
        site = [r for r in gpu_sites(kernel.plan(prog)) if r['site'].kind in ('map', 'fold')
                and r['site'].body][0]['site']
        how, got = run_site(gpu, site, caps, src)
        check(how == 'gpu', 'engine %s: GPU handed it back (%s)' % (name, got))
        if s0 is not None:                     # the fold's start value, combined as the engine does
            got = kernel.combine_exact(site.fold_op, s0, got)
        text = ','.join(str(v) for v in got) if isinstance(got, list) else str(got)
        if text == out:
            print('  engine %-6s agrees (%d chars of output)' % (name, len(out)))
        check(text == out, 'engine %s: GPU %s vs engine %s' % (name, text[:60], out[:60]))


REPEAT = """
step(ps:Seq[I], k:I) : Seq[I] =
  [ (ps[i] * 2 + (0 < i ? true -> ps[i - 1] | false -> ps[i])
     + (i + 1 < len(ps) ? true -> ps[i + 1] | false -> ps[i])) // 4 + k | i <- 0..len(ps)-1 ]

heat(ps:Seq[I], n:N, k:I) : Seq[I] =
  fold(ps, 1..n, (qs, t) -> step(qs, k))
"""


def test_repeat(gpu, tmp, rng):
    """A step repeated n times stays on the GPU: each run reads the last one's output, and the
    list comes back once. Exact against Python and against the C engine."""
    main = ('main =\n  >Out join([enc(Dec, v) | v <- heat([ (j * 7919) % 10007 - 5000 | j <- 0..3999 ], 25, -3)], ",")'
            ' ++ "\\n"\n')
    prog = compile_program('heat', REPEAT, tmp, main)
    sites = [r['site'] for r in gpu_sites(kernel.plan(prog))]
    rep = [s for s in sites if s.kind == 'repeat']
    check(len(rep) == 1, 'heat: expected a repeated step, got %s' % [s.describe() for s in sites])
    if not rep:
        return
    s = rep[0]
    print('  heat     %s, %d-bit' % (s.describe(), s.width))
    I64 = 1 << 63
    n_gpu = n_cpu = 0
    for n, k, b, c in [(1, 1, 100, 0), (50, 3, 1000, 7), (4000, 25, 5000, -3), (1000, 200, 1 << 40, 1),
                       (64, 5, I64 // 2, 0), (64, 70, I64 // 4, I64 // 4), (100, 0, 10, 0), (0, 4, 10, 0)]:
        ps = [rng.randrange(-b, b) for _ in range(n)]
        how, got = gpu.repeat(s, [c], ps, k)
        want, why = ps, None
        try:
            for _ in range(k):
                want = kernel.reference(s.step, [c], range(len(want)), width=s.width, tables=[want])
        except (kernel.Failure, kernel.Beyond) as e:
            why = e
        if how == 'gpu':
            n_gpu += 1
            check(why is None and got == want, 'heat n=%d k=%d: GPU differs' % (n, k))
        else:
            n_cpu += 1
            check(why is not None or k == 0 or n == 0, 'heat n=%d k=%d: handed back without cause (%s)' % (n, k, got))
    print('  heat: %d runs on the GPU, %d handed back (all justified)' % (n_gpu, n_cpu))
    out = subprocess.run([str(ENGINE), str(tmp / 'heat.axiom')], capture_output=True, text=True, timeout=300).stdout.strip()
    how, got = gpu.repeat(s, [-3], [(j * 7919) % 10007 - 5000 for j in range(4000)], 25)
    text = ','.join(map(str, got)) if how == 'gpu' else None
    check(text == out, 'engine heat: GPU %s vs engine %s' % (str(text)[:60], out[:60]))
    if text == out:
        print('  engine heat   agrees (%d chars of output)' % len(out))


def unguarded(self, cond):
    """A check that fails even in the arm the engine doesn't run."""
    self.checks += 1
    self.bad = self.m.op('LogicalOr', self.bool, self.bad, cond)


def test_mutations(gpu, plans, rng):
    """Planted bugs in the kernel writer must make the differential test fail."""
    mutants = {
        'no overflow checks': ('flag', lambda self, cond: None),
        'truncating %': ('arith', None),
        'checks ignore their guard': ('flag', unguarded),
    }
    real_arith = kernel.Lower.arith

    def trunc(self, op, d, x, y, a, b):
        if op == 'MOD':                         # C's % (sign of the dividend) instead of Euclidean
            yz = self.m.op('Select', self.tW, self.m.op('IEqual', self.bool, y, self.c(0)), self.c(1), y)
            return self.m.op('SRem', self.tW, x, yz)
        return real_arith(self, op, d, x, y, a, b)
    for label, (attr, fn) in mutants.items():
        saved = getattr(kernel.Lower, attr)
        setattr(kernel.Lower, attr, fn if fn else trunc)
        before = len(FAILS)
        try:
            fresh = {n: dict(r, site=_relower(r['site'])) for n, r in plans.items()}
            quiet(lambda: test_differential(gpu, fresh, random.Random(7), 'mutant'))
        finally:
            setattr(kernel.Lower, attr, saved)
        caught = len(FAILS) > before
        del FAILS[before:]
        check(caught, 'mutation "%s" was not caught' % label)
        print('  mutation %-20s caught' % ('"%s"' % label))
    for r in plans.values():
        _relower(r['site'])


def _relower(s):
    kernel.lower(s, True)
    return s


def quiet(fn):
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        fn()


def main(argv):
    rng = random.Random(20261205)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        print('sites:')
        plans = test_sites(tmp)
        print('spirv-val:')
        test_spirv_val(plans, tmp)
        if '--no-gpu' not in argv:
            import vkrun
            gpu = vkrun.GPU()
            print('device: %s (64-bit integers: %s)' % (gpu.name, gpu.int64))
            for r in plans.values():
                kernel.lower(r['site'], True)
            test_differential(gpu, plans, rng, '64-bit device')
            print('engine:')
            test_engine(gpu, tmp)
            print('repeated steps:')
            test_repeat(gpu, tmp, rng)
            print('mutations:')
            test_mutations(gpu, plans, rng)
            gpu32 = vkrun.GPU(want_int64=False)
            plans32 = {}
            for n, r in plans.items():
                try:
                    kernel.lower(r['site'], False)
                    plans32[n] = r
                except kernel.Reject:
                    pass
            test_differential(gpu32, plans32, rng, '32-bit-only device')
    print('FAILED: %d' % len(FAILS) if FAILS else 'all GPU checks passed')
    return 1 if FAILS else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
