"""The compiler's checks. Every check ends Proven, Invalid (with a counterexample) or Conditional
(holds because a written run-time rule is checked every time). Nothing is skipped or trusted.

Width proof: layout decisions only move one way as the width grows, so the range splits into
intervals with one fixed set of decisions (found by bisection on whole units). Inside an interval
every rectangle edge is linear in the width, so a linear condition that holds at both ends holds
everywhere between. Overlap of two controls is checked by finding one side that separates them at
both ends; when no single side does, every whole width of that interval is checked one by one.
"""
from fractions import Fraction as F
from layout import Layout, number, fmt
from screen import CONTROLS, SYSTEM, rng, show
import theme as T
import color as C

PROVEN, INVALID, CONDITIONAL = 'Proven', 'Invalid', 'Conditional'
TAP = F(48)

class Report:
    def __init__(self):
        self.items = []          # (check, outcome, detail)
        self.errors = []         # (file, line, kind, message, fix, data)
    def add(self, check, outcome, detail=''): self.items.append((check, outcome, detail))
    def error(self, node, kind, msg, fix=None, **data):
        self.errors.append({'file': node.line.file, 'line': node.line.no, 'kind': kind,
                            'element': node.label(), 'message': msg, **({'fix': fix} if fix else {}), **data})

def compile_app(app):
    nodes, elems = number(app)
    app.nodes, app.elems = nodes, elems
    rep = Report()
    check_handlers(app, rep)
    check_labels(app, rep)
    check_contrast(app, rep)
    check_layout(app, rep)
    rep.add('system values', CONDITIONAL if uses_system(app) else PROVEN,
            'fps, draw_us, hz and shown are capped to their shown digits at run time' if uses_system(app) else '')
    return rep

def uses_system(app):
    return any(isinstance(p, tuple) and p[1] in SYSTEM for n in app.nodes if n.text for p in n.text)

# ---------------------------------------------------------------------------- handlers and ranges
def check_handlers(app, rep):
    bad = 0
    def bound(n, e, what):
        try: return rng(app, e)
        except ValueError as ex:
            rep.error(n, 'range', f"{what}: {ex}"); return None
    for n in app.nodes:
        for v, e in n.props.get('on', []):
            r = bound(n, e, f"{v} = {show(e)}")
            if r is None: bad += 1; continue
            s = app.state[v]
            if r[0] < s.lo or r[1] > s.hi:
                bad += 1
                lo = f"max({show(e)}, {s.lo})" if r[0] < s.lo else show(e)
                fix = f"{v} = " + (f"min({lo}, {s.hi})" if r[1] > s.hi else lo)
                rep.error(n, 'range', f"{v} = {show(e)} can reach {r[0] if r[0] < s.lo else r[1]}, outside {v}'s range {s.lo}..{s.hi}",
                          fix, counterexample=r)
        if n.kind in ('Checkbox', 'Switch') and 'value' in n.props:
            s = app.state[n.props['value']]
            if (s.lo, s.hi) != (0, 1): bad += 1; rep.error(n, 'range', f"{n.kind} value {s.name} must be 0..1")
        if n.kind == 'Slider':
            if 'value' not in n.props: bad += 1; rep.error(n, 'range', 'Slider needs value: <state>')
        if n.props.get('fill'):
            _, sc, e = n.props['fill']; r = bound(n, e, 'fill'); lo, hi = app.theme.scales[sc][:2]
            if r and (r[0] < lo or r[1] > hi):
                bad += 1; rep.error(n, 'range', f"{show(e)} can be {r[0]}..{r[1]}, outside scale {sc} {lo}..{hi}")
    rep.add('state ranges', INVALID if bad else PROVEN, 'every assignment stays inside its declared range')

def check_labels(app, rep):
    bad = 0
    for n in app.nodes:
        if n.kind in CONTROLS and not n.text and not n.props.get('a11y'):
            bad += 1; rep.error(n, 'label', f"{n.kind} has no label", f'add a text "…" or a11y: "…"')
    rep.add('labels', INVALID if bad else PROVEN, 'every control has a label')

# ---------------------------------------------------------------------------- contrast
def modes_of(app):
    """Which modes each node can be drawn in, from with-mode blocks above it."""
    out = {}
    def walk(n, modes):
        if n.kind == 'with':
            modes = [n.mode[1]] if n.mode[0] == 'static' else list(app.theme.modes)
        out[n.id] = modes
        for c in n.children: walk(c, modes)
        for _, c in n.cases: walk(c, modes)
    walk(app.root, list(app.theme.modes))
    return out

def backgrounds(app):
    """For each node, the containers above it (nearest first) that may paint a fill."""
    out = {}
    def walk(n, stack):
        out[n.id] = list(stack)
        e = app.elems.get(n.id)
        nxt = ([n] + stack) if e is not None and e.sname and n.kind in ('column', 'row', 'grid', 'stack') else stack
        if n.kind == 'Overlay': nxt = stack
        for c in n.children: walk(c, nxt)
        for _, c in n.cases: walk(c, nxt)
    walk(app.root, [])
    return out

def bg_of(app, chain, mode):
    th = app.theme
    for c in chain:
        e = app.elems[c.id]
        fill = th.resolve(e.sname, e.combos[0], 'rest', mode)['fill']
        if fill != 'none': return fill
    return None

def check_contrast(app, rep):
    th = app.theme; modes = modes_of(app); bgs = backgrounds(app)
    checked = bad = 0
    for n in app.nodes:
        e = app.elems.get(n.id)
        if e is None or e.sname is None: continue
        for mode in modes[n.id]:
            parent = bg_of(app, bgs[n.id], mode)
            for combo in e.combos:
                for state in e.states:
                    if state == 'disabled' or (state == 'loading' and th.styles[e.sname].flat_states['loading'][0] == 'disabled'):
                        continue      # WCAG exempts inactive controls
                    r = th.resolve(e.sname, combo, state, mode)
                    own = r['fill'] if r['fill'] != 'none' else parent
                    if n.kind in ('column', 'row', 'grid', 'stack'):
                        if r['fill'] != 'none' and parent is None: pass
                        continue
                    pairs = []
                    if n.text or n.kind in ('Checkbox', 'Switch', 'Slider'):
                        text_bg = parent if n.kind in ('Checkbox', 'Switch', 'Slider') else own
                        if n.props.get('fill'): text_bg = 'scale'
                        large = r['text'] >= 24
                        if n.text: pairs.append(('text', r['ink'], text_bg, 3.0 if large else 4.5))
                    if r['mark'] != 'none' and r['fill'] != 'none':
                        pairs.append(('mark', r['mark'], r['fill'], 3.0))
                    for what, fg, bgc, need in pairs:
                        if bgc is None:
                            rep.error(n, 'contrast', f"{n.label()} has no background in mode {mode}: give a container a fill")
                            bad += 1; continue
                        cases = [(None, bgc)] if bgc != 'scale' else scale_cases(app, n, mode)
                        for val, bgv in cases:
                            checked += 1
                            ratio = C.contrast(fg, bgv)
                            if ratio < need:
                                bad += 1
                                where = '' if val is None else f" at value {val}"
                                rep.error(n, 'contrast',
                                    f"{n.label()}: {what} {C.hexs(fg)} on {C.hexs(bgv)} is {ratio:.2f}:1, needs {need}:1 "
                                    f"({e.sname}({', '.join(f'{a}: {v}' for a, v in combo.items())}) state {state} mode {mode}{where})",
                                    f"change a color token or the {state} look of {e.sname}",
                                    style=e.sname, combo=combo, state=state, mode=mode, ratio=round(ratio, 2))
    rep.add('contrast', INVALID if bad else PROVEN, f"{checked} ink/background pairs over every mode, variant and state")

def scale_cases(app, n, mode):
    _, sc, e = n.props['fill']
    lo, hi = rng(app, e)
    return [(v, app.theme.scale_color(sc, v, mode, n.line)) for v in range(lo, hi + 1)]

# ---------------------------------------------------------------------------- layout proof
def controls(app):
    return [n for n in app.nodes if n.kind in CONTROLS]

def coexist(a, b):
    pa, pb = dict(a.path), dict(b.path)
    for k in set(pa) & set(pb):
        if pa[k] != pb[k]: return False
    if any(v == 'overlay' for v in pa.values()) != any(v == 'overlay' for v in pb.values()): return False
    return True

def sep_conditions(r1, r2):
    """Which sides separate two rectangles (a set of names), with their slack values."""
    (x1, y1, w1, h1), (x2, y2, w2, h2) = r1, r2
    return {'left': x2 - (x1 + w1), 'right': x1 - (x2 + w2), 'above': y2 - (y1 + h1), 'below': y1 - (y2 + h2)}

def check_layout(app, rep):
    lo, hi = int(app.width_range[0]), int(app.width_range[1])
    ctrls = controls(app)
    pairs = [(a, b) for i, a in enumerate(ctrls) for b in ctrls[i + 1:] if coexist(a, b)]
    total_layouts = 0; intervals_all = 0
    reported = set()
    for fs in app.font_scales:
        cache = {}
        def L(W):
            nonlocal total_layouts
            if W not in cache: cache[W] = Layout(app, W, fs, app.elems); total_layouts += 1
            return cache[W]
        intervals = []
        def split(a, b):
            if L(a).sig == L(b).sig: intervals.append((a, b)); return
            if b - a == 1: intervals.append((a, a)); intervals.append((b, b)); return
            m = (a + b) // 2; split(a, m); split(m, b)
        split(lo, hi)
        # merge touching intervals with the same decisions
        merged = []
        for a, b in sorted(set(intervals)):
            if merged and merged[-1][1] >= a - 1 and L(merged[-1][0]).sig == L(a).sig:
                merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
            elif merged and merged[-1][1] >= b: continue
            else: merged.append((a, b))
        intervals_all += len(merged)
        for a, b in merged:
            for W in sorted({a, b}):
                lay = L(W)
                for n, kind, msg, fix in lay.problems:
                    key = (n.id, kind, fs)
                    if key in reported: continue
                    reported.add(key)
                    rep.error(n, kind, f"{msg} (at width {W}u, font scale {float(fs)})", fix, width=W, font_scale=float(fs))
                for c in ctrls:
                    if c.id not in lay.rect: continue
                    x, y, w, h = lay.rect[c.id]
                    if (w < TAP or h < TAP) and (c.id, 'tap', fs) not in reported:
                        reported.add((c.id, 'tap', fs))
                        rep.error(c, 'tap', f"{c.label()} is {fmt(w)} x {fmt(h)}; touch targets are at least 48u x 48u "
                                  f"(at width {W}u, font scale {float(fs)})", 'use a style with min_size: size.tap', width=W)
            for p, q in pairs:
                if (p.id, q.id, 'overlap', fs) in reported: continue
                ra, rb = L(a).rect, L(b).rect
                if not all(i in r for i in (p.id, q.id) for r in (ra, rb)): continue   # not shown at these widths
                sa, sb = sep_conditions(ra[p.id], ra[q.id]), sep_conditions(rb[p.id], rb[q.id])
                if any(sa[k] >= 0 and sb[k] >= 0 for k in sa): continue
                for W in range(a, b + 1):     # no single side separates them at both ends: check each width
                    r = L(W).rect; s = sep_conditions(r[p.id], r[q.id])
                    if not any(v >= 0 for v in s.values()):
                        reported.add((p.id, q.id, 'overlap', fs))
                        ov = min(-v for v in s.values())
                        rep.error(p, 'overlap', f"{p.label()} ({p.where()}) and {q.label()} ({q.where()}) overlap by {fmt(ov)} "
                                  f"at width {W}u, font scale {float(fs)}", 'separate them: a row or column instead of a stack, or a gap',
                                  width=W, other=q.where())
                        break
    bad = any(e['kind'] in ('overflow', 'clip', 'tap', 'overlap') for e in rep.errors)
    rep.add('layout', INVALID if bad else PROVEN,
            f"every whole width {lo}u..{hi}u at font scale {', '.join(str(float(f)) for f in app.font_scales)}: "
            f"{intervals_all} intervals, {total_layouts} layout passes instead of {(hi - lo + 1) * len(app.font_scales)}")
    app.layout_passes = total_layouts
