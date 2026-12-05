"""Hosted adb checks of AXIOM Quantum on an Android emulator: finds the 180x320 frame on screen,
taps the real buttons and reads pixels back (bars, the PROOF result line, the saved circuit file).
Writes quantum-*.png screenshots in the current folder."""
import subprocess, time, io, sys, functools
print = functools.partial(print, flush=True)
from PIL import Image
PKG = 'nl.perry3d.axiom.quantum'
FW, FH = 180, 320
def rgb(v): return (v & 255, (v >> 8) & 255, (v >> 16) & 255)
BG, PANEL, INK, DANGER, ACCENT, TRACK = (rgb(v) for v in (4280227600, 4281673500, 4294111212, 4286219766, 4294490475, 4283648065))

def adb(*a): return subprocess.check_output(['adb', *a])
def shot(): return Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p'))).convert('RGB')
geo = None
def locate(im):
    global geo
    for s in range(min(im.width // FW, im.height // FH), 0, -1):
        ox = (im.width - FW * s) // 2
        for oy in range(0, im.height - FH * s + 1, max(1, s // 2)):
            if all(im.getpixel((ox + x * s + s // 2, oy + y * s + s // 2)) == BG for x, y in ((1, 1), (FW - 2, 1), (1, 222), (FW - 2, 222))) \
               and im.getpixel((ox + 1 * s + s // 2, oy + 260 * s + s // 2)) == PANEL:
                geo = (ox, oy, s); return True
    return False
def px(im, x, y):
    ox, oy, s = geo; return im.getpixel((ox + x * s + s // 2, oy + y * s + s // 2))
def tap(x, y):
    ox, oy, s = geo; adb('shell', 'input', 'tap', str(ox + x * s + s // 2), str(oy + y * s + s // 2))
def wait(cond, what, seconds=40):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        im = shot()
        try:
            if cond(im): return im
        except Exception: pass
        time.sleep(.3)
    im.save('quantum-failed.png'); raise AssertionError('not reached: ' + what)
def bar_filled(i, y): return lambda im: px(im, 2 + i * 11 + 5, y) not in (PANEL, TRACK, BG)
def line_colours(im, y):
    return {px(im, x, yy) for x in range(4, 176) for yy in range(y, y + 7)}

# A phone lying at an angle: negative readings on every axis (this crashed the first build).
adb('emu', 'sensor', 'set', 'acceleration', '-0.7:-9.5:-1.3')
wait(locate, 'app frame on screen', 60)
print('frame at', geo, adb('shell', 'wm', 'size').decode().strip())
im = wait(bar_filled(3, 205), 'Grover 2Q: all probability on |11>'); im.save('quantum-grover2.png')
assert px(im, 2 + 0 * 11 + 5, 200) == PANEL, 'other bars empty'
tap(20, 237)                                                    # NEXT -> Grover 3Q
im = wait(bar_filled(7, 136), 'Grover 3Q: 121/128 on |111>'); im.save('quantum-grover3.png')
tap(92, 237); time.sleep(1.5); shot().save('quantum-shots.png')  # SHOTS
tap(128, 237)                                                   # PROOF: 1000 round trips
im = wait(lambda im: ACCENT in line_colours(im, 276), 'proof finished', 120)
cols = line_colours(im, 276); assert DANGER not in cols, 'proof reported drift'; im.save('quantum-proof.png')
tap(164, 237); time.sleep(3); shot().save('quantum-bench.png')  # BENCH
for _ in range(3): tap(20, 237); time.sleep(.6)                 # Grover 3Q -> Deutsch-Jozsa, teleport, QFT 3Q
im = wait(lambda im: all(bar_filled(i, 205)(im) for i in range(8)) and not bar_filled(8, 205)(im), 'QFT: 8 equal bars')
assert len({px(im, 2 + i * 11 + 5, 205) for i in range(8)}) == 8, 'QFT phases: 8 different colours'
im.save('quantum-qft.png')
# Edit: pick X, put it on qubit 3 column 13 -> the circuit is saved to file 1
tap(46, 99); time.sleep(.4); tap(11 + 13 * 12 + 6, 24 + 3 * 16 + 8); time.sleep(1)
im = shot(); im.save('quantum-edited.png')
assert px(im, 11 + 13 * 12 + 6, 24 + 3 * 16 + 4) == ACCENT, 'X placed'
saved = adb('exec-out', 'run-as', PKG, 'cat', 'files/1.axw')
assert len(saved) >= 58 * 8 and int.from_bytes(saved[:8], 'little') == 7701, len(saved)
adb('shell', 'am', 'force-stop', PKG)
subprocess.run(['timeout', '60', 'adb', 'shell', 'am', 'start', '-W', '-n', PKG + '/android.app.NativeActivity'])
im = wait(lambda im: locate(im) and px(im, 11 + 13 * 12 + 6, 24 + 3 * 16 + 4) == ACCENT, 'restart keeps the edited circuit')
im.save('quantum-restarted.png')
print('emulator checks passed')
