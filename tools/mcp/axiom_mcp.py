#!/usr/bin/env python3
"""AXIOM tool server for AI models (Model Context Protocol, stdio).

An AI client starts this program and talks JSON-RPC to it over stdin/stdout, one JSON message per
line. It offers tools to check AXIOM source with the shared checker, compile it to native code and
run it, ask what can be written at a position, and look up modules and their pinned header lines.
The model writing guide (docs/AI_GUIDE.md) and its verified examples are served as resources.

Native only: a program runs as an ARM64 executable written by the direct native compilers
(core/native/arm64/bytecode_native.py first, then axs, the AXIOM-written compiler). There is no
interpreter fallback. When neither compiler can realize a program, the answer says so and why.
On an x86-64 machine the executable runs under qemu-aarch64.

Why this file is not AXIOM yet: AXIOM programs cannot start another program, and the checker
is still compiler/axc.py (self-hosting stage 4). This server only connects those existing tools to
the protocol. When axs has the checker and AXIOM can start a process, the server moves into AXIOM.

Usage:
  python3 tools/mcp/axiom_mcp.py              serve MCP on stdin/stdout
  python3 tools/mcp/axiom_mcp.py --self-check run every guide example through check, compile and
                                              run, compare with its expected output, and test
                                              the protocol answers; exit 1 on any mismatch

Standard library only. Protocol: dual-era MCP (2026-07-28 per-request _meta and server/discover,
and the older initialize handshake for 2025-11-25 and earlier).
"""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
AXC = ROOT / 'compiler' / 'axc.py'
BYTECODE_NATIVE = ROOT / 'core' / 'native' / 'arm64' / 'bytecode_native.py'
AXS_SOURCE = ROOT / 'core' / 'native' / 'self' / 'axs.axc'
HOST = ROOT / 'axiom_adapter' / 'axiom-host'
GUIDE = ROOT / 'docs' / 'AI_GUIDE.md'
EXAMPLES = ROOT / 'docs' / 'ai' / 'examples'
MANUAL = ROOT / 'docs' / 'AXIOM_Language_Manual_v0_5.md'
GAPS = ROOT / 'core' / 'native' / 'NATIVE_GAPS.md'

SERVER_INFO = {'name': 'axiom-tools', 'version': '0.1.0'}
MODERN = ['2026-07-28']
LEGACY = ['2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05']
CACHE = {'ttlMs': 60000, 'cacheScope': 'private'}
TOOL_TIMEOUT = 120
INSTRUCTIONS = (
    'Tools for writing AXIOM (EXONOMS) programs. Read the resource axiom://guide first: it is short '
    'and lists the syntax, the rules the checker enforces and the common errors with their fixes. '
    'Then write a program, call axiom_check until it passes, and axiom_run to see its output. '
    'Programs run as native code only; when a feature has no native realization yet, axiom_run '
    'says so, and the program has to be written with features that do. Use axiom_interface to get '
    'the exact pinned header line for a module.')

EXIT_MEANING = {
    0: 'success',
    1: 'an AXIOM failure reached main unhandled (a need, !Div0, !Oob, !Range, !Parse, !Io, !Empty, !Bound or a named failure)',
    3: 'the exact result is beyond this native realization (a value beyond 63/64-bit integers, or the call stack, value stack or memory is full)',
}

# Messages the checker gives, and what usually fixes them. Every entry was seen on real programs;
# docs/AI_GUIDE.md lists the same table.
HINTS = [
    (r'has no strictly decreasing N measure',
     'Every recursive call must make the same N parameter smaller, provably: match it, e.g. '
     '`n ? 0 -> base | m -> f(m - 1)`, or `need n >= 1 !Bound` before calling f(n - 1). '
     'For loops without such a measure use until(stop, step, start, max_steps).'),
    (r'>Out expects Text or Bytes',
     'Turn numbers into text with enc(Dec, n) and Booleans with enc(BoolText, b).'),
    (r"'\+' expects numbers, got Text",
     'Join text with ++, not +.'),
    (r"'\+\+' joins sequences, got",
     'Both sides of ++ must be the same kind of sequence: convert numbers with enc(Dec, n).'),
    (r'is I and not proven >= 0',
     'An index or count must be N. Declare the parameter N, add `need i >= 0 !Range` first, or narrow '
     'with `i as N` (fails !Range at run time when negative).'),
    (r'does not cover all values',
     'Add a final arm `| _ -> ...` (or both true and false for a B subject).'),
    (r'is not within the declared',
     'The inferred result is wider than the declaration. Subtraction gives I, products of I stay I '
     '(no non-linear facts): declare parameters N, widen the declared result, or narrow with `as N`.'),
    (r"expected '=', found '(in|then|do)'",
     'AXIOM has no for/while/if/let. Use a match `c ? true -> a | false -> b`, a comprehension '
     '[e | x <- xs], fold, until, scan; a binding is `x = e;`.'),
    (r"unknown name 'comment'|unknown name '\w+'.*",
     'Unknown name. Comments start with #. Check the spelling against axiom_context callables.'),
    (r'the header does not match',
     'Copy the header lines exactly as the compiler prints them below the error; get one with axiom_interface.'),
    (r'defined twice',
     'The name clashes with another definition or a prelude capability (sum, mean, split, join, len): rename it.'),
    (r'does not accept B',
     'Write Booleans with enc(BoolText, b).'),
    (r'unexpected character "\'"',
     "Text uses double quotes. Single quotes hold one character (Ch): 'a'."),
    (r"found '\.'",
     'There are no decimal literals: write 7/2 (an exact rational).'),
    (r'rebuilds the indexed capability even',
     'Use even(n) instead of n % 2 == 0 (and not even(n) for odd).'),
    (r'not native|no native|not supported natively|unknown definition|unexpected character',
     'This feature has no native realization yet. See the guide section "What runs natively today" '
     'and write it with supported features (lists of numbers, records, text built with ++, fold/until).'),
]


# ---------------------------------------------------------------- toolchain

def hints_for(text):
    seen = []
    for pattern, hint in HINTS:
        if re.search(pattern, text) and hint not in seen:
            seen.append(hint)
    return seen


def parse_messages(text, name):
    """Checker output lines 'NAME: line L:C: message' (and continuation lines) as records."""
    errors, warnings = [], []
    for line in text.splitlines():
        if line.startswith(name + ':'):
            rest = line[len(name) + 1:].strip()
            target = errors
            if rest.startswith('warning:'):
                rest = rest[len('warning:'):].strip()
                target = warnings
            m = re.match(r'line (\d+):(\d+): (.*)', rest)
            if m:
                target.append({'line': int(m.group(1)), 'col': int(m.group(2)), 'message': m.group(3)})
            else:
                target.append({'message': rest})
        elif line.strip() and (errors or warnings):
            last = (errors or warnings)[-1]
            last['message'] += '\n' + line
    return errors, warnings


class Source:
    """The program to work on: given text (written to a fresh folder) or a file path."""

    def __init__(self, args, work):
        if args.get('source') is not None:
            self.path = Path(work) / 'main.axc'
            self.path.write_text(args['source'], encoding='utf-8')
            self.name = 'main.axc'
        elif args.get('path'):
            p = Path(args['path'])
            self.path = p if p.is_absolute() else ROOT / p
            if not self.path.is_file():
                raise ToolError(f'no such file: {args["path"]}')
            self.name = str(self.path)
        else:
            raise ToolError('give "source" (the program text) or "path" (a .axc file)')


class ToolError(Exception):
    pass


def run(cmd, timeout=TOOL_TIMEOUT, stdin=None, cwd=None, env=None):
    return subprocess.run(cmd, input=stdin, capture_output=True, timeout=timeout, cwd=cwd, env=env)


def check(src, out):
    r = run([sys.executable, '-I', str(AXC), str(src.path), '-o', str(out), '--annex'])
    text = r.stderr.decode('utf-8', 'replace')
    errors, warnings = parse_messages(text, str(src.path))   # axc names the file as it was given
    if r.returncode != 0 and not errors:
        errors = [{'message': text.strip() or f'checker exit {r.returncode}'}]
    return r.returncode == 0, errors, warnings, text


def arm64_runner():
    """How to start an ARM64 Linux executable here, or None."""
    if sys.platform.startswith('linux') and platform.machine().lower() in ('aarch64', 'arm64'):
        return [], None
    qemu = shutil.which('qemu-aarch64')
    if not qemu:
        return None
    env = dict(os.environ)
    if 'QEMU_LD_PREFIX' not in env and Path('/usr/aarch64-linux-gnu').is_dir():
        env['QEMU_LD_PREFIX'] = '/usr/aarch64-linux-gnu'   # executables that use the GPU host load libc
    return [qemu], env


def cache_dir():
    base = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache')
    return base / 'axiom-mcp'


def axs_compiler():
    """The native axs executable, built once from axs.axc (the documented bootstrap: the engine
    runs axs once and writes axs1). Returns (path, None) or (None, reason)."""
    digest = hashlib.sha256(AXS_SOURCE.read_bytes()).hexdigest()[:16]
    target = cache_dir() / f'axs1-{digest}'
    if target.is_file():
        return target, None
    if not HOST.is_file():
        return None, 'axs is not built and axiom_adapter/axiom-host is missing (run: make -C axiom_adapter axiom-host)'
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        program = Path(d) / 'axs.axiom'
        r = run([sys.executable, '-I', str(AXC), str(AXS_SOURCE), '-o', str(program)])
        if r.returncode != 0:
            return None, 'axs.axc does not pass the checker: ' + r.stderr.decode('utf-8', 'replace')
        tmp = Path(d) / 'axs1'
        r = run([str(HOST), str(program)], stdin=f'{AXS_SOURCE}\n{tmp}\n'.encode())
        if r.returncode != 0 or not tmp.is_file():
            return None, 'building axs failed: ' + r.stderr.decode('utf-8', 'replace')
        tmp.chmod(0o755)
        shutil.move(str(tmp), str(target))
    return target, None


def native_compile(src, program, exe):
    """bytecode_native first, then axs. Returns (backend, refusals)."""
    refusals = []
    r = run([sys.executable, str(BYTECODE_NATIVE), str(program), '-o', str(exe)])
    if r.returncode == 0 and exe.is_file():
        return 'bytecode_native', refusals
    refusals.append({'compiler': 'bytecode_native', 'message': r.stderr.decode('utf-8', 'replace').strip()})
    axs, why = axs_compiler()
    runner = arm64_runner()
    if axs is None:
        refusals.append({'compiler': 'axs', 'message': why})
        return None, refusals
    if runner is None:
        refusals.append({'compiler': 'axs', 'message': 'axs is an ARM64 executable and this machine cannot run one (install qemu-user)'})
        return None, refusals
    prefix, env = runner
    r = run(prefix + [str(axs)], stdin=f'{src.path}\n{exe}\n'.encode(), env=env)
    if r.returncode == 0 and exe.is_file():
        exe.chmod(0o755)
        return 'axs', refusals
    refusals.append({'compiler': 'axs', 'message': (r.stdout + r.stderr).decode('utf-8', 'replace').strip()})
    return None, refusals


# ---------------------------------------------------------------- tools

def tool_check(args):
    with tempfile.TemporaryDirectory() as work:
        src = Source(args, work)
        ok, errors, warnings, text = check(src, Path(work) / 'program.axiom')
        return {'ok': ok, 'errors': errors, 'warnings': warnings,
                'hints': hints_for(text)}


def tool_run(args):
    timeout = min(float(args.get('timeout_seconds') or 10), 120)
    stdin = args.get('input') or ''
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        src = Source(args, work)
        program, exe = work / 'program.axiom', work / 'program'
        ok, errors, warnings, text = check(src, program)
        if not ok:
            return {'stage': 'check', 'ok': False, 'errors': errors, 'warnings': warnings,
                    'hints': hints_for(text)}
        backend, refusals = native_compile(src, program, exe)
        if backend is None:
            return {'stage': 'native', 'ok': False, 'warnings': warnings, 'refusals': refusals,
                    'hints': hints_for(' '.join(x['message'] for x in refusals))
                    + ['The checker accepted the program; only the native realization is missing. '
                       'There is no interpreter to fall back to.']}
        runner = arm64_runner()
        if runner is None:
            return {'stage': 'run', 'ok': False, 'backend': backend,
                    'errors': [{'message': 'this machine cannot run ARM64 executables (install qemu-user)'}]}
        prefix, env = runner
        rundir = work / 'run'
        rundir.mkdir()
        try:
            r = run(prefix + [str(exe)], timeout=timeout, stdin=stdin.encode('utf-8'), cwd=rundir, env=env)
        except subprocess.TimeoutExpired as e:
            return {'stage': 'run', 'ok': False, 'backend': backend, 'exit': None,
                    'stdout': (e.stdout or b'').decode('utf-8', 'replace'),
                    'meaning': f'stopped after {timeout} seconds'}
        out = {'stage': 'run', 'ok': r.returncode == 0, 'backend': backend, 'exit': r.returncode,
               'meaning': EXIT_MEANING.get(r.returncode, 'stopped by the system (signal or crash)'),
               'stdout': r.stdout.decode('utf-8', 'replace'),
               'stderr': r.stderr.decode('utf-8', 'replace'), 'warnings': warnings}
        files = sorted(p.name for p in rundir.iterdir())
        if files:
            out['files_written'] = files
        return out


def tool_context(args):
    line, col = int(args.get('line', 0)), int(args.get('col', 1))
    with tempfile.TemporaryDirectory() as work:
        src = Source(args, work)
        r = run([sys.executable, '-I', str(AXC), str(src.path), f'--at={line}:{col}'])
        if r.returncode == 2:
            raise ToolError(r.stderr.decode('utf-8', 'replace').strip() or 'position outside the file')
        answer = json.loads(r.stdout.decode('utf-8'))
        if not args.get('include_catalog'):
            for key in ('builtins', 'app_calls', 'forms'):
                if key in answer:
                    answer[key] = f'left out ({len(answer[key])} entries): call again with include_catalog true'
        return answer


def tool_modules(args):
    r = run([sys.executable, '-I', str(AXC), '--modules'])
    mods = []
    for line in r.stdout.decode('utf-8').splitlines():
        parts = line.split()
        if parts:
            mods.append({'name': parts[0], 'file': os.path.relpath(parts[1], ROOT) if len(parts) > 1 else None})
    return {'modules': mods, 'next': 'axiom_interface with a name gives its exports and the exact header line'}


def tool_interface(args):
    name = args.get('name') or ''
    if not re.fullmatch(r'[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*', name):
        raise ToolError('name must be a module or namespace full name, like axiom.stats')
    r = run([sys.executable, '-I', str(AXC), '--interface', name])
    text = (r.stdout + r.stderr).decode('utf-8', 'replace').strip()
    if r.returncode != 0:
        raise ToolError(text)
    return {'interface': text}


def example_files():
    return sorted(EXAMPLES.glob('*.axc'))


def parse_example(path):
    text = path.read_text(encoding='utf-8')
    stdout = ''.join(l[3:] + '\n' for l in text.splitlines() if l.startswith('#> ') or l == '#>')
    stdin = ''.join(l[3:] + '\n' for l in text.splitlines() if l.startswith('#< '))
    m = re.search(r'^#exit (\d+)$', text, re.M)
    return {'name': path.stem, 'source': text, 'input': stdin, 'stdout': stdout,
            'exit': int(m.group(1)) if m else 0}


def tool_guide(args):
    return {'guide': GUIDE.read_text(encoding='utf-8')}


def tool_examples(args):
    return {'examples': [{'name': e['name'], 'source': e['source']} for e in map(parse_example, example_files())],
            'format': 'lines "#> text" are the expected output, "#< text" input lines, "#exit N" the exit code'}


OBJ = 'object'
SOURCE_PROPS = {
    'source': {'type': 'string', 'description': 'AXIOM program text (.axc notation)'},
    'path': {'type': 'string', 'description': 'or: a .axc file, relative to the repository root or absolute'},
}
TOOLS = [
    ('axiom_check', tool_check,
     'Check AXIOM source with the shared checker (domains, failures, effects, linear facts, recursion '
     'measures, match coverage, module pins). Returns ok, errors with line and column, warnings, and '
     'hints for the usual fix.',
     {'type': OBJ, 'properties': SOURCE_PROPS}),
    ('axiom_run', tool_run,
     'Check, compile to native ARM64 code and run an AXIOM program. Returns stdout, stderr, the exit '
     'code and its meaning, and which native compiler built it. No interpreter fallback: a program '
     'the native compilers cannot realize is reported with their reasons. The program runs in an '
     'empty temporary folder; files it writes there are listed and then removed.',
     {'type': OBJ, 'properties': dict(SOURCE_PROPS,
        input={'type': 'string', 'description': 'text given to the program as its input (lines for @In.line)'},
        timeout_seconds={'type': 'number', 'description': 'run time limit, default 10, at most 120'})}),
    ('axiom_context', tool_context,
     'What can be written at a position (line and col from 1): names in scope with their domains, '
     'linear facts known there, callable definitions with failures and effects, and checks the '
     'checker could not prove. Works on programs that do not compile yet.',
     {'type': OBJ, 'properties': dict(SOURCE_PROPS,
        line={'type': 'integer', 'minimum': 1}, col={'type': 'integer', 'minimum': 1},
        include_catalog={'type': 'boolean', 'description': 'also list every builtin, app call and form (large)'}),
      'required': ['line', 'col']}),
    ('axiom_modules', tool_modules,
     'List every module that can be used (full names such as axiom.stats).',
     {'type': OBJ, 'properties': {}}),
    ('axiom_interface', tool_interface,
     'Exports of a module (or a whole namespace) with their checked signatures, preconditions and '
     'the exact pinned header line to put at the top of a program, e.g. stats => axiom.stats#45fc4585c10e206f.',
     {'type': OBJ, 'properties': {'name': {'type': 'string', 'description': 'full name, e.g. axiom.stats'}},
      'required': ['name']}),
    ('axiom_guide', tool_guide,
     'The compact AXIOM writing guide for models (same as resource axiom://guide).',
     {'type': OBJ, 'properties': {}}),
    ('axiom_examples', tool_examples,
     'Small AXIOM programs with their expected output, each checked by running it natively.',
     {'type': OBJ, 'properties': {}}),
]
TOOL_FN = {name: fn for name, fn, _, _ in TOOLS}


def resources():
    items = [('axiom://guide', 'AXIOM writing guide for models', GUIDE, 'text/markdown'),
             ('axiom://manual', 'AXIOM language manual (full reference)', MANUAL, 'text/markdown'),
             ('axiom://native-gaps', 'What native code does not cover yet', GAPS, 'text/markdown')]
    for f in example_files():
        items.append((f'axiom://examples/{f.stem}', f'Example {f.stem}', f, 'text/plain'))
    return items


# ---------------------------------------------------------------- protocol

class RpcError(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


def meta_version(params):
    meta = (params or {}).get('_meta') or {}
    return meta.get('io.modelcontextprotocol/protocolVersion')


class Server:
    def __init__(self):
        self.legacy = None          # the version negotiated by initialize, if the client used it

    def complete(self, result):
        result = dict(result)
        result.setdefault('resultType', 'complete')
        meta = dict(result.get('_meta') or {})
        meta['io.modelcontextprotocol/serverInfo'] = SERVER_INFO
        result['_meta'] = meta
        return result

    def handle(self, msg):
        """One JSON-RPC message in, the answer out (None for notifications)."""
        if not isinstance(msg, dict) or msg.get('jsonrpc') != '2.0' or 'method' not in msg:
            return {'jsonrpc': '2.0', 'id': msg.get('id') if isinstance(msg, dict) else None,
                    'error': {'code': -32600, 'message': 'Invalid Request'}}
        rid, method, params = msg.get('id'), msg['method'], msg.get('params') or {}
        if 'id' not in msg:
            return None                 # notifications (initialized, cancelled) need no answer
        try:
            result = self.dispatch(method, params)
            return {'jsonrpc': '2.0', 'id': rid, 'result': result}
        except RpcError as e:
            err = {'code': e.code, 'message': e.message}
            if e.data is not None:
                err['data'] = e.data
            return {'jsonrpc': '2.0', 'id': rid, 'error': err}
        except Exception as e:          # a bug here must not end the session
            return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32603, 'message': f'internal error: {e}'}}

    def dispatch(self, method, params):
        if method == 'initialize':
            asked = params.get('protocolVersion')
            self.legacy = asked if asked in LEGACY else LEGACY[0]
            return {'protocolVersion': self.legacy,
                    'capabilities': {'tools': {}, 'resources': {}},
                    'serverInfo': SERVER_INFO, 'instructions': INSTRUCTIONS}
        if method == 'server/discover':
            return self.complete(dict({'supportedVersions': MODERN + LEGACY,
                                       'capabilities': {'tools': {}, 'resources': {}},
                                       'instructions': INSTRUCTIONS}, **CACHE))
        version = meta_version(params)
        if version is not None and version not in MODERN + LEGACY:
            raise RpcError(-32022, 'Unsupported protocol version',
                           {'supported': MODERN + LEGACY, 'requested': version})
        if method == 'ping':
            return {}
        if method == 'tools/list':
            return self.complete(dict({'tools': [
                {'name': n, 'description': d, 'inputSchema': s} for n, _, d, s in TOOLS]}, **CACHE))
        if method == 'tools/call':
            name = params.get('name')
            if name not in TOOL_FN:
                raise RpcError(-32602, f'unknown tool: {name}')
            try:
                value = TOOL_FN[name](params.get('arguments') or {})
                is_error = False
            except ToolError as e:
                value, is_error = {'error': str(e)}, True
            except subprocess.TimeoutExpired:
                value, is_error = {'error': 'a toolchain step took too long'}, True
            return self.complete({'content': [{'type': 'text', 'text': json.dumps(value, indent=1, ensure_ascii=False)}],
                                  'structuredContent': value, 'isError': is_error})
        if method == 'resources/list':
            return self.complete(dict({'resources': [
                {'uri': u, 'name': n, 'mimeType': m} for u, n, _, m in resources()]}, **CACHE))
        if method == 'resources/read':
            uri = params.get('uri')
            for u, _, path, mime in resources():
                if u == uri:
                    return self.complete(dict({'contents': [{'uri': u, 'mimeType': mime,
                                                             'text': path.read_text(encoding='utf-8')}]}, **CACHE))
            raise RpcError(-32602, f'resource not found: {uri}')
        raise RpcError(-32601, f'method not found: {method}')


def serve():
    server = Server()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            answer = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}}
        else:
            answer = server.handle(msg)
        if answer is not None:
            sys.stdout.write(json.dumps(answer, ensure_ascii=False) + '\n')
            sys.stdout.flush()
    return 0


# ---------------------------------------------------------------- self-check

def self_check():
    """Every guide example through the real tools, then the protocol over a real stdio session."""
    failures = 0
    for f in example_files():
        e = parse_example(f)
        got = tool_run({'path': str(f), 'input': e['input'], 'timeout_seconds': 60})
        good = got.get('stage') == 'run' and got.get('exit') == e['exit'] and got.get('stdout') == e['stdout'] \
            and not got.get('warnings')
        print(f"{'PASS' if good else 'FAIL'} example {e['name']} ({got.get('backend', got.get('stage'))})", flush=True)
        if not good:
            failures += 1
            print(json.dumps(got, indent=1), flush=True)
    m = 'axiom/'
    session = [
        {'jsonrpc': '2.0', 'id': 1, 'method': 'server/discover', 'params': {'_meta': {
            'io.modelcontextprotocol/protocolVersion': '2026-07-28'}}},
        {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list', 'params': {}},
        {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'axiom_check', 'arguments': {
            'source': 'main = >Out 5\n'}}},
        {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'axiom_run', 'arguments': {
            'source': 'main = >Out enc(Dec, 6 * 7) ++ "\\n"\n'}}},
        {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': {'name': 'axiom_interface', 'arguments': {
            'name': 'axiom.stats'}}},
        {'jsonrpc': '2.0', 'id': 6, 'method': 'tools/list', 'params': {'_meta': {
            'io.modelcontextprotocol/protocolVersion': '1900-01-01'}}},
        {'jsonrpc': '2.0', 'id': 7, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18',
            'capabilities': {}, 'clientInfo': {'name': 'self-check', 'version': '0'}}},
        {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
        {'jsonrpc': '2.0', 'id': 8, 'method': 'resources/read', 'params': {'uri': 'axiom://guide'}},
        {'jsonrpc': '2.0', 'id': 9, 'method': 'tools/call', 'params': {'name': 'axiom_context', 'arguments': {
            'source': 'f(n:N) = n + 1\nmain = >Out enc(Dec, f(2))\n', 'line': 1, 'col': 10}}},
    ]
    p = subprocess.run([sys.executable, '-I', str(Path(__file__).resolve())],
                       input=''.join(json.dumps(s) + '\n' for s in session).encode(),
                       capture_output=True, timeout=600)
    answers = {a.get('id'): a for a in map(json.loads, p.stdout.decode().splitlines())}

    def expect(label, cond):
        nonlocal failures
        print(f"{'PASS' if cond else 'FAIL'} protocol {label}", flush=True)
        failures += 0 if cond else 1

    def sc(i):
        return answers.get(i, {}).get('result', {}).get('structuredContent', {})

    expect('discover lists 2026-07-28', '2026-07-28' in answers.get(1, {}).get('result', {}).get('supportedVersions', []))
    expect('tools/list names every tool',
           [t['name'] for t in answers.get(2, {}).get('result', {}).get('tools', [])] == [t[0] for t in TOOLS])
    expect('check reports the error and a hint',
           sc(3).get('ok') is False and sc(3).get('errors', [{}])[0].get('line') == 1 and any('enc(Dec' in h for h in sc(3).get('hints', [])))
    expect('run prints 42 natively', sc(4).get('stdout') == '42\n' and sc(4).get('exit') == 0)
    expect('interface gives the pinned header', 'stats => axiom.stats#' in sc(5).get('interface', ''))
    expect('unsupported version is refused', answers.get(6, {}).get('error', {}).get('code') == -32022)
    expect('initialize negotiates 2025-06-18', answers.get(7, {}).get('result', {}).get('protocolVersion') == '2025-06-18')
    expect('no answer to a notification', None not in answers and len(answers) == 9)
    expect('guide resource', answers.get(8, {}).get('result', {}).get('contents', [{}])[0].get('text', '').startswith('# '))
    expect('context names the parameter', any(n.get('name') == 'n' for i in sc(9).get('instances', []) for n in i.get('names', [])))
    print(f'{failures} failure(s)')
    return 1 if failures else 0


if __name__ == '__main__':
    if '--self-check' in sys.argv[1:]:
        sys.exit(self_check())
    sys.exit(serve())
