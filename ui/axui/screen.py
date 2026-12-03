"""AXIOM UI app files (.axu): header, state, and the element tree.

    app perry.ui_test
    theme => perry.theme#c30b4031b0bc7786
    target 360u x 640u
    check width 320u..1440u font 1.0, 1.5, 2.0
    state
      count  0..9999 = 0
      mode   light | dark | contrast = light
    motion reduced when reduce == 1
    screen
      column gap: space.m inset: space.m
        Text theme.title "AXIOM"
        Button theme.button(tone: ghost) "ADD" on: count = min(count + 1, 9999)
"""
from fractions import Fraction
from common import UIError, Cursor, tokenize, blocks, did_you_mean
import theme as T

CONTAINERS = ('column', 'row', 'grid', 'stack')
STRUCTURE = ('switch', 'fit', 'with', 'Overlay')
ELEMENTS = ('Text', 'Button', 'Checkbox', 'Switch', 'Slider', 'Box')
CONTROLS = ('Button', 'Checkbox', 'Switch', 'Slider')
# Keys each kind accepts. Layout keys take tokens only; look keys do not exist at the use site.
LAYOUT_KEYS = {'gap', 'inset', 'align', 'overflow', 'grow', 'width', 'height', 'cols'}
KEYS = {
    'column': LAYOUT_KEYS, 'row': LAYOUT_KEYS, 'grid': LAYOUT_KEYS, 'stack': LAYOUT_KEYS,
    'Text': {'grow', 'width', 'overflow', 'align'},
    'Button': {'grow', 'width', 'on', 'enabled', 'loading', 'a11y'},
    'Checkbox': {'grow', 'value', 'on', 'enabled', 'a11y'},
    'Switch': {'grow', 'value', 'on', 'enabled', 'a11y'},
    'Slider': {'grow', 'width', 'value', 'on', 'enabled', 'a11y'},
    'Box': {'grow', 'width', 'height', 'fill', 'a11y'},
    'Overlay': {'open'},
}
LOOK = {'fill', 'ink', 'ring', 'mark', 'text', 'font', 'corner', 'color', 'background'}
SYSTEM = {'fps': (0, 99999), 'draw_us': (0, 99999), 'hz': (0, 999), 'shown': (0, 999)}

class Node:
    def __init__(self, kind, line):
        self.kind, self.line = kind, line
        self.style = None          # (style name, {axis: name | match expr})
        self.text = None           # [str | ('var', name)]
        self.props = {}
        self.children = []
        self.cases = []            # switch / fit: [(value, node)]
        self.subject = None        # switch: state name
        self.mode = None           # with: ('static', mode) | ('var', name)
        self.id = None
    def __repr__(self): return f"{self.kind}@{self.line.no}"
    def where(self): return f"{self.line.file}:{self.line.no}"
    def label(self):
        t = ''.join(p if isinstance(p, str) else '{' + p[1] + '}' for p in (self.text or []))
        return f'{self.kind} "{t}"' if t else self.kind

class StateVar:
    def __init__(self, name, lo, hi, init, enum, line, slot):
        self.name, self.lo, self.hi, self.init, self.enum, self.line, self.slot = name, lo, hi, init, enum, line, slot

class App:
    def __init__(self, path, theme_paths=()):
        self.path = path
        with open(path, encoding='utf-8') as fh: self.lines = tokenize(fh.read(), path)
        self.state, self.enum_values = {}, {}
        self.target = (Fraction(360), Fraction(640))
        self.width_range = (Fraction(320), Fraction(1440))
        self.font_scales = [Fraction(1)]
        self.reduced = None
        self.root = None; self.overlays = []
        self.theme = None; self.alias = None
        self.theme_paths = theme_paths
        self.parse()

    def parse(self):
        L = self.lines
        if not L or L[0].toks[:1] != [('name', 'app')]: raise UIError('an app file starts with: app <full.name>', self.path, 1)
        c = Cursor(L[0]); c.text('app'); parts = [c.name()]
        while c.accept('.'): parts.append(c.name())
        self.name = '.'.join(parts); c.end()
        i = 1
        while i < len(L):
            ln = L[i]; word = ln.toks[0][1]
            if ln.indent: raise ln.err('unexpected indentation')
            kids, nxt = blocks(L, i, 0)
            if word == 'state': self.p_state([L[k] for k in kids])
            elif word == 'screen':
                if self.theme is None: raise ln.err('the theme header comes before screen', fix='theme => perry.theme#…')
                if len(kids) != 1: raise ln.err('screen holds exactly one element (usually a column)')
                self.root = self.p_node(kids[0])
            elif word == 'target':
                c = Cursor(ln); c.text('target'); w = self.unit(c, 'u'); c.text('x'); h = self.unit(c, 'u'); c.end()
                if w % 2 or h % 2: raise ln.err('the native target is 2u per pixel: use even sizes')
                self.target = (w, h)
            elif word == 'check':
                c = Cursor(ln); c.text('check')
                while not c.done():
                    k = c.name()
                    if k == 'width':
                        lo = self.unit(c, 'u'); c.text('..'); hi = self.unit(c, 'u'); self.width_range = (lo, hi)
                        if hi < lo: raise ln.err('width range is low..high')
                    elif k == 'font':
                        self.font_scales = [Fraction(c.next()[1])]
                        while c.accept(','): self.font_scales.append(Fraction(c.next()[1]))
                    else: raise ln.err(f"check takes width and font, not {k}")
            elif word == 'motion':
                c = Cursor(ln); c.text('motion'); c.text('reduced'); c.text('when')
                self.reduced = self.expr(c); c.end()
            elif len(ln.toks) >= 2 and ln.toks[1][1] == '=>':
                c = Cursor(ln); self.alias = c.name(); c.text('=>'); parts = [c.name()]
                while c.accept('.'): parts.append(c.name())
                pin = None
                if c.peek()[1] and c.peek()[1].startswith('#'): pin = c.next()[1][1:]
                elif c.accept('#'): pin = c.next()[1]
                c.end()
                full = '.'.join(parts)
                self.theme = T.load(full, pin, ln, self.theme_paths)
            else:
                raise ln.err(f"unknown section {word!r}; sections are theme header, target, check, state, motion, screen")
            i = nxt
        if self.root is None: raise UIError('the app has no screen', self.path, L[-1].no)

    def unit(self, c, u):
        k, v = c.next()
        if k != 'num' or not v.endswith(u): raise c.line.err(f"expected a size in {u}, found {v!r}")
        return Fraction(v[:-len(u)])

    def p_state(self, lines):
        slot = 16
        for ln in lines:
            c = Cursor(ln); name = c.name('a state name')
            if name in self.state or name in SYSTEM: raise ln.err(f"state {name} declared twice or is a system value")
            if slot > 31: raise ln.err('the native target has room for 16 state values')
            if c.peek()[0] == 'num':
                lo = int(c.next()[1]); c.text('..'); hi = int(c.next()[1]); enum = None
                if hi < lo or lo < 0: raise ln.err('a state range is low..high with low >= 0')
            else:
                enum = [c.name('an enum value')]
                while c.accept('|'): enum.append(c.name('an enum value'))
                lo, hi = 0, len(enum) - 1
                for v in enum:
                    if v in self.enum_values and self.enum_values[v][1] != name:
                        pass
                    self.enum_values.setdefault(v, (enum.index(v), name))
            c.text('=')
            k, v = c.next()
            if enum: init = enum.index(v) if v in enum else None
            else: init = int(v) if k == 'num' else None
            if init is None or not lo <= init <= hi: raise ln.err(f"start value {v} is not in {name}'s range")
            c.end()
            self.state[name] = StateVar(name, lo, hi, init, enum, ln, slot); slot += 1

    # ------------------------------------------------------------------ elements
    def p_node(self, idx):
        L = self.lines; ln = L[idx]
        kids, _ = blocks(L, idx, ln.indent)
        c = Cursor(ln); kind = c.name('an element')
        if kind not in CONTAINERS + STRUCTURE + ELEMENTS:
            raise ln.err(f"unknown element {kind}." + did_you_mean(kind, CONTAINERS + STRUCTURE + ELEMENTS))
        n = Node(kind, ln)
        if kind == 'switch':
            n.subject = c.name('a state value'); self.need_state(n.subject, ln); c.end()
            sv = self.state[n.subject]
            for k in kids:
                cl = L[k]; cc = Cursor(cl); kk, v = cc.next(); cc.end()
                if v == '_': val = '_'
                elif sv.enum:
                    if v not in sv.enum: raise cl.err(f"{v} is not a value of {n.subject}: {' | '.join(sv.enum)}")
                    val = sv.enum.index(v)
                else: val = int(v)
                sub, _ = blocks(L, k, cl.indent)
                if len(sub) != 1: raise cl.err('each case holds exactly one element')
                n.cases.append((val, self.p_node(sub[0])))
            vals = [v for v, _ in n.cases]
            if '_' not in vals:
                missing = [x for x in range(sv.lo, sv.hi + 1) if x not in vals]
                if missing: raise ln.err(f"switch {n.subject} does not cover {missing[:5]}; add the cases or _")
            return n
        if kind == 'fit':
            c.end()
            for k in kids:
                cl = L[k]; cc = Cursor(cl); v = cc.next()[1]; cc.end()
                if v != '_': self.theme.token('width', v, cl)
                sub, _ = blocks(L, k, cl.indent)
                if len(sub) != 1: raise cl.err('each width class holds exactly one element')
                n.cases.append((v, self.p_node(sub[0])))
            if not n.cases or n.cases[-1][0] != '_': raise ln.err('fit needs a last case _ for the other widths')
            return n
        if kind == 'with':
            c.text('mode'); v = c.name('a mode or state'); c.end()
            if v in self.theme.modes: n.mode = ('static', v)
            elif v in self.state and self.state[v].enum == self.theme.modes: n.mode = ('var', v)
            else: raise ln.err(f"{v} is not a mode of {self.theme.name} ({', '.join(self.theme.modes)}) or a state with exactly those values")
            if len(kids) != 1: raise ln.err('with holds exactly one element')
            n.children = [self.p_node(kids[0])]
            return n
        # style reference
        if c.peek()[1] == self.alias and c.peek(1)[1] == '.':
            c.next(); c.next(); sname = c.name('a style')
            args = {}
            if c.accept('('):
                while not c.accept(')'):
                    a = c.name('an axis'); c.text(':'); args[a] = self.axis_arg(c); c.accept(',')
            n.style = (sname, args)
        if c.peek()[0] == 'str':
            n.text = self.p_text(c.next()[1], ln)
        while not c.done():
            key = c.name('a key'); c.text(':')
            if key in LOOK and not (key == 'fill' and kind == 'Box'):
                raise ln.err(f"{key} cannot be set on an element: the look comes from the theme",
                             fix=f"add a variant to the style in {self.theme.name}")
            if key not in KEYS.get(kind, ()):
                raise ln.err(f"{kind} has no key {key}." + did_you_mean(key, KEYS.get(kind, ())))
            if key in n.props: raise ln.err(f"{key} given twice")
            n.props[key] = self.p_value(key, c, n)
        if kind in CONTAINERS + ('Overlay',):
            if kind == 'Overlay':
                if 'open' not in n.props: raise ln.err('Overlay needs open: <condition>')
                if len(kids) != 1: raise ln.err('Overlay holds exactly one element')
            n.children = [self.p_node(k) for k in kids]
            if not n.children: raise ln.err(f"{kind} has no children")
        elif kids:
            raise L[kids[0]].err(f"{kind} cannot hold children")
        if kind in ('Text',) and n.text is None: raise ln.err('Text needs a "string"')
        return n

    def p_text(self, s, ln):
        s = s[1:-1].replace('\\"', '"')
        parts, i = [], 0
        while i < len(s):
            j = s.find('{', i)
            if j < 0: parts.append(s[i:]); break
            if j > i: parts.append(s[i:j])
            k = s.find('}', j)
            if k < 0: raise ln.err('text has { without }')
            name = s[j + 1:k].strip()
            if name not in self.state and name not in SYSTEM:
                raise ln.err(f"{{{name}}} is not a state or system value." + did_you_mean(name, list(self.state) + list(SYSTEM)))
            parts.append(('var', name)); i = k + 1
        import font
        for p in parts:
            if isinstance(p, str):
                bad = sorted({ch for ch in p if ch not in font.ROWS})
                if bad: raise ln.err(f"builtin.sans has no glyph for {''.join(bad)!r} (it has A-Z, 0-9 and {''.join(ch for ch in font.CHARS if not ch.isalnum())})")
        return parts

    def p_value(self, key, c, n):
        ln = c.line
        if key in ('gap', 'inset'):
            cat = c.name(); c.text('.'); name = c.name()
            if cat != 'space': raise ln.err(f"{key} takes a space token, not {cat}.{name}")
            return self.theme.typed(self.theme.token('space', name, ln), 'space', key, ln)
        if key in ('width', 'height'):
            k, v = c.peek()
            if k == 'num': raise ln.err(f"{key} takes a size token, not a number", fix=f"{key}: size.<name>")
            cat = c.name(); c.text('.'); name = c.name()
            if cat not in ('size', 'space'): raise ln.err(f"{key} takes a size token, not {cat}.{name}")
            return self.theme.typed(self.theme.token(cat, name, ln), cat, key, ln)
        if key == 'align':
            v = c.name()
            if v not in ('start', 'center', 'end', 'stretch'): raise ln.err('align is start, center, end or stretch')
            return v
        if key == 'overflow':
            v = c.name()
            if v not in ('clip', 'wrap', 'ellipsis', 'scroll'): raise ln.err('overflow is clip, wrap, ellipsis or scroll')
            if n.kind == 'Text' and v == 'scroll': raise ln.err('text overflows by wrap, ellipsis or clip')
            if n.kind != 'Text' and v == 'ellipsis': raise ln.err('ellipsis is for Text')
            return v
        if key in ('grow', 'cols'):
            k, v = c.next()
            if k != 'num' or not v.isdigit() or int(v) < 1: raise ln.err(f"{key} is a whole number of 1 or more")
            return int(v)
        if key == 'value':
            v = c.name(); self.need_state(v, ln); return v
        if key in ('enabled', 'loading', 'open'):
            return self.expr(c)
        if key == 'a11y':
            k, v = c.next()
            if k != 'str': raise ln.err('a11y takes a "label"')
            return v[1:-1]
        if key == 'fill':
            a = c.name()
            if a != self.alias: raise ln.err(f"fill on {n.kind} takes a theme scale: {self.alias}.<scale>(value)")
            c.text('.'); sc = c.name('a scale')
            if sc not in self.theme.scales:
                raise ln.err(f"no scale {sc} in {self.theme.name}." + did_you_mean(sc, self.theme.scales))
            c.text('('); e = self.expr(c); c.text(')')
            return ('scale', sc, e)
        if key == 'on':
            stmts = []
            while True:
                v = c.name('a state to set'); self.need_state(v, ln); c.text('='); e = self.expr(c)
                stmts.append((v, e))
                if not c.accept(';'): break
            return stmts
        raise ln.err(f"cannot read {key}")

    def axis_arg(self, c):
        k, v = c.peek()
        if k == 'name' and c.peek(1)[1] != '?':
            c.next(); return v
        subj = self.expr_atom(c)
        c.text('?'); arms = []
        while True:
            k, v = c.next()
            if v == '_': pat = '_'
            elif k == 'num': pat = int(v)
            elif v in self.enum_values: pat = self.enum_values[v][0]
            else: raise c.line.err(f"{v} is not a number or state value")
            c.text('->'); arms.append((pat, c.name('an axis value')))
            if not c.accept('|'): break
        return ('match', subj, arms)

    def need_state(self, name, ln):
        if name not in self.state:
            raise ln.err(f"no state {name}." + did_you_mean(name, self.state), fix=f"declare it under state: {name} 0..1 = 0")

    # ------------------------------------------------------------------ expressions
    def expr(self, c):
        return self.e_or(c)
    def e_or(self, c):
        a = self.e_and(c)
        while c.accept('or'): a = ('or', a, self.e_and(c))
        return a
    def e_and(self, c):
        a = self.e_not(c)
        while c.accept('and'): a = ('and', a, self.e_not(c))
        return a
    def e_not(self, c):
        if c.accept('not'): return ('not', self.e_not(c))
        return self.e_cmp(c)
    def e_cmp(self, c):
        a = self.e_add(c)
        if c.peek()[1] in ('==', '!=', '<', '<=', '>', '>='):
            op = c.next()[1]; a = ('cmp', op, a, self.e_add(c))
        return a
    def e_add(self, c):
        a = self.e_mul(c)
        while c.peek()[1] in ('+', '-') or (c.peek()[0] == 'num' and c.peek()[1].startswith('-')):
            if c.peek()[0] == 'num':      # a-1 is read as a, -1: treat it as a - 1
                k, v = c.next(); a = ('bin', '-', a, ('int', int(v[1:]))); continue
            op = c.next()[1]; a = ('bin', op, a, self.e_mul(c))
        return a
    def e_mul(self, c):
        a = self.expr_atom(c)
        while c.peek()[1] in ('*', '//', '%'):
            op = c.next()[1]; a = ('bin', op, a, self.expr_atom(c))
        return a
    def expr_atom(self, c):
        k, v = c.next()
        if k == 'num':
            if not v.lstrip('-').isdigit(): raise c.line.err(f"{v}: state values are whole numbers")
            return ('int', int(v))
        if v == '(':
            e = self.expr(c); c.text(')'); return e
        if k == 'name':
            if v in ('min', 'max') and c.accept('('):
                a = self.expr(c); c.text(','); b = self.expr(c); c.text(')'); return (v, a, b)
            if v in self.state: return ('var', v)
            if v in SYSTEM: return ('sys', v)
            if v in self.enum_values: return ('int', self.enum_values[v][0])
            raise c.line.err(f"{v} is not a state value." + did_you_mean(v, list(self.state) + list(self.enum_values)))
        raise c.line.err(f"unexpected {v!r} in an expression")

def rng(app, e):
    """Smallest and largest value an expression can take, from the declared state ranges."""
    k = e[0]
    if k == 'int': return (e[1], e[1])
    if k == 'var': s = app.state[e[1]]; return (s.lo, s.hi)
    if k == 'sys': return SYSTEM[e[1]]
    if k in ('cmp', 'and', 'or', 'not'): return (0, 1)
    if k in ('min', 'max'):
        a, b = rng(app, e[1]), rng(app, e[2]); f = min if k == 'min' else max
        return (f(a[0], b[0]), f(a[1], b[1]))
    if k == 'bin':
        op, a, b = e[1], rng(app, e[2]), rng(app, e[3])
        if op == '+': return (a[0] + b[0], a[1] + b[1])
        if op == '-': return (a[0] - b[1], a[1] - b[0])
        if op == '*':
            p = [x * y for x in a for y in b]; return (min(p), max(p))
        if op in ('//', '%'):
            if b[0] <= 0: raise ValueError('division by a value that can be 0 or less')
            if a[0] < 0: raise ValueError('division of a value that can be negative')
            return (a[0] // b[1], a[1] // b[0]) if op == '//' else (0, min(a[1], b[1] - 1))
    raise ValueError(f"cannot bound {k}")

def show(e):
    k = e[0]
    if k == 'int': return str(e[1])
    if k in ('var', 'sys'): return e[1]
    if k in ('min', 'max'): return f"{k}({show(e[1])}, {show(e[2])})"
    if k == 'not': return f"not {show(e[1])}"
    if k in ('and', 'or'): return f"{show(e[1])} {k} {show(e[2])}"
    return f"{show(e[2])} {e[1]} {show(e[3])}"
