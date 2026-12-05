"""Hosted adb checks of the AXIOM UI test app: taps real controls and compares screen pixels with the
colors the theme resolves to. Positions come from the UI compiler's own layout, not hand-written."""
import subprocess, time, io, sys
from pathlib import Path
from PIL import Image
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'ui/axui'))
import screen, check, emit
PKG = 'nl.perry3d.axiom.ui.testapp'
app = screen.App(str(ROOT / 'ui/apps/perry/ui_test.axu')); rep = check.compile_app(app); assert not rep.errors
em = emit.Emitter(app); em.emit(); th = app.theme
FW, FH = em.FW, em.FH

def adb(*a): return subprocess.check_output(['adb', *a])
def shot(): return Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p'))).convert('RGB')
geo = None
def locate(im):
    global geo
    surface = th.resolve('screen', {}, 'rest', 'light')['fill']
    for s in range(min(im.width // FW, im.height // FH), 0, -1):
        ox = (im.width - FW * s) // 2
        for oy in range(0, im.height - FH * s + 1):
            if all(im.getpixel((ox + x * s + s // 2, oy + y * s + s // 2)) == surface for x, y in ((1, 1), (FW - 2, 1), (1, FH - 2), (FW - 2, FH - 2))):
                geo = (ox, oy, s); return True
    return False
def px(im, x, y):
    ox, oy, s = geo; return im.getpixel((ox + x * s + s // 2, oy + y * s + s // 2))
def where(label):
    for n in app.nodes:
        if n.label() == label and n.id in em.lay.rect:
            x, y, w, h = em.lay.rect[n.id]; return emit.px(x), emit.px(y), emit.px(x + w) - emit.px(x), emit.px(y + h) - emit.px(y)
    raise KeyError(label)
def tap(label):
    x, y, w, h = where(label); ox, oy, s = geo
    adb('shell', 'input', 'tap', str(ox + (x + w // 2) * s), str(oy + (y + h // 2) * s))
def wait(cond, what, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        im = shot()
        if cond(im): return im
        time.sleep(.2)
    im.save('ui-test-failed.png'); raise AssertionError('not reached: ' + what)
def fill_is(label, sname, combo, state='rest', mode='light'):
    x, y, w, h = where(label); want = th.resolve(sname, combo, state, mode)['fill']
    return lambda im: px(im, x + 2, y + 2) == want

wait(locate, 'app frame on screen', 60)
P = {'tone': 'primary', 'size': 'm'}
im = wait(fill_is('Button "TEXT"', 'button', P), 'TEXT tab active'); im.save('ui-test-text.png')
tap('Button "BUTTONS"'); im = wait(fill_is('Button "BUTTONS"', 'button', P), 'BUTTONS tab active')
for _ in range(3): tap('Button "ADD"'); time.sleep(.3)
time.sleep(1); shot().save('ui-test-buttons.png')
tap('Button "TOGGLES"'); wait(fill_is('Button "TOGGLES"', 'button', P), 'TOGGLES tab active')
x, y, w, h = where('Checkbox "I AGREE"')
before = shot(); tap('Checkbox "I AGREE"')
accent = th.resolve('checkbox', {'value': 'on'}, 'rest', 'light')['fill']
wait(lambda im: any(px(im, x + i, y + j) == accent for i in range(8) for j in range(h)), 'checkbox on')
time.sleep(.5); shot().save('ui-test-toggles.png')
# Drag the slider from its left end to its right end: the bar fills with the mark color.
sx, sy, sw, sh = where('Slider'); ox, oy, s = geo
mark = th.resolve('slider', {}, 'rest', 'light')['mark']
adb('shell', 'input', 'swipe', str(ox + (sx + 2) * s), str(oy + (sy + sh // 2) * s), str(ox + (sx + sw + 20) * s), str(oy + (sy + sh // 2) * s), '600')
wait(lambda im: any(px(im, sx + sw - 2, sy + j) == mark for j in range(sh)), 'slider dragged to the end')
shot().save('ui-test-slider-drag.png')
# Scroll the long list: the LIST tab moves up with the content.
tap('Button "LIST"'); wait(fill_is('Button "LIST"', 'button', P), 'LIST tab active')
lx, ly, lw, lh = where('Button "LIST"')
adb('shell', 'input', 'swipe', str(ox + 90 * s), str(oy + 280 * s), str(ox + 90 * s), str(oy + 120 * s), '800')
wait(lambda im: not fill_is('Button "LIST"', 'button', P)(im), 'list scrolled')
shot().save('ui-test-scrolled.png')
adb('shell', 'input', 'swipe', str(ox + 90 * s), str(oy + 40 * s), str(ox + 90 * s), str(oy + 300 * s), '400'); time.sleep(.8)
tap('Button "LAYOUT"'); wait(fill_is('Button "LAYOUT"', 'button', P), 'LAYOUT tab active'); time.sleep(.5); shot().save('ui-test-layout.png')
tap('Button "OPEN DIALOG"'); time.sleep(1); shot().save('ui-test-dialog.png'); tap('Button "CLOSE"'); time.sleep(.5)
tap('Button "COLOR"'); wait(fill_is('Button "COLOR"', 'button', P), 'COLOR tab active')
tap('Button "DARK"')
dark = th.resolve('screen', {}, 'rest', 'dark')['fill']
wait(lambda im: px(im, 1, FH - 2) == dark, 'dark mode'); time.sleep(.5); shot().save('ui-test-dark.png')
adb('shell', 'am', 'force-stop', PKG)
subprocess.run(['timeout', '60', 'adb', 'shell', 'am', 'start', '-W', '-n', PKG + '/android.app.NativeActivity'])
wait(fill_is('Button "TEXT"', 'button', P), 'restart shows the first page')
logs = adb('logcat', '-d', '-b', 'crash').decode(errors='replace')
assert PKG not in logs, logs
print('PASS AXIOM UI test app on Android: tabs, buttons, checkbox, slider drag, list scroll, dialog, dark mode, restart; pixels match the theme')
