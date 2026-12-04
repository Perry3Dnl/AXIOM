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

# A native Win32 window probe, not the AXIOM application. The STATIC system
# class provides a default window procedure until our shared callback exists.
imports = (
    ("kernel32.dll", ("GetModuleHandleW", "ExitProcess")),
    ("user32.dll", ("CreateWindowExW", "GetMessageW", "TranslateMessage",
                    "DispatchMessageW", "IsWindow")),
)
data = bytearray(256)
data[0:14] = "STATIC\0".encode("utf-16le")
title = "AXIOM native window probe\0".encode("utf-16le")
data[16:16+len(title)] = title
MSG = 128
HWND = 192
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

# UNWIND_INFO: version 1, prologue 4 bytes, one UWOP_ALLOC_SMALL
# slot (120 bytes), no frame register, padded to four-byte boundary.
unwind = [(0,len(code),bytes.fromhex("0104010004e20000"))]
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
