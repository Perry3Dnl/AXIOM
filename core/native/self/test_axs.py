"""axs (the AXIOM-written compiler, core/native/self/axs.axc) against the interpreter.

axs itself is AXIOM: compiler/axc.py turns it into engine bytecode once, and the engine (axiom-host)
runs it. For every test program, axs writes an AArch64 Linux executable, which runs natively on
ARM64 or under qemu-aarch64 elsewhere. The interpreter runs the same program as the reference. Rule:
- native exit 0: the interpreter succeeded with exactly the same output;
- native exit 1 (an AXIOM failure): the interpreter failed too, with the same output before it;
- native exit 3 (exact result beyond 64 bits, or the native stack): allowed, never a wrong number;
- axs refuses the program (a message with line:column): allowed only where the test says so.
Then the fixed point: the engine runs axs on its own source (axs1), axs1 compiles axs.axc (axs2), axs2
compiles it again (axs3); axs1, axs2 and axs3 must be the same bytes, and the native axs must write the
same executable as the engine-run axs for every test program.
WebAssembly: every program is also compiled to a .wasm module (axs writes it when the output path
ends in .wasm) and run by node with web/wasm/run.mjs, under the same rule; the native axs must write
the same module bytes. Programs using files or input lines must be refused for the web target.
UI apps: the lab app (and with --apps-full the particle water app) is compiled to WebAssembly and
driven step by step (web/wasm/drive.mjs) next to the ARM64 Android backend's build of the same app
in Unicorn (core/native/android/test_direct.py): after every step the frame bytes and the 32 state
slots must be equal. axs must refuse app calls for an ARM64 executable.
Usage: python3 core/native/self/test_axs.py [axiom-host] [--fuzz N] [--seed S] [--apps-full]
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


NODE = shutil.which('node')
WASM_RUN = ROOT / 'web' / 'wasm' / 'run.mjs'
# Targeted programs whose web outcome differs from the native one.
WEB_EXPECT = {}


def judge(code, out, r, expect):
    """The rule above, for a native or WebAssembly run against the interpreter's run r."""
    if code == 0:
        good = r.returncode == 0 and out == r.stdout
    elif code == 1:
        good = r.returncode != 0 and r.stdout.startswith(out)
    elif code == 3:
        good = r.stdout.startswith(out)
    else:
        good = False
    return good and (expect in (None, 'fuzz') or code == expect)


def axs(cmd, src, out, cwd=None):
    r = subprocess.run(cmd, input=f'{src}\n{out}\n', capture_output=True, text=True, timeout=600, cwd=cwd)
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
FEATURES = '''
P = {x:I, y:I}
T = {k:N, s:N, name:Text}
padd(a:P, b:P) = {x: a.x + b.x, y: a.y + b.y}
oddsq(xs:Seq[I]) = [v * v | v <- xs, v % 2 == 1]
tri(n:N) = fold(0, 1..n, (a, k) -> a + k)
lastv(xs:Seq[I]) = need len(xs) >= 1 !Empty; xs[len(xs) - 1]
mk(i:N) = {k: i, s: i * i, name: "n" ++ enc(Dec, i)}
cls(t:Text) = t ? "a" -> 1 | "bb" -> 2 | _ -> 3
'''

# Files that must not exist after a targeted program ran (natively and as WebAssembly), and files
# whose contents must be exactly these bytes.
ABSENT = {'file-nul-path': ['a'], 'file-failed-replace': ['..tmp'], 'file-replace': ['keep.txt.tmp'],
          'fs-manage': ['t'], 'fs-rename-replaces': ['r1'], 'fs-nul-path': ['t'], 'fs-make-no-parent': ['nope']}
KEPT = {'file-failed-replace': {'keep.txt': b'old'}, 'file-replace': {'keep.txt': b'new'},
        'fs-rename-replaces': {'r2': b'one'}, 'fs-remove-folder-as-file': {'dirt/a': b''},
        'fs-remove-full-folder': {'dirt/a': b''}, 'fs-remove-file-as-folder': {'dirt/a': b''},
        'bytes-copy': {'keep.txt': bytes([0, 1, 254])}}
SCRATCH = ['out.txt', 'keep.txt', 'a', 'raw.bin', 'r1', 'r2', 't']


# (name, main body, expected native outcome: 0 ok, 1 failure, 3 beyond, 'reject', or None = as the
# interpreter, stdin). Integers are 63-bit natively: -2^62 .. 2^62-1.
TARGETED = [
    ('gcd', '>Out enc(Dec, gcd(48, 18)) ++ "\\n"', 0),
    ('fact-20', '>Out enc(Dec, fact(20)) ++ "\\n"', 0),
    ('fact-21-beyond', '>Out enc(Dec, fact(21)) ++ "\\n"', 3),
    ('fib', '>Out enc(Dec, fib(20)) ++ "\\n"', 0),
    ('euclid', '>Out enc(Dec, -7 // 2) ++ " " ++ enc(Dec, -7 % 2) ++ " " ++ enc(Dec, 7 // -2) ++ " " ++ enc(Dec, 7 % -2) ++ " " ++ enc(Dec, -7 // -2) ++ " " ++ enc(Dec, -7 % -2) ++ "\\n"', 0),
    ('div0', '>Out "a\\n"; >Out enc(Dec, 7 // (3 - 3)) ++ "\\n"', 1),
    ('min-div-minus-one', '>Out enc(Dec, (-4611686018427387903 - 1) // -1) ++ "\\n"', 3),
    ('min-literal', '>Out enc(Dec, -4611686018427387903 - 1) ++ " " ++ enc(Dec, -4611686018427387904) ++ "\\n"', 0),
    ('max-plus-one', '>Out enc(Dec, 4611686018427387903 + 1) ++ "\\n"', 3),
    ('neg-min', '>Out enc(Dec, 0 - (-4611686018427387903 - 1)) ++ "\\n"', 3),
    ('mul-overflow', '>Out enc(Dec, 2147483648 * 2147483648) ++ "\\n"', 3),
    ('mul-edge', '>Out enc(Dec, 2147483647 * 2147483647) ++ " " ++ enc(Dec, -2305843009213693952 * 2) ++ "\\n"', 0),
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
    ('records', 'p = padd({x: 1, y: 2}, {x: 10, y: 20}); >Out enc(Dec, p.x) ++ "," ++ enc(Dec, p.y) ++ enc(BoolText, p == {x: 11, y: 22}) ++ "\\n"', 0),
    ('sequences', 'xs = [1, 2, 3, 4, 5]; ys = oddsq(xs) ++ [100]; >Out enc(Dec, len(ys)) ++ " " ++ enc(Dec, ys[2]) ++ " " ++ enc(Dec, ys[3]) ++ enc(BoolText, slice(xs, 1, 3) == [2, 3]) ++ "\\n"', 0),
    ('loops', 'zs = scan(0, [1, 2, 3, 4, 5], (a, v) -> a + v); u = until(i -> i * i > 1000, i -> i + 1, 0, 100); g = grow(s -> len(s) >= 10, s -> lastv(s) * 2, [1], 20); >Out enc(Dec, tri(100)) ++ " " ++ enc(Dec, zs[5]) ++ " " ++ enc(Dec, u) ++ " " ++ enc(Dec, g[9]) ++ "\\n"', 0),
    ('scatter', 'h = scatter([0 | i <- 0..9], [3, 5, 3, 7], (t, x) -> [x], (v, x) -> v + 1); >Out enc(Dec, h[3]) ++ enc(Dec, h[5]) ++ enc(Dec, h[0]) ++ "\\n"', 0),
    ('records-in-lists', 'ts = [mk(i) | i <- 0..5]; nested = [[1, 2], [3], []]; >Out ts[3].name ++ " " ++ enc(Dec, ts[4].s) ++ " " ++ enc(Dec, len(nested[0] ++ nested[1] ++ nested[2])) ++ "\\n"', 0),
    ('text', 't = "h\u00e9llo" ++ " world"; bs = enc(Utf8, "AZ"); >Out t ++ " " ++ enc(Dec, len(enc(Utf8, t))) ++ " " ++ enc(Dec, bs[0]) ++ dec(Utf8, enc(Utf8, "hi")) ++ enc(Dec, cls("a")) ++ enc(Dec, cls("bb")) ++ enc(Dec, cls("zz")) ++ enc(Dec, dec(Dec, "12345") + 1) ++ "\\n"', 0),
    ('scan-comprehension-start', 'ys = [3, 4]; zs = scan({d: 0, ld: [0 - 1 | j <- ys]}, [x * 2 | x <- ys], (st, o) -> {d: st.d + o, ld: st.ld ++ [o]}); >Out enc(Dec, zs[2].d) ++ " " ++ enc(Dec, len(zs[2].ld)) ++ "\\n"', 0),
    ('index-oob', 'xs = [1, 2]; >Out "a\\n"; >Out enc(Dec, xs[7]) ++ "\\n"', 1),
    ('stdin-and-files', 'line = @In.line; >Out "got " ++ line ++ "\\n"; >File["out.txt"] "file body\\n" ++ line; back = @File["out.txt"]; >Out back ++ "|" ++ enc(Dec, len(enc(Utf8, back))) ++ "\\n"', 0, 'hello\\n'),
    ('crlf-line', 'line = @In.line; >Out enc(Dec, len(enc(Utf8, line))) ++ "\\n"', 0, 'abc\r\nnext\n'),
    ('end-of-input', 'line = @In.line; >Out "never\\n"', 1),
    ('missing-file', '>Out "a\\n"; back = @File["missing.txt"]; >Out back', 1),
    # Files (docs/FILES.md): a write replaces the whole file; a path that cannot name a file (empty,
    # or with a NUL inside) is !Io and never means another file; a failed replacement leaves the old
    # file as it was and no temporary file behind (ABSENT is checked after every run).
    ('file-replace', '>File["keep.txt"] "older and longer"; >File["keep.txt"] "new"; >Out @File["keep.txt"] ++ "\\n"', 0),
    ('file-nul-path', '>Out "a\\n"; p = dec(Utf8, [97 as U8, 0 as U8, 98 as U8]); >File[p] "x"; >Out "never\\n"', 1),
    ('file-nul-read', '>File["a"] "x"; >Out "a\\n"; p = dec(Utf8, [97 as U8, 0 as U8, 98 as U8]); >Out @File[p]', 1),
    ('file-empty-path', '>Out "a\\n"; >Out @File[""]', 1),
    ('file-failed-replace', '>File["keep.txt"] "old"; >File["."] "x"; >Out "never\\n"', 1),
    ('file-bad-utf8', '>File["raw.bin"] [104 as U8, 255 as U8]; >Out "a\\n"; >Out @File["raw.bin"]', 1),
    # Folders (docs/FILES.md): @Dir lists names sorted by their bytes, folders with a final /; the
    # folders are made by make_folders below.
    ('dir-list', 'ns = @Dir["dirt"]; >Out enc(Dec, len(ns)) ++ " " ++ fold("", ns, (a, n) -> a ++ n ++ ",") ++ "\\n"', 0),
    ('dir-empty', '>Out enc(Dec, len(@Dir["dirt/sub"])) ++ "\\n"', 0),
    ('dir-many', 'ns = @Dir["many"]; >Out enc(Dec, len(ns)) ++ " " ++ fold("", ns, (a, n) -> a ++ n ++ ",") ++ "\\n"', 0),
    ('dir-missing', '>Out "a\\n"; >Out enc(Dec, len(@Dir["nope"]))', 1),
    ('dir-of-file', '>Out "a\\n"; >Out enc(Dec, len(@Dir["dirt/a"]))', 1),
    ('dir-bad-name', '>Out "a\\n"; >Out enc(Dec, len(@Dir["badnames"]))', 1),
    ('dir-nul-path', '>Out "a\\n"; p = dec(Utf8, [100 as U8, 0 as U8]); >Out enc(Dec, len(@Dir[p]))', 1),
    # An empty text literal is its own empty text (axs once pointed it at the next literal's data).
    ('empty-literal', '>Out ("" ++ "q") ++ "|" ++ fold("", ["x", "yy"], (a, n) -> a ++ n ++ ",") ++ "|" ++ enc(Dec, len("")) ++ "\\n"', 0),
    # Managing files and folders (docs/FILES.md): make_dir, remove_file, remove_dir, rename.
    ('fs-manage', 'make_dir("t"); make_dir("t/u"); >File["t/x"] "hi"; rename("t/x", "t/y"); >Out fold("", @Dir["t"], (a, n) -> a ++ n ++ ",") ++ @File["t/y"] ++ "\\n"; remove_file("t/y"); remove_dir("t/u"); remove_dir("t"); make_dir("t"); remove_dir("t"); >Out "done\\n"', 0),
    ('fs-make-existing', '>Out "a\\n"; make_dir("dirt"); >Out "never\\n"', 1),
    ('fs-make-no-parent', '>Out "a\\n"; make_dir("nope/t"); >Out "never\\n"', 1),
    ('fs-remove-missing', '>Out "a\\n"; remove_file("nope"); >Out "never\\n"', 1),
    ('fs-remove-folder-as-file', '>Out "a\\n"; remove_file("dirt/sub"); >Out "never\\n"', 1),
    ('fs-remove-full-folder', '>Out "a\\n"; remove_dir("dirt"); >Out "never\\n"', 1),
    ('fs-remove-file-as-folder', '>Out "a\\n"; remove_dir("dirt/a"); >Out "never\\n"', 1),
    ('fs-rename-replaces', '>File["r1"] "one"; >File["r2"] "two"; rename("r1", "r2"); >Out @File["r2"] ++ "\\n"; >Out @File["r1"]', 1),
    ('fs-rename-missing', '>Out "a\\n"; rename("nope", "r2"); >Out "never\\n"', 1),
    ('fs-nul-path', '>Out "a\\n"; make_dir(dec(Utf8, [116 as U8, 0 as U8])); >Out "never\\n"', 1),
    # Binary files (docs/FILES.md): @Bytes reads a file's bytes as they are.
    ('bytes-read', '>File["raw.bin"] [104 as U8, 0 as U8, 255 as U8, 10 as U8]; bs = @Bytes["raw.bin"]; >Out enc(Dec, len(bs)) ++ ":" ++ fold("", bs, (a, b) -> a ++ enc(Dec, b) ++ ",") ++ "\\n"', 0),
    ('bytes-of-text', '>File["out.txt"] "h\u00e9"; >Out enc(Dec, len(@Bytes["out.txt"])) ++ " " ++ enc(Dec, len(@Bytes["dirt/a"])) ++ "\\n"', 0),
    ('bytes-copy', '>File["raw.bin"] [0 as U8, 1 as U8, 254 as U8]; >File["keep.txt"] @Bytes["raw.bin"]; >Out "ok\\n"', 0),
    ('bytes-missing', '>Out "a\\n"; >Out enc(Dec, len(@Bytes["nope"]))', 1),
    ('bytes-of-folder', '>Out "a\\n"; >Out enc(Dec, len(@Bytes["dirt"]))', 1),
    ('reject-wide-literal', '>Out enc(Dec, 9223372036854775807) ++ "\\n"', 'reject'),
    ('reject-function-value', 'f = (x) -> x + 1; >Out enc(Dec, f(2)) ++ "\\n"', 'reject'),
]


def gen_expr(rng, depth, names, callables):
    if depth <= 0 or rng.random() < 0.2:
        r = rng.random()
        if r < 0.45:
            return rng.choice(names)
        if r < 0.8:
            return str(rng.choice([0, 1, 2, 3, 7, 100, -1, -5, 255, 65536]))
        v = rng.choice([1 << 31, 1 << 32, (1 << 61) - 1, 1 << 61, (1 << 62) - 1, 2147483647])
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


LAB_STEPS = ([["setup", 160, 128, 0], ["call", "ui_init"], ["call", "ui_frame"]] + [["call", "ui_touch", 110, 84]] * 5 +
             [["call", "ui_touch", 14, 108], ["call", "ui_touch", 10, 84], ["clock", 10000000], ["call", "ui_frame"],
              ["call", "ui_frame"], ["clock", 10000000], ["call", "ui_frame"], ["call", "ui_touch", 10, 84],
              ["clock", 10000000], ["call", "ui_frame"], ["call", "ui_touch", 60, 84]])
PARTICLE_STEPS = [["setup", 512, 896, 147456], ["call", "ui_init"], ["call", "ui_frame"], ["clock", 16000000], ["call", "ui_frame"],
                  ["call", "ui_touch", 256, 360, 0], ["call", "ui_touch", 286, 390, 2], ["clock", 16000000],
                  ["call", "ui_touch", 286, 390, 1], ["call", "ui_frame"], ["call", "ui_touch", 410, 20, 0],
                  ["clock", 16000000], ["call", "ui_frame"]]
# The device app: its device_* calls answered on the web like the ARM64 test machine's stubbed
# Android services answer them (drive.mjs [id, a, b, value]; ids from axs's devnames, 10 + index).
DEVICE_ANSWERS = [[16, 0, None, 160], [16, 1, None, 128], [16, 2, None, 2], [16, 4, None, 1],
                  [12, None, 2, 1], [12, None, None, 0], [13, None, None, 1], [15, 0, None, 1], [15, None, None, 0],
                  [22, None, None, 1]]
# An out-of-range device argument (axis 6) is an AXIOM failure on both targets.
RANGE_APP = ('ui_init() = 0\nui_touch(x:I,y:I) = native_set(1, x)\n'
             'ui_frame() = native_set(0, device_sensor(1, native_get(1) + 6))\n')
RANGE_STEPS = [["setup", 160, 128, 0], ["call", "ui_touch", 0, 0], ["call", "ui_touch", 0, 0], ["call", "ui_frame"]]
DEVICE_STEPS = [["setup", 180, 320, 0], ["call", "ui_init"], ["call", "ui_frame"], ["call", "ui_touch", 30, 40],
                ["clock", 16000000], ["call", "ui_frame"]]


def apps(work, engine_axs, native_axs, full):
    """UI apps on WebAssembly against the ARM64 Android backend, step by step."""
    cases = [('app-lab', [ROOT / 'ui/platforms/android-native/lab.axc'], LAB_STEPS, []),
             ('app-device', [ROOT / 'ui/apps/device/device.axc'], DEVICE_STEPS, DEVICE_ANSWERS),
             ('app-device-range', [RANGE_APP], RANGE_STEPS, [])]
    if full:
        cases.append(('app-particles', [ROOT / 'core/physics/dddb/dynamic.axc', ROOT / 'ui/apps/buoyancy/particles.axc'], PARTICLE_STEPS, []))
    lab = work / 'app-lab.axc'
    lab.write_text((ROOT / 'ui/platforms/android-native/lab.axc').read_text())
    built, msg = axs(engine_axs, lab, work / 'app-lab.elf')
    check('app calls refused for ARM64 executables', not built and 'WebAssembly target only' in msg, msg.strip())
    if not NODE:
        print('SKIP apps: node not found')
        return
    try:
        sys.path.insert(0, str(ROOT / 'core/native/android'))
        import struct, hashlib, json
        import test_direct as td
    except ImportError as e:
        print(f'SKIP apps: {e} (pip install unicorn)')
        return
    for name, parts, steps, answers in cases:
        src = '\n'.join(p if isinstance(p, str) else p.read_text() for p in parts)
        s = work / f'{name}.axc'
        s.write_text(src)
        wasm = work / f'{name}.wasm'
        built, msg = axs(engine_axs, s, wasm)
        check(f'{name} (wasm builds)', built, msg.strip())
        if not built:
            continue
        if native_axs:
            nbuilt, nmsg = axs(native_axs, s, work / f'{name}.native.wasm')
            check(f'{name} (native axs writes the same bytes)', nbuilt and (work / f'{name}.native.wasm').read_bytes() == wasm.read_bytes(), nmsg.strip())
        w, h, words = steps[0][1:]
        td.backend.set_frame(w, h); td.backend.TOUCH_EVENTS = name == 'app-particles'; td.backend.BUFFER_WORDS = words
        try:
            m = td.Machine(src)
            ref = []
            for st in steps[1:]:
                if st[0] == 'clock':
                    m.clock += st[1]
                    continue
                m.call('axiom:' + st[1], *st[2:], limit=2000000000)
                ref.append({'code': 1 if m.fault else None,
                            'slots': [str(struct.unpack('<q', struct.pack('<Q', m.get(i)))[0]) for i in range(32)],
                            'frame': hashlib.sha256(m.frame()).hexdigest()})
        finally:
            td.backend.set_frame(160, 128); td.backend.TOUCH_EVENTS = False; td.backend.BUFFER_WORDS = 0
        r = subprocess.run([NODE, str(ROOT / 'web/wasm/drive.mjs'), str(wasm), json.dumps(steps), json.dumps(answers)], capture_output=True, text=True, timeout=600)
        got = json.loads(r.stdout)[1:] if r.returncode == 0 else []
        bad = [i for i, (a, b) in enumerate(zip(ref, got)) if a != b]
        check(f'{name} (wasm frames and state equal ARM64, {len(ref)} steps)', len(got) == len(ref) and not bad,
              f'first different step {bad[:1]} {r.stderr[-300:]}')


# Processes and arguments (docs/PROCESSES.md) are native only: the interpreter answers !Deny, so these
# are checked against their expected output instead. (name, main body, exit, stdout, arguments).
PROCESSES = [
    ('proc-echo', 'r = run_process("/bin/echo", ["hello", "w\u00f6rld"], ""); >Out r.out ++ enc(Dec, r.exit) ++ "|" ++ r.err ++ "\n"',
     0, 'hello w\u00f6rld\n0|\n', []),
    ('proc-input', 'r = run_process("/bin/cat", [], "line one\nline two\n"); >Out r.out', 0, 'line one\nline two\n', []),
    ('proc-both-streams', 'r = run_process("/bin/sh", ["-c", "echo out; echo err >&2; exit 7"], ""); >Out r.out ++ r.err ++ enc(Dec, r.exit) ++ "\n"',
     0, 'out\nerr\n7\n', []),
    ('proc-signal', 'r = run_process("/bin/sh", ["-c", "kill -9 $$"], ""); >Out enc(Dec, r.exit) ++ "\n"', 0, '-9\n', []),
    ('proc-big-input', 't = fold("", 1..13, (s, i) -> s ++ s ++ "abcdefgh"); r = run_process("/bin/cat", [], t); >Out enc(Dec, len(r.out)) ++ enc(BoolText, r.out == t) ++ "\n"',
     0, '65528true\n', []),
    ('proc-many', 'n = fold(0, 1..300, (s, i) -> s + len(run_process("/bin/cat", [], "ab").out)); >Out enc(Dec, n) ++ "\n"', 0, '600\n', []),
    ('proc-missing', '>Out "a\\n"; r = run_process("/nonexistent/prog", [], ""); >Out "never\\n"', 1, 'a\n', []),
    ('proc-args', 'a = program_args(); >Out enc(Dec, len(a)) ++ fold("", a, (s, x) -> s ++ "[" ++ x ++ "]") ++ "\n"',
     0, '3[one][two words][\u00e9]\n', ['one', 'two words', '\u00e9']),
]


def main():
    args = sys.argv[1:]
    host = str(ROOT / 'axiom_adapter' / 'axiom-host')
    fuzz, seed, apps_full = 60, 1, False
    i = 0
    while i < len(args):
        if args[i] == '--apps-full':
            apps_full = True; i += 1
        elif args[i] == '--fuzz':
            fuzz = int(args[i + 1]); i += 2
        elif args[i] == '--seed':
            seed = int(args[i + 1]); i += 2
        else:
            host = str(Path(args[i]).resolve()); i += 1
    run = runner()
    work = Path(tempfile.mkdtemp(prefix='axs-'))
    prog = work / 'axs.axiom'
    ok, err = axc(HERE / 'axs.axc', prog)
    if not ok:
        sys.exit(f'axs.axc does not compile: {err}')
    engine_axs = [host, str(prog)]

    # The fixed point: axs1 (written by axs on the engine), axs2 (by axs1), axs3 (by axs2).
    stages = [engine_axs]
    for k in (1, 2, 3):
        out = work / f'axs{k}.elf'
        built, msg = axs(stages[-1], HERE / 'axs.axc', out)
        check(f'fixed-point-axs{k}', built, msg.strip())
        if not built:
            break
        out.chmod(0o755)
        stages.append(run + [str(out)])
    if len(stages) == 4:
        b = [(work / f'axs{k}.elf').read_bytes() for k in (1, 2, 3)]
        check('fixed-point-identical', b[0] == b[1] == b[2], f'sizes {[len(x) for x in b]}')
    native_axs = stages[-1] if len(stages) == 4 else None

    # axs as WebAssembly (node, files and input lines through the host): it writes the same ARM64
    # executable of itself as the engine-run axs, and the same WebAssembly module of itself.
    if NODE and len(stages) == 4:
        wasm_axs = work / 'axs.wasm'
        built, msg = axs(engine_axs, HERE / 'axs.axc', wasm_axs)
        check('axs as WebAssembly (builds)', built, msg.strip())
        if built:
            web_axs = [NODE, str(WASM_RUN), str(wasm_axs)]
            e, emsg = axs(web_axs, HERE / 'axs.axc', work / 'axs-web.elf')
            check('axs as WebAssembly writes axs1 byte for byte', e and (work / 'axs-web.elf').read_bytes() == b[0], emsg.strip())
            w, wmsg = axs(web_axs, HERE / 'axs.axc', work / 'axs-web.wasm')
            check('axs as WebAssembly writes itself (fixed point)', w and (work / 'axs-web.wasm').read_bytes() == wasm_axs.read_bytes(), wmsg.strip())

    def make_folders():
        d = work / 'dirt'
        for f in ('b', 'a', 'Ab', '\u00e9', 'a b', 'a.txt'):
            (d / f).parent.mkdir(exist_ok=True)
            (d / f).write_bytes(b'')
        for f in ('sub', 'zz', 'A'):
            (d / f).mkdir(exist_ok=True)
        m = work / 'many'
        m.mkdir(exist_ok=True)
        for k in range(400):
            (m / f'n{(k * 7919) % 400:03d}-{"x" * (k % 50)}').write_bytes(b'')
        b = work / 'badnames'
        b.mkdir(exist_ok=True)
        (b / 'ok').write_bytes(b'')
        try:
            os.close(os.open(os.fsencode(str(b)) + b'/bad\xff', os.O_CREAT | os.O_WRONLY, 0o644))
        except OSError as e:
            print(f'SKIP dir-bad-name setup: {e}')

    make_folders()

    def scratch():
        for f in SCRATCH:
            if (work / f).is_dir():
                shutil.rmtree(work / f)
            (work / f).unlink(missing_ok=True)

    def files_left(name, label):
        left = [f for f in ABSENT.get(name, []) if (work / f).exists()]
        wrong = [f for f, b in KEPT.get(name, {}).items() if not (work / f).exists() or (work / f).read_bytes() != b]
        if name in ABSENT or name in KEPT:
            check(f'{name} ({label} files)', not left and not wrong, f'left behind {left}, wrong contents {wrong}')
        for f in ABSENT.get(name, []):
            if (work / f).is_dir():
                shutil.rmtree(work / f)
            (work / f).unlink(missing_ok=True)

    def web(name, s, r, expect, stdin=b''):
        if not NODE:
            print(f'SKIP {name} (wasm): node not found')
            return
        wasm = work / f'{name}.wasm'
        built, msg = axs(engine_axs, s, wasm)
        if native_axs:
            nwasm = work / f'{name}.native.wasm'
            nbuilt, nmsg = axs(native_axs, s, nwasm)
            same = nbuilt == built and (not built or nwasm.read_bytes() == wasm.read_bytes())
            check(f'{name} (wasm; native axs writes the same bytes)', same, f'engine: {msg.strip()} native: {nmsg.strip()}')
        if not built:
            check(f'{name} (wasm)', expect in ('reject', 'fuzz'), f'axs refused it: {msg.strip()}')
            return
        if expect == 'reject':
            check(f'{name} (wasm)', False, 'axs compiled a program the web target should refuse')
            return
        scratch()
        w = subprocess.run([NODE, str(WASM_RUN), str(wasm)], input=stdin, capture_output=True, timeout=600, cwd=work)
        good = judge(w.returncode, w.stdout, r, expect)
        files_left(name, 'wasm')
        check(f'{name} (wasm)', good, f'wasm exit {w.returncode} stdout {w.stdout[:200]!r} stderr {w.stderr[-300:]!r}; '
                                      f'interpreter exit {r.returncode} stdout {r.stdout[:200]!r}')

    def one(name, src, expect, stdin=b''):
        s = work / f'{name}.axc'
        s.write_text(src, encoding='utf-8')
        ref = work / f'{name}.axiom'
        ok, err = axc(s, ref)
        if not ok:
            check(name, False, f'interpreter compiler refused it: {err.strip()}')
            return 'error'
        scratch()
        r = subprocess.run([host, str(ref)], input=stdin, capture_output=True, timeout=600, cwd=work)
        files_left(name, 'interpreter')
        elf = work / f'{name}.elf'
        built, msg = axs(engine_axs, s, elf)
        if native_axs:
            nelf = work / f'{name}.native.elf'
            nbuilt, nmsg = axs(native_axs, s, nelf)
            same = nbuilt == built and (not built or nelf.read_bytes() == elf.read_bytes())
            check(f'{name} (native axs writes the same bytes)', same, f'engine: {msg.strip()} native: {nmsg.strip()}')
        if not built:
            check(name, expect == 'reject' or expect == 'fuzz', f'axs refused it: {msg.strip()}')
            return 'reject'
        if expect == 'reject':
            check(name, False, 'axs compiled a program it should refuse')
            return 'error'
        elf.chmod(0o755)
        scratch()
        n = subprocess.run(run + [str(elf)], input=stdin, capture_output=True, timeout=600, cwd=work)
        code = n.returncode
        good = judge(code, n.stdout, r, expect)
        files_left(name, 'native')
        check(name, good, f'native exit {code} stdout {n.stdout[:200]!r}; interpreter exit {r.returncode} stdout {r.stdout[:200]!r}')
        web(name, s, r, WEB_EXPECT.get(name, expect), stdin)
        return code

    for t in TARGETED:
        name, body, expect = t[:3]
        stdin = t[3].encode() if len(t) > 3 else b''
        one(name, SUPPORT + FEATURES + 'main =\n  ' + body + '\n', expect, stdin)
    for name, body, want_exit, want_out, argv in PROCESSES:
        s = work / f'{name}.axc'
        s.write_text('main =\n  ' + body + '\n', encoding='utf-8')
        ok, err = axc(s, work / f'{name}.axiom')
        check(f'{name} (checker)', ok, err.strip())
        elf = work / f'{name}.elf'
        built, msg = axs(native_axs or engine_axs, s, elf)
        check(f'{name} (builds)', built, msg.strip())
        if built:
            elf.chmod(0o755)
            n = subprocess.run(run + [str(elf)] + argv, capture_output=True, timeout=600, cwd=work)
            got = n.stdout.decode('utf-8', 'replace')
            check(name, n.returncode == want_exit and got == want_out, f'exit {n.returncode} stdout {got!r} stderr {n.stderr[-300:]!r}')
        wbuilt, wmsg = axs(engine_axs, s, work / f'{name}.wasm')
        check(f'{name} (refused for the web)', not wbuilt and 'Linux executables only' in wmsg, wmsg.strip())
    apps(work, engine_axs, native_axs, apps_full)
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
