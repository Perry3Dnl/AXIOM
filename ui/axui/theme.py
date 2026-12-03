"""Theme modules: tokens with modes, styles with axes and states, defaults, scales and transitions.

A theme is the file a/b.axt under a theme root, named a.b. Its pin is the start of its identity:
sha256 over its token stream, so comments and spacing do not change it. See docs/proposals/ui-design.md.
"""
import hashlib, itertools, os
from fractions import Fraction
from common import UIError, Cursor, tokenize, blocks, did_you_mean
import color as C

IDENTITY_VERSION = 'axiom-theme-1'
THEME_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'themes')

# What each token category holds, and the unit its raw values must carry.
CATEGORIES = {'space': 'u', 'size': 'u', 'radius': 'u', 'text': 't', 'font': 'font',
              'motion': 'ms', 'width': 'range', 'color': 'color'}
# Style fields: (token category they take, may be none, default when absent).
FIELDS = {
    'fill':   ('color', True, None),     # None = must be written
    'ink':    ('color', False, None),
    'ring':   ('color', True, 'none'),
    'mark':   ('color', True, 'none'),
    'text':   ('text', False, 'first'),
    'font':   ('font', False, 'first'),
    'inset':  ('space', False, 0),
    'corner': ('radius', False, 0),
    'show':   ('show', False, 'none'),
    'min_size': ('size', False, 0),     # smallest width and height, for tap targets
}
SHOW = ('none', 'spinner')
LAYOUT_FIELDS = ('text', 'font', 'inset', 'min_size')
FUNCS = {'shade': 2, 'fade': 2, 'mix': 3}
# Interaction states each element kind must have a look for. 'rest' is the style itself.
REQUIRED_STATES = {
    'Button': ('pressed', 'focused', 'disabled', 'loading'),
    'Checkbox': ('pressed', 'focused', 'disabled'),
    'Switch': ('pressed', 'focused', 'disabled'),
    'Slider': ('pressed', 'focused', 'disabled'),
    'Text': (), 'Box': (), 'Panel': (),
}
ALL_STATES = ('pressed', 'focused', 'disabled', 'loading')

def identity(text, file):
    h = hashlib.sha256(IDENTITY_VERSION.encode())
    for line in tokenize(text, file):
        for kind, value in line.toks: h.update(b'\0' + kind.encode() + b'\1' + value.encode())
    return h.hexdigest()

def theme_roots(extra=()):
    env = [d for d in os.environ.get('AXIOM_PATH', '').split(os.pathsep) if d]
    return [os.path.realpath(d) for d in list(extra) + env + [THEME_ROOT]]

def find_theme(full, roots, line):
    parts = full.split('.')
    hits = [p for p in (os.path.join(r, *parts) + '.axt' for r in roots) if os.path.isfile(p)]
    if not hits:
        known = []
        for r in roots:
            for d, _, files in os.walk(r):
                rel = os.path.relpath(d, r)
                for f in files:
                    if f.endswith('.axt') and rel != '.': known.append('.'.join(rel.split(os.sep) + [f[:-4]]))
        raise line.err(f"no theme named {full}." + did_you_mean(full, known))
    if len(hits) > 1: raise line.err(f"theme {full} exists twice: {', '.join(hits)}")
    return hits[0]

class Style:
    def __init__(self, name, line, base=None):
        self.name, self.line, self.base = name, line, base
        self.axes = []            # [(axis, [values])], first value is the default
        self.fields = {}          # field -> (expr, line)
        self.states = {}          # state -> (from_state or None, {field: (expr, line)}, line)
        self.used = False

class Theme:
    def __init__(self, path, full=None):
        self.path = path
        with open(path, encoding="utf-8") as fh: text = fh.read()
        self.ident = identity(text, path)
        self.lines = tokenize(text, path)
        self.modes, self.tokens, self.scales, self.styles = [], {}, {}, {}
        self.defaults, self.transitions = {}, {}
        self.token_lines, self.used_tokens = {}, set()
        self._cache = {}
        self.parse()
        for cat, table in self.tokens.items():
            for name, vals in table.items():
                if cat != 'color' and len({repr(v) for v in vals.values()}) > 1:
                    raise self.token_lines[(cat, name)].err(f"only colors may differ by mode; {cat}.{name} would move the layout")
        for st in self.styles.values():
            for s, (frm, fields, line, _) in st.states.items():
                for f in fields:
                    if f in LAYOUT_FIELDS:
                        raise line.err(f"state {s} sets {f}, which changes size; a state changes only the look")
        if full and self.name != full:
            raise UIError(f"file says theme {self.name}, but it is found as {full}", path, self.lines[0].no)
        self.check()

    # ------------------------------------------------------------------ parsing
    def parse(self):
        L = self.lines
        if not L or L[0].toks[:1] != [('name', 'theme')]:
            raise UIError('a theme file starts with: theme <full.name>', self.path, L[0].no if L else 1)
        cur = Cursor(L[0]); cur.text('theme'); self.name = self.dotted(cur); cur.end()
        i = 1
        sections = {'modes', 'tokens', 'scales', 'styles', 'defaults', 'transitions'}
        seen = set()
        while i < len(L):
            ln = L[i]
            word = ln.toks[0][1]
            if ln.indent != 0 or word not in sections:
                raise ln.err(f"expected a section ({', '.join(sorted(sections))}), found {word!r}")
            if word in seen: raise ln.err(f"section {word} appears twice")
            seen.add(word)
            kids, nxt = blocks(L, i, 0)
            getattr(self, 'p_' + word)(ln, [L[k] for k in kids], L, kids)
            i = nxt
        if not self.modes: self.modes = ['light']

    def dotted(self, cur):
        parts = [cur.name()]
        while cur.accept('.'): parts.append(cur.name())
        return '.'.join(parts)

    def p_modes(self, ln, kids, L, idx):
        cur = Cursor(ln); cur.text('modes')
        while not cur.done():
            m = cur.name('a mode name')
            if m in self.modes: raise ln.err(f"mode {m} listed twice")
            self.modes.append(m); cur.accept(',')
        if kids: raise kids[0].err('modes are listed on one line')

    def p_tokens(self, ln, kids, L, idx):
        for k, line in zip(idx, kids):
            cur = Cursor(line); cat = cur.name('a token category')
            if cat not in CATEGORIES: raise line.err(f"unknown token category {cat}." + did_you_mean(cat, CATEGORIES))
            table = self.tokens.setdefault(cat, {})
            if not cur.done():                        # space  s: raw(4u)  m: raw(8u)
                while not cur.done():
                    name = cur.name('a token name'); cur.text(':')
                    v = self.raw(cur, cat); self.add_token(cat, name, {m: v for m in self.modes}, line)
            else:                                     # color, then one token per line
                sub, _ = blocks(L, k, line.indent)
                if not sub: raise line.err(f"category {cat} has no tokens")
                for s in sub:
                    sl = L[s]; c2 = Cursor(sl); name = c2.name('a token name')
                    if c2.peek()[1] == 'raw':
                        v = self.raw(c2, cat); vals = {m: v for m in self.modes}
                    else:
                        vals = {}
                        while not c2.done():
                            m = c2.name('a mode'); c2.text(':')
                            if m not in self.modes: raise sl.err(f"unknown mode {m}." + did_you_mean(m, self.modes))
                            if m in vals: raise sl.err(f"mode {m} given twice for {cat}.{name}")
                            vals[m] = self.raw(c2, cat)
                        missing = [m for m in self.modes if m not in vals]
                        if missing:
                            raise sl.err(f"{cat}.{name} has no value for mode {', '.join(missing)}",
                                         fix=f"add {missing[0]}: raw(…), or give one raw(…) for every mode")
                    c2.end(); self.add_token(cat, name, vals, sl)

    def add_token(self, cat, name, vals, line):
        if name in self.tokens[cat]: raise line.err(f"token {cat}.{name} defined twice")
        self.tokens[cat][name] = vals; self.token_lines[(cat, name)] = line

    def raw(self, cur, cat):
        """raw(...) with the unit the category requires."""
        line = cur.line
        cur.text('raw'); cur.text('(')
        unit = CATEGORIES[cat]
        def number(want):
            k, v = cur.next()
            if k != 'num': raise line.err(f"expected a number in {want}, found {v!r}")
            for u in ('ms', 'px', 'fr', 'u', 't'):
                if v.endswith(u):
                    if u != want: raise line.err(f"{cat} tokens are in {want}, not {u}: {v}")
                    return Fraction(v[:-len(u)])
            raise line.err(f"{v} has no unit; {cat} tokens are in {want}", fix=f"raw({v}{want})")
        if unit == 'color':
            k, v = cur.peek()
            if k == 'hex':
                cur.next()
                try: val = ('color', C.hex_rgb(v))
                except ValueError as e: raise line.err(str(e))
            elif v == 'oklch':
                cur.next(); cur.text('(')
                nums = []
                for _ in range(3):
                    k2, v2 = cur.next()
                    if k2 != 'num': raise line.err('oklch takes three plain numbers: lightness chroma hue')
                    nums.append(float(v2))
                cur.text(')'); val = ('color', C.oklch(*nums))
            else: raise line.err('a color is #rrggbb or oklch(L C h)')
        elif unit == 'font':
            n = self.dotted(cur)
            if n not in ('builtin.sans',): raise line.err(f"only builtin.sans exists so far, not {n}")
            val = ('font', n)
        elif unit == 'range':
            lo = number('u'); cur.text('..')
            hi = None if cur.peek()[1] == ')' else number('u')
            val = ('range', lo, hi)
        elif cat == 'radius' and cur.peek()[1] == 'round':
            cur.next(); val = ('round',)
        elif unit == 'ms':
            ms = number('ms'); curve = 'linear'
            if cur.accept(','): curve = cur.name('a curve')
            if curve not in ('linear', 'ease_out', 'ease_in', 'ease_in_out'):
                raise line.err(f"unknown curve {curve}; use linear, ease_out, ease_in or ease_in_out")
            val = ('ms', ms, curve)
        else:
            k, v = cur.peek()
            if k == 'num' and v.endswith('px'):
                cur.next(); val = ('px', Fraction(v[:-2]))
            else:
                val = (unit, number(unit))
        cur.text(')')
        if cat == 'text' and val[1] % 14:
            raise line.err(f"builtin.sans comes in sizes 14t, 28t and 42t; {val[1]}t is not one of them")
        return val

    def p_scales(self, ln, kids, L, idx):
        for line in kids:
            cur = Cursor(line); name = cur.name('a scale name')
            lo = int(cur.next()[1]); cur.text('..'); hi = int(cur.next()[1]); cur.text('->')
            a = self.dotted(cur); cur.text('..'); b = self.dotted(cur); cur.end()
            if hi <= lo: raise line.err('a scale needs low .. high')
            refs = []
            for r in (a, b):
                cat, _, nm = r.partition('.')
                if cat != 'color': raise line.err(f"a scale goes between color tokens, not {r}")
                refs.append(('ref', 'color', nm, line))
            self.scales[name] = (lo, hi, refs[0], refs[1], line)

    def p_styles(self, ln, kids, L, idx):
        for k, line in zip(idx, kids):
            cur = Cursor(line); name = cur.name('a style name'); base = None
            if cur.accept('extends'): base = cur.name('the base style')
            cur.end()
            if name in self.styles: raise line.err(f"style {name} defined twice")
            st = Style(name, line, base)
            sub, _ = blocks(L, k, line.indent)
            for s in sub:
                sl = L[s]; c2 = Cursor(sl); override = c2.accept('override'); word = c2.name('a field')
                if word == 'axes':
                    if st.axes: raise sl.err('axes are declared on one line')
                    while not c2.done():
                        ax = c2.name('an axis'); c2.text(':'); vals = [c2.name('an axis value')]
                        while c2.accept('|'): vals.append(c2.name('an axis value'))
                        if len(set(vals)) != len(vals): raise sl.err(f"axis {ax} repeats a value")
                        if ax in [a for a, _ in st.axes]: raise sl.err(f"axis {ax} declared twice")
                        st.axes.append((ax, vals))
                    st.axes_override = override
                elif word == 'states':
                    for s2 in blocks(L, s, sl.indent)[0]:
                        self.p_state(st, L[s2], override)
                elif word in FIELDS:
                    if word in st.fields: raise sl.err(f"field {word} set twice in {name}; one line per field")
                    st.fields[word] = (self.p_expr(c2, st, sl), sl, override)
                    c2.end()
                else:
                    raise sl.err(f"unknown style field {word}." + did_you_mean(word, list(FIELDS) + ['axes', 'states']))
            self.styles[name] = st

    def p_state(self, st, sl, override_block):
        c = Cursor(sl); override = c.accept('override') or override_block
        state = c.name('a state')
        if state not in ALL_STATES: raise sl.err(f"unknown state {state}; states are {', '.join(ALL_STATES)}")
        if state in st.states: raise sl.err(f"state {state} set twice in {st.name}")
        frm = None; fields = {}
        if c.accept('from'):
            frm = c.name('a state')
            if frm not in ALL_STATES: raise sl.err(f"unknown state {frm}")
        while not c.done():
            f = c.name('a field'); c.text(':')
            if f not in FIELDS: raise sl.err(f"unknown style field {f}." + did_you_mean(f, FIELDS))
            fields[f] = (self.p_expr(c, st, sl), sl)
        if frm is None and not fields: raise sl.err(f"state {state} changes nothing; write fields or from <state>")
        st.states[state] = (frm, fields, sl, override)

    def p_expr(self, c, st, line, inner=False):
        k, v = c.peek()
        if k == 'name' and c.peek(1)[1] == '?':
            axis = c.name(); c.text('?'); arms = []
            while True:
                val = c.name('an axis value'); c.text('->')
                arms.append((val, self.p_expr(c, st, line, True)))
                if not c.accept('|'): break
            return ('match', axis, arms, line)
        if v == '(':
            c.next(); e = self.p_expr(c, st, line); c.text(')'); return e
        if k == 'num':
            c.next(); return ('int', int(v), line)
        if v == 'raw': raise line.err('raw values belong in tokens; a style is built from tokens only',
                                      fix='add a token and use it here')
        if k != 'name': raise line.err(f"expected a token, field or function, found {v!r}")
        c.next()
        if v == 'none' or v in SHOW: return ('kw', v, line)
        if c.accept('('):
            if v not in FUNCS: raise line.err(f"unknown function {v}." + did_you_mean(v, FUNCS))
            args = [self.p_expr(c, st, line, True)]
            while c.accept(','): args.append(self.p_expr(c, st, line, True))
            c.text(')')
            if len(args) != FUNCS[v]: raise line.err(f"{v} takes {FUNCS[v]} arguments")
            return ('call', v, args, line)
        if c.accept('.'):
            return ('ref', v, c.name('a token name'), line)
        if v in FIELDS: return ('field', v, line)
        raise line.err(f"{v} is not a token (write category.name), field or function")

    def p_defaults(self, ln, kids, L, idx):
        for line in kids:
            c = Cursor(line); kind = c.name('an element kind'); c.text('->')
            sname = c.name('a style'); args = {}
            if c.accept('('):
                while not c.accept(')'):
                    a = c.name('an axis'); c.text(':'); args[a] = c.name('an axis value'); c.accept(',')
            c.end()
            if kind not in REQUIRED_STATES:
                raise line.err(f"unknown element kind {kind}." + did_you_mean(kind, REQUIRED_STATES))
            if kind in self.defaults: raise line.err(f"default for {kind} given twice")
            self.defaults[kind] = (sname, args, line)

    def p_transitions(self, ln, kids, L, idx):
        for line in kids:
            c = Cursor(line); sname = c.name('a style'); c.text('.'); state = c.name('a state')
            spec = {'line': line}
            while not c.done():
                key = c.name(); c.text(':')
                if key == 'duration': spec['duration'] = self.dotted(c)
                elif key == 'reduced':
                    spec['reduced'] = 'instant' if c.accept('instant') else self.dotted(c)
                else: raise line.err(f"unknown transition field {key}; use duration and reduced")
            if 'duration' not in spec: raise line.err('a transition needs duration: motion.<token>')
            if 'reduced' not in spec:
                raise line.err(f"transition {sname}.{state} must say what happens under reduced motion",
                               fix=f"add  reduced: instant")
            self.transitions[(sname, state)] = spec

    # ------------------------------------------------------------------ checks
    def token(self, cat, name, line, mode=None):
        if cat not in CATEGORIES:
            raise line.err(f"unknown token category {cat}." + did_you_mean(cat, CATEGORIES))
        if name not in self.tokens.get(cat, {}):
            raise line.err(f"no token {cat}.{name}." + did_you_mean(name, self.tokens.get(cat, {})))
        self.used_tokens.add((cat, name))
        vals = self.tokens[cat][name]
        return vals[mode or self.modes[0]]

    def check(self):
        # Inheritance: one base, no cycles; every changed field says override.
        for st in self.styles.values():
            seen, b = {st.name}, st.base
            while b:
                if b not in self.styles: raise st.line.err(f"no style {b} to extend." + did_you_mean(b, self.styles))
                if b in seen: raise st.line.err(f"styles extend each other in a circle: {' -> '.join(seen)}")
                seen.add(b); b = self.styles[b].base
        for st in self.styles.values():
            self.flatten(st)
        self.check_matches()
        for kind, (sname, args, line) in self.defaults.items():
            self.style_call(sname, args, line)
        for (sname, state), spec in self.transitions.items():
            line = spec['line']
            if sname not in self.styles: raise line.err(f"no style {sname}." + did_you_mean(sname, self.styles))
            if state not in self.styles[sname].flat_states:
                raise line.err(f"style {sname} has no state {state} to animate")
            for key in ('duration', 'reduced'):
                v = spec[key]
                if v == 'instant': continue
                cat, _, nm = v.partition('.')
                if cat != 'motion': raise line.err(f"{key} takes a motion token, not {v}")
                self.token('motion', nm, line)
            if spec['reduced'] != 'instant':
                d = self.tokens['motion'][spec['duration'].split('.')[1]][self.modes[0]][1]
                r = self.tokens['motion'][spec['reduced'].split('.')[1]][self.modes[0]][1]
                if r >= d: raise line.err('the reduced-motion transition must be shorter than the normal one')
        for st in self.styles.values():
            for combo in self.combos(st):
                for state in ['rest'] + list(st.flat_states):
                    for m in self.modes: self.resolve(st.name, combo, state, m)
        for name, (lo, hi, a, b, line) in self.scales.items():
            for r in (a, b): self.token('color', r[2], line)

    def flatten(self, st):
        if hasattr(st, 'flat'): return
        if st.base:
            b = self.styles[st.base]; self.flatten(b)
            fields, states, axes = dict(b.flat), dict(b.flat_states), list(b.flat_axes)
            for f, (e, line, ov) in st.fields.items():
                if f in fields and not ov:
                    raise line.err(f"{st.name} changes field {f} of {st.base}; write override to say so",
                                   fix=f"override {f} …")
                if ov and f not in fields:
                    raise line.err(f"override {f}: {st.base} has no field {f} to override")
                fields[f] = (e, line, ov)
            if st.axes:
                if not getattr(st, 'axes_override', False):
                    raise st.line.err(f"{st.name} redeclares axes of {st.base}; write override axes")
                axes = st.axes
            for s, v in st.states.items():
                if s in states and not v[3]:
                    raise v[2].err(f"{st.name} changes state {s} of {st.base}; write override to say so")
                states[s] = v
        else:
            for f, (e, line, ov) in st.fields.items():
                if ov: raise line.err(f"override {f}: {st.name} extends nothing")
            fields, states, axes = dict(st.fields), dict(st.states), st.axes
        for f, (_, _, dflt) in FIELDS.items():
            if f not in fields and dflt is None:
                raise st.line.err(f"style {st.name} must set {f}")
        for s, (frm, _, line, _) in states.items():
            seen = [s]
            while frm:
                if frm not in states: raise line.err(f"state {s} is from {frm}, which {st.name} does not define")
                if frm in seen: raise line.err(f"states come from each other in a circle: {' -> '.join(seen + [frm])}")
                seen.append(frm); frm = states[frm][0]
        st.flat, st.flat_states, st.flat_axes = fields, states, axes

    def combos(self, st):
        names = [a for a, _ in st.flat_axes]
        for vals in itertools.product(*[v for _, v in st.flat_axes]):
            yield dict(zip(names, vals))

    def style_call(self, sname, args, line):
        """Check a style use like button(tone: primary); return the full combo (missing axes take their first value)."""
        if sname not in self.styles:
            raise line.err(f"no style {sname} in theme {self.name}." + did_you_mean(sname, self.styles))
        st = self.styles[sname]; st.used = True
        axes = dict(st.flat_axes); combo = {}
        for a, v in args.items():
            if a not in axes:
                raise line.err(f"{sname} has no axis {a}; axes are {', '.join(axes) or 'none'}")
            if isinstance(v, str) and v not in axes[a]:
                raise line.err(f"{v} is not a {a} of {sname}; {a}s are {', '.join(axes[a])}")
            combo[a] = v
        for a, vals in st.flat_axes: combo.setdefault(a, vals[0])
        return combo

    # ------------------------------------------------------------------ resolution
    def resolve(self, sname, combo, state, mode):
        """Final field values of one style, axis combination, state and mode. Order: base -> extend
        overrides -> axis values -> state (state fields see the resolved rest values)."""
        key = (sname, tuple(sorted(combo.items())), state, mode)
        if key in self._cache: return self._cache[key]
        st = self.styles[sname]
        if state == 'rest':
            out = {}
            for f, (cat, can_none, dflt) in FIELDS.items():
                if f in st.flat:
                    e, line, _ = st.flat[f]
                    out[f] = self.value(e, combo, mode, {}, f, line)
                elif dflt == 'first':
                    first = next(iter(self.tokens.get(cat, {})), None)
                    if first is None: raise st.line.err(f"style {sname} has no {f} and the theme has no {cat} tokens")
                    out[f] = self.typed(self.tokens[cat][first][mode], cat, f, st.line)
                elif dflt == 'none': out[f] = 'none'
                else: out[f] = Fraction(dflt)
        else:
            frm, fields, line, _ = st.flat_states[state]
            base = self.resolve(sname, combo, frm or 'rest', mode)
            rest = self.resolve(sname, combo, 'rest', mode)
            out = dict(base)
            for f, (e, fl) in fields.items():
                out[f] = self.value(e, combo, mode, rest, f, fl)
        self._cache[key] = out
        return out

    def typed(self, v, cat, field, line):
        kind = v[0]
        if kind == 'color': return v[1]
        if kind in ('u', 't'): return v[1]
        if kind == 'px': return v[1] * 2       # 1px is 2u on the native target
        if kind == 'round': return 'round'
        if kind == 'font': return v[1]
        raise line.err(f"field {field} cannot hold a {kind} value")

    def value(self, e, combo, mode, rest, field, line):
        cat, can_none, _ = FIELDS[field]
        k = e[0]
        if k == 'match':
            axis, arms = e[1], e[2]
            if axis not in combo:
                raise line.err(f"{axis} is not an axis of this style; axes are {', '.join(combo) or 'none'}")
            vals = [v for v, _ in arms]
            st_axes = None
            for v in vals:
                if vals.count(v) > 1: raise line.err(f"{axis} value {v} matched twice")
            chosen = [x for v, x in arms if v == combo[axis]]
            # Every declared value must be covered (checked against the combo source of truth by caller)
            if not chosen: raise line.err(f"{field}: {axis} ? … does not cover {combo[axis]}")
            return self.value(chosen[0], combo, mode, rest, field, line)
        if k == 'kw':
            if e[1] == 'none':
                if not can_none: raise line.err(f"{field} cannot be none")
                return 'none'
            if cat != 'show': raise line.err(f"{e[1]} is not a value for {field}")
            return e[1]
        if k == 'ref':
            tcat, name = e[1], e[2]
            want = cat
            if tcat != want and not (cat in ('space', 'size') and tcat in ('space', 'size')):
                raise line.err(f"{field} takes a {want} token, not {tcat}.{name}")
            return self.typed(self.token(tcat, name, line, mode), tcat, field, line)
        if k == 'field':
            if e[1] not in rest: raise line.err(f"{e[1]} can only be used inside states, where it means the rest value")
            if FIELDS[e[1]][0] != cat: raise line.err(f"{field} cannot take the value of {e[1]}")
            return rest[e[1]]
        if k == 'int': raise line.err(f"a plain number cannot be a {field}")
        if k == 'call':
            if cat != 'color': raise line.err(f"{e[1]} makes a color; {field} is not a color")
            fn, args = e[1], e[2]
            def col(a):
                v = self.value(a, combo, mode, rest, field, line)
                if v == 'none': return None
                return v
            if fn == 'shade':
                c = col(args[0])
                if args[1][0] != 'int': raise line.err('shade(color, steps) takes a whole number of steps')
                return 'none' if c is None else C.shade(c, args[1][1])
            if fn == 'fade':
                c, over = col(args[0]), col(args[1])
                if over is None: raise line.err('fade needs the color it fades into, e.g. fade(ink, color.surface)')
                return 'none' if c is None else C.fade(c, over)
            if fn == 'mix':
                a, b = col(args[0]), col(args[1])
                if args[2][0] != 'int' or not 0 <= args[2][1] <= 100: raise line.err('mix(a, b, percent) takes 0..100')
                if a is None or b is None: raise line.err('mix needs two colors')
                return C.mix(a, b, args[2][1])
        raise line.err(f"cannot use this as {field}")

    def check_matches(self):
        """Every axis match covers every value of its axis (a missing value is an error, not a default)."""
        for st in self.styles.values():
            axes = dict(st.flat_axes)
            exprs = [(f, e, l) for f, (e, l, _) in st.flat.items()]
            for frm, fields, _, _ in st.flat_states.values():
                exprs += [(f, e, l) for f, (e, l) in fields.items()]
            for f, e, line in exprs:
                self._walk_match(e, axes, f, line)

    def _walk_match(self, e, axes, f, line):
        if e[0] == 'match':
            axis = e[1]
            if axis not in axes: raise line.err(f"{axis} is not an axis of this style; axes are {', '.join(axes) or 'none'}")
            vals = [v for v, _ in e[2]]
            for v in vals:
                if v not in axes[axis]: raise line.err(f"{v} is not a {axis}; {axis}s are {', '.join(axes[axis])}")
            missing = [v for v in axes[axis] if v not in vals]
            if missing: raise line.err(f"{f}: {axis} ? … does not cover {', '.join(missing)}")
            for _, x in e[2]: self._walk_match(x, axes, f, line)
        elif e[0] == 'call':
            for a in e[2]: self._walk_match(a, axes, f, line)

    def scale_color(self, name, value, mode, line):
        lo, hi, a, b, sl = self.scales[name]
        ca = self.token('color', a[2], sl, mode)[1]; cb = self.token('color', b[2], sl, mode)[1]
        pct = Fraction(value - lo, hi - lo) * 100
        return C.mix(ca, cb, float(pct))

    # ------------------------------------------------------------------ printing
    def index(self):
        """The full theme as plain text: every token per mode, every style with axes, states, defaults."""
        out = [f"theme {self.name}#{self.ident[:16]}", f"modes {', '.join(self.modes)}", '', 'tokens']
        for cat, table in self.tokens.items():
            for name, vals in table.items():
                shown = {m: fmt(v) for m, v in vals.items()}
                if len(set(shown.values())) == 1: out.append(f"  {cat}.{name} = {next(iter(shown.values()))}")
                else: out.append(f"  {cat}.{name} = " + '  '.join(f"{m}: {s}" for m, s in shown.items()))
        if self.scales:
            out += ['', 'scales']
            for n, (lo, hi, a, b, _) in self.scales.items():
                out.append(f"  {n}: {lo}..{hi} -> color.{a[2]} .. color.{b[2]}")
        out += ['', 'styles']
        for st in self.styles.values():
            ax = '  '.join(f"{a}: {' | '.join(v)}" for a, v in st.flat_axes) or 'no axes'
            out.append(f"  {st.name}{' extends ' + st.base if st.base else ''}  ({ax})")
            out.append(f"    states: rest, {', '.join(st.flat_states) or '-'}")
        out += ['', 'defaults']
        for k, (s, args, _) in self.defaults.items():
            out.append(f"  {k} -> {s}({', '.join(f'{a}: {v}' for a, v in args.items())})")
        if self.transitions:
            out += ['', 'transitions']
            for (s, state), spec in self.transitions.items():
                out.append(f"  {s}.{state}  duration {spec['duration']}  reduced {spec['reduced']}")
        return '\n'.join(out)

    def unused(self):
        toks = [f"{c}.{n}" for c, t in self.tokens.items() for n in t if (c, n) not in self.used_tokens]
        styles = [s.name for s in self.styles.values() if not s.used]
        return toks, styles

def fmt(v):
    k = v[0]
    if k == 'color': return C.hexs(v[1])
    if k in ('u', 't', 'px'): return f"{v[1]}{k}"
    if k == 'ms': return f"{v[1]}ms {v[2]}"
    if k == 'range': return f"{v[1]}u..{'' if v[2] is None else str(v[2]) + 'u'}"
    if k == 'round': return 'round'
    return str(v[1])

def flat_text(theme, sname, combo, state, mode):
    r = theme.resolve(sname, combo, state, mode)
    return '  '.join(f"{f}={C.hexs(v) if isinstance(v, tuple) else v}" for f, v in r.items())

def load(full, pin, line, roots=()):
    path = find_theme(full, theme_roots(roots), line)
    t = Theme(path, full)
    if not pin or len(pin) < 12 or not t.ident.startswith(pin):
        right = f"theme => {full}#{t.ident[:16]}"
        why = 'has no pin' if not pin else ('pin is too short (12+ hex digits)' if len(pin) < 12 else 'pin does not match: the theme changed')
        raise line.err(f"theme {full} {why}", fix=right)
    return t
