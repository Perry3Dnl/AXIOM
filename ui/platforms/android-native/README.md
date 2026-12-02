# AXIOM direct native Android preview

This is a new path, separate from the interpreter-based Java/C UI Lab.
The bootstrap Python compiler parses actual AXIOM syntax with the existing AXIOM parser,
then lowers supported scalar functions to AArch64 instructions and writes an Android ELF
shared library directly. Gradle packages that library; it compiles no app Java/C/C++.

The app has android:hasCode=false, no classes.dex, no JNI app bridge, no C interpreter,
no native_app_glue.c, and no generated C/assembler/linker stage. lab.axc owns glyph masks,
text drawing, rectangle layout, controls, shape positions, animation and FPS calculation.
The machine emitter supplies explicit native_clear, native_fill, native_get/native_set and
native_ms capabilities and the Android lifecycle/window/input adapters.

**System boundary:** Android's built-in android.app.NativeActivity is a Java framework class.
libandroid.so and Android's graphics/runtime/OS libraries contain C/C++. This is removal of
app-owned Java/C, not removal of those languages from Android. Python and Java/Gradle are
build-time tools in GitHub Actions. Calling an Android C ABI does not compile app C code.

The native scalar profile currently supports I parameters, scalar literals, bindings,
acyclic functions/calls, comparisons, boolean conditions, matches, checked + / - / *,
nonnegative // and %, bit masks/shifts and bounded inclusive fold ranges. Integer overflow,
invalid primitive bounds and unsupported syntax fail; no silent VM/C fallback. Negative
division is rejected at runtime until exact AXIOM floor-division semantics are implemented.
This does not make the entire AXIOM language native.

Android's main looper delivers timerfd and input callbacks. Window access is synchronous
on that thread; destroyed input queues are detached and windows released before callbacks
return. Pause disarms the timer, resume rearms it, destruction removes/closes it. A native
RGBA8888 window buffer is locked once and posted once per frame. The source draws rectangles
directly; no decimal-pixel serialization, IPC patch handshake or Java bitmap decoding.
The 160x128 logical layout is scaled by an integer factor and centred in the actual window.

RUN/STOP, +/- load 1..16 and the checkbox exercise the native AXIOM UI. FPS is a windowed
integer frame count; MS is the preceding native lock/draw/post duration, not scanout latency.
All compilation/execution is hosted. Unicorn checks actual emitted UI/arithmetic instructions;
the APK/AAB audit rejects app DEX/classes/C sources and extra libraries. Android screenshot
tests must separately pass on an emulator with ARM64 translation. That is not a physical
phone performance result, and this preview is not a Play-ready signed release.
