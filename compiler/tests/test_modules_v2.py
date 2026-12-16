"""Modules v2 (docs/proposals/modules-v2.md): full names, header lines `alias => full.name#pin @E`,
qualified names `alias.member`, required pins, exact header effects, closest-name errors, and
`--interface NAME` / `--modules`. Cheap and local: a few seconds, no display, no network.
Usage: python3 test_modules_v2.py [path/to/axiom-host]   (with a host, programs also run)
Each case writes a module root and a program into a fresh temporary directory."""
import os, re, subprocess, sys, tempfile
here = os.path.dirname(os.path.abspath(__file__))
axc = os.path.join(here, '..', 'axc.py')
host = sys.argv[1] if len(sys.argv) > 1 else None
results = []

def check(name, cond, detail=''):
    results.append(cond); print(f"{name}: {'PASS' if cond else 'FAIL'}{'' if cond else '  ' + detail}")

def tree(files, d=None):
    d = d or tempfile.mkdtemp()
    for rel, src in files.items():
        p = os.path.join(d, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f: f.write(src)
    return d

def axc_run(*args, env=None):
    e = dict(os.environ); e.pop('AXIOM_PATH', None); e.update(env or {})
    return subprocess.run([sys.executable, '-I', axc, *args], capture_output=True, text=True, env=e)

def build(d, prog='p.axc', roots=('lib',), env=None):
    out = os.path.join(d, 'p.axiom')
    r = axc_run(os.path.join(d, prog), '-o', out, *[f'--path={os.path.join(d, x)}' for x in roots], env=env)
    return r, out

def run(out, stdin=''):
    return subprocess.run([host, out], input=stdin, capture_output=True, text=True).stdout if host else None

def suggested_header(stderr):
    """The block after 'Replace the header with:' in a header error."""
    return stderr.split('Replace the header with:\n', 1)[1].strip() if 'Replace the header with:' in stderr else None

def fix_header(d, prog, stderr):
    """Do what an AI would: replace the program's header lines with the compiler's suggestion."""
    p = os.path.join(d, prog); src = open(p, encoding='utf-8').read().split('\n')
    keep = [l for l in src if not re.match(r'^[a-z][a-z0-9_]* => ', l)]
    first = next(i for i, l in enumerate(src) if re.match(r'^[a-z][a-z0-9_]* => ', l))
    lead = [l for l in src[:first] if not re.match(r'^[a-z][a-z0-9_]* => ', l)]
    with open(p, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lead + suggested_header(stderr).split('\n') + keep[len(lead):]))

MATH = {'lib/acme/math.axc': 'export Pair = {a:I, b:I}\n'
                             'export twice(x:I) : I = 2 * x\n'
                             'export swap(p:Pair) : Pair = {a: p.b, b: p.a}\n'
                             'helper(x:I) = x + 1\n'
                             'export loud(t:Text) : Unit !Io >Out = >Out t\n'}

# ---------------------------------------------------------------- pins are required and supplied by the compiler
d = tree(dict(MATH, **{'p.axc': 'm => acme.math\nmain = >Out enc(Dec, m.twice(21)) ++ "\\n"\n'}))
r, out = build(d)
line = suggested_header(r.stderr) or ''
check('missing pin is an error', r.returncode == 1 and 'acme.math has no pin (a pin is required)' in r.stderr, r.stderr)
check('error prints the line to copy', re.fullmatch(r'm => acme\.math#[0-9a-f]{16}', line) is not None, r.stderr)
ident = axc_run('--interface', 'acme.math', f'--path={os.path.join(d, "lib")}').stdout.split('\n')[0].split()[-1]
check('printed pin is a prefix of the identity --interface reports', line.endswith('#' + ident[:16]), f"{line} / {ident}")
fix_header(d, 'p.axc', r.stderr)
r, out = build(d)
check('copying the printed line compiles', r.returncode == 0, r.stderr)
if host: check('program runs', run(out) == '42\n', repr(run(out)))

# a full 64-digit pin, and a 12-digit one, are accepted; 11 digits are not
for k, ok in ((64, True), (12, True), (11, False)):
    tree({'p.axc': f'm => acme.math#{ident[:k]}\nmain = >Out enc(Dec, m.twice(1))\n'}, d)
    r, _ = build(d)
    check(f'pin of {k} hex digits {"accepted" if ok else "rejected"}', (r.returncode == 0) == ok, r.stderr)

# ---------------------------------------------------------------- switching out the module is caught
good = f'm => acme.math#{ident[:16]}\nmain = >Out enc(Dec, m.twice(21)) ++ "\\n"\n'
tree({'p.axc': good}, d)
tree({'lib/acme/math.axc': MATH['lib/acme/math.axc'].replace('2 * x', 'x + x')}, d)
r, _ = build(d)
check('changed module breaks the pin', r.returncode == 1 and 'acme.math is not the module that was pinned' in r.stderr
      and f'#{ident[:16]}' in r.stderr, r.stderr)
tree(MATH, d)
check('restored module matches the pin again', build(d)[0].returncode == 0)
# layout and comments do not change identity
tree({'lib/acme/math.axc': '# a comment\n' + MATH['lib/acme/math.axc'].replace('2 * x', '2   *   x')}, d)
check('layout and comments keep the identity', build(d)[0].returncode == 0, build(d)[0].stderr)

# a dependency's change reaches every module above it (the pin covers everything below)
d2 = tree({'lib/acme/base.axc': 'export one() : I = 1\n',
           'lib/acme/top.axc': 'b => acme.base#PIN\nexport two() : I = b.one() + b.one()\n',
           'p.axc': 't => acme.top\nmain = >Out enc(Dec, t.two())\n'})
r = axc_run('--interface', 'acme.top', f'--path={os.path.join(d2, "lib")}')
base_line = suggested_header(r.stderr)
tree({'lib/acme/top.axc': base_line + '\nexport two() : I = b.one() + b.one()\n'}, d2)
r, _ = build(d2); fix_header(d2, 'p.axc', r.stderr)
check('two-level program compiles once pinned', build(d2)[0].returncode == 0, build(d2)[0].stderr)
tree({'lib/acme/base.axc': 'export one() : I = 2 - 1\n'}, d2)
r = axc_run('--interface', 'acme.top', f'--path={os.path.join(d2, "lib")}')
check('changing the lower module breaks the middle pin', r.returncode == 1 and 'acme.base is not the module that was pinned' in r.stderr, r.stderr)

# ---------------------------------------------------------------- effects are visible and exact
pin = ident[:16]
for header, used, frag in (
        (f'm => acme.math#{pin}', 'm.loud("hi")', 'the exports used have >Out'),
        (f'm => acme.math#{pin} >Out', 'm.loud("hi")', None),
        (f'm => acme.math#{pin} >Out', '>Out enc(Dec, m.twice(2))', 'no export used has >Out'),
        (f'm => acme.math#{pin} @Net >Out', 'm.loud("hi")', 'no export used has @Net')):
    tree({'p.axc': f'{header}\nmain = {used}\n'}, d)
    r, _ = build(d)
    if frag is None: check(f'header "{header[-12:]}" with {used} compiles', r.returncode == 0, r.stderr)
    else:
        check(f'header effects checked: {frag}', r.returncode == 1 and frag in r.stderr, r.stderr)
        fix_header(d, 'p.axc', r.stderr)
        check(f'  ... and the printed header fixes it', build(d)[0].returncode == 0, build(d)[0].stderr)

# ---------------------------------------------------------------- unknown names: hard errors with the closest real names
def expect(name, files, *frags, roots=('lib',)):
    dd = tree(dict(MATH, **files))
    r, _ = build(dd, roots=roots)
    check(name, r.returncode == 1 and all(f in r.stderr for f in frags), r.stderr.strip())
P = f'm => acme.math#{pin}\n'
expect('unknown module: closest names', {'p.axc': f'm => acme.maht#{pin}\nmain = >Out "x"\n'},
       'no module named acme.maht', 'Did you mean: acme.math?')
expect('unknown namespace: lists namespaces', {'p.axc': f'm => zzz.math#{pin}\nmain = >Out "x"\n'},
       'There is no namespace zzz', 'acme')
expect('unknown export: closest names and the export list', {'p.axc': P + 'main = >Out enc(Dec, m.twcie(1))\n'},
       "acme.math has no export 'twcie'", 'Did you mean: twice?', 'Its exports: Pair, loud, swap, twice')
expect('private definition named', {'p.axc': P + 'main = >Out enc(Dec, m.helper(1))\n'}, "'helper' is private to acme.math")
expect('type used as a value', {'p.axc': P + 'main = >Out enc(Dec, m.Pair)\n'}, 'acme.math.Pair is a type')
expect('unqualified use of an export', {'p.axc': P + 'main = >Out enc(Dec, twice(1))\n'},
       "'twice' is not defined in this file", 'write m.twice')
expect('full name in a body', {'p.axc': P + 'main = >Out enc(Dec, acme.math.twice(1))\n'},
       "only a header alias can be called with a dot", "'math => acme.math#…'")
expect('unused header line', {'p.axc': P + 'main = >Out "x"\n'}, "'m => acme.math' is not used; remove the line")
expect('header after a definition', {'p.axc': 'f = 1\n' + P + 'main = >Out "x"\n'}, 'header lines (alias => full.name#pin) go at the top')
expect('alias shadowed by a local name', {'p.axc': P + 'f(m:I) = m.twice(m)\nmain = >Out "x"\n'}, "hides the header alias 'm'")
expect('alias equal to a definition', {'p.axc': P + 'm = 1\nmain = >Out enc(Dec, m.twice(1))\n'}, "both defined here and a header alias")
expect('alias equal to a built-in', {'p.axc': f'sum => acme.math#{pin}\nmain = >Out "x"\n'}, "built-in capability")
expect('alias declared twice', {'p.axc': P + P + 'main = >Out "x"\n'}, "declared twice")
expect('pin outside a header', {'p.axc': P + 'main = >Out enc(Dec, m.twice(1))\nx = y#cafe00\n'}, "reads as a module pin")
expect('upper-case module part', {'p.axc': f'm => acme.Math#{pin}\nmain = >Out "x"\n'}, "each part of a module name is lowercase")
d3 = tree(dict(MATH, **{'other/acme/math.axc': 'export twice(x:I) : I = x\n', 'p.axc': P + 'main = >Out enc(Dec, m.twice(1))\n'}))
r, _ = build(d3, roots=('lib', 'other'))
check('same full name in two roots is an error', r.returncode == 1 and 'found in more than one module root' in r.stderr, r.stderr)
d4 = tree({'lib/acme/a.axc': f'b => acme.b#{"0" * 16}\nexport fa() : I = b.fb()\n',
           'lib/acme/b.axc': f'a => acme.a#{"0" * 16}\nexport fb() : I = a.fa()\n', 'p.axc': f'a => acme.a#{"0" * 16}\nmain = >Out enc(Dec, a.fa())\n'})
r, _ = build(d4)
check('cycle through headers rejected', r.returncode == 1 and 'cycle' in r.stderr, r.stderr)

# ---------------------------------------------------------------- types, records, and main = >Out still a definition
tree({'p.axc': P + 'main =>Out enc(Dec, (m.swap({a: 1, b: 2}) : m.Pair).a)\n'}, d)
r, out = build(d)
check('alias.Type in a type position; "main =>Out" is still a definition', r.returncode == 0, r.stderr)
if host: check('  ... runs', run(out) == '2', repr(run(out)))
tree({'p.axc': P + 'first(p:m.Pair) : I = p.a\nmain = >Out enc(Dec, first({a: 7, b: 8}))\n'}, d)
r, out = build(d)
check('alias.Type as a parameter domain', r.returncode == 0, r.stderr)
if host: check('  ... runs', run(out) == '7', repr(run(out)))

# ---------------------------------------------------------------- only what is used is compiled in
# The same program over the full module and over a module holding only `twice` compiles to the same bytes.
prog = 'main = x = len(@In.line); >Out enc(Dec, m.twice(x))\n'
tree({'p.axc': P + prog}, d)
r1, out1 = build(d)
d5 = tree({'lib/acme/math.axc': 'export twice(x:I) : I = 2 * x\n', 'p.axc': 'm => acme.math\n' + prog})
r, _ = build(d5); fix_header(d5, 'p.axc', r.stderr)
r2, out2 = build(d5)
check('unused exports are not compiled in', r1.returncode == 0 and r2.returncode == 0
      and open(out1, 'rb').read() == open(out2, 'rb').read(), r1.stderr + r2.stderr)

# ---------------------------------------------------------------- roots: --path, AXIOM_PATH, bundled
tree({'p.axc': P + 'main = >Out enc(Dec, m.twice(3))\n'}, d)
r = axc_run(os.path.join(d, 'p.axc'), '-o', os.path.join(d, 'p.axiom'), env={'AXIOM_PATH': os.path.join(d, 'lib')})
check('AXIOM_PATH is a module root', r.returncode == 0, r.stderr)
r = axc_run(os.path.join(d, 'p.axc'), '-o', os.path.join(d, 'p.axiom'))
check('without a root the module is not found', r.returncode == 1 and 'no module named acme.math' in r.stderr, r.stderr)
r = axc_run('--interface', 'axiom')
check('--interface axiom prints every axiom module', r.returncode == 0 and '  name axiom.stats' in r.stdout and '  name axiom.text' in r.stdout
      and re.search(r'  header stats => axiom\.stats#[0-9a-f]{16}', r.stdout) is not None, r.stdout + r.stderr)
r = axc_run('--interface', 'acme', f'--path={os.path.join(d, "lib")}')
check('--interface shows effects to add', 'add the effects of the exports you use: >Out' in r.stdout and 'export loud(t:Text) : Unit !Io >Out' in r.stdout, r.stdout + r.stderr)
r = axc_run('--interface', 'axoim')
check('--interface unknown namespace suggests', r.returncode == 1 and 'Did you mean: axiom?' in r.stderr, r.stderr)
r = axc_run('--modules', f'--path={os.path.join(d, "lib")}')
check('--modules lists every module', all(n in r.stdout for n in ('acme.math', 'axiom.stats', 'axiom.text', 'perry.ginor')), r.stdout)

# ---------------------------------------------------------------- legacy use still works, also of a v2 module
tree({'p.axc': 'use "lib/acme/math.axc" (twice)\nmain = >Out enc(Dec, twice(5))\n'}, d)
r, out = build(d)
check('legacy use still compiles', r.returncode == 0, r.stderr)
if host: check('  ... runs', run(out) == '10', repr(run(out)))

# ---------------------------------------------------------------- bundled modules pin each other correctly
for n in ('axiom.text', 'axiom.stats', 'perry.ginor'):
    r = axc_run('--interface', n)
    check(f'bundled {n} checks', r.returncode == 0, r.stderr)


# Public core modules use ordinary pins and exact effects, including through third-party modules.
for public_name, member, args, effect in (
    ('app_state', 'read_slot', '0', '@AppState'),
    ('app_state', 'write_slot', '0, 7', '>AppState'),
    ('frame', 'frame_index', '', '@Frame'),
    ('frame', 'clear_frame', '0', '>Frame'),
    ('clock', 'microseconds', '', '@Clock'),
    ('device', 'screen_status', '0', '@Screen'),
):
    fullname = 'axiom.' + public_name
    info = axc_run('--interface', fullname)
    check(fullname + ' public interface checks', info.returncode == 0, info.stderr)
    if info.returncode != 0:
        continue
    public_pin = info.stdout.splitlines()[0].split()[-1][:16]
    header = f'cap => {fullname}#{public_pin} {effect}'
    invocation = f'cap.{member}({args})'
    fixture = tree({'p.axc': header + '\nmain = ' + invocation + '\n'})
    check(fullname + ' pinned capability compiles', build(fixture)[0].returncode == 0, build(fixture)[0].stderr)
    tree({'p.axc': header.rsplit(' ', 1)[0] + '\nmain = ' + invocation + '\n'}, fixture)
    result, _ = build(fixture)
    check(fullname + ' missing effect rejected', result.returncode == 1 and 'the exports used have ' + effect in result.stderr, result.stderr)
    # A third-party module can consume exactly the same published method.
    tree({'lib/acme/consumer.axc': header + '\nexport invoke() : I !Range ' + effect + ' = ' + invocation + '\n',
          'p.axc': 'ext => acme.consumer\nmain = ext.invoke()\n'}, fixture)
    result, _ = build(fixture)
    if suggested_header(result.stderr):
        fix_header(fixture, 'p.axc', result.stderr)
    result, _ = build(fixture)
    check(fullname + ' third-party consumer compiles', result.returncode == 0, result.stderr)
    tree({'lib/acme/consumer.axc': header + '\nexport invoke() : I !Range = ' + invocation + '\n'}, fixture)
    result, _ = build(fixture)
    # Re-pin the changed consumer before testing its invalid contract.
    if suggested_header(result.stderr):
        fix_header(fixture, 'p.axc', result.stderr)
        result, _ = build(fixture)
    check(fullname + ' third-party effect cannot be hidden', result.returncode == 1 and 'which its signature does not declare' in result.stderr, result.stderr)

# Artifact declarations bind bytes to existing module pins; no foreign code is loaded.
import hashlib
payload = b'fixture native artifact bytes'
digest = hashlib.sha256(payload).hexdigest()
d = tree({'lib/acme/artifact.axc': f'artifact "native.bin" "{digest}"\nexport answer():I=42\n'})
artifact = os.path.join(d, 'lib', 'acme', 'native.bin')
with open(artifact, 'wb') as f: f.write(payload)
roots = f'--path={os.path.join(d, "lib")}'
info = axc_run('--interface', 'acme.artifact', roots)
check('artifact digest verified and discoverable', info.returncode == 0 and digest in info.stdout, info.stderr)
if info.returncode == 0:
    pin = info.stdout.splitlines()[0].split()[-1]
    tree({'p.axc': f'a => acme.artifact#{pin}\nmain = a.answer()\n'}, d)
    result, _ = build(d)
    check('artifact module compiles with ordinary pin', result.returncode == 0, result.stderr)
    with open(artifact, 'wb') as f: f.write(payload+b'changed')
    result, _ = build(d)
    check('artifact substitution rejected before compilation', result.returncode == 1 and 'artifact digest mismatch' in result.stderr, result.stderr)
    new_digest = hashlib.sha256(payload+b'changed').hexdigest()
    tree({'lib/acme/artifact.axc': f'artifact "native.bin" "{new_digest}"\nexport answer():I=42\n'}, d)
    result, _ = build(d)
    check('new artifact digest invalidates old module pin', result.returncode == 1 and 'not the module that was pinned' in result.stderr, result.stderr)
    os.remove(artifact)
    result, _ = build(d)
    check('missing artifact rejected', result.returncode == 1 and 'cannot read artifact' in result.stderr, result.stderr)
for path in ('../outside.bin', '/absolute.bin', 'a//b.bin', 'C:/native.bin'):
    tree({'lib/acme/artifact.axc': f'artifact "{path}" "{digest}"\nexport answer():I=42\n'}, d)
    result = axc_run('--interface', 'acme.artifact', roots)
    check('unsafe artifact path rejected: '+path, result.returncode == 1 and 'portable module-relative' in result.stderr, result.stderr)
tree({'lib/acme/artifact.axc': 'artifact "native.bin" "abcd"\nexport answer():I=42\n'}, d)
result = axc_run('--interface', 'acme.artifact', roots)
check('short artifact digest rejected', result.returncode == 1 and 'full lowercase SHA-256' in result.stderr, result.stderr)

# A linker consumes the exact verified bytes, even after the initial load.
sys.path.insert(0, os.path.dirname(axc))
import axc as shared_compiler
from axc_parse import CompileError
d = tree({'lib/acme/asset.axc': f'artifact "native.bin" "{digest}"\nexport answer():I=42\n'})
path = os.path.join(d, 'lib', 'acme', 'asset.axc')
asset = os.path.join(os.path.dirname(path), 'native.bin')
with open(asset, 'wb') as f: f.write(payload)
with open(path, encoding='utf-8') as f:
    compiler = shared_compiler.Compiler(f.read(), path)
module = compiler.root
snapshot = compiler.loader.artifact_bytes(module, 'native.bin')
check('linker receives verified artifact bytes', snapshot == payload)
with open(asset, 'wb') as f: f.write(b'replacement')
check('verified snapshot is independent of later file mutation', snapshot == payload)
for name, diagnostic in (('native.bin', 'artifact digest mismatch'), ('other.bin', 'undeclared artifact')):
    try:
        compiler.loader.artifact_bytes(module, name)
    except CompileError as e:
        check('linker rejects '+name, diagnostic in str(e), str(e))
    else:
        check('linker rejects '+name, False)

# Independent system assembler produces an actual ELF object; inspect without execution.
import shutil, struct
from axc_native_objects import resolve_function
if sys.platform.startswith('linux') and shutil.which('as') and os.uname().machine == 'x86_64':
    d = tree({'lib/acme/object.axc': 'export answer():I=42\n',
              'function.s': '.text\n.globl answer\n.type answer,@function\nanswer:\n mov $42,%eax\n ret\n.size answer,.-answer\n.globl data\n.data\ndata: .quad 42\n'})
    obj = os.path.join(d, 'lib', 'acme', 'native.o')
    subprocess.run(['as', '--64', '-o', obj, os.path.join(d, 'function.s')], check=True)
    with open(obj, 'rb') as f: data = f.read()
    digest_obj = hashlib.sha256(data).hexdigest()
    tree({'lib/acme/object.axc': f'artifact "native.o" "{digest_obj}"\nexport answer():I=42\n'}, d)
    path = os.path.join(d, 'lib', 'acme', 'object.axc')
    with open(path, encoding='utf-8') as f:
        cc = shared_compiler.Compiler(f.read(), path)
    sym = cc.loader.native_symbol(cc.root, 'native.o', 'x86_64', 'answer')
    check('resolve real verified native function', sym.code == bytes.fromhex('b82a000000c3') and not sym.has_relocations)
    for blob, target, name, diagnostic in (
        (data, 'arm64', 'answer', 'architecture mismatch'),
        (data, 'x86_64', 'absent', 'missing or ambiguous'),
        (data, 'x86_64', 'data', 'not a default-visible global function'),
        (data[:32], 'x86_64', 'answer', 'truncated'),
        (b'not an ELF object', 'x86_64', 'answer', 'expected little-endian'),
    ):
        try:
            resolve_function(blob, target, name)
        except CompileError as e:
            check('native rejection: '+diagnostic, diagnostic in str(e), str(e))
        else:
            check('native rejection: '+diagnostic, False)

# Relocation fixtures: independent assembler emits a real same-section PLT32
# relocation; the complete section is kept to retain pre-resolved references.
from axc_native_objects import link_text
from dataclasses import replace
if sys.platform.startswith('linux') and shutil.which('as') and os.uname().machine == 'x86_64':
    d = tree({'call.s': '.text\n.globl caller\n.type caller,@function\ncaller:\n call callee\n ret\n.size caller,.-caller\n.globl callee\n.type callee,@function\ncallee:\n mov $42,%eax\n ret\n.size callee,.-callee\n'})
    obj = os.path.join(d, 'call.o')
    subprocess.run(['as', '--64', '-o', obj, os.path.join(d, 'call.s')], check=True)
    with open(obj, 'rb') as f: blob = f.read()
    caller = resolve_function(blob, 'x86_64', 'caller')
    linked = link_text(caller)
    check('real intra-object relocation present', caller.has_relocations)
    check('real x86-64 call resolves to callee', linked.image == bytes.fromhex('e801000000c3b82a000000c3') and linked.entry_offset == 0)
    # Execute only our own trusted assembler fixture, with the system C ABI.
    # A separate native process maps writable bytes, then changes them to RX.
    # No production linker/runtime uses this harness.
    runner = tree({'run.c': '#include <sys/mman.h>\n#include <stdio.h>\n#include <string.h>\n#include <stdlib.h>\nint main(int argc,char **argv){\n if(argc!=2)return 1;\n FILE *f=fopen(argv[1],"rb"); if(!f)return 2;\n unsigned char bytes[4096]; size_t n=fread(bytes,1,sizeof bytes,f); fclose(f);\n if(!n||n==sizeof bytes)return 3;\n void *p=mmap(0,4096,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);\n if(p==MAP_FAILED)return 4;\n memcpy(p,bytes,n); if(mprotect(p,4096,PROT_READ|PROT_EXEC))return 5;\n int result=((int(*)(void))p)(); munmap(p,4096);\n printf("%d\\n",result); return 0;\n}\n'}, d)
    image_path = os.path.join(d, 'linked.bin')
    with open(image_path, 'wb') as f: f.write(linked.image)
    executable = os.path.join(d, 'run')
    if not shutil.which('cc'):
        check('native relocated function executes', False, 'system C compiler required')
    else:
        subprocess.run(['cc', '-O2', os.path.join(runner, 'run.c'), '-o', executable], check=True)
        result = subprocess.run([executable, image_path], capture_output=True, text=True, timeout=10)
        check('native relocated function executes', result.returncode == 0 and result.stdout == '42\n', result.stdout+result.stderr)
    # A missing destination is not silently delegated to a runtime resolver.
    tree({'external.s': '.text\n.globl caller\n.type caller,@function\ncaller:\n call external\n ret\n.size caller,.-caller\n'}, d)
    subprocess.run(['as', '--64', '-o', obj, os.path.join(d, 'external.s')], check=True)
    with open(obj, 'rb') as f: unresolved = resolve_function(f.read(), 'x86_64', 'caller')
    try:
        link_text(unresolved)
    except CompileError as e:
        check('undefined external relocation rejected', 'external or cross-section' in str(e), str(e))
    else:
        check('undefined external relocation rejected', False)
    # Validate the AArch64 immediate field independently of host architecture.
    arm = replace(caller, target='arm64', image=bytes.fromhex('00000094c0035fd6c0035fd6'),
                  relocations=((0,283,0,caller.section,8),))
    check('AArch64 BL26 displacement', link_text(arm).image == bytes.fromhex('02000094c0035fd6c0035fd6'))
    for record, diagnostic in (
        ((0,283,2,caller.section,8), 'unaligned'),
        ((0,282,0,caller.section,8), 'opcode mismatch'),
        ((0,999,0,caller.section,8), 'unsupported'),
        ((0,283,1<<27,caller.section,8), 'overflow'),
    ):
        try:
            link_text(replace(arm, relocations=(record,)))
        except CompileError as e:
            check('AArch64 relocation rejection: '+diagnostic, diagnostic in str(e), str(e))
        else:
            check('AArch64 relocation rejection: '+diagnostic, False)

print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
