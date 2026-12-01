#!/usr/bin/env python3
"""axc1 - legacy AXIOM-C subset to engine binary format 1 (kept for the format-1 fixtures).

Host tooling only: it translates AXIOM-C source into engine bytes; it never runs the program
and never evaluates it at compile time. Supported subset = what engine registry revision 1 can
realize (manual section 11a):

    even(n)            I -> B          engine ID 1
    enc(BoolText, b)   B -> Text       engine ID 2
    a + b              I, I -> I       engine ID 5   (exact; N + N : N)
    enc(Dec, n)        I -> Text       engine ID 6
    >Out t             Text -> ()      engine ID 3   (F: !Io)
    end of main                        engine ID 4

Plus: integer, Boolean and text literals, immutable bindings (x = e;), '#' comments.
Usage:  axc.py source.axc -o program.axiom [--review]
"""
import sys, re

class CompileError(Exception):
    pass

# ---------------------------------------------------------------- lexer
TOKEN = re.compile(r'''
  (?P<ws>[ \t\r\n]+) | (?P<comment>\#[^\n]*) |
  (?P<int>-?[0-9]+) | (?P<text>"(?:[^"\\]|\\.)*") |
  (?P<name>[A-Za-z_][A-Za-z0-9_]*) | (?P<sym>[=;(),>]) | (?P<other>\.\.|//|->|[-+*/%\[\]:.?|!'@{}<])
''', re.X)

def lex(src):
    pos, out = 0, []
    while pos < len(src):
        m = TOKEN.match(src, pos)
        if not m:
            raise CompileError(f"{where(src, pos)}: unexpected character {src[pos]!r}")
        kind = m.lastgroup
        if kind not in ('ws', 'comment'):
            out.append((kind, m.group(), pos))
        pos = m.end()
    out.append(('eof', '', pos))
    return out

def where(src, pos):
    line = src.count('\n', 0, pos) + 1
    col = pos - (src.rfind('\n', 0, pos) + 1) + 1
    return f"line {line}:{col}"

# ---------------------------------------------------------------- parser -> AST
# AST nodes: ('int', v, pos) ('bool', v, pos) ('text', s, pos) ('var', name, pos)
#            ('call', fname, [args], pos) ('write', dev, expr, pos)
class Parser:
    def __init__(self, src):
        self.src, self.toks, self.i = src, lex(src), 0
    def peek(self):
        return self.toks[self.i]
    def take(self, kind=None, value=None):
        t = self.toks[self.i]
        if (kind and t[0] != kind) or (value is not None and t[1] != value):
            if t[0] == 'other':
                raise CompileError(f"{where(self.src, t[2])}: '{t[1]}' is AXIOM-C (manual v0.4.1) but has "
                                   "no engine realization yet")
            want = value or kind
            raise CompileError(f"{where(self.src, t[2])}: expected {want!r}, found {t[1] or 'end of file'!r}")
        self.i += 1
        return t
    def program(self):
        defs = {}
        while self.peek()[0] != 'eof':
            name = self.take('name')
            if self.peek()[1] == '(':
                raise CompileError(f"{where(self.src, name[2])}: capabilities with parameters are not "
                                   "realizable on engine revision 1 (no call/return); only 'main' is supported")
            self.take('sym', '=')
            if name[1] in defs:
                raise CompileError(f"{where(self.src, name[2])}: '{name[1]}' defined twice")
            defs[name[1]] = self.body()
        if 'main' not in defs:
            raise CompileError("no 'main' definition")
        extra = [d for d in defs if d != 'main']
        if extra:
            raise CompileError(f"only 'main' is supported on engine revision 1; also found: {', '.join(extra)}")
        return defs['main']
    def body(self):
        items = [self.item()]
        while self.peek()[1] == ';':          # ';' continues the body; a new definition has none
            self.take()
            if self.peek()[0] == 'eof': break
            items.append(self.item())
        return items
    def item(self):
        t = self.peek()
        if t[0] == 'name' and self.toks[self.i+1][1] == '=':
            self.take(); self.take('sym', '=')
            return ('bind', t[1], self.expr(), t[2])
        return ('expr', self.expr(), t[2])
    def expr(self):
        left = self.primary()
        while self.peek()[1] == '+':
            t = self.take()
            left = ('add', left, self.primary(), t[2])
        return left
    def primary(self):
        t = self.peek()
        if t[1] == '>':
            self.take()
            dev = self.take('name')
            return ('write', dev[1], self.expr(), t[2])
        if t[0] == 'int':
            self.take(); return ('int', int(t[1]), t[2])
        if t[0] == 'text':
            self.take(); return ('text', unescape(self.src, t), t[2])
        if t[0] == 'name':
            self.take()
            if t[1] in ('true', 'false'):
                return ('bool', t[1] == 'true', t[2])
            if self.peek()[1] == '(':
                self.take()
                args = []
                if self.peek()[1] != ')':
                    args.append(self.arg())
                    while self.peek()[1] == ',':
                        self.take(); args.append(self.arg())
                self.take('sym', ')')
                return ('call', t[1], args, t[2])
            return ('var', t[1], t[2])
        if t[0] == 'other':
            raise CompileError(f"{where(self.src, t[2])}: '{t[1]}' is AXIOM-C (manual v0.4.1) but has no "
                               "engine realization yet")
        raise CompileError(f"{where(self.src, t[2])}: expected an expression, found {t[1] or 'end of file'!r}")
    def arg(self):
        t = self.peek()
        if t[0] == 'name' and t[1] in REPRESENTATIONS:
            self.take(); return ('repr', t[1], t[2])
        return self.expr()

ESCAPES = {'n': '\n', 't': '\t', '"': '"', '\\': '\\'}
def unescape(src, tok):
    body, out, i = tok[1][1:-1], [], 0
    while i < len(body):
        if body[i] == '\\':
            if body[i+1] not in ESCAPES:
                raise CompileError(f"{where(src, tok[2] + 1 + i)}: unknown escape '\\{body[i+1]}'")
            out.append(ESCAPES[body[i+1]]); i += 2
        else:
            out.append(body[i]); i += 1
    return ''.join(out)

INTS = ('U8', 'N', 'I')
REPRESENTATIONS = {'BoolText', 'Dec', 'Hex2', 'Utf8'}

# ---------------------------------------------------------------- binary helpers
def uv(n):
    out = bytearray()
    while True:
        b, n = n & 127, n >> 7
        if n: out.append(b | 128)
        else: out.append(b); return bytes(out)
def zz(n):
    return uv(2 * n if n >= 0 else -2 * n - 1)

# ---------------------------------------------------------------- checker + code generator
# Values during lowering: ('lit_int', v) ('lit_bool', v) ('const', index) ('slot', index, type)
class Compiler:
    def __init__(self, src):
        self.src = src
        self.consts, self.const_index = [], {}
        self.slots = 0
        self.records, self.used = [], set()
        self.env = {}                      # immutable bindings: name -> (value, type)
        self.memo = {}                     # pure computations already emitted
        self.review = []                   # (line, type, F, E)
    def err(self, pos, msg):
        raise CompileError(f"{where(self.src, pos)}: {msg}")
    def const(self, s):
        if s not in self.const_index:
            self.const_index[s] = len(self.consts); self.consts.append(s)
        return self.const_index[s]
    def new_slot(self, typ):
        if self.slots >= 1024: raise CompileError("more than 1024 working slots")
        self.slots += 1
        return ('slot', self.slots - 1, typ)
    def emit(self, cap, out_slot, *args):
        self.used.add(cap)
        body = uv(cap) + (uv(out_slot) if out_slot is not None else b'') + b''.join(map(self.encode_arg, args))
        self.records.append(uv(len(body)) + body)
    def pure(self, cap, args, typ):
        """Pure capability: identical capability + identical inputs = identical value. Slots are never
        overwritten by compiled code, so an earlier result can be reused instead of recomputed."""
        key = (cap,) + tuple(self.encode_arg(a) for a in args)
        if key not in self.memo:
            out = self.new_slot(typ); self.emit(cap, out[1], *args); self.memo[key] = out
        return self.memo[key]
    def encode_arg(self, v):
        if v is None: return b''
        kind = v[0]
        if kind == 'slot': return b'\x00' + uv(v[1])
        if kind == 'lit_int': return b'\x01' + zz(v[1])
        if kind == 'const': return b'\x02' + uv(v[1])
        if kind == 'lit_bool': return b'\x04' if v[1] else b'\x03'
        raise AssertionError(v)
    @staticmethod
    def typ(v):
        return {'lit_int': 'I' if v[0] == 'lit_int' and v[1] < 0 else 'N',
                'lit_bool': 'B', 'const': 'Text'}.get(v[0]) if v[0] != 'slot' else v[2]
    # returns (value, type, failures, effects)
    def lower(self, e):
        k = e[0]
        if k == 'int':  return ('lit_int', e[1]), ('N' if e[1] >= 0 else 'I'), set(), set()
        if k == 'bool': return ('lit_bool', e[1]), 'B', set(), set()
        if k == 'text': return ('const', self.const(e[1])), 'Text', set(), set()
        if k == 'var':
            if e[1] not in self.env: self.err(e[2], f"unknown name '{e[1]}'")
            v, t = self.env[e[1]]
            return v, t, set(), set()
        if k == 'repr': self.err(e[2], f"representation '{e[1]}' used outside enc/dec")
        if k == 'add':
            a, ta, fa, xa = self.lower(e[1]); b, tb, fb, xb = self.lower(e[2])
            for t in (ta, tb):
                if t not in INTS: self.err(e[3], f"'+' expects integers, got {t}")
            rt = 'N' if ta in ('U8', 'N') and tb in ('U8', 'N') else 'I'   # closure (manual 2)
            return self.pure(5, [a, b], rt), rt, fa | fb, xa | xb
        if k == 'write':
            if e[1] != 'Out': self.err(e[3], f"device '{e[1]}' has no engine realization (only Out)")
            v, t, f, fx = self.lower(e[2])
            if t != 'Text': self.err(e[3], f">Out expects Text, got {t}")
            self.emit(3, None, v)
            return None, '()', f | {'!Io'}, fx | {'>Out'}
        if k == 'call':
            name, args, pos = e[1], e[2], e[3]
            if name == 'even':
                if len(args) != 1: self.err(pos, "even takes 1 argument")
                v, t, f, fx = self.lower(args[0])
                if t not in ('U8', 'N', 'I'): self.err(pos, f"even expects an integer, got {t}")
                return self.pure(1, [v], 'B'), 'B', f, fx
            if name == 'enc':
                if len(args) != 2 or args[0][0] != 'repr':
                    self.err(pos, "enc expects (Representation, value)")
                rep = args[0][1]
                if rep not in ('BoolText', 'Dec'):
                    self.err(pos, f"enc({rep}, ...) has no engine realization (only BoolText, Dec)")
                v, t, f, fx = self.lower(args[1])
                if rep == 'BoolText' and t != 'B': self.err(pos, f"enc(BoolText, b) expects B, got {t}")
                if rep == 'Dec' and t not in INTS: self.err(pos, f"enc(Dec, n) expects an integer, got {t}")
                return self.pure(2 if rep == 'BoolText' else 6, [v], 'Text'), 'Text', f, fx
            known = {'sum', 'mean', 'split', 'join', 'sort', 'len', 'sample', 'shuffle', 'dec'}
            if name in known:
                self.err(pos, f"'{name}' is in the manual (11b) but has no engine realization yet")
            self.err(pos, f"unknown capability '{name}' (not in the capability index)")
        raise AssertionError(e)
    def compile(self, items):
        for it in items:
            line = where(self.src, it[-1]).split(':')[0]
            if it[0] == 'bind':
                _, name, e, pos = it
                if name in self.env: self.err(pos, f"'{name}' already bound (bindings are immutable)")
                v, t, f, fx = self.lower(e)
                if v is None: self.err(pos, "an effect has no value to bind")
                self.env[name] = (v, t)        # literals bind by substitution (referential transparency)
                self.review.append((line, f"{name} : {t}", f, fx))
            else:
                v, t, f, fx = self.lower(it[1])
                self.review.append((line, t, f, fx))
        self.emit(4, None, None)
        header = b'AXM\x01' + uv(1) + uv(self.slots) + uv(len(self.consts))
        for s in self.consts:
            data = s.encode('utf-8'); header += b'\x01' + uv(len(data)) + data
        header += uv(len(self.used)) + b''.join(uv(c) + uv(1) for c in sorted(self.used))
        return header + b''.join(self.records)

def main(argv):
    args = [a for a in argv[1:] if not a.startswith('--')]
    review = '--review' in argv
    if len(args) != 3 or args[1] != '-o':
        print("usage: axc.py source.axc -o program.axiom [--review]", file=sys.stderr); return 2
    src = open(args[0], encoding='utf-8').read()
    try:
        c = Compiler(src)
        code = c.compile(Parser(src).program())
    except CompileError as e:
        print(f"{args[0]}: {e}", file=sys.stderr); return 1
    open(args[2], 'wb').write(code)
    if review:
        allF = set().union(*(r[2] for r in c.review)) if c.review else set()
        allE = [x for r in c.review for x in sorted(r[3])]
        for line, t, f, fx in c.review:
            print(f"  {line:8} {t:12} F {sorted(f) or '{}'}  E {sorted(fx) or '{}'}")
        print(f"  main: F {sorted(allF) or '{}'}  E {allE or '{}'} (canonical order)  "
              f"capabilities {sorted(c.used)}  {len(code)} bytes")
    return 0

if __name__ == '__main__':
    sys.exit(main(sys.argv))
