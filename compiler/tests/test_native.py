"""Native realization (compiler/axnative.py, docs/NATIVE.md): differential tests against the interpreter.

Usage: python3 compiler/tests/test_native.py path/to/axiom-host [--fuzz N] [--seed S]

Every program runs twice on the same engine, interpreted and with its native library (--native), and
must give byte-identical stdout, stderr and exit status. Checked:
- targeted programs: int64 overflow to big integers, Euclidean // and %, shifts past 63 bits, Booleans as
  parameters and results, mutual recursion, need/!Div0/user failures (also caught with a match), cost()
  step counts, step budgets that run out at the same step, time budgets, the depth limit;
- that native code really ran where it should (entries and bails from AXIOM_NATIVE_STATS);
- random integer programs (--fuzz, default 60) with literals near 2^63, so results cross int64 often;
- every conformance case (conformance/cases.json) that compiles, and the challenge solvers;
- a library made from other program bytes is refused (F_NATIVE_MISMATCH).
"""
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
AXC = ROOT / 'compiler' / 'axc.py'
AXN = ROOT / 'compiler' / 'axnative.py'
TIMEOUT = 120
failures = []


def check(name, ok, detail=''):
    print(f"{'PASS' if ok else 'FAIL'} {name}" + ('' if ok else f': {detail}'))
    if not ok:
        failures.append(name)


def build(src, work, name):
    axc, prog, lib = work / f'{name}.axc', work / f'{name}.axiom', work / f'{name}.so'
    axc.write_text(src + '\n', encoding='utf-8')
    c = subprocess.run([sys.executable, str(AXC), str(axc), '-o', str(prog)], capture_output=True, text=True,
                       timeout=TIMEOUT)
    if c.returncode != 0:
        return None, None, c.stderr
    n = subprocess.run([sys.executable, str(AXN), str(prog), '-o', str(lib)], capture_output=True, text=True,
                       timeout=TIMEOUT)
    if n.returncode != 0:
        return prog, None, n.stderr
    return prog, lib, ''


def run(host, prog, lib=None, stats=False):
    env = dict(os.environ)
    env.pop('AXIOM_NATIVE_STATS', None)
    if stats:
        env['AXIOM_NATIVE_STATS'] = '1'
    cmd = [host] + (['--native', str(lib)] if lib else []) + [str(prog)]
    r = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT, env=env)
    native = None
    err = r.stderr
    if stats:
        keep = []
        for line in err.decode('utf-8', 'replace').splitlines(keepends=True):
            if line.startswith('{"native"'):
                native = json.loads(line)['native']
            else:
                keep.append(line)
        err = ''.join(keep).encode('utf-8')
    return (r.returncode, r.stdout, err), native


def differential(host, src, work, name, want_native=None, want_bails=None, show=True):
    """Interpreted and native runs must agree. want_native: require at least this many native entries."""
    prog, lib, err = build(src, work, name)
    if prog is None or lib is None:
        check(name, False, 'does not build: ' + err.strip()[:300])
        return None
    a, _ = run(host, prog)
    b, st = run(host, prog, lib, stats=True)
    ok = a == b
    detail = '' if ok else f'interpreted {a!r}\n      native {b!r}'
    if ok and want_native is not None and (st is None or st['entries'] < want_native):
        ok, detail = False, f'expected native entries >= {want_native}, got {st}'
    if ok and want_bails is not None and (st is None or st['bails'] != want_bails):
        ok, detail = False, f'expected {want_bails} bails, got {st}'
    if show or not ok:
        check(name, ok, detail)
    if os.environ.get('AXN_VERBOSE'):
        print('     ', a, st)
    return ok, a, st


TARGETED = [
    ('overflow-to-big', '''
fact(n:N) = n ? 0 -> 1 | m -> m * fact(m - 1)
main = >Out enc(Dec, fact(20)) ++ " " ++ enc(Dec, fact(21)) ++ " " ++ enc(Dec, fact(30))''', 1, None),
    ('fib-steps-and-cost', '''
fib(n:N) : N = n < 2 ? true -> n | false -> fib(n - 1) + fib(n - 2)
main = c = cost(() -> fib(18)); >Out enc(Json, [c.value, c.steps, fib(25)])''', 1, 0),
    ('euclid', '''
dm(a:I, b:I) = [a // b, a % b]
q(a:I, b:I) = a // b * 1000 + a % b
main = >Out enc(Json, [q(-7, 2), q(7, -2), q(-7, -2), q(7, 2), q(0, -3), q(-9223372036854775807 - 1, 3), q(-9223372036854775807 - 1, -1)])''', 1, None),
    ('shifts', '''
sh(a:I, k:N) = [shl(a, k), shr(a, k)]
s(a:I, k:N) = shl(a, k) - shr(a, k)
main = >Out enc(Json, [s(-5, 3), s(3, 61), s(3, 62), s(3, 70), s(-3, 70), s(0, 1000), s(-1, 63), s(1, 62), shr(-9, 100)])''', 1, None),
    ('bitwise', '''
b(x:I, y:I) = band(x, y) + bor(x, y) * 3 - xor(x, y)
low(x:N) = band(x, 0 - x)
main = >Out enc(Json, [b(12, 10), b(-12, 10), b(-1, -1), low(40), low(0), b(4611686018427387904, 4611686018427387904)])''', 1, None),
    ('bitlen', '''
bl(n:N) : N = bitlen(n)
lg(n:N) : N = n >= 1 ? true -> bitlen(n) - 1 | false -> 0
main = >Out enc(Json, [bl(0), bl(1), bl(255), bl(256), bl(9223372036854775807), bl(9223372036854775807 + 1), bl(shl(1, 300)), lg(1000)])''', 1, None),
    ('isqrt', '''
sq(n:N) : N = isqrt(n)
d(x:N, y:N) : N = isqrt(x * x + y * y)
main = >Out enc(Json, [sq(0), sq(1), sq(15), sq(16), sq(9223372036854775807), sq(9223372036854775807 + 1), sq(shl(1, 300)),
  d(3, 4), d(5, 12), d(3037000499, 3037000499)])''', 2, 1),
    ('powmod', '''
pm(b:I, e:N, m:I) = powmod(b, e, m)
q(b:I, e:N, m:N) : N = powmod(b, e, m + 1) + powmod(b, e + 1, m + 2) * 7
main = >Out enc(Json, [pm(3, 200, 1000000007), pm(-7, 13, 10), pm(5, 0, 1), pm(2, 100, -9223372036854775807 - 1),
  pm(9223372036854775807, 9223372036854775807, 9223372036854775783), pm(123456789012345678901, 5, 1000), q(-3, 5, 6),
  (pm(3, 5, 0) ? !Div0 -> -1 | v -> v)])''', 2, None),
    ('booleans', '''
mult3(n:N) : B = n % 3 == 0
pick(b:B, x:N) : N = b ? true -> x | false -> x + 1
both(a:B, b:B) : B = a and not b
useb(n:N) : N = pick(mult3(n), n) + (both(mult3(n), n > 5) ? true -> 100 | false -> 0)
main = >Out enc(Json, [useb(3), useb(9), useb(10), useb(0)])''', 1, None),
    ('mutual-recursion', '''
ev(n:N) = n ? 0 -> true | m -> od(m - 1)
od(n:N) = n ? 0 -> false | m -> ev(m - 1)
main = >Out enc(BoolText, ev(51)) ++ enc(BoolText, od(51))''', 1, None),
    ('gcd', '''
gcd(a:N, b:N) : N = b ? 0 -> a | c -> gcd(c, a % c)
main = >Out enc(Json, [gcd(1071, 462), gcd(0, 5), gcd(9223372036854775807, 3), gcd(123456789012345678901234567890, 987654321)])''', 1, None),
    ('need-failure', '''
chk(n:N) = need n < 100 !Range; n * 2
main = >Out enc(Dec, chk(5)) ++ " "; >Out enc(Dec, chk(500))''', 1, 1),
    ('div0-failure', '''
d(a:I, b:I) = a // b + 1
main = >Out enc(Dec, d(7, 2)) ++ " "; >Out enc(Dec, d(1, 0))''', 1, 1),
    ('user-failure-caught', '''
f(n:N) = need n % 2 == 0 !Odd; n // 2
g(n:N) = f(n) ? !Odd -> 1000 + n | v -> v
main = >Out enc(Json, [g(4), g(7), g(10), g(13)])''', None, None),
    ('failure-match', '''
f(n:I) = 100 // n
main = >Out enc(Json, [(f(x) ? !Div0 -> -1 | v -> v) | x <- -3..3])''', 1, None),
    ('step-budget-exact', '''
fib(n:N) : N = n < 2 ? true -> n | false -> fib(n - 1) + fib(n - 2)
main = s = cost(() -> fib(16)).steps;
  need s >= 1 !Range;
  less = s - 1;
  >Out enc(Dec, s) ++ " ";
  >Out enc(Dec, budget({steps: s}, () -> fib(16))) ++ " ";
  >Out enc(Dec, budget({steps: less}, () -> fib(16)))''', 1, None),
    ('step-budget-caught', '''
fib(n:N) : N = n < 2 ? true -> n | false -> fib(n - 1) + fib(n - 2)
try(k:N) = budget({steps: k}, () -> fib(15)) ? !Budget -> 0 - 1 | v -> v
main = >Out enc(Json, [try(k) | k <- 1970..1976])''', None, None),
    # a step budget that runs out in native code fails there (!Budget), without a rerun: no bails, and
    # the function stays native for the next budget
    ('step-budget-out-no-rerun', '''
walk(n:N, k:N) : N = until(x -> x.k == 0, x -> {k: x.k - 1, a: (x.a * 7 + x.k) % 1000003}, {k: k, a: n}, k + 1).a
rec(n:N, k:N) : N = k == 0 ? true -> n | false -> rec((n * 7 + k) % 1000003, k - 1)
inner(n:N, s:N) : I = budget({steps: s}, () -> walk(n, 300)) ? !Budget -> 0 - 1 | v -> v
outer(n:N, s:N, t:N) : I = budget({steps: t}, () -> inner(n, s) + inner(n + 1, s)) ? !Budget -> 0 - 2 | v -> v
r1(s:N) : I = budget({steps: s}, () -> rec(3, 500)) ? !Budget -> 0 - 1 | v -> v
main = >Out enc(Json, [[inner(5, s) | s <- 895..910], [outer(5, s, t) | s <- [300, 905, 2000], t <- [1000, 1810, 1815, 1830, 5000]],
  [r1(s) | s <- 495..510], [cost(() -> r1(s)).steps | s <- 495..510]])''', 2, 0),
    ('time-budget', '''
fib(n:N) : N = n < 2 ? true -> n | false -> fib(n - 1) + fib(n - 2)
main = >Out enc(Dec, budget({ms: 1000000}, () -> fib(15)))''', None, None),
    ('depth-limit', '''
deep(n:N) : N = n == 0 ? true -> 0 | false -> 1 + deep(n - 1)
main = >Out enc(Dec, deep(100)) ++ " "; >Out enc(Dec, deep(30000))''', 1, None),
    ('until-record-state', '''
walk(n:N) =
  s = until(s -> s.x < n, s -> {x: even(s.x) ? true -> s.x // 2 | false -> 3 * s.x + 1, k: s.k + 1}, {x: n, k: 0}, 1000);
  s.k
main = >Out enc(Json, [walk(n) | n <- 2..60])''', 1, 0),
    ('fold-range', '''
sumsq(n:N) = fold(0, 1..n, (a, i) -> a + i * i)
stepped(n:N) = fold(0, 3..n by 7, (a, i) -> a * 3 + i)
main = >Out enc(Json, [sumsq(100), sumsq(0), stepped(50), stepped(200), stepped(2)])''', 1, None),
    ('fold-record-acc', '''
stats(n:N) = fold({lo: n, hi: 0, odd: 0}, 1..n, (s, i) -> {lo: i < s.lo ? true -> i | false -> s.lo, hi: i > s.hi ? true -> i | false -> s.hi, odd: s.odd + (even(i) ? true -> 0 | false -> 1)})
f(n:N) = (s = stats(n); s.lo * 1000000 + s.hi * 1000 + s.odd)
main = >Out enc(Json, [f(n) | n <- 0..20])''', 1, 0),
    ('nested-records', '''
g(n:I) = (r = {a: {b: n, c: n * 2}, d: n + 1}; r.a.b + r.a.c * r.d)
main = >Out enc(Json, [g(x) | x <- -5..5])''', 1, 0),
    ('function-value-argument', '''
twice(f, x:N) = f(f(x))
h(n:N) = twice(y -> y * 3 + n, n)
main = >Out enc(Json, [h(n) | n <- 0..10])''', 1, None),
    ('range-sum-overflows', '''
big(k:N) = fold(0, 9223372036854775800..(9223372036854775800 + k), (a, i) -> a + i)
main = >Out enc(Json, [big(0), big(3)])''', 1, None),
    ('range-too-long', '''
n(k:N) = len(0..shl(1, k))
main = >Out enc(Json, n(10)) ++ " "; >Out enc(Json, n(29))''', 1, None),
    ('masked-shift', '''
m(mask:N, x:I, k:N) = band(mask, shl(x, k))
t(x:I) = [m(255, x, k) | k <- [0, 1, 7, 8, 62, 63, 64, 70, 200]] ++ [m(9223372036854775807, x, k) | k <- [0, 1, 62, 63, 64]]
main = >Out enc(Json, [t(1), t(0 - 1), t(12345), t(0 - 9223372036854775807 - 1), t(9223372036854775807)])''', 1, None),
    ('relation-sub', '''
d(a:N, b:N) = (need b <= a !Range; a - b)
e(a:I, b:I) = (need b < a !Range; a - b)
main = >Out enc(Json, [d(9223372036854775807, 0), d(5, 5), e(9223372036854775807, 0 - 9223372036854775807 - 1), e(1, 0 - 9223372036854775807), e(0, 0 - 1), d(3, 4) ? !Range -> 0 - 1 | v -> v])''', 1, None),
    ('entry-guard', '''
inner(x:I) = x - 1 + x
outer(n:N) = inner(n) + inner(n + 1)
main = >Out enc(Json, [outer(5), inner(0 - 9223372036854775807 - 1), inner(9223372036854775807), inner(0 - 3), outer(4611686018427387904)])''', 1, None),
    ('cost-of-allocating', '''
walk(n:N) =
  s = until(s -> s.x < n, s -> {x: even(s.x) ? true -> s.x // 2 | false -> 3 * s.x + 1, k: s.k + 1}, {x: n, k: 0}, 1000);
  s.k
main = c = cost(() -> walk(27)); >Out enc(Json, [c.value, c.steps, c.cells, walk(97)])''', 1, 0),
    ('cells-budget', '''
walk(n:N) =
  s = until(s -> s.x < n, s -> {x: even(s.x) ? true -> s.x // 2 | false -> 3 * s.x + 1, k: s.k + 1}, {x: n, k: 0}, 1000);
  s.k
try(c:N) = budget({cells: c}, () -> walk(27)) ? !Budget -> 0 - 1 | v -> v
main = >Out enc(Json, [try(c) | c <- 0..12])''', None, None),
    ('until-bound-failure', '''
spin(n:N) = until(x -> x == 0, x -> x + 1, n, 50)
main = >Out enc(Json, (spin(1) ? !Bound -> "bound" | v -> enc(Json, v)))''', 1, None),
    # Sequence arguments (loop-free functions only): borrowed byte, int64, bit, range and generic tables.
    ('seq-arg-layouts', '''
pick(xs:Seq[I], i:N) : I = xs[i] * 2 + len(xs)
main =
  b = [3, 200, 7];
  w = [5, 0 - 9, 123456789012];
  r = 10..40 by 3;
  z = scatter([0 | i <- 0..99], [1], (t, x) -> 0..99 by 7, (v, x) -> 1);
  g = [x * x | x <- [123456789012345678901, 2]];
  >Out enc(Json, [pick(b, 1), pick(w, 1), pick(w, 2), pick(r, 4), pick(z, 14), pick(z, 15), pick(g, 1), pick(g, 0)])''', 1, None),
    ('seq-arg-oob', '''
at(xs:Seq[I], i:N) : I = xs[i]
main = >Out enc(Json, [(at([1, 2, 3], k) ? !Oob -> 0 - 1 | v -> v) | k <- 0..4])''', 1, None),
    ('seq-arg-unused-param-and-range-result', '''
main =
  ps = [3, 5, 7, 11];
  o = [9, 12, 24, 60];
  t = scatter([0 | i <- 0..99], 0..3, (t, q) -> (p = ps[q]; need p >= 1 !Range; o[q]..99 by p), (v, q) -> 1);
  >Out enc(Json, [sum(t), t[9], t[10], t[60], len(t)])''', 1, None),
    ('seq-arg-cells-observed', '''
main =
  ps = [3, 5];
  f = () -> scatter([0 | i <- 0..50], 0..1, (t, q) -> (p = ps[q]; need p >= 1 !Range; 0..50 by p), (v, q) -> 1);
  c = cost(f);
  >Out enc(Json, [c.steps, c.cells, sum(c.value)])''', None, None),
    ('loops-until', '''
collatz(n:N) = until(x -> x == 1, x -> even(x) ? true -> x // 2 | false -> 3 * x + 1, n, 1000)
main = >Out enc(Json, [collatz(27), collatz(97)])''', None, None),
    # Sequences built in native code (stack sequences): literals, xs ++ ys in place, len, indexing.
    ('stack-seq-walk', '''
seen(path:Seq[I], p:I) : B = until(i -> i >= len(path) or path[i] == p, i -> i + 1, 0, len(path) + 1) < len(path)
saw(path:Seq[I], p:I, k:N) : N =
  k == 0 ? true -> 1
  | false -> fold(0, 0 .. 3, (s, d) -> (
      q = d == 0 ? true -> p + 1 | false -> (d == 1 ? true -> p - 1 | false -> (d == 2 ? true -> p + 1000 | false -> p - 1000));
      s + (seen(path, q) ? true -> 0 | false -> saw(path ++ [q], q, k - 1))))
walk(b:Seq[N], k:N) : N =
  k == 0 ? true -> fold(0, 0 .. len(b) - 1, (s, i) -> s + b[i] * (i + 1))
  | false -> walk(b ++ [k], k - 1) + walk(b ++ [k * 2, 1], k - 1)
go(k:N) : N = saw([0], 0, k) * 1000000 + walk([], k) + walk([5, 6], k)
main = >Out enc(Json, [go(1), go(6), go(9)])''', 1, 0),
    ('stack-seq-outgrow', '''
deep(b:Seq[N], k:N) : N =
  k == 0 ? true -> fold(0, 0 .. len(b) - 1, (s, i) -> s + b[i] * (i % 7 + 1))
  | false -> (k % 9 == 0 ? true -> deep(b ++ [k], k - 1) + deep(b ++ [k + 1, k + 2, k + 3], k - 1)
              | false -> deep(b ++ [k], k - 1))
go(k:N) : N = deep([1, 2, 3], k)
main = >Out enc(Json, [go(20), go(70)])''', 1, 0),
    ('stack-seq-overwritten-bails', '''
fork(k:N) : N =
  b = [1, 2, 3];
  x = b ++ [k];
  y = b ++ [k + 1];
  x[3] + y[3] + len(x ++ y)
side(k:N) : N =
  b = [k, k + 1];
  x = b ++ [7];
  x[2] + len(b ++ b) + (b ++ x)[4]
main = >Out enc(Json, [fork(10), side(3)])''', 2, 2),
    ('stack-seq-oob', '''
at(k:N, i:N) : N = ([k, k + 1] ++ [k + 2])[i]
main = >Out enc(Json, [(at(5, i) ? !Oob -> 0 - 1 | v -> v) | i <- 0..4])''', 1, None),
    ('stack-seq-cost-and-budget', '''
walk(b:Seq[N], k:N) : N =
  k == 0 ? true -> fold(0, 0 .. len(b) - 1, (s, i) -> s + b[i] * (i + 1))
  | false -> walk(b ++ [k], k - 1) + walk(b ++ [k * 2, 1], k - 1)
go(k:N) : N = walk([], k)
try(n:N) : I = budget({steps: n}, () -> go(8)) ? !Budget -> 0 - 1 | v -> v
main = c = cost(() -> go(7));
  s = cost(() -> go(8)).steps;
  need s >= 1 !Range;
  >Out enc(Json, [c.value, c.steps, c.cells, s, try(s), try(s - 1), try(s // 2)])''', None, None),
    # native tables: a comprehension filled at once, a scatter over ranges with its two ends checked,
    # bits for a 0/1 table, and a sum counted a word at a time; steps and budgets exactly as interpreted
    ('tables-sieve-steps-and-budget', '''
odd(n:N) : N =
  n < 2 ? true -> 0 | false -> (
    need n>0 !Range;
    k = (n-1)//2;
    r = isqrt(n);
    need r>0 !Range;
    t = scatter([1 | i<-0..k],1..(r-1)//2,
      (t,i) -> (
        need i>=1 !Range;
        p = 2*i+1;
        t[i as N] == 1 ?
          true -> (p*p-1)//2..k by p | false -> []),
      (v,i) -> 0);
    sum(t))
try(s:N) : I = budget({steps: s}, () -> odd(3000)) ? !Budget -> 0 - 1 | v -> v
main = c = cost(() -> odd(3000)).steps;
  need c >= 3 !Range;
  >Out enc(Json, [odd(n) | n <- [0, 1, 2, 3, 4, 10, 100, 1000, 10007]]); >Out enc(Json, [c]); >Out enc(Json, [try(s) | s <- 1..(c + 3) by 97]); >Out enc(Json, [try(s) | s <- (c - 3)..(c + 1)])''', 1, None),
    # byte and int64 tables, values that leave a byte (rerun), a shared table (copied, not written in
    # place), and an index past the end (!Oob, caught)
    ('tables-widths-sharing-oob', '''
marks(n:N, v:N) : N =
  t = scatter([3 | i <- 0..n], 1..n, (t, i) -> 0..n by i, (old, i) -> old + v);
  sum(t)
neg(n:N) : I =
  t = scatter([0 - 2 | i <- 0..n], 2..n, (t, i) -> i..n by i, (old, i) -> old - i);
  sum(t)
shared(n:N) : N =
  t = [1 | i <- 0..n];
  u = scatter(t, 2..n, (t, i) -> i*2..n by i, (old, i) -> 0);
  sum(t) * 1000 + sum(u)
oob(n:N) : I = (t = scatter([1 | i <- 0..n], 2..3, (t, i) -> 0..(n + i) by i, (old, i) -> 0); sum(t)) ? !Oob -> 0 - 1 | v -> v
main = >Out enc(Json, [marks(10, 1), marks(10, 30), marks(40, 7), neg(30), shared(50), oob(20)])''', 1, None),
    # tables that leave a function: in a fold's record state, returned, captured by a closure; two
    # fields or a closure holding the same table keep it from being written in place; tables and stack
    # sequences freed where they die; arithmetic on constants beyond int64 folded exactly (-2^63)
    ('tables-escape-free-fold', '''
mk(n:N) : Seq[N] = [i * i | i <- 0..n]
step(s, g) = (t = scatter([0 | i <- 0..9], 0..len(s.o) - 1, (t, q) -> [(s.o[q as N] + g) % 10], (v, q) -> v + 1);
  {c: s.c + sum(t), o: [x + 1 | x <- s.o]})
walk(n:N) : N = (r = fold({c: 0, o: mk(n)}, 0..n, step); r.c * 1000 + sum(r.o))
twice(n:N) : N = (t = mk(n); r = {a: t, b: t}; u = scatter(r.a, 0..n, (t, i) -> [i], (v, i) -> 7); sum(r.b) * 1000 + sum(u))
keep(n:N) : N = (t = mk(n); f = i -> t[i as N]; u = scatter(t, 0..n, (t, i) -> [i], (v, i) -> 0); f(n) * 1000 + sum(u))
pick(n:N) : N = sum([p | q <- 0..n, p <- [q * 2], p >= 3])
low(b:N) : I = b == 63 ? true -> 0 - shl(1, 63) | false -> shl(1, b)
big(k:N) : I = (shl(1, 64) - shl(1, 63)) - shl(1, 62) + k
over(k:N) : I = shl(1, 63) + k - k
main = >Out enc(Json, [walk(5), walk(20), twice(6), keep(6), pick(10), low(63), low(5), big(3), over(1) ? !_ -> 0 | v -> v - 1])''', 1, None),
]


# Parallel sums: folds over a range whose step is acc + t(x). Run with AXIOM_PAR_WARM=0 so every such
# fold goes parallel at once, and compared with the interpreter like everything else.
PARALLEL = [
    ('par-sum', '''
spin(i:N) = until(x -> x.k == 0, x -> {k: x.k - 1, s: x.s + band(x.k, i)}, {k: 500 + i % 7, s: 0}, 1000).s
a(n:N) = fold(0, 0..n, (s, i) -> s + spin(i))
b(n:N) = fold(5, 3..n by 4, (acc, x) -> spin(x) * 2 + acc)
main = >Out enc(Json, [a(299), b(400)])''', True),
    ('par-sum-captures', '''
term(a:N, b:N, i:N) = until(x -> x.k == 0, x -> {k: x.k - 1, s: x.s + a * x.k + b}, {k: i % 50, s: 0}, 100).s
tot(a:N, b:N) = fold(0, 0..199, (s, i) -> s + term(a, b, i))
main = >Out enc(Json, [tot(3, 4), tot(0, 0), tot(1000, 1)])''', True),
    ('par-sum-failure', '''
term(i:N) = (need i != 137 or i == 137 and false !Range; until(x -> x == 0, x -> x - 1, i, 1000))
tot(n:N) = fold(0, 0..n, (s, i) -> s + term(i))
main = >Out enc(Json, [tot(100), tot(300) ? !Range -> 0 - 1 | v -> v])''', True),
    ('par-sum-overflow', '''
big(i:N) : N = shl(1, 61) + i
tot(n:N) : N = fold(0, 0..n, (s, i) -> s + big(i))
main = >Out enc(Json, [tot(2), tot(3), tot(40)])''', True),
    ('par-sum-step-budget', '''
spin(i:N) = until(x -> x == 0, x -> x - 1, 100 + i, 1000)
tot(n:N) = fold(0, 0..n, (s, i) -> s + (spin(i) + i))
try(b:N) : I = budget({steps: b}, () -> tot(40)) ? !Budget -> 0 - 1 | v -> v
main = >Out enc(Json, [try(b) | b <- [100000, 14900, 14920, 14925, 14926, 14927, 14928, 14930, 15000, 10]])''', True),
] + [(f'par-sum-step-budget-{b}', f'''
spin(i:N) = until(x -> x == 0, x -> x - 1, 100 + i, 1000)
tot(n:N) = fold(0, 0..n, (s, i) -> s + (spin(i) + i))
try(b:N) : I = budget({{steps: b}}, () -> tot(40)) ? !Budget -> 0 - 1 | v -> v
main = >Out enc(Json, try({b}))''', True) for b in (14925, 14926)] + [
    ('par-sum-nested', '''
inner(i:N) : N = fold(0, 0..i % 30, (s, j) -> s + j * i)
outer(n:N) : N = fold(0, 0..n, (s, i) -> s + inner(i))
main = >Out enc(Json, [outer(50), outer(1)])''', True),
    # until loops whose step adds a term independent of the sum (the shape of a backtracking count)
    ('par-until-queens', '''
q(mask:N, cols:N, l:N, r:N, rows:N) : N =
  free = band(mask, 0 - 1 - bor(bor(cols, l), r));
  rows == 1 ? true -> (free == 0 ? true -> 0 | false -> 1)
  | false -> (need rows > 1 !Range;
    s = until(x -> x.free == 0,
      x -> (b = band(x.free, 0 - x.free);
        {free: band(x.free, x.free - 1), total: x.total + q(mask, bor(cols, b), band(mask, shl(bor(l, b), 1)), shr(bor(r, b), 1), rows - 1)}),
      {free: free, total: 0}, rows);
    s.total)
queens(n:N) : N = (t = shl(1, n); need t >= 1 !Range; need n >= 1 !Range; q(t - 1, 0, 0, 0, n))
main = >Out enc(Json, [queens(n) | n <- 1..9])''', True),
    ('par-until-failure', '''
term(i:N) = (need i != 37 !Range; until(x -> x == 0, x -> x - 1, i, 1000))
walk(n:N) = until(x -> x.k == n, x -> {k: x.k + 1, s: x.s + term(x.k)}, {k: 0, s: 0}, n + 1).s
main = >Out enc(Json, [walk(30), walk(60) ? !Range -> 0 - 1 | v -> v])''', True),
    ('par-until-overflow', '''
big(i:N) : N = shl(1, 61) + i
walk(n:N) = until(x -> x.k == n, x -> {k: x.k + 1, s: x.s + big(x.k)}, {k: 0, s: 0}, n + 1).s
main = >Out enc(Json, [walk(2), walk(3), walk(40)])''', True),
    ('par-until-step-budget', '''
spin(i:N) = until(x -> x == 0, x -> x - 1, 50 + i, 1000)
walk(n:N) = until(x -> x.k == n, x -> {k: x.k + 1, s: x.s + spin(x.k) + x.k}, {k: 0, s: 0}, n + 1).s
try(b:N) : I = budget({steps: b}, () -> walk(40)) ? !Budget -> 0 - 1 | v -> v
main = c = cost(() -> walk(40)).steps;
  need c >= 2 !Range;
  >Out enc(Json, [c, try(c), try(c - 1), try(c - 2), try(c // 2), try(10), try(100000)])''', True),
    ('par-until-limit', '''
term(i:N) = until(x -> x == 0, x -> x - 1, i, 1000)
walk(n:N, lim:N) = until(x -> x.k == n, x -> {k: x.k + 1, s: x.s + term(x.k)}, {k: 0, s: 0}, lim).s
main = >Out enc(Json, [walk(20, 21), walk(20, 20) ? !Bound -> 0 - 1 | v -> v])''', True),
    ('par-until-not-a-sum', '''
term(i:N) = until(x -> x == 0, x -> x - 1, i, 1000)
walk(n:N) = until(x -> x.k >= n, x -> {k: x.k + 1 + x.s % 2, s: x.s + term(x.k)}, {k: 0, s: 0}, n + 1).s
main = >Out enc(Json, walk(50))''', False),
    ('par-not-a-sum', '''
tot(n:N) : N = fold(1, 1..n, (s, i) -> s * 2 % 1000003 + i)
main = >Out enc(Json, tot(500))''', False),
]


def run_parallel(host, work):
    env = dict(os.environ, AXIOM_PAR_WARM='0', AXIOM_THREADS='4', AXIOM_PAR_STATS='1')
    for name, src, want_par in PARALLEL:
        prog, lib, err = build(src.strip(), work, name)
        if lib is None:
            check(name, False, 'does not build: ' + err.strip()[:300])
            continue
        a = subprocess.run([host, str(prog)], capture_output=True, timeout=TIMEOUT)
        b = subprocess.run([host, '--native', str(lib), str(prog)], capture_output=True, timeout=TIMEOUT, env=env)
        err_b = b''.join(l for l in b.stderr.splitlines(keepends=True) if not l.startswith(b'{"par"'))
        ran_par = b'{"par"' in b.stderr
        ok = (a.returncode, a.stdout, a.stderr) == (b.returncode, b.stdout, err_b) and ran_par == want_par
        check(name, ok, f'interpreted {(a.returncode, a.stdout, a.stderr)!r}\n      native {(b.returncode, b.stdout, b.stderr)!r}'
              f'  parallel ran: {ran_par}')


def gen_expr(rng, depth, nparams, callables):
    """nparams: a count (variables p0..) or a list of variable names."""
    names = nparams if isinstance(nparams, list) else [f'p{i}' for i in range(nparams)]
    if depth <= 0 or rng.random() < 0.2:
        r = rng.random()
        if r < 0.45:
            return rng.choice(names)
        if r < 0.75:
            return str(rng.choice([0, 1, 2, 3, 7, 100, -1, -5, 255, 65536]))
        v = rng.choice([1 << 31, 1 << 32, (1 << 62) - 1, 1 << 62, (1 << 63) - 1, 1 << 63, 3 << 61])
        return str(v) if rng.random() < 0.6 else f'(0 - {v})'
    sub = lambda: gen_expr(rng, depth - 1, nparams, callables)
    r = rng.random()
    if r < 0.40:
        op = rng.choice(['+', '-', '*', '//', '%'])
        return f'({sub()} {op} {sub()})'
    if r < 0.55:
        return f'{rng.choice(["band", "bor", "xor"])}({sub()}, {sub()})'
    if r < 0.65:
        return f'{rng.choice(["shl", "shr"])}({sub()}, {rng.choice([0, 1, 5, 31, 61, 62, 63, 64, 70])})'
    if r < 0.82:
        c = f'{sub()} {rng.choice(["<", "<=", "==", "!=", ">", ">="])} {sub()}'
        return f'({c} ? true -> {sub()} | false -> {sub()})'
    if r < 0.90 and callables:
        name, k = rng.choice(callables)
        return f'{name}(' + ', '.join(sub() for _ in range(k)) + ')'
    if r < 0.95:
        return f'(need {sub()} >= {sub()} !Range; {sub()})'
    return f'(0 - {sub()})'


def gen_program(rng):
    defs, callables = [], []
    for k in range(rng.randrange(2, 6)):
        n = rng.randrange(1, 4)
        params = ', '.join(f'p{i}:I' for i in range(n))
        r = rng.random()
        if r < 0.6 or not callables:
            body = gen_expr(rng, 4, n, callables)
        elif r < 0.8:      # a fold over a range: closure, range, loop
            lo = f'p0 % 5 - {rng.randrange(3)}'
            hi = f'p0 % 5 + {rng.randrange(1, 30)}'
            step = rng.choice(['', ' by 3'])
            lam = gen_expr(rng, 3, ['acc', 'i'] + [f'p{j}' for j in range(n)], callables)
            body = f'fold({gen_expr(rng, 2, n, [])}, ({lo})..({hi}){step}, (acc, i) -> {lam})'
        else:              # until with a record state
            upd = gen_expr(rng, 3, ['s.a', 's.k'] + [f'p{j}' for j in range(n)], callables)
            body = (f'(st = until(s -> s.k >= 12 or s.a > 1000000, s -> {{a: {upd}, k: s.k + 1}}, '
                    f'{{a: {gen_expr(rng, 1, n, [])}, k: 0}}, 13); st.a + st.k)')
        defs.append(f'f{k}({params}) = {body}')
        callables.append((f'f{k}', n))
    vals = [0, 1, -1, 2, 7, -13, 1000, 1 << 40, -(1 << 40), (1 << 62), (1 << 63) - 1, -(1 << 63)]
    calls = []
    for _ in range(12):
        name, n = rng.choice(callables)
        args = ', '.join(str(rng.choice(vals)) if rng.random() < 0.8 else str(rng.randrange(-50, 50)) for _ in range(n))
        calls.append(f'({name}({args}) ? !_ -> "fail" | v -> enc(Json, v))')
    main = 'main = >Out ' + ' ++ " " ++ '.join(calls)
    return '\n'.join(defs + [main])


def challenge_programs():
    """Each challenge solver with a small harness of its own functions."""
    exprs = {
        'euler-14': ['e14table(300)', 'e14best(1000)'],
        'euler-72': ['e72phi(200)', '[e72count(n) | n <- 0..50]'],
        'euler-78': ['e78table(1000, 300)'],
        'euler-301': ['[e301count(n) | n <- 0..300]', '[e301lose(n) | n <- 0..300]', 'e301(30)', 'e301brute(70000)'],
        'euler-60': ['e60solve(4, 1000)', '[n | n <- 0..3000, e60prime(n)]', 'e60tdsolve(3, 300)',
                     '[e60prime(n) | n <- [2147483647, 3215031751, 25326001, 1000000007, 2152302898745]]'],
        'euler-99': ['e99best([{i: 0, b: 2, e: 12}, {i: 1, b: 3, e: 7}, {i: 2, b: 4, e: 6}, {i: 3, b: 632382, e: 518061}, {i: 4, b: 519432, e: 525806}])',
                     'e99log(999999, 64)', 'e99cmp({i: 0, b: 2, e: 6}, {i: 1, b: 4, e: 3})'],
        'euler-83': ['e83min(e83grid(e83rows("131,673,234\\n201,96,342\\n630,803,746\\n")))'],
        'euler-639': None, 'euler-684': None, 'euler-59': None,   # 59 reads files; 639/684 have own drivers
    }
    out = []
    for d in sorted((ROOT / 'challenges').iterdir()):
        src = d / 'solver.axc'
        if not src.exists() or exprs.get(d.name) is None:
            continue
        calls = ' ++ "\\n" ++ '.join(f'enc(Json, {e})' for e in exprs[d.name])
        out.append((d.name, src.read_text(encoding='utf-8') + '\nmain = >Out ' + calls))
    return out


NQUEENS = '''
nqrow(m:N,full:N,cols:N,left:N,right:N,rows:N) : N =
  rows == 0 ? true -> 1 | false -> (
    need m > 0 !Range;
    free = band(full,0-1-bor(bor(cols,left),right));
    nqchoices(m-1,full,cols,left,right,rows,free))
nqchoices(m:N,full:N,cols:N,left:N,right:N,rows:N,free:N) : N =
  free == 0 ? true -> 0 | false -> (
    need m > 0 !Range;
    need rows > 0 !Range;
    b = band(free,0-free);
    nqrow(m-1,full,bor(cols,b),band(full,shl(bor(left,b),1)),shr(bor(right,b),1),rows-1)
      + nqchoices(m-1,full,cols,left,right,rows,band(free,free-1)))
nqueens(n:N) : N =
  t = shl(1,n);
  need t >= 1 !Range;
  full = t - 1;
  m = n*n+n+1;
  h = shl(1, n // 2);
  need h >= 1 !Range;
  s = nqchoices(m,full,0,0,0,n,h - 1);
  n % 2 == 1 ? true -> 2*s + nqchoices(m,full,0,0,0,n,h) | false -> 2*s
'''

NQUEENS_UNTIL = '''
nqstep(full:N,cols:N,left:N,right:N,rows:N) : N =
  rows == 0 ? true -> 1 | false -> (
    need rows > 0 !Range;
    free = band(full,0-1-bor(bor(cols,left),right));
    s = until(x -> x.free == 0,
      x -> (b = band(x.free,0-x.free);
        {free: band(x.free,x.free-1),
         total: x.total + nqstep(full,bor(cols,b),band(full,shl(bor(left,b),1)),shr(bor(right,b),1),rows-1)}),
      {free: free, total: 0}, rows);
    s.total)
nqu(n:N) : N =
  t = shl(1,n);
  need t >= 1 !Range;
  nqstep(t - 1, 0, 0, 0, n)
'''


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = str(Path(argv[1]).resolve())
    nfuzz = int(argv[argv.index('--fuzz') + 1]) if '--fuzz' in argv else 60
    seed = int(argv[argv.index('--seed') + 1]) if '--seed' in argv else 20261201
    with tempfile.TemporaryDirectory(prefix='axiom-native-') as tmp:
        work = Path(tmp)
        for name, src, want, bails in TARGETED:
            differential(host, src.strip(), work, name, want, bails)

        run_parallel(host, work)

        # N-Queens: the known counts, natively, with no bail
        known = {1: 1, 4: 2, 5: 10, 6: 4, 8: 92, 10: 724, 11: 2680}
        src = NQUEENS + '\nmain = >Out enc(Json, [' + ', '.join(f'nqueens({n})' for n in known) + '])'
        res = differential(host, src, work, 'nqueens-differential', 1, 0)
        if res and res[0]:
            check('nqueens-counts', json.loads(res[1][1]) == list(known.values()), res[1][1])

        # the same, written with until and a record state (no closure or record is allocated natively)
        src = NQUEENS_UNTIL + '\nmain = >Out enc(Json, [' + ', '.join(f'nqu({n})' for n in known) + '])'
        res = differential(host, src, work, 'nqueens-until-differential', 1, 0)
        if res and res[0]:
            check('nqueens-until-counts', json.loads(res[1][1]) == list(known.values()), res[1][1])

        # a library from other bytes is refused
        p1, lib1, _ = build('f(n:N) = n + 1\nmain = >Out enc(Dec, f(1))', work, 'mm1')
        p2, _, _ = build('f(n:N) = n + 2\nmain = >Out enc(Dec, f(1))', work, 'mm2')
        r, _ = run(host, p2, lib1)
        check('mismatch-refused', r[0] != 0 and b'F_NATIVE_MISMATCH' in r[2] and r[1] == b'', repr(r))

        rng = random.Random(seed)
        bad, entries, bails = 0, 0, 0
        for i in range(nfuzz):
            src = gen_program(rng)
            res = differential(host, src, work, f'fuzz-{seed}-{i}', show=False)
            if not res or not res[0]:
                bad += 1
                print('--- program:\n' + src)
            elif res[2]:
                entries += res[2]['entries']; bails += res[2]['bails']
        check(f'fuzz {nfuzz} random integer programs (seed {seed}; {entries} native entries, {bails} bails)',
              bad == 0 and (entries > 0 or nfuzz == 0), f'{bad} differ')

        cases = json.loads((ROOT / 'conformance' / 'cases.json').read_text(encoding='utf-8'))['cases']
        ran = same = 0
        for case in cases:
            if case['expect']['status'] == 'compile_error':
                continue
            res = differential(host, case['source'], work, 'conf-' + case['id'], show=False)
            ran += 1
            same += bool(res and res[0])
        check(f'conformance: {same}/{ran} runnable cases identical with --native', same == ran)

        for name, src in challenge_programs():
            differential(host, src, work, 'challenge-' + name)
    print(f"{'ALL PASS' if not failures else f'{len(failures)} FAILED: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
