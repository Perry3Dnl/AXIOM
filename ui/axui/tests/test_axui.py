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
