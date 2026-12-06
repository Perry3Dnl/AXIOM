"""Hosted adb checks of the AXIOM GPU test app on an Android emulator: finds the 180x320 frame,
waits for each run to finish, checks that both loops agreed (the green SAME RESULT line) and taps
through every size. Writes gpu-*.png screenshots in the current folder."""
import subprocess, time, io, functools
print = functools.partial(print, flush=True)
from PIL import Image
FW, FH = 180, 320
def rgb(v): return (v & 255, (v >> 8) & 255, (v >> 16) & 255)
BG, PANEL, GOOD, DANGER, ACCENT = (rgb(v) for v in (4280227600, 4281673500, 4286895978, 4286219766, 4294490475))

def adb(*a): return subprocess.check_output(['adb', *a])
def shot(): return Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p'))).convert('RGB')
geo = None
def locate(im):
    global geo
    for s in range(min(im.width // FW, im.height // FH), 0, -1):
        ox = (im.width - FW * s) // 2
        for oy in range(0, im.height - FH * s + 1, max(1, s // 2)):
            if all(im.getpixel((ox + x * s + s // 2, oy + y * s + s // 2)) == BG for x, y in ((1, 1), (FW - 2, 1), (1, 260), (FW - 2, 260))) \
               and im.getpixel((ox + 1 * s + s // 2, oy + 284 * s + s // 2)) == PANEL:
                geo = (ox, oy, s); return True
    return False
def px(im, x, y):
    ox, oy, s = geo; return im.getpixel((ox + x * s + s // 2, oy + y * s + s // 2))
def tap(x, y):
    ox, oy, s = geo; adb('shell', 'input', 'tap', str(ox + x * s + s // 2), str(oy + y * s + s // 2))
def colours(im, y): return {px(im, x, yy) for x in range(4, 176) for yy in range(y, y + 7)}
def wait(cond, what, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        im = shot()
        try:
            if cond(im): return im
        except Exception: pass
        time.sleep(.5)
    im.save('gpu-failed.png'); raise AssertionError('not reached: ' + what)
def done(im): return ACCENT not in colours(im, 84) and (GOOD in colours(im, 140) or DANGER in colours(im, 140))

wait(locate, 'app frame on screen')
print('frame at', geo, adb('shell', 'wm', 'size').decode().strip())
for k, n in enumerate(('1000000', '4000000', '1000', '10000', '100000')):
    if k: tap(90, 160); time.sleep(1)
    im = wait(done, 'run with %s items finished' % n, 240)
    im.save('gpu-%s.png' % n)
    assert DANGER not in colours(im, 140), 'the engine and the CPU-only loop disagree at %s items' % n
    print(n, 'items: same result; GPU line', 'ready' if GOOD in colours(im, 40) else 'none/not yet',
          '; engine chose', 'GPU' if GOOD in colours(im, 76) else 'CPU')
print('emulator checks passed')
