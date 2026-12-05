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
6. mutations: a kernel writer with its overflow checks or its Euclidean correction removed must be
   caught by the tests above.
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
    # refused: a filter (items are not one per input), and an order-dependent fold
    'filtered': """
filtered(n:N) : Seq[N] =
  need n <= 1000 !Bound;
  [ x | x <- 0..n, even(x) ]
""",
    'ordered': """
ordered(n:N) : I =
  need n <= 1000 !Bound;
  fold(0, 0..n, (s, x) -> s * 3 + x)
""",
}

EXPECT = {   # program -> (kind, op, width) of its GPU site, or None when refused
    'emod': ('map', None, 64), 'mix': ('map', None, 64), 'hashx': ('fold', 'BXOR', 64),
    'poly': ('fold', 'ADD', 64), 'scale': ('map', None, 64), 'small': ('fold', 'ADD', 32),
    'filtered': None, 'ordered': None,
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
    """(caps, source) pairs for a site: source ('range', lo, step, count) or ('list', items)."""
    I32, I64 = 1 << 31, 1 << 63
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
    elif name == 'small':
        for n in (0, 10, 10000):
            yield [], ('range', 0, 1, n + 1)


def run_site(gpu, s, caps, src):
    spv = s.spirv_cache
    if src[0] == 'range':
        _, lo, step, count = src
        return gpu.run(s, spv, caps, lo=lo, step=step, count=count)
    return gpu.run(s, spv, caps, items=src[1])


def exact(s, caps, src):
    xs = range(src[1], src[1] + src[2] * src[3], src[2]) if src[0] == 'range' else src[1]
    try:
        return 'ok', kernel.reference(s, caps, xs)
    except kernel.Failure as f:
        return 'fail', str(f)


def needs_cpu(s, caps, src):
    """True when the exact computation fails or leaves the kernel's width somewhere: the only reasons
    the GPU may hand a site back."""
    W = s.width
    ok = lambda v: kernel.fits((v, v), W)
    xs = list(range(src[1], src[1] + src[2] * src[3], src[2])) if src[0] == 'range' else src[1]
    if not all(ok(v) for v in caps + xs):
        return True
    for i, x in enumerate(xs):
        vals = {'x': x, 'i': i}
        for k, v in enumerate(caps):
            vals[('cap', k)] = v
        get = lambda nm: nm[1] if isinstance(nm, tuple) and nm[0] == 'c' else vals[nm]
        for op, d, a, b in s.body:
            p, q = get(a), (get(b) if b is not None else None)
            if op in ('IDIV', 'MOD') and q == 0:
                return True
            r = kernel.exact_op(op, p, q)
            if not ok(r):
                return True
            vals[d] = r
    if s.kind == 'fold' and s.fold_op == 'ADD':      # running partial sums in the accumulator's width
        res = kernel.reference(s, caps, xs)
        if not kernel.fits((res, res), s.acc_width):
            return True
    return False


def test_differential(gpu, plans, rng, label):
    n_gpu = n_cpu = 0
    for name, r in plans.items():
        s = r['site']
        for caps, src in cases(name, rng):
            how, got = run_site(gpu, s, caps, src)
            st, want = exact(s, caps, src)
            if how == 'gpu':
                n_gpu += 1
                check(st == 'ok' and got == want, '%s %s caps=%s src=%s: GPU %s, exact %s %s' % (
                    label, name, caps, str(src)[:60], str(got)[:80], st, str(want)[:80]))
            else:
                n_cpu += 1
                check(needs_cpu(s, caps, src), '%s %s caps=%s src=%s: handed to the CPU without cause (%s)' % (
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
    ]
    if not ENGINE.exists():
        subprocess.run(['make', '-s', '-C', str(ROOT / 'axiom_adapter'), 'axiom-host'], check=True)
    for name, main, caps, src, _ in runs:
        prog = compile_program(name + '_main', PROGRAMS[name] + '\n', tmp, main)
        out = subprocess.run([str(ENGINE), str(tmp / (name + '_main.axiom'))], capture_output=True, text=True,
                             timeout=120).stdout.strip()
        site = [r for r in gpu_sites(kernel.plan(prog)) if r['site'].kind in ('map', 'fold')
                and r['site'].body][0]['site']
        how, got = run_site(gpu, site, caps, src)
        check(how == 'gpu', 'engine %s: GPU handed it back (%s)' % (name, got))
        text = ','.join(str(v) for v in got) if isinstance(got, list) else str(got)
        if text == out:
            print('  engine %-6s agrees (%d chars of output)' % (name, len(out)))
        check(text == out, 'engine %s: GPU %s vs engine %s' % (name, text[:60], out[:60]))


def test_mutations(gpu, plans, rng):
    """Planted bugs in the kernel writer must make the differential test fail."""
    mutants = {
        'no overflow checks': ('flag', lambda self, cond: None),
        'truncating %': ('arith', None),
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
