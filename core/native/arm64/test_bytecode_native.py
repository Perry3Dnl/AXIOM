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
import re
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
from native_programs import gen_expr, NQUEENS, NQUEENS_UNTIL  # noqa: E402

NQ = (ROOT / 'benchmarks' / 'nqueens' / 'nqueens.axc').read_text(encoding='utf-8')
BIG = (1 << 63) - 1

# (name, source without main, expression, expected native exit or None for "as the interpreter")
TARGETED = [
    ('table-fill-grow', 'f(n:N) : I = (need n>=1 !Range; t=[i*3-7 | i<-0..n-1]; t[n-1]+len(t))', 'f(300)', 0),
    ('table-scatter', 'f(n:N) : I = (need n>=1 !Range; t=scatter([0 | i<-0..n-1],0..n-1,(t,i)->[i],(v,i)->i*3-7); sum(t))', 'f(100)', 0),
    ('table-alias', 'f(n:N) : I = (need n>=2 !Range; t=[i+1 | i<-0..n-1]; u=scatter(t,0..n-1,(t,i)->[i],(v,i)->v+10); t[0]*1000+u[0]*10+t[n-1])', 'f(20)', 0),
    ('table-return-borrow', 'make(n:N) : Seq[I] = [i*3-7 | i<-0..n]\nget(t:Seq[I],i:N) : I = t[i]\nf(n:N) : I = (t=make(n); get(t,n)+len(t))', 'f(40)', 0),
    ('table-borrow-range', 'mk(n:N) : Seq[I] = [k*k | k <- 0..n-1]\nf(n:N) : I = (t=mk(n); fold(0, 0..n-1, (a,k) -> a*7+t[k] % 1003))', 'f(100)', 3),
    ('main-record', 'f(n:N) = {a: n+1, b: n*2, c: n>3}', 'f(5).b', None),
    ('isqrt-max', 'f(n:N) : N = isqrt(n)', 'f(9223372036854775807)', 0),
    ('isqrt-square-edge', 'f(n:N) : N = isqrt(n)', 'f(9223372030926249000)', 0),
    ('isqrt-sum', 'f(n:N) : N = fold(0, 0..n, (a,k) -> a + isqrt(k*k+k) + isqrt(k*k))', 'f(3000)', 0),
    ('fold-big-constant', 'f(b:N) : I = b == 63 ? true -> 0 - shl(1,63) | false -> shl(1,b)', 'f(63)', 0),
    # lowering.table_compact: a loop carrying one table while making garbage
    ('compact-fold-new-table', 'step(o:Seq[I], g:I) : Seq[I] = (t = [o[i as N]*g+1 | i <- 0..len(o)-1]; [t[i as N] % 1000 + i | i <- 0..len(o)-1])\nf1(n:N) : I = (r = fold([i+1 | i <- 0..4], 0..n, (o,g) -> step(o, g)); r[4] - r[0])', 'f1(3000)', 0),
    ('compact-append-garbage', 'f2(n:N) : I = (r = fold([0], 1..n, (o,g) -> (junk = [g, g+1, g+2]; o ++ [junk[1]])); len(r) * 1000 + r[(len(r)-1) as N])', 'f2(5000)', 0),
    ('compact-scatter-garbage', 'f3(n:N) : I = (t = scatter([0 | i <- 0..99], 0..n, (t,j) -> (junk = [j, j+1]; [junk[1] % 100]), (v,j) -> v+1); sum(t))', 'f3(20000)', 0),
    # lowering.prove_bounds: proven indexes lose their check, the rest keep it
    ('bounds-loop', 'f(n:N) : I = (t = [k*k | k <- 0..n]; fold(0, 0..n, (a,k) -> a + t[k]))', 'f(500)', 0),
    ('bounds-off-by-one', 'f(n:N) : I = (t = [k | k <- 0..n]; fold(0, 0..n+1, (a,k) -> a + t[k]))', 'f(10)', 1),
    ('bounds-other-table', 'f(n:N) : I = (t = [k | k <- 0..n]; u = [k | k <- 0..2]; fold(0, 0..n, (a,k) -> a + t[k] + u[k]))', 'f(10)', 1),
    ('bounds-after-push', 'f(n:N) : I = (t = [k | k <- 0..n]; u = scatter(t, 0..2, (t,j) -> [j], (v,j) -> v+1); fold(0, 0..n+1, (a,k) -> a + u[k]))', 'f(10)', 1),
    ('table-oob', 'f(n:N) : I = (t=[i | i<-0..n]; t[n+1])', 'f(8)', 1),
    ('nqmirror', NQ, 'nqmirror(9)', None),
    ('nqmirror-1', NQ, 'nqmirror(1)', None),
    ('nqmirror-0', NQ, 'nqmirror(0)', None),
    ('nqueens-recursive', NQUEENS, 'nqueens(8)', None),
    ('nqueens-until', NQUEENS_UNTIL, 'nqu(7)', None),
    # a recursive call's first steps copied into the caller, the callee resumed at its loop with many
    # live values (more than eight: some on the stack)
    ('resume-wide', '''w(a:I, b:I, c:I, d:I, e:I, f:I, g:I, h:I, n:I) : I =
  n <= 0 ? true -> a - b + c * d - e + f - g + h | false -> (
    s = until(x -> x.i == 3, x -> {i: x.i + 1, t: x.t + w(a + x.i, b, c - 1, d, e + 2, f, g, h - x.t % 7, n - 1)},
      {i: 0, t: 0}, 10);
    s.t + a * 3 - h)''', 'w(1, 2, 3, 4, 5, 6, 7, 8, 5)', 0),
    ('resume-fail', '''v(n:N, k:I) : I =
  n == 0 ? true -> (need k < 3 !Range; k) | false -> (
    s = until(x -> x.i == 2, x -> {i: x.i + 1, t: x.t + v(n - 1, k + 1)}, {i: 0, t: 0}, 5);
    s.t)''', 'v(4, 0)', 1),
    # recursion invariants in global words: re-entered with other values through another function
    ('invariant-reenter', '''r(a:I, n:N) : I =
  n == 0 ? true -> a | false -> (
    s = until(x -> x.i == 2, x -> {i: x.i + 1, t: x.t + r(a, n - 1) * 3 + q(a, n - 1)}, {i: 0, t: 0}, 5);
    s.t - a)
q(a:I, n:N) : I = n == 0 ? true -> 1 | false -> r(a + 7, n - 1)''', 'r(5, 6)', 0),
    # the recursion as a loop with pushed levels: deep (100000 levels) and correct
    ('levels-deep', '''d(n:N) : N =
  n == 0 ? true -> 1 | false -> (
    s = until(x -> x.i == 1, x -> {i: x.i + 1, t: x.t + d(n - 1) + n % 3}, {i: 0, t: 0}, 3);
    s.t)''', 'd(100000)', 0),
    ('add-edge', 'f(a:I, b:I) : I = a + b', f'f({BIG - 1}, 1)', None),
    # loop counters: x <= b at the start and the exit x == b prove x + 1 fits; without that it stays checked
    ('counter-to-max', 'f(a:I, b:I) : I = (need a <= b !Range; until(x -> x == b, x -> x + 1, a, 100))',
     f'f({BIG - 3}, {BIG})', 0),
    ('counter-unproven', 'f(a:I, b:I) : I = until(x -> x == b, x -> x + 1, a, 100)', f'f({BIG - 3}, {BIG})', 0),
    ('counter-above', 'f(a:I, b:I) : I = until(x -> x == b, x -> x + 1, a, 100)', f'f({BIG - 1}, 5)', 3),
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
    ('nqsym', NQ, 'nqsym(9)', None),
    ('nqsym-small', NQ, 'nqsym(5)', None),
    ('range-fold', 'f(n:I) : I = fold(0, 1..n, (acc, i) -> acc + i * i)', 'f(100)', None),
    ('range-step', 'f(a:I, b:I) : I = fold(0, a..b by 7, (acc, i) -> acc * 3 + i)', 'f(0 - 20, 30)', None),
    ('range-empty', 'f(a:I, b:I) : I = fold(5, a..b, (acc, i) -> acc + i)', 'f(10, 3)', None),
    ('range-index', 'f(a:I, i:N) : I = (a..(a + 100) by 3)[i]', 'f(0 - 7, 20)', None),
    ('range-oob', 'f(a:I, i:N) : I = (a..(a + 100) by 3)[i]', 'f(0 - 7, 40)', 1),
    ('seq-build', 'g(xs:Seq[I], k:N) : I = k == 0 ? true -> xs[0] * 1000 + len(xs) | false -> g(xs ++ [k * k], k - 1)\n'
                  'f(n:N) : I = g([7], n)', 'f(30)', None),
    ('seq-siblings', 'h(xs:Seq[I]) : I = fold(0, 0..(len(xs) - 1), (acc, i) -> acc * 10 + xs[i])\n'
                     'f(a:I) : I = (xs = [a, 2]; ys = xs ++ [3]; zs = xs ++ [4, 5]; h(ys) * 100000 + h(zs) + h(xs ++ ys))', 'f(1)', None),
    ('seq-cat2', 'f(a:I) : I = (xs = [a, 2]; ys = [3, a]; zs = ys ++ xs; ws = xs ++ ys; zs[0] * 1000 + ws[3] * 10 + len(zs ++ ws))', 'f(9)', None),
    # levels of a recursion that make sequences: one arena mark per level, lists kept across a level
    ('levels-arena', '''w(board:Seq[N], n:N) : N =
  n == 0 ? true -> board[0] + 2 * board[(len(board) - 1) as N] + len(board)
  | false -> (
    s = until(x -> x.i == 3,
      x -> (ys = [x.i, n]; zs = board ++ [n * 3 + x.i]; r = w(zs, n - 1);
            {i: x.i + 1, t: x.t + r + ys[0] + ys[1] + zs[(len(zs) - 1) as N]}), {i: 0, t: 0}, 4);
    s.t)
f(a:N) : N = w([a], 6)''', 'f(1)', None),
    # the list handed to the recursion does not end at the arena's top (another list was made after
    # it): it is copied there once, and the appends of every level then work in place
    ('levels-arena-tip', '''w(board:Seq[N], n:N) : N =
  n == 0 ? true -> board[0] + 2 * board[(len(board) - 1) as N] + len(board)
  | false -> (
    s = until(x -> x.i == 3,
      x -> (zs = board ++ [n * 3 + x.i]; r = w(zs, n - 1);
            {i: x.i + 1, t: x.t + r + zs[(len(zs) - 1) as N]}), {i: 0, t: 0}, 4);
    s.t)
f(a:N) : N = (xs = [a, a + 1]; ys = [a + 2, a + 3, a + 4]; w(xs, 5) + ys[2] + xs[1])''', 'f(1)', None),
    # the step counter of until counts down from its limit (the limit is N)
    ('fuel-short', 'f(a:N) : I = until(x -> x > 5, x -> x + 1, 0, a)', 'f(3)', None),
    ('fuel-enough', 'f(a:N) : I = until(x -> x > 5, x -> x + 1, 0, a)', 'f(7)', None),
    # ... also in the levels of a recursion: each level's count starts from its own limit
    ('fuel-levels', '''g(mask:N, free0:N, rows:N) : N =
  rows == 1 ? true -> (free0 == 0 ? true -> 0 | false -> 1)
  | false -> (
    need rows > 1 !Range;
    s = until(x -> x.free == 0,
      x -> {free: band(x.free, x.free - 1), total: x.total + g(mask, mask, rows - 1)},
      {free: free0, total: 0}, rows);
    s.total)
h(a:N) : N = g(a, a, 4) + g(3, 3, 3)''', 'h(3)', None),
    ('fuel-levels-short', '''g(mask:N, free0:N, rows:N) : N =
  rows == 1 ? true -> (free0 == 0 ? true -> 0 | false -> 1)
  | false -> (
    need rows > 1 !Range;
    s = until(x -> x.free == 0,
      x -> {free: band(x.free, x.free - 1), total: x.total + g(mask, mask, rows - 1)},
      {free: free0, total: 0}, rows);
    s.total)
h(a:N) : N = g(a, a, 4) + g(3, 3, 3)''', 'h(7)', 1),
    ('seq-oob', 'f(a:I) : I = (xs = [a, 2]; xs[2])', 'f(1)', 1),
    # [] is one list type: an empty list that a fold grows into a built list compiles natively
    ('empty-meets-built', 'build(n:N) : Seq[N] = fold([], 0 .. n - 1, (xs, i) -> xs ++ [band(i * 7, 1023)])\n'
                          'total(xs:Seq[N]) : N = fold(0, 0 .. len(xs) - 1, (s, i) -> s + xs[i])\n'
                          'f(n:N) : N = (xs = build(n); fold(0, 0 .. 3, (s, r) -> s + total(xs)) + len(build(0)))', 'f(5000)', 0),
    ('empty-returned', 'g(n:N) : Seq[I] = n == 0 ? true -> [] | false -> g(n - 1) ++ [n * 3]\n'
                       'f(n:N) : I = (xs = g(n); len(xs) * 1000 + (len(xs) > 0 ? true -> xs[len(xs) - 1] | false -> 7))', 'f(40)', None),
    ('empty-returned-0', 'g(n:N) : Seq[I] = n == 0 ? true -> [] | false -> g(n - 1) ++ [n * 3]\n'
                         'f(n:N) : I = (xs = g(n); len(xs) * 1000 + (len(xs) > 0 ? true -> xs[len(xs) - 1] | false -> 7))', 'f(0)', None),
    # items of 0 .. len(xs) - 1 index xs with no check; lo > 0 and an empty list too
    ('range-index-lo', 'f(n:N) : I = (xs = [k * k - 50 | k <- 0..n]; a = fold(0, 0 .. len(xs) - 1, (s, i) -> s + xs[i]);\n'
                    '  b = fold(0, 2 .. len(xs) - 1, (s, i) -> s * 3 + xs[i] % 1000); a * 7 + b)', 'f(30)', 0),
    ('range-index-short', 'f(n:N) : I = (xs = [k | k <- 0..n]; fold(0, 3 .. len(xs) - 1, (s, i) -> s + xs[i]))', 'f(1)', 0),
    # a function main calls takes main's values too, though native callers pass it only small ones
    ('entry-range', 'g(a:I) : I = a * 2 + 1\nf(n:N) : I = fold(0, 0 .. n, (s, i) -> s + g(i % 3))', 'g(1099511627776)', 0),
    # a sum kept below a mask stays in range across the loop and the calls: its multiply needs no check
    ('mask-loop', 'sq(x:N) : N = x * x\nmix(a:N, b:N) : N = band(a * 31 + b, 1048575)\nrun(n:N) : N = fold(0, 0 .. n - 1, (s, i) -> mix(s, sq(i)))', 'run(5000)', 0),
    ('logic-imm', 'f(n:I) : I = band(n, 255) + bor(n, 4096) + xor(n, -8) + band(n, 6148914691236517205) + bor(n, -1024) + band(n, 12345)', 'f(-987654321)', 0),
    # a base case tested before the frame: each comparison, each side, a literal or a parameter
    ('early-exit-fib', 'fib(n:N) : N = n < 2 ? true -> n | false -> fib(n - 1) + fib(n - 2)', 'fib(20)', 0),
    ('early-exit-eq', 'g(n:N, a:I) : I = n == 0 ? true -> a | false -> g(n - 1, a * 3 % 1000003 - 5)', 'g(300, -7)', None),
    ('early-exit-le', 'g(n:N) : I = n <= 3 ? true -> 41 | false -> g(n - 2) + 1', 'g(25)', None),
    ('early-exit-le-at', 'g(n:N) : I = n <= 3 ? true -> 41 | false -> g(n - 2) + 1', 'g(3)', None),
    ('early-exit-else', 'g(n:N, m:I) : I = n > 4 ? true -> g(n - 1, m + 3) * 2 % 1000 | false -> m', 'g(20, -9)', None),
    ('early-exit-not', 'g(n:N, m:I) : I = not (n < 4) ? true -> g(n - 1, m + n) | false -> m', 'g(20, 3)', None),
    ('early-exit-big', 'g(n:N) : I = n < 3 ? true -> -9223372036854775807 | false -> g(n - 1)', 'g(30)', None),
    ('early-exit-bool', 'g(n:N) : B = n == 0 ? true -> true | false -> (n == 1 ? true -> false | false -> g(n - 2))\n'
                        'f(n:N) : I = g(n) ? true -> 5 | false -> 9', 'f(31)', None),
    ('many-params', 'g(a:I,b:I,c:I,d:I,e:I,u:I,v:I,h:I,i:I,j:I,k:I) : I = a+2*b+3*c+4*d+5*e+6*u+7*v+8*h+9*i+10*j+11*k\n'
                    'f(x:I) : I = g(x,x+1,x+2,x+3,x+4,x+5,x+6,x+7,x+8,x+9,x+10)', 'f(1)', None),
]


# Programs reading their integers from input: (name, source, main, input, expected native exit)
READ3 = ('main = (n = dec(Dec, @In.line); w = dec(Dec, @In.line);\n'
         '  >Out enc(Dec, f(n as N, w)))')
INPUTS = [
    ('in-plain', 'f(n:N, w:I) : I = n*w-1', READ3, b'6\n-7\n', 0),
    ('in-zeros', 'f(n:N, w:I) : I = n*w-1', READ3, b'007\n-0\n', 0),
    ('in-no-newline', 'f(n:N, w:I) : I = n*w-1', READ3, b'5\n9', 0),
    ('in-min', 'f(n:N, w:I) : I = w+n', READ3, b'0\n-9223372036854775808\n', 0),
    ('in-negative-as-N', 'f(n:N, w:I) : I = n', READ3, b'-3\n1\n', 1),
    ('in-plus', 'f(n:N, w:I) : I = n', READ3, b'+3\n1\n', 1),           # !Parse
    ('in-minus-alone', 'f(n:N, w:I) : I = n', READ3, b'-\n1\n', 1),
    ('in-blank-line', 'f(n:N, w:I) : I = n', READ3, b'\n1\n', 1),
    ('in-space', 'f(n:N, w:I) : I = n', READ3, b'3 \n1\n', 1),
    ('in-big-then-junk', 'f(n:N, w:I) : I = n', READ3, b'99999999999999999999x\n1\n', 1),
    ('in-crlf', 'f(n:N, w:I) : I = n*w', READ3, b'3\r\n4\r\n', 0),
    ('in-cr-inside', 'f(n:N, w:I) : I = n*w', READ3, b'3\r5\n4\n', None),
    ('in-big', 'f(n:N, w:I) : I = n', READ3, b'9223372036854775808\n1\n', 3),
    ('in-empty', 'f(n:N, w:I) : I = n', READ3, b'5\n', 1),        # no second line: the failure !Empty
    ('in-table', 'f(n:N, w:I) : I = (t = [k*w | k <- 0..n]; t[n] + len(t))', READ3, b'50\n3\n', 0),
]


# main beyond literals and calls: checked arithmetic of call results, and text ++ (bytes made at run time)
TRIPLE = 'f(a:I) : I = a * 3'
MAINS = [
    ('main-sum-of-calls', TRIPLE, 'main = >Out enc(Dec, f(2) + f(5) - f(1) * f(4))', b'', 0),
    ('main-add-over', 'f(a:I) : I = a', f'main = >Out enc(Dec, f({BIG}) + f(1))', b'', 3),
    ('main-sub-over', 'f(a:I) : I = a', f'main = >Out enc(Dec, f(0 - {BIG}) - f(2))', b'', 3),
    ('main-mul-over', 'f(a:I) : I = a', 'main = >Out enc(Dec, f(4294967296) * f(4294967296))', b'', 3),
    ('main-mul-neg-edge', 'f(a:I) : I = a', 'main = >Out enc(Dec, f(0 - 4294967296) * f(2147483648))', b'', 0),
    ('main-neg-min', 'f(a:I) : I = a', f'main = >Out enc(Dec, 0 - f(0 - {BIG} - 1))', b'', 3),
    ('main-cat', TRIPLE, 'main = >Out enc(Dec, f(4)) ++ " and " ++ enc(Dec, f(0 - 2)) ++ "\n"', b'', 0),
    ('main-cat-reuse', TRIPLE, 'main = t = "ab" ++ enc(Dec, f(1)); >Out t ++ t ++ "\n"; >Out t', b'', 0),
    ('main-cat-empty', TRIPLE, 'main = >Out "" ++ "" ++ enc(Dec, f(0)) ++ ""', b'', 0),
    ('main-cat-utf8-nul', TRIPLE, 'main = >Out "\u00e9\u0000x" ++ enc(Dec, f(7)) ++ "\u2603"', b'', 0),
    ('main-cat-input', 'f(n:N, w:I) : I = n*w', 'main = a = @In.line; >Out "<" ++ a ++ ">" ++ a ++ "\n"', b'hello\n', 0),
    ('main-input-none', 'f(n:N, w:I) : I = n*w', 'main = a = @In.line; >Out a', b'', 1),
]


# exact rationals inside functions: a / b, + - * / < <= == with I operands, as I, enc(Dec); int64 parts, beyond -> 3
Q = 'h(a:I, b:I) : Q = a / b'
QSHOW = Q + '\nshow(q:Q) = >Out enc(Dec, q) ++ " "'
RATIONALS = [
    ('q-basic', QSHOW, 'main = show(h(3, 2)); show(h(0 - 6, 4)); show(h(6, 3)); show(h(3, 0 - 6)); show(h(0, 0 - 5))', b'', 0),
    ('q-arith', QSHOW, 'main = show(h(1, 3) + h(1, 6)); show(h(1, 3) - h(1, 2)); show(h(2, 3) * h(9, 4)); '
     'show(h(1, 2) / h(0 - 3, 4)); show(h(5, 2) + 1); show(3 - h(1, 2)); show(0 - h(7, 3))', b'', 0),
    ('q-compare', Q, 'main = >Out enc(BoolText, h(1, 2) < h(2, 3)) ++ enc(BoolText, h(2, 4) == h(1, 2)) ++ '
     'enc(BoolText, h(4, 2) == 2) ++ enc(BoolText, h(0 - 1, 2) <= h(0 - 2, 4)) ++ enc(BoolText, h(7, 2) > 3)', b'', 0),
    ('q-as-int', Q, 'main = >Out enc(Dec, (h(8, 2) as I) + 1)', b'', 0),
    ('q-as-int-fail', Q, 'main = >Out enc(Dec, h(7, 2) as I)', b'', 1),
    ('q-div-zero', Q, 'main = >Out enc(Dec, h(1, 0))', b'', 1),
    ('q-div-zero-q', Q, 'main = >Out enc(Dec, h(1, 2) / h(0, 3))', b'', 1),
    ('q-over', Q, f'main = >Out enc(Dec, h({BIG}, 3) * h({BIG}, 5))', b'', 3),
    ('q-big-cancel', Q, f'main = >Out enc(Dec, h({BIG}, 7) * h(7, {BIG}))', b'', 0),
    ('q-sum', 'h(k:I) : Q = 1 / k\nhsum(n:N) : Q = n == 0 ? true -> 0 / 1 | false -> h(n) + hsum(n - 1)',
     'main = >Out enc(Dec, hsum(10))', b'', 0),
]

# failure matching (e ? v -> ... | !F -> ...): a failure anywhere in e, however deep, lands at the match
SAFE = 'safe(a:I, b:I) : I = need b != 0 !Zero; a // b'
DEEP = SAFE + '\ndeep(n:N, b:I) : I = n == 0 ? true -> safe(100, b) | false -> 1 + deep(n - 1, b)'
FAILS = [
    ('try-basic', SAFE + '\npick(a:I, b:I) : I = safe(a, b) ? v -> v + 1 | !Zero -> 0 - 1',
     'main = >Out enc(Dec, pick(7, 2)) ++ " " ++ enc(Dec, pick(7, 0))', b'', 0),
    ('try-deep', DEEP + '\nf(n:N, b:I) : I = (k = n * 3; m = n + b; r = deep(n, b) ? v -> v | !Zero -> 0 - k - m; r * 2 + k)',
     'main = >Out enc(Dec, f(50, 4)) ++ " " ++ enc(Dec, f(50, 0)) ++ " " ++ enc(Dec, f(400, 0))', b'', 0),
    ('try-builtin', 'g(a:I, b:I) : I = a // b\nh(xs:Seq[I], i:N) : I = xs[i]\n'
     'f(a:I, b:I) : I = g(a, b) ? v -> v | !Div0 -> 0 - 1\nk(i:N) : I = h([1, 2, 3], i) ? v -> v | !Oob -> 0 - 2',
     'main = >Out enc(Dec, f(9, 3)) ++ enc(Dec, f(9, 0)) ++ enc(Dec, k(1)) ++ enc(Dec, k(5))', b'', 0),
    ('try-parse', 'p(t:Text) : I = dec(Dec, t) ? v -> v | !Parse -> 0 - 1',
     'main = >Out enc(Dec, p("42")) ++ " " ++ enc(Dec, p("4x")) ++ " " ++ enc(Dec, p(""))', b'', 0),
    ('try-line', 'r(u:I) : Text = @In.line ? l -> l | !Empty -> "none"',
     'main = >Out r(0) ++ "|" ++ r(0) ++ "|" ++ r(0)', b'one\ntwo\n', 0),
    ('try-reraise', SAFE + '\nneedpos(n:I) : I = need n > 0 !Neg; safe(10, n - 1)\n'
     'inner(n:I) : I = needpos(n) ? v -> v | !Neg -> 0 - 1\nouter(n:I) : I = inner(n) ? v -> v | !Zero -> 0 - 2',
     'main = >Out enc(Dec, outer(3)) ++ " " ++ enc(Dec, outer(0 - 3)) ++ " " ++ enc(Dec, outer(1))', b'', 0),
    ('try-uncaught', SAFE + '\nneedpos(n:I) : I = need n > 0 !Neg; safe(10, n - 1)\ninner(n:I) : I = needpos(n) ? v -> v | !Neg -> 0 - 1',
     'main = >Out enc(Dec, inner(5)); >Out enc(Dec, inner(1))', b'', 1),
    ('try-catch-all', SAFE + '\nf(a:I, b:I) : I = safe(a, b) ? v -> v | !_ -> 0',
     'main = >Out enc(Dec, f(8, 2) + f(8, 0))', b'', 0),
    ('try-loop', SAFE + '\nf(n:N) : I = fold(0, 0..n, (s, i) -> s + (safe(i * 7, i % 3) ? v -> v | !Zero -> 1000))',
     'main = >Out enc(Dec, f(3000))', b'', 0),
    ('try-lists', 'mk(n:N, bad:I) : Seq[I] = (t = [k * 2 | k <- 0..n]; need bad != n !Bad; t)\n'
     'f(m:N) : I = fold(0, 0..m, (s, i) -> s + (mk(500, i % 4) ? t -> len(t) + t[3] | !Bad -> 1))',
     'main = >Out enc(Dec, f(2000))', b'', 0),
    ('try-text', 'lab(n:I) : Text = need n >= 0 !Neg; "n=" ++ enc(Dec, n)\nshow(n:I) : Text = lab(n) ? t -> t | !Neg -> "negative"',
     'main = >Out show(5) ++ "," ++ show(0 - 5)', b'', 0),
    ('try-beyond', 'big(n:I) : I = n * n * n * n\nf(n:I) : I = big(n) ? v -> v | !_ -> 0',
     'main = >Out enc(Dec, f(10)); >Out enc(Dec, f(100000))', b'', 3),
]

# text inside functions: literals, enc(Dec), enc(BoolText), ++ and >Out, and main as an ordinary function
SHOW = 'show(n:I) = >Out enc(Dec, n) ++ "\\n"'
TEXTS = [
    ('text-show', SHOW, 'main = show(5); show(0 - 12); show(0)', b'', 0),
    ('text-enc-edges', SHOW, f'main = show({BIG}); show(0 - {BIG} - 1); show(1); show(0 - 1)', b'', 0),
    ('text-label', 'label(n:I) : Text = "n=" ++ enc(Dec, n * 2) ++ (n > 3 ? true -> " big" | false -> " small")',
     'main = >Out label(7) ++ "|" ++ label(1) ++ "\\n"', b'', 0),
    ('text-booltext', 'yes(n:I) : Text = enc(BoolText, n > 2)', 'main = >Out yes(3) ++ yes(1) ++ enc(BoolText, 1 == 2)', b'', 0),
    ('text-repeat', 'rep(s:Text, n:N) : Text = n == 0 ? true -> "" | false -> s ++ rep(s, n - 1)',
     'main = >Out rep("ab", 5) ++ "|" ++ rep("", 3) ++ "|" ++ rep("x", 0)', b'', 0),
    ('text-fold-chunks', 'digits(n:N) : Text = fold("", 0..n, (acc, i) -> acc ++ enc(Dec, i % 10))',
     'main = >Out digits(3000)', b'', 0),
    ('text-utf8-nul', 'wrap(s:Text) : Text = "\u00e9[" ++ s ++ "]\u2603"', 'main = >Out wrap("\u0000a") ++ wrap("")', b'', 0),
    ('text-out-in-loop', 'f(n:N) : N = fold(0, 0..n, (a, i) -> (>Out enc(Dec, i) ++ " "; a + i))',
     'main = >Out enc(Dec, f(12))', b'', 0),
    ('text-out-then-fail', 'g(n:I) = (>Out "before "; need n > 3 !Range; >Out "after")', 'main = g(5); g(1); >Out "never"', b'', 1),
    ('text-beyond-after-out', 'h(n:I) : I = n * n', f'main = >Out "x"; >Out enc(Dec, h({BIG}))', b'', 3),
    # ==, len (characters, not bytes) and dec of text; input in functions
    ('text-eq-len', 'same(a:Text, b:Text) : B = a == b\nsize(t:Text) : N = len(t)',
     'main = >Out enc(BoolText, same("ab", "a" ++ "b")) ++ enc(BoolText, same("ab", "ac")) ++ enc(BoolText, same("", ""))'
     ' ++ enc(BoolText, same("a", "ab")) ++ " " ++ enc(Dec, size("h\u00e9\u2603!")) ++ " " ++ enc(Dec, size(""))', b'', 0),
    ('text-dec-in-function', 'num(t:Text) : I = dec(Dec, t) * 2', 'main = >Out enc(Dec, num("-21") + num("007"))', b'', 0),
    ('text-dec-parse-fails', 'num(t:Text) : I = dec(Dec, t)', 'main = >Out enc(Dec, num("12a"))', b'', 1),
    ('text-dec-beyond', 'num(t:Text) : I = dec(Dec, t)', 'main = >Out enc(Dec, num("99999999999999999999"))', b'', 3),
    ('in-function-lines', 'ask(q:Text) : Text = (>Out q ++ "? "; @In.line)\ngreet(n:Text) : Text = "hi " ++ n',
     'main = a = ask("name"); b = ask("age"); >Out greet(a) ++ "/" ++ b ++ "/" ++ enc(Dec, len(a))', b'Per\xc3\xa9\n42\r\n', 0),
    ('in-long-line', 'twice(t:Text) : Text = t ++ t', 'main = >Out twice(@In.line)', b'x' * 5000 + b'\n', 0),
    ('in-too-long-line', 'twice(t:Text) : Text = t ++ t', 'main = >Out twice(@In.line)', b'x' * 70000 + b'\n', 3),
    ('in-not-utf8', 'twice(t:Text) : Text = t ++ t', 'main = >Out twice(@In.line)', b'a\xc3(\n', 1),
    ('in-overlong-utf8', 'twice(t:Text) : Text = t ++ t', 'main = >Out twice(@In.line)', b'\xc0\xaf\n', 1),
    ('in-surrogate-utf8', 'twice(t:Text) : Text = t ++ t', 'main = >Out twice(@In.line)', b'\xed\xa0\x80\n', 1),
    ('in-four-byte-utf8', 'twice(t:Text) : Text = t ++ t', 'main = >Out twice(@In.line) ++ enc(Dec, len(@In.line))',
     b'\xf0\x9f\x91\x8b\n\xf4\x8f\xbf\xbf\xf0\x90\x80\x80\n', 0),
    ('in-above-max-utf8', 'twice(t:Text) : Text = t ++ t', 'main = >Out twice(@In.line)', b'\xf4\x90\x80\x80\n', 1),
    ('in-sum-lines', 'total(k:N, acc:I) : I = k == 0 ? true -> acc | false -> total(k - 1, acc + dec(Dec, @In.line))',
     'main = >Out enc(Dec, total(4, 0))', b'1\n-2\n30\n400\n', 0),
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

    def memory_reuse(self):
        import resource
        src = ('mk(n:N, g:I) : I = (t = [k + g | k <- 0..n]; t[n] + len(t))\n'
               'f(m:N) : I = fold(0, 0..m, (a, g) -> a + mk(999, g) % 7)')
        before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        if not self.run('memory-reuse', src, 'f(99999)', 0):
            return False
        peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss     # KiB, the largest child so far
        if peak > max(before, 300 * 1024):
            return self.bad('memory-reuse', f'a child reached {peak // 1024} MiB: objects are not reused')
        return True

    def memory_report(self):
        """The measurement build's report (native_memory.py) agrees with itself and with the program:
        the free lists, walked at exit, hold exactly the bytes taken from chunks (every object was
        freed and nothing else was made), the answer matches the interpreter, and after a 4,000,000-
        item list is dropped its pages are given back (not resident at exit) while reused blocks still
        compute correctly."""
        import native_memory
        ok = True
        for name, src, check in (
                ('memory-report-churn', native_memory.WORKLOADS[1][2],
                 lambda r: r['live'] == 0 and r['free_bytes'] == r['carved'] and r['freed'] == r['fresh'] + r['reused']),
                ('memory-report-reclaim', native_memory.WORKLOADS[4][2],
                 lambda r: r['given_bytes'] >= 32 << 20 and r['resident'] < 8 << 20 and r['peak'] >= 32 << 20)):
            try:
                r = native_memory.measure(name, src, self.work, 1, self.host)
            except (RuntimeError, ValueError) as e:
                ok = self.bad(name, str(e))
                continue
            if not check(r):
                ok = self.bad(name, f'report {dict((k, v) for k, v in r.items() if k != "chunk_table")}')
        return ok

    def run(self, name, src, expr, want=None, reject_ok=False, main=None, stdin=b''):
        p = self.work / 'p.axc'
        p.write_text(src + '\n' + (main or f'main = >Out enc(Dec, {expr})') + '\n', encoding='utf-8')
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
        a = subprocess.run([self.host, str(prog)], capture_output=True, timeout=120, input=stdin)
        b = subprocess.run(self.q + [str(exe)], capture_output=True, timeout=120, input=stdin,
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
            if a.returncode == 0:
                # allowed (an intermediate or the result needs more than int64), listed for review
                self.count['beyond-interp-ok'] = self.count.get('beyond-interp-ok', 0) + 1
                v = a.stdout.strip()
                big = any(len(w) >= 19 for w in re.findall(r'\d+', src + expr))   # a literal near or past int64
                if v.lstrip(b'-').isdigit() and abs(int(v)) < 1 << 40 and not big and 'shl' not in src and '*' not in src:
                    self.bad(name, f'beyond on a program with small values: {expr} -> {v!r}')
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
        r = rng.random()
        if r < 0.55 or not callables:
            body = gen_expr(rng, 4, n, callables)
        elif r < 0.75:      # a fold over a range: closure, range, loop
            lo = f'p0 % 5 - {rng.randrange(3)}'
            hi = f'p0 % 5 + {rng.randrange(1, 30)}'
            step = rng.choice(['', ' by 3'])
            lam = gen_expr(rng, 3, ['acc', 'i'] + [f'p{j}' for j in range(n)], callables)
            body = f'fold({gen_expr(rng, 2, n, [])}, ({lo})..({hi}){step}, (acc, i) -> {lam})'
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
        # memory is given back: lists made and dropped in a loop reuse the same objects. 800 MB are made
        # in all; with every object freed at its last use the process stays small.
        if ch.memory_reuse():
            print('PASS memory-reuse')
        if ch.memory_report():
            print('PASS memory-report')
        # no fixed amount of memory: with 64 KiB chunks, live lists and tables take many new chunks
        keep = bytecode_native.ARENA_BYTES, bytecode_native.CHUNK_BYTES
        bytecode_native.ARENA_BYTES = bytecode_native.CHUNK_BYTES = 1 << 16
        try:
            for name, src, expr in (
                    ('memory-chunks-table', 'f(n:N) : I = (t = [k * 3 | k <- 0..n]; t[n] + t[n // 2] + len(t))', 'f(4000000)'),
                    ('memory-chunks-lists', 'g(n:N) : I = (xs = fold([0], 1..n, (o, k) -> o ++ [k]); ys = fold([1], 1..n, (o, k) -> o ++ [o[k - 1] + k]); xs[n] + ys[n] + len(xs))', 'g(30000)'),
                    ('memory-chunks-text', 'f(a:I) : I = a * 3', None),
                    ('memory-chunks-reuse', 'mk(n:N, g:I) : I = (t = [k + g | k <- 0..n]; t[n] + len(t))\nf(m:N) : I = fold(0, 0..m, (a, g) -> a + mk(9999, g) % 7)', 'f(3000)')):
                main_ = None
                if expr is None:                  # text ++ across many chunks (each one 64 KiB)
                    expr, main_ = '', 'main = t = enc(Dec, f(11111)); ' + ''.join(
                        f't{k} = t ++ t ++ t ++ t; t = t{k} ++ t{k}; ' for k in range(5)) + '>Out enc(Dec, f(2)) ++ t'
                if ch.run(name, src, expr, 0, main=main_):
                    print(f'PASS {name}')
        finally:
            bytecode_native.ARENA_BYTES, bytecode_native.CHUNK_BYTES = keep
        # given-back pages read 0 when an object is taken again: large lists made, dropped and made
        # again (each 300,000 items, above the reclaim threshold) still compute exactly
        if ch.run('memory-reclaim-reuse', 'mk(n:N, g:I) : I = (t = [k * g + 1 | k <- 0..n]; t[n] + t[n // 3] + len(t))\n'
                  'f(m:N) : I = fold(0, 0..m, (a, g) -> a + mk(300000 + g % 3, g) % 1000)', 'f(40)', 0):
            print('PASS memory-reclaim-reuse')
        for name, src, main_, stdin, want in INPUTS + MAINS + TEXTS + RATIONALS + FAILS:
            if ch.run(name, src, stdin.decode(errors='replace'), want, main=main_, stdin=stdin):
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
