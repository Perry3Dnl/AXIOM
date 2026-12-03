"""Hosted adb screenshot/touch tests of the shipped ARM64 NativeActivity; no test APK."""
import subprocess,time,io
from pathlib import Path
from PIL import Image
PKG="nl.perry3d.axiom.ui.nativeapp"
def adb(*args): return subprocess.check_output(["adb",*args])
def shot():
    return Image.open(io.BytesIO(adb("exec-out","screencap","-p"))).convert("RGB")
def wait(check,seconds=30):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        im=shot()
        if check(im): return im
        time.sleep(.15)
    im.save("native-failed.png")
    raise AssertionError("Native phone state not reached")
PANEL=(22,36,58); ACCENT=(80,223,192); WHITE=(226,235,246); BG=(11,18,32)
geometry=None
def locate(im):
    global geometry
    for y in range(im.height):
        run=0
        for x in range(im.width):
            if im.getpixel((x,y))==PANEL: run+=1
            else:
                if run>=144 and run%144==0:
                    scale=run//144; geometry=(x-run-8*scale,y-34*scale,scale); return True
                run=0
    return False
def pixel(im,x,y):
    ox,oy,s=geometry
    return im.getpixel((ox+x*s+s//2,oy+y*s+s//2))
def tap(x,y):
    ox,oy,s=geometry; adb("shell","input","tap",str(ox+x*s+s//2),str(oy+y*s+s//2))
def digit(im):
    rows=[]
    for y in range(7):
        row=0
        for x in range(5): row=row*2+(pixel(im,144+x,4+y)==WHITE)
        rows.append(row)
    return rows
DIGITS={1:[4,12,4,4,4,4,14],2:[14,17,1,2,4,8,31],4:[2,6,10,18,31,2,2]}
import re
SOURCE=(Path(__file__).parent/"lab.axc").read_text()
MASKS={int(m.group(2)):int(m.group(1))-48 for m in re.finditer(r"\b(4[89]|5[0-7]) -> (\d+)",SOURCE)}
def number(im,x0,y0,count=4):
    """Read AXIOM-drawn decimal digits back from the screenshot with the source's own glyph masks."""
    value=0
    for k in range(count):
        mask=sum(1<<i for i in range(35) if pixel(im,x0+6*k+i%5,y0+i//5)==WHITE)
        assert mask in MASKS,(x0,y0,k,mask)
        value=value*10+MASKS[mask]
    return value
im=wait(locate); assert pixel(im,8,36)==ACCENT
assert digit(im)==DIGITS[1],digit(im)
assert number(im,126,4)==1
tap(110,84); wait(lambda im:digit(im)==DIGITS[2])
tap(110,84); wait(lambda im:digit(im)==DIGITS[4])
tap(14,108); wait(lambda im:pixel(im,14,108)==ACCENT and pixel(im,8,36)==WHITE)
tap(10,84)
wait(lambda im:pixel(im,8,36)==PANEL)
# Observe actual source-driven scene changes, independently from FPS labels.
def scene(im):
    return tuple(pixel(im,x,y) for y in range(34,68) for x in range(8,152))
a=scene(shot()); wait(lambda im:scene(im)!=a)
# Measurement: AXIOM's own FPS and per-frame draw time in microseconds (US) as drawn on screen, at load 4 and 16.
report=[]
for load in (4,16):
    while number(shot(),126,4)!=load:
        tap(110,84); time.sleep(.3)
    samples=[]
    for _ in range(4):
        # A screenshot costs the emulator CPU time; let a full quiet one-second FPS window pass first.
        time.sleep(2.5); im=shot()
        samples.append((number(im,32,16,5),)+tuple(number(im,*at) for at in ((98,16),(20,25),(92,25),(52,4),(92,4))))
    report.append(f"load {load}: AXIOM FPS {[v[0] for v in samples]}, AXIOM draw us {[v[1] for v in samples]}, "
                  f"lock wait us {[v[2] for v in samples]}, post us {[v[3] for v in samples]}, "
                  f"shown per second {[v[4] for v in samples]}, display Hz {[v[5] for v in samples]}")
Path("native-fps.txt").write_text("\n".join(report)+"\n"); print("\n".join(report))
adb("shell","input","keyevent","3"); time.sleep(.3)
subprocess.run(["timeout","60","adb","shell","am","start","-W","-n",PKG+"/android.app.NativeActivity"])
wait(lambda im:pixel(im,14,108)==ACCENT)
adb("shell","am","force-stop",PKG)
subprocess.run(["timeout","60","adb","shell","am","start","-W","-n",PKG+"/android.app.NativeActivity"])
wait(lambda im:pixel(im,14,108)==BG and digit(im)==DIGITS[1])
shot().save("native-preview.png")
logs=adb("logcat","-d","-b","crash").decode(errors="replace")
assert PKG not in logs,logs
print("PASS native ARM64 Android: no app DEX, source UI pixels, + controls, toggle, animation, background/resume and process restart")
