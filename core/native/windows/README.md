# Windows direct native backend — foundation

Commit 894083e adds a transitional PE32+ image packer for x64 and ARM64
machine-code bodies. It is not a Windows UI application yet.

Verification status: the earlier 15-case local audit was reported but its execution evidence is not available in this session. Treat it as unverified, not as a passing gate. Neither executable has been confirmed running under Windows.

Reproduce the two minimal images locally from the repository root:

```sh
out=$(mktemp -d)
PYTHONPATH=core/native/windows python3 - "$out" <<'PY'
import pe, sys
from pathlib import Path
for target in pe.MACHINES:
    p = Path(sys.argv[1]) / (target + ".exe")
    p.write_bytes(pe.smoke(target))
    assert p.read_bytes() == pe.smoke(target)
    print(p)
PY
file "$out"/*.exe
objdump -p "$out/x64.exe"
rm -rf "$out"
```

The Python invocation is transitional build tooling, not part of emitted
executables. The smoke entry is a leaf returning zero; its ExitProcess import
is present for table inspection, not exercised. No APK, image artifacts or
CI jobs are needed. The 15-case local structural audit is not yet a checked-in
automated regression fixture; migrate it to the native test infrastructure.

## Relocation and unwind milestone

Commit 807f048 adds explicit DIR64 relocation blocks grouped by page, rejects overlapping/out-of-bounds fixups, and accepts caller-supplied x64 UNWIND_INFO and ARM64 packed function records. The exception directory points to sorted .pdata, and x64 records reference read-only .xdata. These are structural checks only; emitter metadata must match actual prologues. ARM64 unpacked records, chained/handler x64 unwind records, real loader rebasing and OS unwinding remain pending.

Run `sh core/native/windows/check-pe.sh` locally to inspect both target images, imports, DIR64 blocks, unwind records and invalid fixup rejection. This is transitional shell/Python bootstrap tooling; no new .py test file, no CI or persistent output intended. The checked-in test has not yet been executed by GPT.

Next: independently execute structural checks; agree emitter fixup/unwind API; implement native Win32 window/presentation and launcher, then validate real Windows execution. Do not claim Windows compatibility or deliver the smoke stubs as the application.

## Native window probe (0611003)

`sh core/native/windows/build-window-smoke.sh /absolute/path/window.exe`
generates a direct x64 Win32 executable using the PE packer. It calls
GetModuleHandleW, CreateWindowExW, GetMessageW, TranslateMessage,
DispatchMessageW, IsWindow and ExitProcess through the import table.
It uses a built-in STATIC class as a temporary window procedure, a blocking
message loop, and a 640x480 initial outer window. No continuous render
loop, application interpreter, CRT or generated C. The code uses Win64
shadow space, stack alignment, RIP-relative references and a matching
UWOP_ALLOC_SMALL unwind record. This is a platform smoke fixture, not an
AXIOM app, and not the eventual shared emitter.

Expected Windows test: launch on x64, see the titled window, move/resize
it, minimize/restore, close it; observe process exit 0. Failure to create
the window or a GetMessageW error exits 1. Check idle CPU externally.
These are expected behaviors, not observed results. Neither the builder
nor the executable has yet been run in this session. ARM64 window code,
custom window procedure, presentation, input events, DPI, lifecycle and
native AXIOM application integration remain pending. Do not distribute
this probe as the full Windows app. Run locally, not through routine CI.

## Custom callback probe (46d9ff5, 062d1de)

The builder now registers AXProbe with a native x64 WNDPROC instead of STATIC.
WM_PAINT uses BeginPaint/GetClientRect/StretchDIBits/EndPaint to present a fixed
2x2 top-down BGRA diagnostic image; no AXIOM renderer is connected yet.
WM_DESTROY posts quit. Mouse down/move/up and capture/focus cancellation
record the latest signed client coordinates and phase in private data, with
capture released only when owned. This is not yet an ordered event queue;
no app receives those events, and DPI, aspect-preserving mapping, keyboard,
ARM64 and actual lifecycle integration remain open. No cursor is configured.
The window scales the diagnostic image to the client rectangle for now.
Build and native execution have not been verified. Re-run local PE checks
and inspect callback disassembly before running the probe on Windows.

## AXIOM apps on Windows (app.py, x86-64)

`python3 core/native/windows/app.py SOURCE.axc -o app.exe [--frame WxH] [--touch-events] [--fps-cap N] [--buffer-words N]`
builds a real AXIOM UI app as one x86-64 .exe: the shared ScalarCompiler with the x86-64 emitter
(`core/native/x64`), plus a Windows platform layer written as machine code in `app.py`, packed by
`pe.py`. Same app ABI as Android (`ui_init`, `ui_frame`, `ui_touch`, `native_*`), same faults.

- Frame pacing: `PeekMessageW` drains input; `MsgWaitForMultipleObjectsEx` waits for the next frame
  deadline (60/s or `--fps-cap`) or for input. `timeBeginPeriod(1)` for accurate waits.
- Presentation: the app's W x H BGRA frame is shown with `StretchDIBits`, integer-scaled and centred;
  the margins get the `native_clear` colour. `CS_HREDRAW|CS_VREDRAW`, arrow cursor,
  `WM_ERASEBKGND` handled, per-monitor DPI aware v2 with `WM_DPICHANGED`.
- Input: left button = finger, with capture. Logical point = (client - origin) / scale, truncating,
  as on Android. Phases with `--touch-events`: 0 down, 2 move, 1 up, 3 cancel (capture lost or
  `WM_CANCELMODE`, which still reaches `DefWindowProcW`). Without it, `ui_touch(x, y)` on release and `ui_move(x, y, presses so far)` on press and drag, as on Android since #107.
- Slots written by the platform, as on Android: 5 = ui_frame µs, 9 = present µs, 13 = frames shown per second.
- Faults: a message box naming the AXIOM function, then exit code 70.
- Every function that opens a frame has a `.pdata`/`.xdata` record (one UWOP_ALLOC_LARGE).
- Not yet: device effects (`@Sensor`, `@File`, ...), keyboard, ARM64 PE, the CPU-picking launcher.

`sh core/native/windows/build-demo.sh OUT.zip` builds the demo zip (Buoyancy Lab, Lab, UI Test).
Executed under Wine 9.0 (Xvfb + openbox): all three start, draw at 60 FPS, take mouse input, scale on
resize/maximize and exit 0 on close; a faulting test app shows the box and exits 70.
`.github/workflows/windows-demo.yml` starts them on real Windows x64 and ARM64 runners.

## Headless numbered-storage milestone (2026-12-07)

See [STORAGE.md](STORAGE.md) for the direct x64 storage routines, shared AXIOM
fixtures, build commands, local Microsoft-ABI model execution and an unexecuted
Windows PowerShell smoke check. This does not yet wire storage into `app.py` and
does not establish Windows parity. Linux model results are kept distinct from
native Windows validation.
