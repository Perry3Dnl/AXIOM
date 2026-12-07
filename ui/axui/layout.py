"""Layout in exact units (u, as fractions) for one screen width W and one font scale.

Every element gets a rectangle. Decisions (where a row wraps, how text breaks, which fit case is
chosen, whether a container overflows) are recorded in `sig`. Each decision only moves one way as
W grows (given its ancestors' decisions), so if `sig` is equal at two widths it is equal at every
width between them, and every position in between is a linear function of W. check.py uses this.

Problems (content that does not fit and has no overflow rule, clipped controls) go to `problems`.
"""
from fractions import Fraction as F
from screen import CONTROLS, SYSTEM
import theme as T

class Elem:
    """Resolved facts about one element: style, the combos it can show, and its size fields."""
    def __init__(self, node, app):
        self.node = node
        th = app.theme
        if node.kind in ('column', 'row', 'grid', 'stack') and node.style is None:
            self.sname, self.args = None, {}
        else:
            if node.style is None:
                if node.kind not in th.defaults:
                    raise node.line.err(f"{node.kind} has no style and {th.name} has no default for {node.kind}",
                                        fix=f"add  {node.kind} -> <style>  under defaults in the theme")
                self.sname, self.args = th.defaults[node.kind][0], dict(th.defaults[node.kind][1])
            else:
                self.sname, self.args = node.style
            static = {a: v for a, v in self.args.items() if isinstance(v, str)}
            th.style_call(self.sname, static, node.line)
            st = th.styles[self.sname]
            axes = dict(st.flat_axes)
            for a, v in self.args.items():
                if not isinstance(v, str):
                    if a not in axes: raise node.line.err(f"{self.sname} has no axis {a}")
                    for _, val in v[2]:
                        if val not in axes[a]: raise node.line.err(f"{val} is not a {a} of {self.sname}; {a}s are {', '.join(axes[a])}")
            # Checkbox and Switch drive an axis named value from their state value.
            if node.kind in ('Checkbox', 'Switch') and 'value' in axes:
                if 'value' in self.args: raise node.line.err('the value axis follows value:, do not set it')
                if 'value' not in node.props: raise node.line.err(f"{node.kind} needs value: <state 0..1>")
                if len(axes['value']) != 2: raise node.line.err(f"{self.sname}'s value axis needs exactly two values (off and on)")
                self.args['value'] = ('match', ('var', node.props['value']), [(0, axes['value'][0]), ('_', axes['value'][1])])
            self.combos = list(self.reachable(th, st))
            self.states = ['rest'] + [s for s in T.REQUIRED_STATES.get(node.kind, ()) ]
            missing = [s for s in T.REQUIRED_STATES.get(node.kind, ()) if s not in st.flat_states]
            if missing:
                raise node.line.err(f"{node.kind} needs a look for {', '.join(missing)}, and style {self.sname} has none",
                                    fix=f"add under {self.sname}: states / {missing[0]} …  (or from <state>)")
            sizes = {tuple((f, th.resolve(self.sname, c, 'rest', th.modes[0])[f]) for f in T.LAYOUT_FIELDS) for c in self.combos}
            if len(sizes) > 1:
                raise node.line.err(f"the axes chosen at run time change size ({', '.join(T.LAYOUT_FIELDS)}); "
                                    "only the look may change at run time, so pick size axes in the source")
            self.f = th.resolve(self.sname, self.combos[0], 'rest', th.modes[0])

    def reachable(self, th, st):
        import itertools
        names = [a for a, _ in st.flat_axes]; choices = []
        for a, vals in st.flat_axes:
            v = self.args.get(a, vals[0])
            if isinstance(v, str): choices.append([v])
            else: choices.append(sorted({x for _, x in v[2]}, key=vals.index))
        for combo in itertools.product(*choices): yield dict(zip(names, combo))

def digits(hi): return len(str(max(0, hi)))

class Layout:
    def __init__(self, app, W, fs, elems):
        self.app, self.W, self.fs, self.E = app, F(W), F(fs), elems
        self.rect, self.lines, self.sig, self.problems, self.clipped = {}, {}, [], [], {}
        self.H = app.target[1]
        root = app.root
        h = self.place(root, F(0), F(0), self.W, None)
        self.content_h = h
        top = root
        while top.kind == 'with': top = top.children[0]
        if h < self.H:                      # the top container fills the screen, so its fill covers it
            x, y, w, _ = self.rect[top.id]; self.rect[top.id] = (x, y, w, self.H)
        if h > self.H and not self.scrolls(root):
            self.problem(root, 'overflow', f"the screen content is {fmt(h)} tall but the screen is {fmt(self.H)}; "
                         "give the top container overflow: scroll", 'overflow: scroll')
        for ov in app.overlays:
            nw = min(self.natural(ov.children[0]), self.W)
            hh = self.measure_h(ov.children[0], nw)
            x, y = (self.W - nw) / 2, max(F(0), (self.H - hh) / 2)
            self.rect[ov.id] = (x, y, nw, hh)
            self.place(ov.children[0], x, y, nw, None)

    def scrolls(self, n):
        while n.kind == 'with': n = n.children[0]
        return n.props.get('overflow') == 'scroll'
    def problem(self, n, kind, msg, fix=None):
        self.problems.append((n, kind, msg, fix))
        self.sig.append(('problem', n.id, kind))

    # -------------------------------------------------------------- text metrics
    def tsize(self, n): return self.E[n.id].f['text'] * self.fs
    def adv(self, t): return t * 6 / 7
    def text_words(self, n):
        """Words with their widths; a {value} counts with the room for its largest value."""
        t = self.tsize(n); words = []
        for p in n.text:
            if isinstance(p, str):
                for i, w in enumerate(p.split(' ')):
                    if i: words.append(None)            # a space
                    if w: words.append(len(w))
            else:
                lo, hi = (self.app.state[p[1]].lo, self.app.state[p[1]].hi) if p[1] in self.app.state else SYSTEM[p[1]]
                words.append(digits(hi))
        return t, words
    def text_w(self, n):
        t, words = self.text_words(n)
        chars = sum(1 if w is None else w for w in words)
        return self.adv(t) * chars - (t / 7 if chars else 0)

    def wrap(self, n, avail):
        t, words = self.text_words(n); a = self.adv(t)
        lines, cur, breaks = 1, 0, []
        for i, w in enumerate(words):
            if w is None: continue
            need = (cur + (1 if cur else 0) + w) * a - t / 7
            if cur and need > avail:
                lines += 1; cur = w; breaks.append(i)
            else: cur = cur + (1 if cur else 0) + w
        return lines, tuple(breaks)

    # -------------------------------------------------------------- natural widths
    def natural(self, n):
        k = n.kind; p = n.props
        if k == 'Text': return self.text_w(n)
        if k in ('with',): return self.natural(n.children[0])
        if k == 'switch': return max(self.natural(c) for _, c in n.cases)
        if k == 'fit': return self.natural(self.fit_case(n)[1])
        if k == 'Overlay': return F(0)
        if k in ('column', 'row', 'grid', 'stack'):
            inset = p.get('inset', F(0)); gap = p.get('gap', F(0))
            kids = [c for c in n.children if c.kind != 'Overlay']
            ws = [self.natural(c) for c in kids]
            if 'width' in p: return p['width']
            if not ws: return 2 * inset
            if k == 'row': return sum(ws) + gap * (len(ws) - 1) + 2 * inset
            if k == 'grid':
                cols = p.get('cols', 1); return max(ws) * cols + gap * (cols - 1) + 2 * inset
            return max(ws) + 2 * inset
        f = self.E[n.id].f; ms = f['min_size']; inset = f['inset']
        if 'width' in p: return p['width']
        t = self.tsize(n) if n.text else F(0)
        tw = self.text_w(n) if n.text else F(0)
        if k == 'Button': return max(ms, tw + 2 * inset)
        if k == 'Checkbox': return max(ms, t + t / 2 + tw + 2 * inset)
        if k == 'Switch': return max(ms, 2 * t + t / 2 + tw + 2 * inset)
        if k == 'Slider': return max(ms * 3, tw + 2 * inset)
        if k == 'Box': return max(ms, tw + 2 * inset)
        raise AssertionError(k)

    def own_h(self, n, w):
        f = self.E[n.id].f; ms = f['min_size']; inset = f['inset']; p = n.props
        t = self.tsize(n) if n.text else F(0)
        if n.kind == 'Box':
            return p.get('height', max(ms, t + 2 * inset))
        return max(ms, t + 2 * inset)

    def measure_h(self, n, w):
        save = (dict(self.rect), list(self.sig), list(self.problems), dict(self.lines), dict(self.clipped))
        h = self.place(n, F(0), F(0), w, None)
        self.rect, self.sig, self.problems, self.lines, self.clipped = save
        return h

    def fit_case(self, n):
        for i, (cls, node) in enumerate(n.cases):
            if cls == '_': return i, node
            lo, hi = self.app.theme.tokens['width'][cls][self.app.theme.modes[0]][1:]
            if self.W >= lo and (hi is None or self.W <= hi): return i, node
        raise AssertionError

    # -------------------------------------------------------------- placement
    def place(self, n, x, y, w, _):
        k = n.kind; p = n.props
        if k == 'with':
            h = self.place(n.children[0], x, y, w, None); self.rect[n.id] = (x, y, w, h); return h
        if k == 'switch':
            h = max(self.place(c, x, y, w, None) for _, c in n.cases)
            self.rect[n.id] = (x, y, w, h); return h
        if k == 'fit':
            i, c = self.fit_case(n); self.sig.append(('fit', n.id, i))
            h = self.place(c, x, y, w, None); self.rect[n.id] = (x, y, w, h); return h
        if k == 'Text':
            nat = self.text_w(n); t = self.tsize(n); lines = 1
            if nat > w:
                ov = p.get('overflow')
                if ov == 'wrap':
                    lines, br = self.wrap(n, w); self.sig.append(('wrap', n.id, br))
                    longest = max(self.word_ws(n)) if self.word_ws(n) else 0
                    if longest > w: self.problem(n, 'overflow', f"{n.label()}: one word is {fmt(longest)} wide but the space is {fmt(w)}", None)
                elif ov in ('clip', 'ellipsis'):
                    self.sig.append(('cut', n.id)); self.clipped[n.id] = True
                else:
                    self.sig.append(('cut', n.id)); self.clipped[n.id] = True
                    self.problem(n, 'overflow', f"{n.label()} is {fmt(nat)} wide but gets {fmt(w)}; say what happens",
                                 'overflow: wrap  (or ellipsis, clip)')
            else: self.sig.append(('fits', n.id))
            h = (lines * 9 - 2) * t / 7; self.lines[n.id] = lines     # 2px of leading per line at 14t
            self.rect[n.id] = (x, y, w, h); return h
        if k in CONTROLS or k == 'Box':
            nat = self.natural(n)
            if nat > w:
                self.sig.append(('tight', n.id))
                self.problem(n, 'overflow', f"{n.label()} needs {fmt(nat)} but gets {fmt(w)}; controls are never cut",
                             'make room: overflow: wrap on its row, a shorter label, or a fit case')
            else: self.sig.append(('ok', n.id))
            h = self.own_h(n, w); self.rect[n.id] = (x, y, w, h); return h
        # containers
        inset = p.get('inset', F(0)); gap = p.get('gap', F(0))
        kids = [c for c in n.children if c.kind != 'Overlay']
        for c in n.children:
            if c.kind == 'Overlay' and c not in self.app.overlays: self.app.overlays.append(c)
        if 'width' in p: w = min(w, p['width'])
        iw = w - 2 * inset; cy = y + inset
        align = p.get('align', 'stretch' if k != 'row' else 'center')
        if k in ('column', 'stack'):
            hs = []
            for c in kids:
                cw = iw if align == 'stretch' or c.kind in ('row', 'column', 'grid', 'stack', 'switch', 'fit', 'with') else min(self.natural(c), iw)
                cx = x + inset + {'start': 0, 'stretch': 0, 'center': (iw - cw) / 2, 'end': iw - cw}[align]
                ch = self.place(c, cx, cy if k == 'column' else y + inset, cw, None)
                hs.append(ch)
                if k == 'column': cy += ch + gap
            h = (sum(hs) + gap * (len(hs) - 1) if k == 'column' else max(hs)) + 2 * inset
            if 'height' in p:
                if h > p['height'] and p.get('overflow') not in ('clip', 'scroll'):
                    self.problem(n, 'overflow', f"{k} content is {fmt(h)} tall but height is {fmt(p['height'])}", 'overflow: scroll')
                h = p['height']
            self.rect[n.id] = (x, y, w, h); return h
        if k == 'grid':
            cols = p.get('cols', 1); cw = (iw - gap * (cols - 1)) / cols
            rows = [kids[i:i + cols] for i in range(0, len(kids), cols)]
            for r in rows:
                hs = [self.place(c, x + inset + j * (cw + gap), cy, cw, None) for j, c in enumerate(r)]
                cy += max(hs) + gap
            h = cy - gap - y + inset if rows else 2 * inset
            self.rect[n.id] = (x, y, w, h); return h
        if k == 'row':
            ws = [self.natural(c) for c in kids]
            ov = p.get('overflow')
            lines = [list(range(len(kids)))]
            total = sum(ws) + gap * (len(ws) - 1)
            if total > iw:
                if ov == 'wrap':
                    lines, cur, used = [], [], F(0)
                    for i, cw in enumerate(ws):
                        need = used + (gap if cur else 0) + cw
                        if cur and need > iw: lines.append(cur); cur, used = [i], cw
                        else: cur.append(i); used = need
                    lines.append(cur)
                    self.sig.append(('rwrap', n.id, tuple(len(l) for l in lines)))
                elif ov in ('clip', 'scroll'):
                    self.sig.append(('rcut', n.id))
                else:
                    self.sig.append(('rcut', n.id))
                    self.problem(n, 'overflow', f"row needs {fmt(total + 2 * inset)} but gets {fmt(w)}; say what happens",
                                 'overflow: wrap  (or clip, scroll)')
            else: self.sig.append(('rfit', n.id))
            for line in lines:
                lw = sum(ws[i] for i in line) + gap * (len(line) - 1)
                grow = {i: kids[i].props.get('grow', 1 if kids[i].kind == 'Slider' else 0) for i in line}
                extra = max(F(0), iw - lw); tg = sum(grow.values())
                hs = {}
                cx = x + inset
                for i in line:
                    cw = ws[i] + (extra * grow[i] / tg if tg else 0)
                    hs[i] = self.measure_h(kids[i], cw)
                lh = max(hs.values())
                for i in line:
                    cw = ws[i] + (extra * grow[i] / tg if tg else 0)
                    dy = {'start': 0, 'stretch': 0, 'center': (lh - hs[i]) / 2, 'end': lh - hs[i]}[align]
                    self.place(kids[i], cx, cy + dy, cw, None)
                    if ov in ('clip', None) and cx + cw > x + inset + iw:
                        self.clipped[kids[i].id] = True
                        if kids[i].kind in CONTROLS and ov == 'clip':
                            self.problem(kids[i], 'clip', f"overflow: clip cuts {kids[i].label()}; controls are never cut",
                                         'overflow: wrap')
                    cx += cw + gap
                cy += lh + gap
            h = cy - gap - y + inset
            self.rect[n.id] = (x, y, w, h); return h
        raise AssertionError(k)

    def word_ws(self, n):
        t, words = self.text_words(n)
        return [w * self.adv(t) - t / 7 for w in words if w]

def fmt(v):
    v = F(v)
    return f"{v.numerator}u" if v.denominator == 1 else f"{float(v):.1f}u"

def number(app):
    """Give every node an id (depth first) and resolve each element's style facts."""
    nodes, elems = [], {}
    def walk(n, path):
        n.id = len(nodes); n.path = path; nodes.append(n)
        if n.kind not in ('switch', 'fit', 'with', 'Overlay'):
            elems[n.id] = Elem(n, app)
        if n.kind in ('switch', 'fit'):
            for i, (v, c) in enumerate(n.cases): walk(c, path + ((n.id, i),))
        else:
            for c in n.children:
                walk(c, path + ((n.id, 'overlay'),) if c.kind == 'Overlay' else path)
    walk(app.root, ())
    return nodes, elems
