"""AXIOM UI compiler (bootstrap, Python). Reads a .axu app and its pinned theme, checks it, and writes
native-profile AXIOM for core/native/android/direct.py. It also supports static HTML output as a compatibility target.

  axui.py APP.axu -o out.axc        compile (fails on any Invalid check)
  axui.py APP.axu --report          checks with outcomes, invalidation and resource report
  axui.py APP.axu --json            the same as machine-readable JSON (one object)
  axui.py --theme axiom.theme       print the full theme index
  axui.py APP.axu --explain 42      final flattened style of the element on line 42, per mode and state
  axui.py APP.axu --uses button     every use of a style, with line and axis values
"""
import sys, os, json, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import UIError
import screen, check, emit, theme as T, color as C
from screen import CONTROLS

def invalidation(app):
    """For every state value: which elements read it, through which property, and the work a change costs."""
    out = {}
    def add(var, node, prop, work): out.setdefault(var, []).append((node, prop, work))
    def names(e, acc):
        if isinstance(e, tuple):
            if e and e[0] == 'var': acc.add(e[1])
            for x in e[1:]: names(x, acc)
        elif isinstance(e, list):
            for x in e: names(x, acc)
        return acc
    for n in app.nodes:
        if n.kind == 'switch': add(n.subject, n, 'shown case', 'structure: draw the other case (its space is reserved)')
        if n.kind == 'with' and n.mode[0] == 'var': add(n.mode[1], n, 'mode', 'paint: colors only, every element below')
        if n.kind == 'Overlay':
            for v in names(n.props['open'], set()): add(v, n, 'overlay open', 'structure: overlay drawn on top, touches go to it')
        if n.text:
            for p in n.text:
                if isinstance(p, tuple) and p[1] in app.state: add(p[1], n, 'text value', 'paint: digits in reserved room')
        e = app.elems.get(n.id)
        if e and e.args:
            for a, v in e.args.items():
                if not isinstance(v, str):
                    for var in names(v[1], set()): add(var, n, f"axis {a}", 'paint: style row changes, size fixed')
        for key in ('enabled', 'loading'):
            if key in n.props:
                for var in names(n.props[key], set()): add(var, n, f"state {key}", 'paint: style row changes')
        if 'value' in n.props and n.kind == 'Slider': add(n.props['value'], n, 'slider value', 'paint: bar length')
        if n.props.get('fill'):
            for var in names(n.props['fill'][2], set()): add(var, n, 'scale fill', 'paint: one color')
        for v, ex in n.props.get('on', []):
            for var in names(ex, set()): add(var, n, 'event handler', 'nothing visible')
    if app.reduced:
        for v in names(app.reduced, set()): out.setdefault(v, []).append((app.root, 'reduced motion', 'animation timing only'))
    return out

def main(argv=None):
    p = argparse.ArgumentParser(description='AXIOM UI compiler')
    p.add_argument('app', nargs='?')
    p.add_argument('-o')
    p.add_argument('--target', choices=('native', 'html'), default='native')
    p.add_argument('--report', action='store_true')
    p.add_argument('--json', action='store_true')
    p.add_argument('--theme')
    p.add_argument('--explain', type=int)
    p.add_argument('--uses')
    p.add_argument('--path', action='append', default=[])
    a = p.parse_args(argv)
    try:
        if a.theme:
            path = T.find_theme(a.theme, T.theme_roots(a.path), _Top(a.theme))
            t = T.Theme(path, a.theme); print(t.index())
            toks, styles = t.unused()
            return 0
        if not a.app: p.error('give an app file or --theme')
        app = screen.App(a.app, a.path)
        rep = check.compile_app(app)
    except UIError as e:
        if a.json: print(json.dumps({'ok': False, 'errors': [e.json()]}, indent=1))
        else: print(e.text(), file=sys.stderr)
        return 1
    th = app.theme
    if a.explain:
        hits = [n for n in app.nodes if n.line.no == a.explain and n.id in app.elems and app.elems[n.id].sname]
        if not hits: print(f"no styled element on line {a.explain}", file=sys.stderr); return 1
        for n in hits:
            e = app.elems[n.id]; st = th.styles[e.sname]
            src = 'its own style' if n.style else f"the theme default for {n.kind}"
            print(f"{n.where()}: {n.label()} uses {e.sname} ({src}){' extends ' + st.base if st.base else ''}")
            for combo in e.combos:
                for state in e.states:
                    for m in th.modes:
                        print(f"  {e.sname}({', '.join(f'{k}: {v}' for k, v in combo.items())}) {state:8} {m:9} {T.flat_text(th, e.sname, combo, state, m)}")
        return 0
    if a.uses:
        for n in app.nodes:
            e = app.elems.get(n.id)
            if e and e.sname == a.uses:
                args = ', '.join(f"{k}: {v if isinstance(v, str) else 'runtime'}" for k, v in e.args.items())
                print(f"{n.where()}: {n.label()}  {a.uses}({args})")
        return 0
    em = None
    if not rep.errors:
        try:
            if a.target == 'html':
                from html_target import render
                src = render(app)
            else:
                em = emit.Emitter(app); src = em.emit()
        except UIError as e:
            if a.json: print(json.dumps({'ok': False, 'errors': [e.json()]}, indent=1))
            else: print(e.text(), file=sys.stderr)
            return 1
        if a.o:
            os.makedirs(os.path.dirname(os.path.abspath(a.o)), exist_ok=True)
            open(a.o, 'w', encoding='utf-8').write(src)
    if a.json:
        print(json.dumps({'ok': not rep.errors, 'checks': [{'check': c, 'outcome': o, 'detail': d} for c, o, d in rep.items],
                          'errors': rep.errors}, indent=1, default=str))
    else:
        for e in rep.errors:
            print(f"{e['file']}:{e['line']}: {e['kind']}: {e['message']}" + (f"\n  fix: {e['fix']}" if e.get('fix') else ''), file=sys.stderr)
        if a.report:
            print(f"checks for {app.name} with theme {th.name}#{th.ident[:16]}")
            for c, o, d in rep.items: print(f"  {o:12} {c}: {d}")
            toks, styles = th.unused()
            if toks or styles: print(f"  unused in theme: {', '.join(styles + toks)}")
            print('\ninvalidation (what each state change costs)')
            for var, uses in invalidation(app).items():
                print(f"  {var}:")
                for n, prop, work in uses: print(f"    {n.where()} {n.label()}: {prop} -> {work}")
            if em: print('\n' + emit.report(app, em))
    return 1 if rep.errors else 0

class _Top:
    def __init__(self, name): self.name = name
    def err(self, msg, **kw): return UIError(msg, '<command line>', 0, **kw)

if __name__ == '__main__':
    sys.exit(main())
