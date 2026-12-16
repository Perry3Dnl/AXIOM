# AXIOM direct native Android preview

This is a new path, separate from the interpreter-based Java/C UI Lab.
The bootstrap Python compiler parses actual AXIOM syntax with the existing AXIOM parser,
then lowers supported scalar functions to AArch64 instructions and writes an Android ELF
shared library directly. package.sh builds the APK with Android's packaging tools only
(aapt2 for the manifest, zip, zipalign, apksigner). There is no Gradle build, no Java source
and no dexer, so the APK has no classes.dex.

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

Making frames and showing them are separate, on two threads. AXIOM runs on its own render
thread: a raw thread started with clone (no C library, own mmap'd stack with a guard page) that
runs only AXIOM code and system calls. It applies queued touches, draws a 160x128 frame and
publishes it, as fast as the CPU allows. Three frames rotate with one atomic swap each way, so
the render thread never waits and the screen never shows a frame that is still being drawn.
The main thread keeps everything Android: input (discrete input and lifecycle events use one 32-entry queue), the window,
and a Choreographer callback that, once per display refresh, takes the newest frame and copies
it, scaled, into the window. Waiting for a free window buffer (L) now happens only on the main
thread and never pauses AXIOM. While paused the render thread sleeps on a futex; destroy moves
a generation counter on so that the thread exits. FPS (frames AXIOM made), S (frames that reached
the screen) and V (the display's refresh rate) are shown separately. Animation advances by the
clock (one step per 8 ms), not per frame. Window access is
synchronous on that thread; destroyed input queues are detached and windows released before
callbacks return. Resume starts the frame callbacks, pause stops them.

Each frame locks the window with a dirty rectangle that covers only the AXIOM area (the
160x128 logical layout scaled by an integer factor and centred). Android keeps the rest of the
buffer, so the margins are not repainted every frame. When Android cannot keep it (first frames,
new buffers, resize) it returns a larger rectangle and the whole buffer is repainted. Fills write
four pixels per 16-byte store. The source draws rectangles directly; no decimal-pixel
serialization, IPC patch handshake or Java bitmap decoding.

RUN/STOP, +/- load 1..16 and the checkbox exercise the native AXIOM UI. FPS is a windowed
integer count of AXIOM frames made per second. US is the time the previous frame's AXIOM drawing took, in microseconds
(capped at 9999); the bar below the scene shows it at 0.1 ms per logical pixel, so a full bar
is 14.4 ms, close to a whole 60 Hz frame.
All compilation/execution is hosted. Unicorn checks actual emitted UI/arithmetic instructions;
the APK audit rejects app DEX/classes/C sources and extra libraries. Android screenshot
tests must separately pass on an emulator with ARM64 translation. check_phone.py reads AXIOM's
own FPS and US digits back from screenshots. That is not a physical phone performance result,
and this preview is signed with a throw-away CI key, not a Play-ready release.

## Application lifecycle and navigation input

Apps may define `ui_lifecycle(event:I)` and `ui_key(key:I,action:I,repeat:I,modifiers:I)`.
The worker delivers these in order with queued touch actions, including while paused, so an app
can react to backgrounding without waiting for another frame. Pause, focus loss and removal of
the input queue or drawable surface cancel an active drag. Apps that omit the optional callbacks
retain their existing behavior and default Android key handling.

See the [shared event contract](../../../core/native/device/INTERFACE.md#pointer-input-shared-rule-agreed-on-15)
for identities, ordering, effects, capacity and loss behavior. Navigation keys do not provide
text entry or IME composition. Process-death restoration, multi-touch and predictive Back
remain separate work. The generated manifest uses the target-35 key-based Back opt-out.

Verification for this change is recorded in its pull request; instruction-model checks alone
are not evidence of physical-phone behavior.
