"""Tests for the AXIOM UI compiler: themes, checks (each with a failing example), the width proof,
and the emitted native code run as real ARM64 instructions in Unicorn."""
import sys, os, tempfile, unittest, textwrap
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent)); sys.path.insert(0, str(HERE))
import theme as T, screen, check, emit, color as C
from common import UIError
from layout import Layout
ROOT = HERE.parents[2]
APP = ROOT / 'ui/apps/perry/ui_test.axu'
THEME = ROOT / 'ui/themes/perry/theme.axt'
PIN = T.Theme(str(THEME), 'perry.theme').ident[:16]

def write(text, name='t.axu', d=None):
    d = d or tempfile.mkdtemp(); p = Path(d) / name; p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text).lstrip()); return p

def app_src(body, state='  n 0..9 = 0\n', extra=''):
    return f"app t.app\ntheme => perry.theme#{PIN}\n{extra}state\n{state}screen\n" + textwrap.indent(textwrap.dedent(body), '  ')

def compile_text(body, **kw):
    a = screen.App(str(write(app_src(body, **kw)))); return a, check.compile_app(a)

def theme_with(edit_from, edit_to):
    d = tempfile.mkdtemp(); src = THEME.read_text()
    assert edit_from in src, edit_from
    return write(src.replace(edit_from, edit_to).replace('theme perry.theme', 'theme test.theme'), 'test/theme.axt', d), d

class ThemeTests(unittest.TestCase):
    def test_index_and_tables(self):
        t = T.Theme(str(THEME), 'perry.theme')
        idx = t.index()
        self.assertIn('button  (tone: primary | ghost | danger  size: m | l)', idx)
        self.assertIn('link extends button', idx)
        r = t.resolve('button', {'tone': 'primary', 'size': 'm'}, 'pressed', 'light')
        self.assertEqual(r['fill'], C.shade(t.resolve('button', {'tone': 'primary', 'size': 'm'}, 'rest', 'light')['fill'], -2))
        self.assertEqual(t.resolve('link', {'tone': 'primary', 'size': 'm'}, 'rest', 'dark')['fill'], 'none')

    def bad(self, a, b, msg):
        p, d = theme_with(a, b)
        with self.assertRaises(UIError) as e: T.Theme(str(p), 'test.theme')
        self.assertIn(msg, str(e.exception))
        return str(e.exception)

    def test_theme_errors(self):
        self.bad('override fill   none', 'fill   none', 'write override to say so')
        self.bad('inset  space.l\n    corner radius.m', 'inset  raw(16u)\n    corner radius.m', 'raw values belong in tokens')
        self.bad('ink    color.ink\n    inset  space.m', 'ink    color.inq\n    inset  space.m', 'Did you mean: color.ink' if False else 'no token color.inq')
        self.bad('dark: raw(oklch(0.27 0.03 255))  contrast: raw(#000000)', 'dark: raw(oklch(0.27 0.03 255))', 'no value for mode contrast')
        self.bad('pressed   fill: shade(fill, -2)  ink: ink', 'pressed   inset: space.s', 'changes size')
        self.bad('button.pressed    duration: motion.calm   reduced: instant', 'button.pressed    duration: motion.calm', 'reduced motion')
        self.bad('ghost -> color.accent | danger -> color.on_danger', 'ghost -> color.accent', 'does not cover danger')
        self.bad('space   none: raw(0u)', 'space   none: raw(0t)', 'space tokens are in u, not t')
        self.bad('body: raw(14t)', 'body: raw(15t)', 'sizes 14t, 28t and 42t')

    def test_pin(self):
        p = write(app_src('Text "A"').replace(PIN, PIN[:-1] + ('0' if PIN[-1] != '0' else '1')))
        with self.assertRaises(UIError) as e: screen.App(str(p))
        self.assertIn('pin does not match', str(e.exception)); self.assertIn(f"theme => perry.theme#{PIN}", str(e.exception))
        # comments and spacing do not change the identity
        t1 = T.identity(THEME.read_text(), 'a'); t2 = T.identity(THEME.read_text().replace('\n\n', '\n\n# note\n'), 'a')
        self.assertEqual(t1, t2)

class CheckTests(unittest.TestCase):
    def test_test_app_is_proven(self):
        a = screen.App(str(APP)); rep = check.compile_app(a)
        self.assertEqual(rep.errors, [])
        outcomes = {c: o for c, o, _ in rep.items}
        self.assertEqual(outcomes['layout'], 'Proven'); self.assertEqual(outcomes['contrast'], 'Proven')
        self.assertEqual(outcomes['system values'], 'Conditional')
        self.assertLess(a.layout_passes, (1440 - 320 + 1) * 3 // 4)

    def kinds(self, rep): return {e['kind'] for e in rep.errors}

    def test_range_error_prints_fix(self):
        _, rep = compile_text('column overflow: scroll\n  Button "UP" on: n = n + 1\n')
        self.assertEqual(self.kinds(rep), {'range'})
        self.assertEqual(rep.errors[0]['fix'], 'n = min(n + 1, 9)')

    def test_label_required(self):
        _, rep = compile_text('column\n  Slider value: n\n')
        self.assertIn('label', self.kinds(rep))

    def test_look_cannot_be_set_on_element(self):
        with self.assertRaises(UIError) as e: compile_text('column\n  Button "A" ink: color.danger\n')
        self.assertIn('the look comes from the theme', str(e.exception))

    def test_unknown_style_suggests(self):
        with self.assertRaises(UIError) as e: compile_text('column\n  Button theme.buton "A"\n')
        self.assertIn('Did you mean: button', str(e.exception))

    def test_overflow_found_at_narrow_width(self):
        _, rep = compile_text('column\n  row gap: space.m\n    Button "FIRST ONE"\n    Button "SECOND ONE"\n    Button "THIRD ONE"\n')
        e = [x for x in rep.errors if x['kind'] == 'overflow'][0]
        self.assertIn('say what happens', e['message']); self.assertEqual(e['fix'], 'overflow: wrap  (or clip, scroll)')
        _, rep = compile_text('column\n  row gap: space.m overflow: wrap\n    Button "FIRST ONE"\n    Button "SECOND ONE"\n    Button "THIRD ONE"\n')
        self.assertEqual(rep.errors, [])

    def test_overlap_in_stack(self):
        _, rep = compile_text('column\n  stack\n    Button "A"\n    Button "B"\n')
        self.assertIn('overlap', self.kinds(rep))

    def test_tap_size(self):
        p, d = theme_with('min_size size.tap\n    states\n      pressed   fill: shade(fill, -2)  ink: ink',
                          'states\n      pressed   fill: shade(fill, -2)  ink: ink')
        pin = T.Theme(str(p), 'test.theme').ident[:16]
        src = app_src('column\n  row\n    Button theme.button(size: m) "A"\n').replace(f'perry.theme#{PIN}', f'test.theme#{pin}')
        a = screen.App(str(write(src)), [d]); rep = check.compile_app(a)
        self.assertIn('tap', self.kinds(rep))

    def test_contrast_counterexample_names_combination(self):
        p, d = theme_with('muted     light: raw(oklch(0.45 0.02 255))', 'muted     light: raw(oklch(0.80 0.02 255))')
        pin = T.Theme(str(p), 'test.theme').ident[:16]
        src = app_src('column theme.screen\n  Text theme.body(tone: muted) "LOW"\n').replace(f'perry.theme#{PIN}', f'test.theme#{pin}')
        a = screen.App(str(write(src)), [d]); rep = check.compile_app(a)
        e = [x for x in rep.errors if x['kind'] == 'contrast'][0]
        self.assertEqual((e['mode'], e['state'], e['combo']), ('light', 'rest', {'tone': 'muted'}))

    def test_proof_matches_every_width(self):
        """The interval proof finds exactly the problems that laying out every whole width finds."""
        for body in (open(APP).read().split('screen\n', 1)[1],
                     'column\n  row gap: space.m\n    Button "FIRST"\n    Text "SOME TEXT HERE"\n    Button "SECOND"\n  Text "A LONG LINE OF TEXT THAT NEEDS ROOM"\n'):
            if body.startswith('  with'):
                a = screen.App(str(APP))
            else:
                a = screen.App(str(write(app_src(body))))
            rep = check.compile_app(a)
            proof = {(e['line'], e['kind']) for e in rep.errors if e['kind'] in ('overflow', 'tap', 'overlap', 'clip')}
            brute = set()
            for fs in a.font_scales:
                for W in range(320, 1441):
                    lay = Layout(a, W, fs, a.elems)
                    brute |= {(n.line.no, kind) for n, kind, _, _ in lay.problems}
            self.assertEqual(proof, brute)

class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from native_run import Native, build
        cls.app, cls.em, src = build(APP)
        cls.m = Native(src, cls.em.FW, cls.em.FH); cls.m.call('ui_init')
    def center(self, label):
        for n in self.app.nodes:
            if n.label() == label and n.id in self.em.lay.rect:
                x, y, w, h = self.em.lay.rect[n.id]; return emit.px(x + w / 2), emit.px(y + h / 2), n
        raise KeyError(label)
    def frames(self):
        for i in range(3): self.m.set_write(i); self.m.call('ui_frame')
    def color(self, sname, combo, state, mode, field='fill'):
        return self.app.theme.resolve(sname, combo, state, mode)[field]
    def test_pages_touch_modes_and_idle(self):
        m = self.m; th = self.app.theme
        self.frames()
        x, y, n = self.center('Button "BUTTONS"'); m.call('ui_touch', x, y)
        self.assertEqual(m.get(self.app.state['page'].slot), 1)
        m.clock += 2_000_000_000; self.frames()
        self.assertEqual(m.pixel(x, y - 6), self.color('button', {'tone': 'primary', 'size': 'm'}, 'rest', 'light'))
        # pressed transition: right after a tap the fill is the pressed color, then eases back
        x, y, _ = self.center('Button "ADD"'); m.call('ui_touch', x, y); self.frames()
        pressed = self.color('button', {'tone': 'primary', 'size': 'm'}, 'pressed', 'light')
        rest = self.color('button', {'tone': 'primary', 'size': 'm'}, 'rest', 'light')
        self.assertEqual(m.pixel(x, y - 6), pressed)
        m.clock += 200_000_000; self.frames(); mid = m.pixel(x, y - 6)
        self.assertNotIn(mid, (pressed, rest))
        m.clock += 300_000_000; self.frames(); self.assertEqual(m.pixel(x, y - 6), rest)
        self.assertEqual(m.get(self.app.state['count'].slot), 1)
        # disabled look while busy, and the disabled button ignores taps
        bx, by, _ = self.center('Button "LOADING"'); m.call('ui_touch', bx, by)
        ix, iy, _ = self.center('Button "IDLE ONLY"'); m.call('ui_touch', ix, iy)
        self.assertEqual(m.get(self.app.state['count'].slot), 1)
        m.call('ui_touch', bx, by)
        # dark mode from the COLOR page
        x, y, _ = self.center('Button "COLOR"'); m.call('ui_touch', x, y)
        x, y, _ = self.center('Button "DARK"'); m.call('ui_touch', x, y)
        m.clock += 2_000_000_000; self.frames()
        self.assertEqual(m.pixel(1, self.em.FH - 2), self.color('screen', {}, 'rest', 'dark'))
        # idle: nothing changed, every frame already holds this version -> no drawing at all
        m.clock += 10_000_000; m.set_write(0); m.call('ui_frame'); self.assertLess(m.steps, 2000)
        # a touch is a new version: the next frame draws again
        m.call('ui_touch', x, y); m.clock += 2_000_000_000; m.set_write(0); m.call('ui_frame'); self.assertGreater(m.steps, 100000)

    def test_drag_slider_and_scroll(self):
        m = self.m; st = self.app.state
        x, y, _ = self.center('Button "TOGGLES"'); m.call('ui_touch', x, y)
        rx, ry, w, h = (emit.px(v) for v in self.em.lay.rect[self.center('Slider')[2].id])
        cy = ry + h // 2
        m.call('ui_move', rx + 2, cy, 101); m.call('ui_move', rx + w // 2, cy + 1, 101); m.call('ui_move', rx - 40, cy, 101)
        self.assertEqual(m.get(st['temp'].slot), 0)              # dragged past the left end: clamped
        m.call('ui_move', rx + w + 40, cy, 101); self.assertEqual(m.get(st['temp'].slot), 100)
        x, y, _ = self.center('Button "LIST"'); m.call('ui_touch', x, y)
        self.assertEqual(m.get(st['page'].slot), 5)
        m.call('ui_move', 90, 250, 102); m.call('ui_move', 90, 100, 102)
        self.assertEqual(m.get(emit.SCROLL), self.em.maxoff); self.assertEqual(m.get(emit.MOVED), 1)
        m.call('ui_touch', 90, 100)                              # the finger lifts after a drag: not a tap
        self.assertEqual(m.get(st['page'].slot), 5); self.assertEqual(m.get(emit.MOVED), 0)
        m.clock += 2_000_000_000; self.frames()                  # scrolled frame draws without faults
        x, y, n = self.center('Button "BACK TO TOP"')
        m.call('ui_touch', x, y - self.em.maxoff)                # its scrolled position on screen
        self.assertEqual(m.get(st['page'].slot), 0)
        m.clock += 2_000_000_000; self.frames(); self.assertEqual(m.get(emit.SCROLL), 0)   # page 0 cannot scroll

if __name__ == '__main__':
    unittest.main()
