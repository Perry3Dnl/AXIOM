"""Direct x86-64 Windows build of a native AXIOM UI app: one .exe, no C, no runtime, no interpreter.

    python3 core/native/windows/app.py SOURCE.axc -o app.exe [--frame WxH] [--touch-events]
            [--fps-cap N] [--buffer-words N] [--source-prefix FILE] [--title TEXT]

The app is compiled by the same ScalarCompiler as the Android build (core/native/android/direct.py),
with the x86-64 emitter (core/native/x64/emit.py), so the AXIOM code computes the same results and
faults at the same calls. This file adds the Windows platform layer, written as x86-64 machine code
here, and packs everything with GPT's PE32+ writer (pe.py). It is transitional Python bootstrap,
like direct.py: the emitted .exe contains only machine code and data.

What the platform does (the same app ABI as Android):
  - ui_init() once, then ui_frame() at the frame rate (60/s by default, or --fps-cap), paced with
    MsgWaitForMultipleObjectsEx so input is handled at once and an idle app uses little CPU.
  - The app draws into its own W x H frame with native_clear/native_fill. Each frame is shown
    integer-scaled and centred in the window (StretchDIBits); the margins get the native_clear colour.
  - Mouse: the left button is the finger. Coordinates are mapped to the logical frame exactly as
    on Android ((client - origin) / scale, truncating). Without --touch-events ui_touch(x, y) runs on
    release, like an Android tap, and press/drag go to ui_move(x, y, number of presses so far).
    With --touch-events ui_touch(x, y, phase) gets 0 down, 2 move,
    1 up and 3 cancel (lost capture), Android's action codes.
  - native_ms/native_us from QueryPerformanceCounter. native_frame is always 0 (one frame buffer).
  - A fault shows a message box naming the AXIOM function and exits with code 70.
  - Per-monitor DPI aware (v2): the window works in physical pixels and follows WM_DPICHANGED.
"""
import argparse
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core/native/android"))
sys.path.insert(0, str(ROOT / "core/native/x64"))
sys.path.insert(0, str(HERE))
import direct  # noqa: E402
import pe  # noqa: E402
from emit import X64, memory_capabilities  # noqa: E402

IMPORTS = (
    ("kernel32.dll", ("GetModuleHandleW", "ExitProcess", "QueryPerformanceCounter",
                      "QueryPerformanceFrequency", "OutputDebugStringA")),
    ("user32.dll", ("RegisterClassW", "CreateWindowExW", "DefWindowProcW", "PeekMessageW",
                    "TranslateMessage", "DispatchMessageW", "PostQuitMessage", "BeginPaint",
                    "EndPaint", "GetClientRect", "GetDC", "ReleaseDC", "FillRect", "SetCapture",
                    "GetCapture", "ReleaseCapture", "LoadCursorW", "LoadIconW", "MessageBoxA",
                    "MsgWaitForMultipleObjectsEx", "SetProcessDpiAwarenessContext",
                    "GetSystemMetrics", "AdjustWindowRectEx", "SetWindowPos")),
    ("gdi32.dll", ("StretchDIBits", "SetDCBrushColor", "GetStockObject", "ExcludeClipRect",
                   "SelectClipRgn")),
    ("winmm.dll", ("timeBeginPeriod",)),
)
STYLE = 0x10CF0000            # WS_OVERLAPPEDWINDOW | WS_VISIBLE


class Data:
    """The .data section: initialized bytes first, then zeroed space (bss)."""

    def __init__(self):
        self.init = bytearray()
        self.zero = 0
        self.offsets = {}

    def put(self, name, payload, align=8):
        while len(self.init) % align:
            self.init.append(0)
        self.offsets[name] = len(self.init)
        self.init.extend(payload)

    def reserve(self, name, size, align=16):
        self.zero = (self.zero + align - 1) & -align
        self.offsets[name] = ("bss", self.zero)
        self.zero += size

    def labels(self, rva):
        start = (len(self.init) + 4095) & -4096   # bss begins on its own page
        out = {}
        for n, v in self.offsets.items():
            out["d:" + n] = rva + (start + v[1] if isinstance(v, tuple) else v)
        return out, start

    def layout(self):
        start = (len(self.init) + 4095) & -4096
        return bytes(self.init) + bytes(start - len(self.init)), self.zero


class Asm:
    """Raw x86-64 for the platform layer, written into the same X64 code buffer as the AXIOM code."""

    def __init__(self, c):
        self.c = c
        self.tails = []

    def h(self, hexstr):
        self.c.code.extend(bytes.fromhex(hexstr.replace(" ", "")))

    def ref(self, prefix, label, tail=""):
        """prefix bytes, a rel32 to label, then tail bytes (an immediate after the displacement).
        rel32 is relative to the end of the instruction, so a tail is accounted for at fix time."""
        self.h(prefix)
        if tail:
            self.c.fix.append((len(self.c.code), label, "rel"))
            self.c.code.extend(b"\0\0\0\0")
            self.tails.append((len(self.c.code) - 4, len(bytes.fromhex(tail.replace(" ", "")))))
            self.h(tail)
        else:
            self.c.rel32(label, "rel")

    def i32(self, v):
        self.c.code.extend(struct.pack("<i", v))

    def u32(self, v):
        self.c.code.extend(struct.pack("<I", v & 0xFFFFFFFF))

    def call(self, name):
        self.c.call("iat:" + name)

    def label(self, n):
        self.c.mark(n)

    def jmp(self, n):
        self.ref("e9", n)

    def jcc(self, cc, n):            # cc: x86 condition nibble
        self.ref("0f%02x" % (0x80 | cc), n)

    def stack_imm(self, off, v):     # mov qword [rsp+off], simm32
        self.h("48c78424"); self.i32(off); self.i32(v)

    def frame(self, size):           # size = 8 mod 16, so rsp is 16-aligned inside
        assert size % 16 == 8
        self.h("4881ec"); self.i32(size)

    def unframe(self, size):
        self.h("4881c4"); self.i32(size); self.h("c3")


JE, JNE, JB, JAE, JBE, JA, JL, JGE, JLE, JG = 4, 5, 2, 3, 6, 7, 12, 13, 14, 15


def platform(c, W, H, touch_events, fps, words, title):
    a = Asm(c)
    d = Data()
    d.put("class", "AXIOMWindow\0".encode("utf-16le"))
    d.put("title", (title + "\0").encode("utf-16le"))
    d.put("fault_caption", b"AXIOM native fault\0")
    d.put("bmi", struct.pack("<IiiHHIIiiII", 40, W, -H, 1, 32, 0, 0, 0, 0, 0, 0) + bytes(8))
    d.reserve("state", 4096)                 # native_get/set slots at +256 (emit.memory_capabilities)
    for n in ("hwnd", "hinst", "freq", "deadline", "clear", "active", "scale", "ox", "oy", "sw",
              "sh", "lastx", "lasty", "posts", "second", "gestures"):
        d.reserve(n, 8, 8)
    d.reserve("wc", 72)                      # WNDCLASSW
    d.reserve("msg", 48)                     # MSG
    d.reserve("ps", 72)                      # PAINTSTRUCT
    d.reserve("rect", 16)
    d.reserve("wrect", 16)
    d.reserve("frame", W * H * 4)
    d.reserve("buffer", max(8, words * 8))
    period = (1000000 + fps - 1) // fps
    starts = []

    # ---------------- capabilities called from AXIOM (AXIOM convention: rax rcx rdx r8 r9) -------
    # native_fill(x, y, w, h, colour): the Android platform's exact bounds checks, then rows of
    # rep stosd. The colour word is RGBA in memory on Android (0xAABBGGRR); the DIB is BGRA.
    c.context = "native_fill"
    starts.append(len(c.code)); c.mark("native_fill")
    for r in range(4):
        c.cmpi(r, 0); c.branch("native_fault", "cond", 11)
        c.cmpi(r, W if r in (0, 2) else H); c.branch("native_fault", "cond", 12)
    c.op("add", 11, 0, 2); c.cmpi(11, W); c.branch("native_fault", "cond", 8)
    c.op("add", 12, 1, 3); c.cmpi(12, H); c.branch("native_fault", "cond", 8)
    c.context = ""
    a.h("4885d2"); a.jcc(JE, "fill_done")             # test rdx,rdx (w == 0)
    a.h("4d85c0"); a.jcc(JE, "fill_done")             # test r8,r8 (h == 0)
    a.h("4869c9"); a.i32(W)                           # imul rcx, rcx, W
    a.h("4801c1")                                     # add rcx, rax
    a.ref("4c8d1d", "d:frame")                        # lea r11, [frame]
    a.h("4d8d1c8b")                                   # lea r11, [r11 + rcx*4]
    a.h("57")                                         # push rdi
    a.h("4489c8 0fc8 c1c808")                         # mov eax,r9d; bswap eax; ror eax,8
    a.label("fill_row")
    a.h("4c89df 4889d1 f3ab")                         # mov rdi,r11; mov rcx,rdx; rep stosd
    a.h("4981c3"); a.i32(W * 4)                       # add r11, W*4
    a.h("49ffc8"); a.jcc(JNE, "fill_row")             # dec r8; jnz
    a.h("5f")                                         # pop rdi
    a.label("fill_done")
    a.h("31c0c3")

    starts.append(len(c.code)); c.mark("native_clear")
    a.ref("488905", "d:clear")                        # mov [clear], rax
    a.h("4989c1 31c0 31c9")                           # mov r9,rax; xor eax,eax; xor ecx,ecx
    a.h("ba"); a.u32(W); a.h("41b8"); a.u32(H)        # mov edx,W; mov r8d,H
    a.jmp("native_fill")

    starts.append(len(c.code)); c.mark("native_frame")
    a.h("31c0c3")

    starts.append(len(c.code)); c.mark("native_us")
    a.frame(0x28)
    a.h("488d4c2420"); a.call("QueryPerformanceCounter")
    a.h("488b442420")                                 # mov rax,[rsp+0x20]
    a.h("b940420f00 48f7e1")                          # mov ecx,1000000; mul rcx
    a.ref("48f735", "d:freq")                         # div qword [freq]
    a.unframe(0x28)

    starts.append(len(c.code)); c.mark("native_ms")
    a.frame(0x28)
    c.call("native_us")
    a.h("31d2 b9e8030000 48f7f1")                     # xor edx,edx; mov ecx,1000; div rcx
    a.unframe(0x28)

    # native_fault: rdx = message. Entered by jmp from any depth; align the stack ourselves.
    c.context = "fault"
    starts.append(len(c.code)); c.mark("native_fault")
    a.h("4883e4f0 4883ec30")                          # and rsp,-16; sub rsp,48
    a.h("4889542428")                                 # mov [rsp+40], rdx
    a.h("4889d1"); a.call("OutputDebugStringA")       # mov rcx, rdx
    a.ref("488b0d", "d:hwnd")                         # mov rcx,[hwnd] (owner, may be 0)
    a.h("488b542428")
    a.ref("4c8d05", "d:fault_caption")
    a.h("41b910000000"); a.call("MessageBoxA")        # MB_ICONERROR
    a.h("b946000000"); a.call("ExitProcess")          # exit code 70, as on Android
    a.h("0f0b")
    c.context = ""

    # ---------------- present(hdc in rcx): integer scale, centred, margins in the clear colour ------
    starts.append(len(c.code)); c.mark("present")
    a.frame(0x88)
    a.h("48894c2470")                                 # [rsp+0x70] = hdc
    a.ref("488b0d", "d:hwnd"); a.ref("488d15", "d:rect"); a.call("GetClientRect")
    a.ref("8b05", "d:rect+8")                         # mov eax,[rect.right]
    a.h("31d2 b9"); a.u32(W); a.h("f7f1 4189c0")      # xor edx,edx; mov ecx,W; div ecx; mov r8d,eax
    a.ref("8b05", "d:rect+12")                        # mov eax,[rect.bottom]
    a.h("31d2 b9"); a.u32(H); a.h("f7f1")             # div ecx
    a.h("4439c0 410f47c0")                            # cmp eax,r8d; cmova eax,r8d
    a.ref("488905", "d:scale")                        # mov [scale],rax (upper half zero)
    a.h("85c0"); a.jcc(JE, "present_out")
    a.h("69c8"); a.u32(W)                             # imul ecx,eax,W
    a.h("69d0"); a.u32(H)                             # imul edx,eax,H
    a.ref("48890d", "d:sw"); a.ref("488915", "d:sh")
    a.ref("448b05", "d:rect+8"); a.h("4129c8 41d1e8")  # r8d = (right - sw) / 2
    a.ref("4c8905", "d:ox")
    a.ref("448b0d", "d:rect+12"); a.h("4129d1 41d1e9")  # r9d = (bottom - sh) / 2
    a.ref("4c890d", "d:oy")
    # ExcludeClipRect(hdc, ox, oy, ox+sw, oy+sh); fill the rest; reset the clip
    a.ref("8b05", "d:oy"); a.ref("0305", "d:sh"); a.h("4889442420")
    a.h("488b4c2470"); a.ref("8b15", "d:ox"); a.ref("448b05", "d:oy")
    a.ref("448b0d", "d:ox"); a.ref("44030d", "d:sw"); a.call("ExcludeClipRect")
    a.h("488b4c2470"); a.ref("8b15", "d:clear"); a.h("81e2ffffff00"); a.call("SetDCBrushColor")
    a.h("b912000000"); a.call("GetStockObject")       # DC_BRUSH
    a.h("4989c0 488b4c2470"); a.ref("488d15", "d:rect"); a.call("FillRect")
    a.h("488b4c2470 31d2"); a.call("SelectClipRgn")
    # StretchDIBits(hdc, ox, oy, sw, sh, 0, 0, W, H, frame, bmi, DIB_RGB_COLORS, SRCCOPY)
    a.ref("8b05", "d:sh"); a.h("4889442420")
    a.stack_imm(0x28, 0); a.stack_imm(0x30, 0); a.stack_imm(0x38, W); a.stack_imm(0x40, H)
    a.ref("488d05", "d:frame"); a.h("4889442448")
    a.ref("488d05", "d:bmi"); a.h("4889442450")
    a.stack_imm(0x58, 0); a.stack_imm(0x60, 0xCC0020)
    a.h("488b4c2470"); a.ref("8b15", "d:ox"); a.ref("448b05", "d:oy"); a.ref("448b0d", "d:sw")
    a.call("StretchDIBits")
    a.label("present_out")
    a.unframe(0x88)

    # ---------------- deliver(ecx = phase, edx = lParam): mouse -> logical frame -> ui_touch ---------
    starts.append(len(c.code)); c.mark("deliver")
    a.frame(0x28)
    a.ref("4c8b05", "d:scale"); a.h("4d85c0"); a.jcc(JE, "deliver_out")   # no drawable surface
    a.h("4c63d9")                                     # movsxd r11, ecx (phase)
    a.h("0fbfc2")                                     # movsx eax, dx (x, signed)
    a.h("4898")                                       # cdqe
    a.h("c1fa10 4863ca")                              # sar edx,16; movsxd rcx,edx (y, signed)
    a.ref("482b05", "d:ox"); a.ref("482b0d", "d:oy")
    a.h("4c8bd1 4899 49f7f8 4c8bc8")                  # r10=y; cqo; idiv r8; r9=x'
    a.h("4c89d0 4899 49f7f8 4889c1")                  # rax=y; cqo; idiv r8; rcx=y'
    a.h("4c89c8")                                     # rax = x'
    a.ref("488905", "d:lastx"); a.ref("48890d", "d:lasty")
    if touch_events:
        a.h("4c89da")                                 # rdx = phase
        c.call("axiom:ui_touch")
    else:
        # As on Android: up is a tap (ui_touch); down and move go to ui_move(x, y, finger-downs so far).
        a.h("4983fb01"); a.jcc(JE, "deliver_tap")
        a.h("4d85db"); a.jcc(JNE, "deliver_move")
        a.ref("48ff05", "d:gestures")
        a.label("deliver_move")
        a.ref("488b15", "d:gestures"); c.call("axiom:ui_move"); a.jmp("deliver_out")
        a.label("deliver_tap")
        c.call("axiom:ui_touch")
    a.label("deliver_out")
    a.unframe(0x28)

    # ---------------- window procedure ------------------------------------------------------------
    starts.append(len(c.code)); c.mark("wndproc")
    a.frame(0x68)                                     # 0x20..0x3f: stack arguments
    a.h("48894c2440 4889542448 4c89442450 4c894c2458")   # save hwnd, msg, wParam, lParam
    for message, dest in ((0x0002, "w_destroy"), (0x000F, "w_paint"), (0x0014, "w_erase"),
                          (0x0201, "w_down"), (0x0200, "w_move"), (0x0202, "w_up"),
                          (0x0215, "w_cancel"), (0x001F, "w_cancel"), (0x02E0, "w_dpi")):
        a.h("81fa"); a.u32(message); a.jcc(JE, dest)
    a.label("w_default")
    a.h("488b4c2440 488b542448 4c8b442450 4c8b4c2458")
    a.call("DefWindowProcW")
    a.jmp("w_return")
    a.label("w_destroy")
    a.h("31c9"); a.call("PostQuitMessage"); a.jmp("w_zero")
    a.label("w_erase")
    a.h("b801000000"); a.jmp("w_return")
    a.label("w_paint")
    a.ref("488d15", "d:ps"); a.call("BeginPaint")
    a.h("4885c0"); a.jcc(JE, "w_endpaint")
    a.h("4889c1"); c.call("present")
    a.label("w_endpaint")
    a.h("488b4c2440"); a.ref("488d15", "d:ps"); a.call("EndPaint")
    a.jmp("w_zero")
    a.label("w_down")
    a.call("SetCapture")                              # rcx = hwnd still
    a.ref("48c705", "d:active", "01000000")
    a.h("31c9 8b542458"); c.call("deliver")
    a.jmp("w_zero")
    a.label("w_move")
    a.ref("48833d", "d:active", "00"); a.jcc(JE, "w_zero")
    a.h("b902000000 8b542458"); c.call("deliver")
    a.jmp("w_zero")
    a.label("w_up")
    a.ref("48833d", "d:active", "00"); a.jcc(JE, "w_zero")
    a.ref("48c705", "d:active", "00000000")           # before ReleaseCapture's WM_CAPTURECHANGED
    a.call("ReleaseCapture")
    a.h("b901000000 8b542458"); c.call("deliver")
    a.jmp("w_zero")
    a.label("w_cancel")                               # capture lost / system cancel
    a.ref("48833d", "d:active", "00"); a.jcc(JE, "w_default")
    a.ref("48c705", "d:active", "00000000")
    if touch_events:
        # Cancel at the last delivered logical point.
        a.ref("488b05", "d:lastx"); a.ref("488b0d", "d:lasty"); a.h("ba03000000")
        c.call("axiom:ui_touch")
    a.call("GetCapture"); a.h("483b442440"); a.jcc(JNE, "w_default")
    a.call("ReleaseCapture")
    a.jmp("w_default")
    a.label("w_dpi")                                  # follow the monitor's DPI: Windows' rectangle
    a.h("4c8b542458")                                 # r10 = RECT*
    a.h("418b02 418b5204 458b4208 452b02 458b4a0c 452b4a04")  # l,t,r-l,b-t
    a.h("89d0"); a.h("418b5204")
    a.h("4c63c8"); a.h("4c63c0")                      # (placeholders replaced below)
    a.jmp("w_zero")
    a.label("w_zero")
    a.h("31c0")
    a.label("w_return")
    a.unframe(0x68)

    # ---------------- entry ---------------------------------------------------------------------
    starts.append(len(c.code)); c.mark("entry")
    a.frame(0x88)
    a.h("48c7c1fcffffff"); a.call("SetProcessDpiAwarenessContext")   # PER_MONITOR_AWARE_V2
    a.h("b901000000"); a.call("timeBeginPeriod")
    a.ref("488d0d", "d:freq"); a.call("QueryPerformanceFrequency")
    a.h("31c9"); a.call("GetModuleHandleW")
    a.ref("488905", "d:hinst")
    a.ref("488905", "d:wc+24")                        # hInstance
    a.ref("48c705", "d:wc", "03000000")               # CS_HREDRAW | CS_VREDRAW
    a.ref("488d05", "wndproc"); a.ref("488905", "d:wc+8")
    a.ref("488d05", "d:class"); a.ref("488905", "d:wc+64")
    a.h("31c9 ba007f0000"); a.call("LoadCursorW"); a.ref("488905", "d:wc+40")   # IDC_ARROW
    a.h("31c9 ba007f0000"); a.call("LoadIconW"); a.ref("488905", "d:wc+32")     # IDI_APPLICATION
    a.ref("488d0d", "d:wc"); a.call("RegisterClassW")
    a.h("85c0"); a.jcc(JE, "e_fail")
    # Start at the largest integer scale whose client area fits 3/4 of the screen.
    a.h("31c9"); a.call("GetSystemMetrics"); a.h("89442460")          # SM_CXSCREEN
    a.h("b901000000"); a.call("GetSystemMetrics")                     # SM_CYSCREEN
    a.h("8d0440 c1e802 31d2 b9"); a.u32(H); a.h("f7f1 89442468")      # (3cy/4)/H
    a.h("8b442460 8d0440 c1e802 31d2 b9"); a.u32(W); a.h("f7f1")      # (3cx/4)/W
    a.h("3b442468 0f47442468")                        # min
    a.h("83f801 b901000000 0f42c1")                   # at least 1
    a.h("69c8"); a.u32(W); a.h("69d0"); a.u32(H)
    a.ref("c705", "d:wrect", "00000000"); a.ref("c705", "d:wrect+4", "00000000")
    a.ref("890d", "d:wrect+8"); a.ref("8915", "d:wrect+12")
    a.ref("488d0d", "d:wrect"); a.h("ba"); a.u32(STYLE); a.h("4531c0 4531c9"); a.call("AdjustWindowRectEx")
    # CreateWindowExW(0, class, title, style, CW_USEDEFAULT, CW_USEDEFAULT, w, h, 0, 0, hinst, 0)
    a.stack_imm(0x20, -0x80000000); a.stack_imm(0x28, -0x80000000)
    a.ref("8b05", "d:wrect+8"); a.ref("2b05", "d:wrect"); a.h("4889442430")
    a.ref("8b05", "d:wrect+12"); a.ref("2b05", "d:wrect+4"); a.h("4889442438")
    a.stack_imm(0x40, 0); a.stack_imm(0x48, 0); a.stack_imm(0x58, 0)
    a.ref("488b05", "d:hinst"); a.h("4889442450")
    a.h("31c9"); a.ref("488d15", "d:class"); a.ref("4c8d05", "d:title"); a.h("41b9"); a.u32(STYLE)
    a.call("CreateWindowExW")
    a.h("4885c0"); a.jcc(JE, "e_fail")
    a.ref("488905", "d:hwnd")
    c.call("axiom:ui_init")
    c.call("native_us"); a.ref("488905", "d:deadline")
    # Message pump with frame pacing: drain messages; at the deadline run one ui_frame and show it.
    a.label("e_loop")
    a.ref("488d0d", "d:msg"); a.h("31d2 4531c0 4531c9"); a.stack_imm(0x20, 1)  # PM_REMOVE
    a.call("PeekMessageW")
    a.h("85c0"); a.jcc(JE, "e_idle")
    a.ref("833d", "d:msg+8", "12"); a.jcc(JE, "e_quit")   # WM_QUIT
    a.ref("488d0d", "d:msg"); a.call("TranslateMessage")
    a.ref("488d0d", "d:msg"); a.call("DispatchMessageW")
    a.jmp("e_loop")
    a.label("e_idle")
    c.call("native_us")
    a.ref("488b0d", "d:deadline"); a.h("4829c1")      # rcx = deadline - now
    a.jcc(JLE, "e_frame")
    a.h("4881c1e7030000 4889c8 31d2 b9e8030000 48f7f1")   # ms = (rcx + 999) / 1000
    a.h("4989c0 31c9 31d2 41b9ff040000"); a.stack_imm(0x20, 4)   # QS_ALLINPUT, MWMO_INPUTAVAILABLE
    a.call("MsgWaitForMultipleObjectsEx")
    a.jmp("e_loop")
    a.label("e_frame")                                # rax = now
    a.ref("488b0d", "d:deadline"); a.h("4881c1"); a.i32(period)
    a.h("4839c1"); a.jcc(JGE, "e_keep")               # behind by a whole frame: restart from now
    a.h("4889c1 4881c1"); a.i32(period)
    a.label("e_keep")
    a.ref("48890d", "d:deadline")
    # Slot 5: microseconds in ui_frame; slot 9: microseconds to show the frame (as on Android).
    c.call("native_us"); a.h("4889442478")
    c.call("axiom:ui_frame")
    c.call("native_us"); a.h("482b442478 4889c1 b805000000"); c.call("native_set")
    c.call("native_us"); a.h("4889442478")
    a.ref("488b0d", "d:hwnd"); a.call("GetDC"); a.h("4889442470")
    a.h("4889c1"); c.call("present")
    a.ref("488b0d", "d:hwnd"); a.h("488b542470"); a.call("ReleaseDC")
    c.call("native_us"); a.h("482b442478 4889c1 b809000000"); c.call("native_set")
    # Slot 13: frames shown per second, measured over about a second (as on Android).
    a.ref("48ff05", "d:posts")
    c.call("native_ms")
    a.ref("488b0d", "d:second"); a.h("4885c9"); a.jcc(JE, "fps_first")
    a.h("4889c2 4829ca 4881fae8030000"); a.jcc(JB, "fps_later")
    a.h("4989c1 4989d0"); a.ref("488b05", "d:posts")
    a.h("4869c0e8030000 31d2 49f7f0")              # posts * 1000 / elapsed ms
    a.ref("488905", "d:state+%d" % (256 + 13 * 8)); a.ref("48c705", "d:posts", "00000000")
    a.h("4c89c8")
    a.label("fps_first")
    a.ref("488905", "d:second")
    a.label("fps_later")
    a.jmp("e_loop")
    a.label("e_quit")
    a.ref("8b0d", "d:msg+16"); a.call("ExitProcess")
    a.label("e_fail")
    a.h("b901000000"); a.call("ExitProcess")
    a.h("0f0b")
    return d, starts, a.tails


def build(source, W=160, H=128, touch_events=False, fps=60, words=0, title="AXIOM"):
    """Return the .exe bytes for an AXIOM UI app."""
    import copy
    direct.OPTIMIZE, direct.BUFFER_WORDS, direct.TOUCH_EVENTS = True, words, touch_events
    direct.set_frame(W, H)
    c = X64()
    memory_capabilities(c, words)
    program = direct.ScalarCompiler(c, source)
    program.compile()
    direct.require(not program.uses, "device effects (%s) have no Windows backend yet" % " ".join(sorted(program.uses)))
    d, starts, tails = platform(c, W, H, touch_events, fps, words, title)
    functions = sorted(set(starts) | {v for n, v in c.labels.items()
                                      if n.startswith("axiom:") or n in ("native_get", "native_set", "native_load", "native_store")})

    externals = sorted({n for _, n, _ in c.fix if n.startswith(("iat:", "d:"))} | {"state", "buffer"})

    # Pass 1: the final code length (fault stubs are appended by finish).
    probe = copy.deepcopy(c)
    length = len(probe.finish(0x1000, {n: 0x1000 for n in externals}))
    init, zero = d.layout()
    imports = IMPORTS
    _, sections, iat = pe.image("x64", b"\xcc" * length, entry=c.labels["entry"], imports=imports,
                                data=init, bss=zero)
    labels, _ = d.labels(sections[".data"])
    for (dll, name), rva in iat.items():
        labels["iat:" + name] = rva
    labels["state"], labels["buffer"] = labels["d:state"], labels["d:buffer"]
    for _, n, _ in c.fix:
        if n.startswith("d:") and "+" in n:
            base, off = n.split("+")
            labels[n] = labels[base] + int(off)
    labels = {n: v for n, v in labels.items() if n not in c.labels}
    used = {n for _, n, _ in c.fix} | {"state", "buffer"}
    code = bytearray(c.finish(0x1000, {n: v for n, v in labels.items() if n in used}))
    assert len(code) == length
    for at, k in tails:                              # rel32 followed by an immediate
        struct.pack_into("<i", code, at, struct.unpack_from("<i", code, at)[0] - k)
    # Unwind: every function that opens a frame with `sub rsp, imm32` gets one UWOP_ALLOC_LARGE.
    ends = functions[1:] + [min(v for n, v in c.labels.items() if n.startswith("fault:"))
                            if any(n.startswith("fault:") for n in c.labels) else len(code)]
    unwind = []
    for begin, end in zip(functions, ends):
        if code[begin:begin + 3] == b"\x48\x81\xec":
            size = struct.unpack_from("<i", code, begin + 3)[0]
            assert size % 8 == 0 and size // 8 < 65536
            unwind.append((begin, end, bytes([1, 7, 2, 0, 7, 1]) + struct.pack("<H", size // 8)))
    image, sections2, iat2 = pe.image("x64", bytes(code), entry=c.labels["entry"], imports=imports,
                                      data=init, bss=zero, unwind=unwind)
    assert sections2[".data"] == sections[".data"] and iat2 == iat
    return image


def main():
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("-o", required=True, type=Path)
    p.add_argument("--frame", default="160x128")
    p.add_argument("--touch-events", action="store_true")
    p.add_argument("--fps-cap", type=int, default=60)
    p.add_argument("--buffer-words", type=int, default=0)
    p.add_argument("--source-prefix", type=Path, action="append", default=[])
    p.add_argument("--title", default="AXIOM")
    a = p.parse_args()
    w, h = (int(v) for v in a.frame.split("x"))
    direct.require(1 <= a.fps_cap <= 240 and 0 <= a.buffer_words <= direct.MAX_BUFFER_WORDS, "fps cap 1..240, buffer words")
    source = "\n".join(f.read_text() for f in [*a.source_prefix, a.source])
    image = build(source, w, h, a.touch_events, a.fps_cap, a.buffer_words, a.title)
    a.o.parent.mkdir(parents=True, exist_ok=True)
    a.o.write_bytes(image)
    print("wrote %s: %d bytes (x86-64 PE32+, %dx%d frame)" % (a.o, len(image), w, h))


if __name__ == "__main__":
    main()
