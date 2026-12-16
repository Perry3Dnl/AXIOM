"""AXIOM-C lexer and parser (manual v0.4.4). Produces Node trees; no semantics here."""
import re

class CompileError(Exception):
    pass

class Node:
    __slots__ = ('kind', 'pos', 'f')
    def __init__(self, kind, pos, **f):
        self.kind, self.pos, self.f = kind, pos, f
    def __getattr__(self, k):
        try: return self.f[k]
        except KeyError: raise AttributeError(k)
    def __repr__(self):
        return f"{self.kind}{self.f}"

TOKEN = re.compile(r'''
  (?P<ws>[ \t\r\n]+) | (?P<pin>(?<=[A-Za-z0-9_])\#[0-9a-f]+(?![A-Za-z0-9_])) | (?P<comment>\#[^\n]*) |
  (?P<int>[0-9]+) | (?P<text>"(?:[^"\\]|\\.)*") | (?P<char>'(?:[^'\\]|\\.)') |
  (?P<name>[A-Za-z_][A-Za-z0-9_]*) |
  (?P<sym>→|->|<-|\.\.|//|\+\+|==|!=|<=|>=|[-+*/%=;(),\[\]{}:.?|!@<>])
''', re.X)
ESC = {'n': '\n', 't': '\t', '"': '"', "'": "'", '\\': '\\'}
KEYWORDS = {'need', 'and', 'or', 'not', 'true', 'false', 'as', 'by'}

def where(src, pos):
    """line:col of offset pos in src (callers subtract their source's base offset first)."""
    line = src.count('\n', 0, pos) + 1
    return f"line {line}:{pos - (src.rfind(chr(10), 0, pos) + 1) + 1}"

def unescape(src, body, pos):
    out, i = [], 0
    while i < len(body):
        if body[i] == '\\':
            if i + 1 >= len(body) or body[i+1] not in ESC:
                raise CompileError(f"{where(src, pos + i)}: unknown escape '\\{body[i+1:i+2]}'")
            out.append(ESC[body[i+1]]); i += 2
        else:
            out.append(body[i]); i += 1
    return ''.join(out)

def lex(src, base=0):
    """Tokens (kind, value, position); positions are offsets into src plus base, so that several
    sources (a program and the modules it uses) share one position space."""
    pos, out = 0, []
    while pos < len(src):
        m = TOKEN.match(src, pos)
        if not m:
            raise CompileError(f"{where(src, pos)}: unexpected character {src[pos]!r}")
        k = m.lastgroup
        if k not in ('ws', 'comment'):
            v = m.group()
            if k == 'pin': v = v[1:]
            elif k == 'text': v = unescape(src, v[1:-1], pos + 1)
            elif k == 'char':
                v = unescape(src, v[1:-1], pos + 1)
                if len(v) != 1: raise CompileError(f"{where(src, pos)}: a character literal holds one character")
            elif k == 'name' and v in KEYWORDS: k = 'kw'
            elif k == 'sym' and v == '->': v = '→'
            out.append((k, v, pos + base))
        pos = m.end()
    out.append(('eof', '', pos + base))
    return out

class Parser:
    def __init__(self, src, base=0, label=''):
        self.src, self.base, self.label = src, base, label
        try: self.t = lex(src, base)
        except CompileError as e: raise CompileError(label + str(e))
        self.i = 0
        self.no_colon = 0          # inside record literals ':' separates fields
        self.artifacts = []        # (relative path, full SHA-256, source position)
        self.uses = []             # (path, pinned identity or None, [(name, local name, pos)], pos, token index of path)
        self.exports = set()       # exported definition and type names
        self.headers = []          # Header, in source order (modules v2: alias => full.name#pin @E)
        self.aliases = set()       # header alias names; 'alias.member' in a body or type is a qualified name
        self.check_pins()
    # ---------------------------------------------------------- helpers
    def peek(self, k=0): return self.t[min(self.i + k, len(self.t) - 1)]
    def at(self, v, k=0): return self.t[self.i + k][1] == v and self.t[self.i + k][0] in ('sym', 'kw')
    def err(self, msg, tok=None):
        tok = tok or self.peek()
        raise CompileError(f"{self.label}{where(self.src, tok[2] - self.base)}: {msg}")
    def take(self, v=None, kind=None):
        tok = self.peek()
        if (v is not None and not (tok[1] == v and tok[0] in ('sym', 'kw'))) or (kind and tok[0] != kind):
            self.err(f"expected {v or kind!r}, found {tok[1] or 'end of file'!r}")
        self.i += 1
        return tok
    # ---------------------------------------------------------- header (modules v2)
    def check_pins(self):
        """A '#' that touches the name before it ('perry.stats#9f2c…') is a module pin; it is allowed only
        at the end of a module name in a header line. Anywhere else, say so (a comment needs a space)."""
        t = self.t
        for i, tok in enumerate(t):
            if tok[0] != 'pin': continue
            j = i - 1
            while j >= 2 and t[j][0] == 'name' and t[j - 1][:2] == ('sym', '.'): j -= 2
            if not (j >= 2 and t[j][0] == 'name' and t[j - 1][:2] == ('sym', '>') and t[j - 2][:2] == ('sym', '=')):
                self.err(f"'#{tok[1]}' touches the name before it, so it reads as a module pin; pins belong only "
                         f"at the end of a header line (alias => full.name#pin). For a comment, put a space before '#'", tok)
    def at_header(self):
        """alias => full.name …  ('=>' is '=' directly followed by '>'; the module name has a dot, which
        no definition can start with, so 'main =>Out "x"' is still a definition)."""
        t0, t1, t2, t3, t4 = (self.peek(k) for k in range(5))
        return (t0[0] == 'name' and t1[:2] == ('sym', '=') and t2[:2] == ('sym', '>') and t2[2] == t1[2] + 1
                and t3[0] == 'name' and t4[:2] == ('sym', '.'))
    def header(self, seen_defs):
        a = self.take(kind='name')
        if seen_defs:
            self.err("header lines (alias => full.name#pin) go at the top of the file, before the first definition", a)
        if not NAME_PART.fullmatch(a[1]):
            self.err(f"a header alias is lowercase letters, digits and '_', starting with a letter; '{a[1]}' is not", a)
        if a[1] in self.aliases: self.err(f"alias '{a[1]}' is declared twice in the header", a)
        self.take('='); self.take('>')
        first = self.i; parts = [self.take(kind='name')]
        while self.at('.'):
            self.take('.'); parts.append(self.take(kind='name'))
        for p in parts:
            if not NAME_PART.fullmatch(p[1]):
                self.err(f"each part of a module name is lowercase letters, digits and '_', starting with a letter; '{p[1]}' is not", p)
        name = '.'.join(p[1] for p in parts)
        if any(h.name == name for h in self.headers): self.err(f"module {name} is named twice in the header", parts[0])
        pin = None
        if self.peek()[0] == 'pin':
            pin = self.take()
            if not 12 <= len(pin[1]) <= 64:
                self.err(f"a pin is 12 to 64 lowercase hex digits; '#{pin[1]}' has {len(pin[1])}", pin)
        last = self.i - 1
        effects = []
        while (self.at('@') or self.at('>')) and self.peek(1)[0] == 'name':
            e = self.take(); effects.append(e[1] + self.take(kind='name')[1])
        self.aliases.add(a[1])
        self.headers.append(Header(a[1], name, pin[1] if pin else None, effects, a[2], first, last))
    # ---------------------------------------------------------- program
    def program(self):
        defs, types = [], {}
        while self.peek()[0] != 'eof':
            if self.at_header():
                self.header(bool(defs or types)); continue
            # Artifact declarations are module metadata, never executable code.
            if self.peek()[:2] == ('name', 'artifact') and self.peek(1)[0] == 'text':
                token = self.take(kind='name')
                if defs or types: self.err("artifact declarations go before definitions", token)
                path = self.take(kind='text')
                digest = self.take(kind='text')
                if not re.fullmatch(r'[0-9a-f]{64}', digest[1]):
                    self.err("artifact requires a full lowercase SHA-256 digest", digest)
                self.artifacts.append((path[1], digest[1], token[2]))
                continue
            # module forms; 'use' and 'export' are words only in these positions, never reserved
            if self.peek()[:2] == ('name', 'use') and self.peek(1)[0] == 'text':
                self.use(); continue
            export = self.peek()[:2] == ('name', 'export') and self.peek(1)[0] == 'name'
            if export: self.i += 1
            name = self.take(kind='name')
            if export:
                if name[1] in self.exports: self.err(f"'{name[1]}' exported twice", name)
                self.exports.add(name[1])
            if name[1][0].isupper() and self.at('='):          # type alias: Name = Type
                self.take('=')
                if name[1] in types: self.err(f"type '{name[1]}' defined twice", name)
                types[name[1]] = self.type_()
                continue
            params = []
            if self.at('('):
                self.take('(')
                if not self.at(')'):
                    params.append(self.param())
                    while self.at(','):
                        self.take(','); params.append(self.param())
                self.take(')')
            names = [pn for pn, _, _ in params]
            if len(names) != len(set(names)):
                self.err("duplicate parameter name in definition", name)
            ann = None
            if self.at(':'):
                self.take(':'); ann = self.type_()
            fails, effects = None, None             # declared failures !F and effects @E / >E
            while self.at('!') or self.at('@') or self.at('>'):
                t = self.take()
                n = self.take(kind='name')[1]
                if t[1] == '!': fails = (fails or set()) | {n}
                else: effects = (effects or set()) | {t[1] + n}
            self.take('=')
            defs.append(Node('def', name[2], name=name[1], params=params, ann=ann, fails=fails, effects=effects,
                             export=export, body=self.body()))
        return defs, types
    def use(self):
        """use "path" ["identity"] (name, name as local, TypeName, ...)"""
        u = self.take(kind='name'); path = self.peek(); ptok = self.i; self.i += 1
        pin = None
        if self.peek()[0] == 'text':
            pin = self.take()
            if not re.fullmatch(r'[0-9a-f]{12,64}', pin[1]):
                self.err("a pinned module identity is 12 to 64 lowercase hex digits", pin)
            pin = pin[1]
        self.take('('); items = []
        while True:
            n = self.take(kind='name'); local = n[1]
            if self.peek()[:2] == ('kw', 'as'):
                self.take('as'); local = self.take(kind='name')[1]
            items.append((n[1], local, n[2]))
            if not self.at(','): break
            self.take(',')
        self.take(')')
        self.uses.append((path[1], pin, items, u[2], ptok))
    def param(self):
        n = self.take(kind='name')
        t = None
        if self.at(':'):
            self.take(':'); t = self.type_()
        return (n[1], t, n[2])
    def type_(self):
        tok = self.peek()
        if self.at('{'):
            self.take('{'); fields = []
            while not self.at('}'):
                names = [self.take(kind='name')[1]]
                while self.at(','):                      # {r,g,b:U8}
                    self.take(',')
                    if self.peek(1)[1] in (',', ':'):
                        names.append(self.take(kind='name')[1])
                    else: break
                self.take(':'); t = self.type_()
                fields += [(n, t) for n in names]
                if self.at(','): self.take(',')
            self.take('}')
            return ('RecT', tuple(fields))
        n = self.take(kind='name')[1]
        if n in self.aliases and self.at('.') and self.peek(1)[0] == 'name':
            self.take('.'); n = n + '.' + self.take()[1]               # alias.Type
        if self.at('['):
            self.take('['); inner = self.type_(); self.take(']')
            t = ('SeqT', n, inner)
        else:
            t = ('NameT', n, tok[2])
        if self.at('|') and self.no_colon == 0 and False:
            pass
        return t
    def body(self):
        items = []
        while True:
            tok = self.peek()
            if self.at('need'):
                self.take('need'); cond = self.expr(); self.take('!')
                f = self.take(kind='name')
                items.append(Node('need', tok[2], cond=cond, fail=f[1], end=f[2] + len(f[1])))
            elif tok[0] == 'name' and self.at('=', 1):
                self.i += 2
                items.append(Node('bind', tok[2], name=tok[1], expr=self.expr()))
            else:
                items.append(Node('stmt', tok[2], expr=self.expr()))
            if not self.at(';'): break
            items[-1].f['after'] = self.peek()[2] + 1    # just past the ';' (axc --at: later names are in scope)
            self.take(';')
        if items[-1].kind != 'stmt':
            self.err("a body must end with an expression", (0, '', items[-1].pos))
        return items
    # ---------------------------------------------------------- expressions
    def expr(self):
        # lambda: x -> e  |  (a, b) -> e
        if self.peek()[0] == 'name' and self.at('→', 1):
            n = self.take(); self.take('→')
            return Node('lam', n[2], params=[n[1]], body=self.lambda_body())
        if self.at('('):
            j = self.i + 1; names = []
            while self.t[j][0] == 'name':
                names.append(self.t[j][1]); j += 1
                if self.t[j][1] == ',': j += 1
                else: break
            if self.t[j][1] == ')' and self.t[j+1][1] == '→':
                pos = self.peek()[2]; self.i = j + 2
                if len(names) != len(set(names)):
                    self.err("duplicate parameter name in lambda", self.t[j])
                return Node('lam', pos, params=names, body=self.lambda_body())
        e = self.or_()
        if self.at('?'):
            q = self.take('?'); arms = [self.arm()]
            while self.at('|') and self.arm_follows():
                self.take('|'); arms.append(self.arm())
            e = Node('match', q[2], subject=e, arms=arms)
        return e
    def lambda_body(self):
        """A lambda body is one expression, or a full body (with ';') when it starts with need or a binding."""
        if self.at('need') or (self.peek()[0] == 'name' and self.at('=', 1)):
            return self.body()
        return [Node('stmt', self.peek()[2], expr=self.expr())]
    def arm_follows(self):
        k = 1
        tok = self.peek(k)
        if tok[1] == '!':
            k += 2
        elif tok[1] == '-' and self.peek(k+1)[0] == 'int':
            k += 2
        else:
            k += 1
        return self.peek(k)[1] == '→'
    def arm(self):
        tok = self.peek()
        if self.at('!'):
            self.take('!')
            n = self.take(kind='name')[1]
            pat = ('fail', None if n == '_' else n)
        elif tok[0] == 'int': self.i += 1; pat = ('lit', int(tok[1]))
        elif self.at('-') and self.peek(1)[0] == 'int': self.i += 2; pat = ('lit', -int(self.t[self.i-1][1]))
        elif self.at('true') or self.at('false'): self.i += 1; pat = ('lit', tok[1] == 'true')
        elif tok[0] == 'text': self.i += 1; pat = ('lit', tok[1])
        elif tok[0] == 'char': self.i += 1; pat = ('litch', tok[1])
        elif tok[0] == 'name': self.i += 1; pat = ('any', None) if tok[1] == '_' else ('var', tok[1])
        else: self.err("expected a pattern")
        self.take('→')
        if self.peek()[0] == 'name' and self.at('→', 1) or self.at('('):
            body = self.expr_noarm()
        else:
            body = self.expr_noarm()
        return (pat, body, tok[2])
    def expr_noarm(self):
        """An arm body: a full expression except that a nested match must be parenthesized."""
        if self.peek()[0] == 'name' and self.at('→', 1):
            return self.expr()
        return self.or_()
    def or_(self):
        e = self.and_()
        while self.at('or'):
            t = self.take(); e = Node('or', t[2], a=e, b=self.and_())
        return e
    def and_(self):
        e = self.not_()
        while self.at('and'):
            t = self.take(); e = Node('and', t[2], a=e, b=self.not_())
        return e
    def not_(self):
        if self.at('not'):
            t = self.take(); return Node('not', t[2], a=self.not_())
        return self.cmp()
    def cmp(self):
        e = self.range_()
        for op in ('==', '!=', '<=', '>=', '<', '>'):
            if self.at(op):
                t = self.take(); return Node('cmp', t[2], op=op, a=e, b=self.range_())
        return e
    def range_(self):
        e = self.add()
        if self.at('..'):
            t = self.take(); hi = self.add(); step = None
            if self.at('by'):
                self.take('by'); step = self.add()
            return Node('range', t[2], lo=e, hi=hi, step=step)
        return e
    def add(self):
        e = self.mul()
        while self.at('+') or self.at('-') or self.at('++'):
            t = self.take(); e = Node('bin', t[2], op=t[1], a=e, b=self.mul())
        return e
    def mul(self):
        e = self.unary()
        while self.at('*') or self.at('/') or self.at('//') or self.at('%'):
            t = self.take(); e = Node('bin', t[2], op=t[1], a=e, b=self.unary())
        return e
    def unary(self):
        if self.at('-'):
            t = self.take()
            if self.peek()[0] == 'int':
                n = self.take(); return self.postfix(Node('int', t[2], value=-int(n[1])))
            return Node('neg', t[2], a=self.unary())
        return self.postfix(self.primary())
    def postfix(self, e):
        while True:
            if self.at('.') and self.peek(1)[0] == 'name':
                t = self.take('.'); e = Node('field', t[2], a=e, name=self.take()[1])
            elif self.at('['):
                t = self.take('['); i = self.expr(); self.take(']'); e = Node('index', t[2], a=e, i=i)
            elif self.at('as'):
                t = self.take('as'); e = Node('as', t[2], a=e, t=self.type_())
            elif self.at(':') and self.no_colon == 0 and self.peek(1)[0] == 'name' and (self.peek(1)[1][0].isupper()
                    or (self.peek(1)[1] in self.aliases and self.peek(2)[:2] == ('sym', '.'))):
                t = self.take(':'); e = Node('assert', t[2], a=e, t=self.type_())
            else:
                return e
    def args(self):
        self.take('('); out = []
        self.no_colon += 0
        if not self.at(')'):
            out.append(self.expr())
            while self.at(','):
                self.take(','); out.append(self.expr())
        self.take(')')
        return out
    def primary(self):
        tok = self.peek(); k, v, pos = tok
        if k == 'int': self.i += 1; return Node('int', pos, value=int(v))
        if k == 'text': self.i += 1; return Node('text', pos, value=v)
        if k == 'char': self.i += 1; return Node('char', pos, value=v)
        if self.at('true') or self.at('false'): self.i += 1; return Node('bool', pos, value=v == 'true')
        if self.at('('):
            # parenthesized expression, or a block ( item; item ) whose value is its last expression
            self.take('('); saved = self.no_colon; self.no_colon = 0
            items = self.body(); self.no_colon = saved; self.take(')')
            if len(items) == 1: return items[0].expr
            return Node('block', pos, items=items)
        if self.at('['): return self.seq()
        if self.at('{'):
            self.take('{'); fields = []; self.no_colon += 1
            while not self.at('}'):
                n = self.take(kind='name'); self.take(':')
                fields.append((n[1], self.expr()))
                if self.at(','): self.take(',')
                elif not self.at('}'): self.err("expected ',' or '}' in record")
            self.no_colon -= 1; self.take('}')
            return Node('rec', pos, fields=fields)
        if self.at('@'):
            self.take('@'); dev = self.take(kind='name')
            if self.at('.'):
                self.take('.'); return Node('obsdim', pos, dev=dev[1], dim=self.take(kind='name')[1])
            self.take('[')
            parts = [self.expr()]
            if self.at(','):
                self.take(','); parts.append(self.expr())
            self.take(']')
            return Node('observe', pos, dev=dev[1], sel=parts)
        if self.at('>'):
            self.take('>'); dev = self.take(kind='name'); target = None
            if self.at('['):
                self.take('['); target = self.expr(); self.take(']')
            return Node('write', pos, dev=dev[1], target=target, value=self.expr_noarm())
        if k == 'name':
            self.i += 1
            if v in self.aliases and self.at('.') and self.peek(1)[0] == 'name':
                self.take('.'); v = v + '.' + self.take()[1]           # alias.member: a qualified name
                if self.at('.') and self.peek(1)[0] == 'name' and self.peek(2)[:2] == ('sym', '('):
                    self.err(f"'{v}.{self.peek(1)[1]}': a qualified name is alias.member, one dot; "
                             f"declare the module you mean in the header and use its alias")
                if self.at('('): return Node('call', pos, fn=v, args=self.args())
                return Node('name', pos, name=v)
            if self.at('.') and self.peek(1)[0] == 'name' and (self.peek(2)[:2] == ('sym', '(') or
                    (self.peek(2)[:2] == ('sym', '.') and self.peek(3)[0] == 'name' and self.peek(4)[:2] == ('sym', '('))):
                j = self.i; parts = [v]
                while self.t[j][:2] == ('sym', '.') and self.t[j + 1][0] == 'name': parts.append(self.t[j + 1][1]); j += 2
                full = '.'.join(parts)
                self.err(f"'{full}(…)': only a header alias can be called with a dot, and '{v}' is not one. "
                         f"Outside code is reached through a header line at the top of the file, e.g. "
                         f"'{parts[-2]} => {'.'.join(parts[:-1])}#…', then written as '{parts[-2]}.{parts[-1]}(…)' "
                         f"(the compiler prints the exact line with its pin)")
            if self.at('('):
                if v in ('enc', 'dec'):
                    self.take('('); rep = self.take(kind='name')[1]; target = None
                    if self.at('['):                      # dec(Json[T], t): the domain JSON is read into
                        self.take('['); target = self.type_(); self.take(']')
                    self.take(',')
                    a = self.expr(); self.take(')')
                    return Node(v, pos, rep=rep, a=a, target=target)
                return Node('call', pos, fn=v, args=self.args())
            return Node('name', pos, name=v)
        self.err(f"expected an expression, found {v or 'end of file'!r}")
    def seq(self):
        t = self.take('[')
        if self.at(']'):
            self.take(']'); return Node('seq', t[2], items=[])
        first = self.expr()
        if self.at('|'):
            self.take('|'); clauses = []
            while True:
                if self.peek()[0] == 'name' and self.at('<-', 1):
                    n = self.take(); self.take('<-')
                    clauses.append(('gen', n[1], self.expr(), n[2]))
                else:
                    c = self.expr(); clauses.append(('pred', c, None, c.pos))
                if not self.at(','): break
                self.take(',')
            self.take(']')
            return Node('comp', t[2], head=first, clauses=clauses)
        items = [first]
        while self.at(','):
            self.take(','); items.append(self.expr())
        self.take(']')
        return Node('seq', t[2], items=items)

NAME_PART = re.compile(r'[a-z][a-z0-9_]*')

class Header:
    """One header line: alias => full.name#pin @E… . first/last are the token indexes of the module name
    and pin (identity replaces them by the named module's identity)."""
    __slots__ = ('alias', 'name', 'pin', 'effects', 'pos', 'first', 'last')
    def __init__(self, alias, name, pin, effects, pos, first, last):
        self.alias, self.name, self.pin, self.effects, self.pos, self.first, self.last = alias, name, pin, effects, pos, first, last

def parse(src):
    return Parser(src).program()

def parse_module(src, base=0, label=''):
    """Parse a source file as a module: returns the Parser (with .uses, .exports, .t) and (defs, types)."""
    p = Parser(src, base, label)
    return p, p.program()
