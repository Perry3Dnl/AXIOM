"""compiler/axfacts.py: the shared facts both native backends read (kinds, exact intervals, table widths,
liveness, call graph). Checks a few facts that must hold on known programs, and that the JSON dump runs.

Usage: python3 compiler/tests/test_axfacts.py [path/to/axiom-host]   (the host is not needed)
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'compiler'))
import axfacts  # noqa: E402

failures = []


def check(name, ok, detail=''):
    print(('PASS ' if ok else 'FAIL ') + name + ('' if ok else ': ' + detail))
    if not ok:
        failures.append(name)


def compile_src(src, work, name):
    axc, out = work / f'{name}.axc', work / f'{name}.axiom'
    axc.write_text(src)
    subprocess.run([sys.executable, str(ROOT / 'compiler' / 'axc.py'), str(axc), '-o', str(out)], check=True,
                   capture_output=True)
    return out.read_bytes()


SIEVE = '''
odd(n:N) : N =
  n < 2 ? true -> 0 | false -> (
    need n>0 !Range;
    k = (n-1)//2;
    r = isqrt(n);
    need r>0 !Range;
    t = scatter([1 | i<-0..k],1..(r-1)//2,
      (t,i) -> (need i>=1 !Range; p = 2*i+1; t[i as N] == 1 ? true -> (p*p-1)//2..k by p | false -> []),
      (v,i) -> 0);
    sum(t))
bytes(n:N) : N = sum(scatter([3 | i <- 0..n], 1..n, (t, i) -> 0..n by i, (old, i) -> 200))
wide(n:N) : N = sum(scatter([3 | i <- 0..n], 1..n, (t, i) -> 0..n by i, (old, i) -> old + 300))
main = >Out enc(Json, [odd(1000), bytes(10), wide(10)])
'''

COUNT = '''
steps(n:N) : N =
  need n >= 1 !Range;
  s = until(x -> x.i == n, x -> {i: x.i + 1, t: x.t + x.i}, {i: 0, t: 0}, n + 1);
  s.t
main = >Out enc(Dec, steps(10))
'''


def main():
    with tempfile.TemporaryDirectory() as d:
        data = compile_src(SIEVE.strip(), Path(d), 'sieve')
    fs = axfacts.facts(data)
    json.dumps(fs)
    check('facts are JSON', True)
    # The bytecode carries no function names: find each function by its facts.
    widths = {f['table_width'] for f in fs}
    for width in ('bit', 'u8', 'i64'):
        check(f'a table of width {width}', width in widths, repr(widths))
    odd = next((f for f in fs if f['table_width'] == 'bit'), None)
    # isqrt of an N below 2^63 is below 3037000500, and need r>0 makes it at least 1
    seen = odd and any(iv and iv[0] == [1, 3037000499] for st in odd['intervals_before'].values() for iv in st.values())
    check('sieve: isqrt interval [1, 3037000499] after need r>0', bool(seen))
    check('sieve: liveness present', bool(odd and odd['live_out']))
    check('sieve: calls its scatter step', bool(odd and odd['calls']))
    # Loop counters: the hidden step counter of until starts at 0, stops when it equals the step limit
    # (an equality exit) and grows by 1, so it never passes the limit and its + 1 cannot overflow.
    # The limit n + 1 itself stays checked (n may be the largest N).
    with tempfile.TemporaryDirectory() as d:
        data = compile_src(COUNT.strip(), Path(d), 'count')
    funcs, consts, _ = axfacts.decode(data)
    native = axfacts.Analysis(funcs, consts).run()
    axfacts.Ranges(native, consts).run()
    f = max(native, key=lambda g: len(g.ins))
    adds = [k for k, (at, e, a) in enumerate(f.ins) if e['name'] == 'ADD']
    eq = [k for k, (at, e, a) in enumerate(f.ins) if e['name'] == 'EQ']
    counter = [k for k in adds if eq and k > eq[-1]]
    check('loop counter: step counter + 1 proven', bool(counter) and all(k in f.safe for k in counter),
          f'adds {adds} safe {sorted(f.safe)}')
    check('loop counter: the limit n + 1 checked', adds and adds[0] not in f.safe, f'adds {adds}')
    print('ALL PASS' if not failures else f'{len(failures)} FAILED: ' + ', '.join(failures))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
