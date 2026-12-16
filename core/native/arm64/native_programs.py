"""Program generators and fixed sources shared by native differential tests.

Moved from compiler/tests/test_native.py when the C-generating accelerator it tested (axnative) was
removed under native-only execution (#168). core/native/arm64/test_bytecode_native.py uses these.
"""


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
