#!/bin/sh
# Transitional build glue: direct x64 machine code, no assembler or C runtime.
# Usage: sh core/native/windows/build-window-smoke.sh /absolute/path/window.exe
set -eu
[ "$#" -eq 1 ] || { echo "usage: $0 OUTPUT.exe" >&2; exit 2; }
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$(dirname "$0")" python3 - "$1" <<'PY'
import struct
import sys
from pathlib import Path
import pe

# Native Win32 callback and paint/input probe, not the AXIOM application.
imports = (
    ("kernel32.dll", ("GetModuleHandleW", "ExitProcess")),
    ("user32.dll", ("CreateWindowExW", "GetMessageW", "TranslateMessage",
                    "DispatchMessageW", "IsWindow", "RegisterClassW", "DefWindowProcW",
                    "PostQuitMessage", "BeginPaint", "EndPaint", "GetClientRect",
                    "SetCapture", "GetCapture", "ReleaseCapture")),
    ("gdi32.dll", ("StretchDIBits",)),
)
data = bytearray(512)
data[0:16] = "AXProbe\0".encode("utf-16le")
title = "AXIOM native window probe\0".encode("utf-16le")
data[16:16+len(title)] = title
MSG = 128
HWND = 192
WC = 208       # WNDCLASSW, 72 bytes
PAINT = 280    # PAINTSTRUCT, 72 bytes
RECT = 352
BMI = 368      # BITMAPINFOHEADER, top-down 2x2 BGRA
PIXELS = 408
ACTIVE = 424
PHASE = 428
X = 432
Y = 436
struct.pack_into('<IiiHHIIiiII',data,BMI,40,2,-2,1,32,0,16,0,0,0,0)
data[PIXELS:PIXELS+16] = bytes.fromhex('2020e0ff20e020ffe02020ffddddddff')
code = bytearray()
fixups = []
labels = {}

def emit(h):
    code.extend(bytes.fromhex(h))

def imm(n):
    code.extend(struct.pack("<I", n & 0xffffffff))

def ref(prefix, kind, value):
    emit(prefix)
    fixups.append((len(code), kind, value))
    imm(0)

def call(dll, name):
    ref("ff15", "iat", (dll+".dll", name))

def lea_rcx(off):
    ref("488d0d", "data", off)

def label(name):
    labels[name] = len(code)

def jump(prefix, dest):
    ref(prefix, "label", dest)

def stackarg(offset, value):
    emit("48c74424")
    code.append(offset)
    imm(value)

# Win64 entry: RSP is 8 mod 16. Reserve 120 bytes (32-byte shadow
# space + eight stack arguments + alignment). No nonvolatile registers used.
emit("4883ec78")
emit("31c9")
call("kernel32", "GetModuleHandleW")
emit("4885c0")
jump("0f84", "fail")
# Register a custom WNDCLASSW. Save instance and fill pointer fields at run time.
ref("488905","data",WC+24)
ref("488d05","label","wndproc")
ref("488905","data",WC+8)
ref("488d05","data",0)
ref("488905","data",WC+64)
lea_rcx(WC)
call("user32","RegisterClassW")
emit("6685c0")
jump("0f84","fail")
ref("488b05","data",WC+24)
# CreateWindowExW arguments 5..12.
for off, value in ((32,0x80000000),(40,0x80000000),(48,640),(56,480),
                   (64,0),(72,0),(88,0)):
    stackarg(off,value)
emit("4889442450")                # hInstance, argument 11
emit("31c9")                      # dwExStyle
ref("488d15", "data", 0)         # class
ref("4c8d05", "data", 16)        # title
emit("41b9"); imm(0x10cf0000)    # visible overlapped window
call("user32", "CreateWindowExW")
emit("4885c0")
jump("0f84","fail")
ref("488905","data",HWND)
label("loop")
lea_rcx(MSG)
emit("31d24531c04531c9")
call("user32","GetMessageW")
emit("85c0")
jump("0f8c","fail")             # -1 is an error
jump("0f84","done")             # WM_QUIT
lea_rcx(MSG)
call("user32","TranslateMessage")
lea_rcx(MSG)
call("user32","DispatchMessageW")
ref("488b0d","data",HWND)
call("user32","IsWindow")
emit("85c0")
jump("0f85","loop")
label("done")
emit("31c9")
jump("e9","exit")
label("fail")
emit("b901000000")
label("exit")
call("kernel32","ExitProcess")
emit("0f0b")                    # unreachable if ExitProcess succeeds

entry_end = len(code)
label("wndproc")
# 136 bytes: shadow + StretchDIBits stack arguments + local HWND/HDC.
emit("4881ec88000000")
emit("48894c2470")
for message, dest in ((2,"destroy"),(15,"paint"),(0x201,"down"),
                      (0x200,"move"),(0x202,"up"),(0x215,"cancel"),
                      (0x1f,"cancel"),(8,"cancel")):
    emit("81fa"); imm(message)
    jump("0f84",dest)
call("user32","DefWindowProcW")
jump("e9","return")

label("destroy")
emit("31c9")
call("user32","PostQuitMessage")
jump("e9","zero")

label("paint")
ref("488d15","data",PAINT)
call("user32","BeginPaint")
emit("4889442478")
emit("488b4c2470")
ref("488d15","data",RECT)
call("user32","GetClientRect")
emit("85c0")
jump("0f84","endpaint")
# StretchDIBits(hdc,0,0,width,height,0,0,2,2,bits,bmi,DIB_RGB_COLORS,SRCCOPY).
ref("8b05","data",RECT+12)
emit("89442420")
for off,value in ((40,0),(48,0),(56,2),(64,2),(88,0),(96,0x00cc0020)):
    stackarg(off,value)
ref("488d05","data",PIXELS)
emit("4889442448")
ref("488d05","data",BMI)
emit("4889442450")
emit("488b4c2478")
emit("31d24531c0")
ref("448b0d","data",RECT+8)
call("gdi32","StretchDIBits")
label("endpaint")
emit("488b4c2470")
ref("488d15","data",PAINT)
call("user32","EndPaint")
jump("e9","zero")

# Store the latest raw client coordinates and phase. A future adapter
# will deliver them to AXIOM, using a bounded ordered queue and viewport.
def store32(offset,value):
    emit("b8"); imm(value)
    ref("8905","data",offset)

def coords():
    emit("410fbfc1")     # movsx eax,r9w (signed x)
    ref("8905","data",X)
    emit("4c89c8c1e8100fbfc0") # mov rax,r9; shr eax,16; movsx eax,ax
    ref("8905","data",Y)

label("down")
coords()
store32(ACTIVE,1)
store32(PHASE,0)
emit("488b4c2470")
call("user32","SetCapture")
jump("e9","zero")
label("move")
ref("8b05","data",ACTIVE)
emit("85c0")
jump("0f84","zero")
coords()
store32(PHASE,1)
jump("e9","zero")
label("up")
ref("8b05","data",ACTIVE)
emit("85c0")
jump("0f84","zero")
coords()
store32(ACTIVE,0)      # before ReleaseCapture sends WM_CAPTURECHANGED
store32(PHASE,2)
call("user32","ReleaseCapture")
jump("e9","zero")
label("cancel")
ref("8b05","data",ACTIVE)
emit("85c0")
jump("0f84","zero")
store32(ACTIVE,0)
store32(PHASE,3)
# Only release capture if still ours (capture-change may mean another
# window now owns it). ACTIVE is already zero before a reentrant callback.
call("user32","GetCapture")
emit("483b442470")
jump("0f85","zero")
call("user32","ReleaseCapture")
label("zero")
emit("31c0")
label("return")
emit("4881c488000000c3")
# Entry: 120-byte UWOP_ALLOC_SMALL; callback: 136-byte UWOP_ALLOC_LARGE
# (opinfo=0, size/8=17), seven-byte prologue.
unwind = [(0,entry_end,bytes.fromhex("0104010004e20000")),
          (labels["wndproc"],len(code),bytes.fromhex("0107020007011100"))]
opts = dict(imports=imports,data=bytes(data),unwind=unwind)
_, sections, iat = pe.image("x64",bytes(code),**opts)
base = sections[".text"]
for off,kind,value in fixups:
    if kind == "iat":
        dest = iat[value]
    elif kind == "data":
        dest = sections[".data"]+value
    else:
        dest = base+labels[value]
    struct.pack_into("<i",code,off,dest-(base+off+4))
image, sections2, iat2 = pe.image("x64",bytes(code),**opts)
assert sections == sections2 and iat == iat2
Path(sys.argv[1]).write_bytes(image)
print("Wrote x64 native Win32 window probe:",len(image),"bytes")
PY
