"""AXIOM-C language tests: compile every example with axc and run it on the engine.
Usage: python3 run_tests.py path/to/axiom-host-x11
Screen test: start `Xvfb :77 -screen 0 64x48x24 -noreset` (-noreset keeps the painted pattern after
clients disconnect), run `DISPLAY=:77 ./paint`, then run this with DISPLAY=:77. Expected screen values
are computed independently from the paint.c pattern, not taken from program output."""
import subprocess, sys, os, collections, tempfile
here = os.path.dirname(os.path.abspath(__file__)); host = sys.argv[1]; axc = os.path.join(here, '..', 'axc.py')
work = tempfile.mkdtemp()
def build(name):
    out = os.path.join(work, name + '.axiom')
    subprocess.run([sys.executable, '-I', axc, os.path.join(here, name + '.axc'), '-o', out], check=True)
    return out
def run(p): return subprocess.run([host, p], capture_output=True, text=True)
ok = True
for name in ('step1', 'step2'):
    got = run(build(name)).stdout; exp = open(os.path.join(here, name + '.expected')).read()
    print(f"{name}: {'PASS' if got == exp else 'FAIL'}"); ok &= got == exp
r = run(build('deep'))
deep_ok = r.stdout.startswith('1000') and 'F_RESOURCE_LIMIT' in r.stdout + r.stderr
print(f"deep recursion ends cleanly: {'PASS' if deep_ok else 'FAIL'}"); ok &= deep_ok
p = build('rnd'); bad = 0; digits = collections.Counter()
for _ in range(100):
    pw, d = run(p).stdout.split('\n')[:2]
    bad += not (len(pw) == 32 and sum(c.isupper() for c in pw) >= 2 and sum(c.islower() for c in pw) >= 2
                and sum(c.isdigit() for c in pw) >= 2 and sum(c in "!@#$%^&*()-_=+" for c in pw) >= 2)
    digits.update(d)
n = sum(digits.values()); chi = sum((v - n / 10) ** 2 / (n / 10) for v in digits.values())
print(f"password rules: {'PASS' if bad == 0 else 'FAIL'} ({bad}/100 violations); digit chi-square {chi:.1f} ({'PASS' if chi < 27.9 else 'CHECK'})")
ok &= bad == 0
if os.environ.get('DISPLAY'):
    lines = run(build('step3')).stdout.split('\n')[2:6]
    exp = open(os.path.join(here, 'step3_screen.expected')).read().split('\n')[:4]
    print(f"screen (64x48 paint.c pattern): {'PASS' if lines == exp else 'FAIL'}"); ok &= lines == exp
else:
    print("screen: SKIPPED (no DISPLAY)")
sys.exit(0 if ok else 1)
