"""Module system tests (manual §14). Cheap and local: no display, no network, a few seconds.
Usage: python3 run_module_tests.py [path/to/axiom-host]
Without a host, only the compile-time checks run; with one, the example program also runs.
Each case writes small source files into a fresh temporary directory and compiles them with axc."""
import subprocess, sys, os, tempfile
here = os.path.dirname(os.path.abspath(__file__))
axc = os.path.join(here, '..', 'axc.py'); lib = os.path.join(here, '..', 'modules', 'axiom')
host = sys.argv[1] if len(sys.argv) > 1 else None
results = []

def check(name, cond, detail=''):
    results.append(cond); print(f"{name}: {'PASS' if cond else 'FAIL'}{'' if cond else '  ' + detail}")

def compile_(main, out=None, extra=()):
    out = out or os.path.join(tempfile.mkdtemp(), 'p.axiom')
    r = subprocess.run([sys.executable, '-I', axc, main, '-o', out, *extra], capture_output=True, text=True)
    return r, out

def interface(path):
    r = subprocess.run([sys.executable, '-I', axc, '--interface', path], capture_output=True, text=True)
    return r

def tree(files):
    """Write {relative path: source} into a fresh directory; return its path."""
    d = tempfile.mkdtemp()
    for rel, src in files.items():
        p = os.path.join(d, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f: f.write(src)
    return d

def expect_error(name, files, main, *fragments):
    d = tree(files)
    r, _ = compile_(os.path.join(d, main))
    ok = r.returncode == 1 and all(f in r.stderr for f in fragments)
    check(name, ok, f"exit {r.returncode}: {r.stderr.strip() or r.stdout.strip()}")

# ---------------------------------------------------------------- the example program
r, out = compile_(os.path.join(here, 'modules', 'report.axc'))
check('example compiles', r.returncode == 0, r.stderr)
if host and r.returncode == 0:
    got = subprocess.run([host, out], capture_output=True, text=True).stdout
    exp = open(os.path.join(here, 'modules', 'report.expected'), encoding='utf-8').read()
    check('example output', got == exp, repr(got))
else:
    print('example output: SKIPPED (no host given)')
for m in ('text.axc', 'stats.axc'):
    r = interface(os.path.join(lib, m))
    check(f'interface of axiom/{m} checks', r.returncode == 0 and r.stdout.startswith('module identity '), r.stderr)

# ---------------------------------------------------------------- signatures
M = 'main = >Out "ok"\n'
expect_error('duplicate function parameters rejected',
    {'p.axc':'f(x:I,x:I)=x\nmain=f(1,2)\n'},'p.axc','duplicate parameter name')
expect_error('duplicate lambda parameters rejected',
    {'p.axc':'main=fold(0,0..1,(x,x)->x)\n'},'p.axc','duplicate parameter name')
expect_error('local explicit effects checked',
    {'p.axc':'f() @File=native_ms()\nmain=f()\n'},'p.axc','effect(s) @Clock')
expect_error('local explicit failures checked',
    {'p.axc':'f(x:I) !Range=1//x\nmain=f(1)\n'},'p.axc','can fail with !Div0')
expect_error('clock effects cannot disappear at export',
    {'p.axc':'export f():I !Range=native_ms()\nmain=f()\n'},'p.axc','effect(s) @Clock')
expect_error('private definition cannot be imported',
    {'m.axc': 'export f(x:N) : N = g(x)\ng(x:N) = x + 1\n', 'p.axc': 'use "m.axc" (g)\n' + M},
    'p.axc', "does not export 'g'", 'private')
expect_error('exported parameter needs a domain',
    {'m.axc': 'export f(x) : N = 1\n', 'p.axc': 'use "m.axc" (f)\n' + M}, 'p.axc', 'declared domain for parameter(s) x')
expect_error('exported result needs a domain',
    {'m.axc': 'export f(x:N) = x\n', 'p.axc': 'use "m.axc" (f)\n' + M}, 'p.axc', 'declared result domain')
expect_error('undeclared failure rejected',
    {'m.axc': 'export f(x:N) : Q = 1 / x\n', 'p.axc': 'use "m.axc" (f)\nmain = >Out enc(Dec, f(2))\n'},
    'p.axc', 'can fail with !Div0')
expect_error('undeclared effect rejected',
    {'m.axc': 'export f(x:N) : Unit !Io = >Out "hi"\n', 'p.axc': 'use "m.axc" (f)\nmain = f(1)\n'},
    'p.axc', 'effect(s) >Out')
expect_error('declared result domain checked',
    {'p.axc': 'f(x:N) : N = x - 1\nmain = >Out enc(Dec, f(3))\n'}, 'p.axc', 'not within the declared N')
expect_error('error located in the module file',
    {'lib/m.axc': '\nexport f(x:N) : N = x +\n', 'p.axc': 'use "lib/m.axc" (f)\n' + M}, 'p.axc', 'm.axc: line 3')

# Locality: the caller sees the declared signature, not the body. The body cannot fail, but the
# signature declares !Range, so the caller must handle (or carry) !Range.
d = tree({'m.axc': 'export f(x:N) : I !Range = x\n',
          'p.axc': 'use "m.axc" (f)\nmain = f(1) ? v → >Out enc(Dec, v) | !Range → >Out "range"\n'})
r, _ = compile_(os.path.join(d, 'p.axc'))
check('caller sees declared failures (locality)', r.returncode == 0 and 'cannot produce it' in r.stderr, r.stderr)
d = tree({'m.axc': 'export f(x:N) : I = x\n',
          'p.axc': 'use "m.axc" (f)\nmain = need f(1) >= 0 !Neg; >Out "ok"\n'})
r, _ = compile_(os.path.join(d, 'p.axc'), extra=('--review',))
check('caller sees declared result domain, not the inferred N', r.returncode == 0 and '!Neg' in r.stdout, r.stdout + r.stderr)
d = tree({'m.axc': 'export h(xs:Seq[I]) : I !Empty = need len(xs) > 0 !Empty; xs[0]\n',
          'p.axc': 'use "m.axc" (h)\nmain = >Out enc(Dec, h([4, 5]))\n'})
r, _ = compile_(os.path.join(d, 'p.axc'), extra=('--review',))
check('precondition discharged at the call site', r.returncode == 0 and '!Empty' not in r.stdout, r.stdout + r.stderr)

# ---------------------------------------------------------------- names
expect_error('import clashes with a local definition',
    {'m.axc': 'export f(x:N) : N = x\n', 'p.axc': 'use "m.axc" (f)\nf(x:N) = x\n' + M}, 'p.axc', "both defined here and imported")
expect_error('two imports of the same name need as',
    {'a.axc': 'export f(x:N) : N = x\n', 'b.axc': 'export f(x:N) : N = x + 1\n',
     'p.axc': 'use "a.axc" (f)\nuse "b.axc" (f)\n' + M}, 'p.axc', "already imported", "'as'")
expect_error('local name may not hide an imported definition',
    {'m.axc': 'export f(x:N) : N = x\n', 'p.axc': 'use "m.axc" (f)\nmain = f = 3; >Out enc(Dec, f)\n'}, 'p.axc', "hides the definition 'f'")
expect_error('builtin names cannot be imported unchanged',
    {'m.axc': 'export sum(x:N) : N = x\n', 'p.axc': 'use "m.axc" (sum)\n' + M}, 'p.axc', 'built-in capability')
d = tree({'a.axc': 'helper(x:N) = x + 1\nexport fa(x:N) : N = helper(x)\n',
          'b.axc': 'helper(x:N) = x * 10\nexport fb(x:N) : N = helper(x)\n',
          'p.axc': 'use "a.axc" (fa)\nuse "b.axc" (fb, fb as fb2)\nmain = >Out enc(Dec, fa(1)) ++ " " ++ enc(Dec, fb(1)) ++ " " ++ enc(Dec, fb2(2))\n'})
r, out = compile_(os.path.join(d, 'p.axc'))
ok = r.returncode == 0
if ok and host: ok = subprocess.run([host, out], capture_output=True, text=True).stdout == '2 10 20'
check('private names of different modules do not collide; as renames', ok, r.stderr)
d = tree({'m.axc': 'export Pt = {x:I, y:I}\nexport mk(a:I) : Pt = {x: a, y: -a}\n',
          'p.axc': 'use "m.axc" (mk, Pt as Point)\nshow(p:Point) = >Out enc(Dec, p.x + p.y)\nmain = show(mk(3))\n'})
r, _ = compile_(os.path.join(d, 'p.axc'))
check('exported type alias imported under another name', r.returncode == 0, r.stderr)

# ---------------------------------------------------------------- graph and identity
expect_error('cycle rejected',
    {'a.axc': 'use "b.axc" (g)\nexport f(x:N) : N = g(x)\n', 'b.axc': 'use "a.axc" (f)\nexport g(x:N) : N = x\n',
     'p.axc': 'use "a.axc" (f)\n' + M}, 'p.axc', 'cycle')
expect_error('missing module file', {'p.axc': 'use "nope.axc" (f)\n' + M}, 'p.axc', 'module file not found')

def ident(path): return interface(path).stdout.split('\n')[0].split()[-1]
base = 'export f(x:N) : N = x + 1   # one\n'
d = tree({'a/m.axc': base, 'b/m.axc': '# a comment\n\nexport  f( x : N ) : N =\n   x+1\n', 'c/m.axc': 'export f(x:N) : N = x + 2\n',
          'u1/m.axc': 'use "../a/m.axc" (f)\nexport g(x:N) : N = f(x)\n', 'u2/m.axc': 'use "../c/m.axc" (f)\nexport g(x:N) : N = f(x)\n',
          'u3/m.axc': 'use "../b/m.axc" (f)\nexport g(x:N) : N = f(x)\n'})
ia, ib, ic = (ident(os.path.join(d, k, 'm.axc')) for k in 'abc')
check('identity ignores layout, comments and location', ia == ib and len(ia) == 64, f"{ia} {ib}")
check('identity changes with a definition', ia != ic)
u1, u2, u3 = (ident(os.path.join(d, k, 'm.axc')) for k in ('u1', 'u2', 'u3'))
check('identity covers dependencies by their identity, not their path', u1 != u2 and u1 == u3, f"{u1} {u2} {u3}")
d2 = tree({'m.axc': base, 'p.axc': f'use "m.axc" "{ia[:16]}" (f)\n' + M, 'q.axc': 'use "m.axc" "0123456789ab" (f)\n' + M})
r, _ = compile_(os.path.join(d2, 'p.axc'))
check('pinned identity accepted when it matches', r.returncode == 0, r.stderr)
r, _ = compile_(os.path.join(d2, 'q.axc'))
check('pinned identity rejected when it differs', r.returncode == 1 and 'pinned' in r.stderr, r.stderr)
d3 = tree({'x/m.axc': base, 'y/m.axc': base,
           'p.axc': 'use "x/m.axc" (f)\nuse "y/m.axc" (f as f2)\nmain = >Out enc(Dec, f(1) + f2(1))\n',
           'q.axc': 'use "x/m.axc" (f)\nmain = >Out enc(Dec, f(1) + f(1))\n'})
rp, op = compile_(os.path.join(d3, 'p.axc')); rq, oq = compile_(os.path.join(d3, 'q.axc'))
check('same content at two paths is one module', rp.returncode == rq.returncode == 0 and open(op, 'rb').read() == open(oq, 'rb').read(), rp.stderr + rq.stderr)

print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
