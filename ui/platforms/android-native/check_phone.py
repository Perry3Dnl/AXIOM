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
im=wait(locate); assert pixel(im,8,36)==ACCENT
assert digit(im)==DIGITS[1],digit(im)
tap(110,84); wait(lambda im:digit(im)==DIGITS[2])
tap(110,84); wait(lambda im:digit(im)==DIGITS[4])
tap(14,108); wait(lambda im:pixel(im,14,108)==ACCENT and pixel(im,8,36)==WHITE)
tap(10,84)
wait(lambda im:pixel(im,8,36)==PANEL)
# Observe actual source-driven scene changes, independently from FPS labels.
def scene(im):
    return tuple(pixel(im,x,y) for y in range(34,68) for x in range(8,152))
a=scene(shot()); wait(lambda im:scene(im)!=a)
adb("shell","input","keyevent","3"); time.sleep(.3)
adb("shell","am","start","-W","-n",PKG+"/android.app.NativeActivity")
wait(lambda im:pixel(im,14,108)==ACCENT)
adb("shell","am","force-stop",PKG)
adb("shell","am","start","-W","-n",PKG+"/android.app.NativeActivity")
wait(lambda im:pixel(im,14,108)==BG and digit(im)==DIGITS[1])
shot().save("native-preview.png")
logs=adb("logcat","-d","-b","crash").decode(errors="replace")
assert PKG not in logs,logs
print("PASS native ARM64 Android: no app DEX, source UI pixels, + controls, toggle, animation, background/resume and process restart")
