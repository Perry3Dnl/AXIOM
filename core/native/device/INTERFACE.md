# The AXIOM device interface

AXIOM programs talk to one interface. Each platform (Android today; Windows 11 and Apple next)
has a backend that implements it in that platform's own machine code and system calls. A program
written against the interface runs unchanged on every platform with a backend, and the list of
features can grow without changing what a program means.

```
 AXIOM program (ui_init / ui_frame / ui_touch, device_* calls, declared effects)
        |
 AXIOM device interface   core/native/device/interface.py  (names, kinds, units, effects)
        |
 platform backend         core/native/android/device.py    (ARM64, libandroid, Linux syscalls)
                          web backend                      web/wasm/device.mjs       (WebAssembly from axs;
                                                           the browser's motion, geolocation and storage APIs)
                          Windows 11 backend               (x86-64 PE, Win32)        planned
                          Apple backend                                              planned
```

Rules for every backend:

- Same meaning everywhere: same call names, same kinds, same units, same axes. A backend converts
  its platform's conventions into the interface's (for example a platform that reports
  acceleration in g multiplies by 9.80665, and flips signs if its axes differ).
- A device that lacks something says so through the answer (`device_sensor_on` returns 0,
  `device_file_size` returns -1). A call never silently means something else.
- Every call is an effect. Under [uniform function contracts](../../../docs/FUNCTION_CONTRACTS.md),
  local functions infer transitive effects; exports and explicit local declarations must include them.
  The former requirement that every private caller repeat a declaration is superseded.
  Inferred effects reach the UI entries; incomplete explicit contracts are rejected.
  Effects are what a person (or a store listing) reads to know what an app touches.
- Only the code for effects a program uses is emitted.
- No app-level Java, C, interpreter or generated source on any platform. Calling the platform's
  own system libraries or framework (libandroid, JNI into Android's framework, Win32) is allowed;
  each such use sits behind an effect.

## Calls

All values are signed 64-bit integers.

| Call | Effect | Answer |
|---|---|---|
| `device_sensor_on(kind, hz)` | `@Sensor` | asks for readings of `kind` about `hz` times a second (1..200), or stops them (0). 1 when the device has that sensor, else 0 |
| `device_sensor(kind, axis)` | `@Sensor` | newest reading of axis 0..3, in millionths of the unit; axis 4 = readings received so far (0 = none yet); axis 5 = time of the newest reading, monotonic microseconds |
| `device_screen(what)` | `@Screen` | 0 width px, 1 height px, 2 orientation (1 portrait, 2 landscape, 0 unknown), 3 density dpi, 4 device pixels per logical pixel. 0 until known |
| `device_file_size(f)` | `@File` | number of words in regular file `f`, -1 when missing or unusable |
| `device_file_read(f, i)` | `@File` | word `i` of file `f`; a missing file or word is a fault (check the size first) |
| `device_file_next(f)` | `@File` | the smallest existing file number above `f` (start with -1), -1 when none |
| `device_file_write(f, i, v)` | `>File` | writes word `i`; writing past the end lengthens the file, words in between read 0. 1 written, 0 refused (full, no storage) |
| `device_file_delete(f)` | `>File` | 1 when `f` existed and is gone, else 0 |
| `device_place_on(on)` | `@Place` | asks for location fixes (1) or stops them (0). 1 when the device has location. Asking shows the platform's permission prompt once per run if location is not allowed yet |
| `device_place(what)` | `@Place` | 0 latitude, 1 longitude (millionths of a degree), 2 accuracy (mm), 3 time of the fix (ms since 1970), 4 fixes received (0 = none yet), 5 permission (0 not allowed (yet), 1 precise, 2 approximate) |
| `device_sensor_state(kind, field)` | `@Sensor` | state code, see "State" |
| `device_screen_state(field)` | `@Screen` | state code |
| `device_file_state(field)` | `@File` | state code |
| `device_place_state(field)` | `@Place` | state code |

Out-of-range arguments (unknown kind, hz over 200, axis over 5, field over 2, file number outside
0..999,999,999, word index outside 0..2^20-1) are faults, like an index out of range.

### State

A state call tells a program why a reading is missing, so a valid zero is never confused with
"not there". It never prompts and never starts anything. `field` 0 = support, 1 = availability,
2 = permission; 0 always means unknown:

| Field | Codes |
|---|---|
| 0 support | 1 supported, 2 unsupported |
| 1 availability | 1 ready, 2 temporarily unavailable |
| 2 permission | 1 not required, 2 granted, 3 promptable, 4 denied, 5 restricted |

Android: sensors are supported when the device has that kind (permission not required); the
screen is temporarily unavailable while there is no drawable surface (`scale` 0); the app's files
need no permission; place reports 4 once it asked and was not granted, 2 when allowed, and
availability 2 when the location service refused to start. When the language-level typed API
arrives, the same codes become `!Unsupported`, `!Unavailable` and `!Deny`.

### Pointer input (shared rule, agreed on #15)

The platform queues touch actions, navigation keys and lifecycle notifications in publication
order. Android uses 32 entries, with eight reserved for gesture cancellation and lifecycle.
Normal input uses at most 24 entries. On touch overflow queued events are kept, `ui_lost()`
is notified after draining, and a cancel closes the active gesture exactly once. New gestures
wait until the loss is drained. A rejected key stays unhandled by the app so Android retains
its default action; it also sets the loss flag. Applications must clear any held-key state
on `ui_lost()`, pause or focus loss. Exhausting all reserved control capacity is an explicit
platform resource fault, never silent overwrite.

The optional entries below are admitted through the same shared checker as other definitions.
Their effects are inferred normally; explicit contracts must include their effects. Their return
values are ignored. They are serialized with `ui_frame` on the application worker, never called
concurrently by the Android main looper. Existing apps may omit every optional entry.

- `ui_touch(x:I,y:I)`: release, or `ui_touch(x:I,y:I,action:I)` with `--touch-events`
  (0 down, 1 up, 2 move, 3 cancel).
- `ui_cancel()`: cancellation in the two-argument touch profile.
- `ui_lost()`: once after draining a queue that experienced input loss.
- `ui_move(x:I,y:I,gesture:I)`: latest coalesced position in the two-argument profile.
  As before, this latest position is delivered before queued discrete events; it is not an
  event history. Only the three-argument touch profile queues individual moves.
- `ui_lifecycle(event:I)`: 1 resumed, 2 paused, 3 focus gained, 4 focus lost,
  5 drawable surface created, 6 drawable surface removed, 7 stopped.
  Lifecycle notifications are delivered in observed platform order, even while paused.
  Focus and activity state are independent; do not assume one implies the other.
- `ui_key(key:I,action:I,repeat:I,modifiers:I)`: optional navigation keys, 0 down / 1 up / 2 cancelled.
  Android flags a cancelled key explicitly; it must not activate a control.
  Repeat is Android's nonnegative repeat count. Modifiers are a portable bit mask:
  1 Shift, 2 Control, 4 Alt, 8 Meta. Defining this callback opts into the listed keys;
  queued events are consumed, and its return value does not decide consumption.

| Key | Identity |
|---|---|
| Back | 1 |
| Enter | 2 |
| Escape | 3 |
| Left / right | 4 / 5 |
| Up / down | 6 / 7 |
| Tab | 8 |
| Backspace | 9 |
| Delete | 10 |
| Space | 11 |
| Letters A-Z (browser host only, for now) | 65-90 |

Other keys, unknown event kinds and Android ACTION_MULTIPLE remain with Android. These are
navigation events, not Unicode text input or IME composition. Apps without `ui_key` keep
Android's default key handling. Android's generated manifest explicitly opts out of predictive
Back for this key-based profile (target SDK 35); predictive Back integration is still pending.
No Android 16/target-36 custom Back compatibility is claimed.

- `ui_audio(n:I,at:I)`: optional sound. The host asks for n mono samples (24000 per second,
  -32767..32767), which the app writes to app-buffer words at..at+n-1; the host plays them. Only the
  browser host (web/wasm/app.html) calls it so far; it passes the last n words of the buffer.

Pause, focus loss, input-queue removal and surface removal cancel an active gesture before
subsequent lifecycle notification. Later up/move events cannot activate the cancelled gesture.
Surface removal clears the scale to zero; input remains unavailable until drawing establishes
a new scale. Draining paused events does not draw frames. Wakeups use a sequence word so an
event arriving immediately before the worker sleeps is not stranded until resume.

These callbacks are asynchronous observations, not synchronous Android save-state hooks.
There is no guaranteed final callback on process death or destruction; persist important state
through the existing file capability before it becomes indispensable. Automatic process-death
restoration, IME text entry and multi-touch remain unimplemented in this profile.

Android API references:
[NativeActivity callbacks](https://developer.android.com/ndk/reference/struct/a-native-activity-callbacks),
[input](https://developer.android.com/ndk/reference/group/input),
[Back migration](https://developer.android.com/guide/navigation/custom-back/predictive-back-gesture).

### Sensor kinds

Axes follow the screen in its natural orientation: x to the right, y up, z out of the screen
towards the viewer.

| Kind | Sensor | Unit / axes |
|---|---|---|
| 1 | accelerometer | m/s², includes gravity: lying flat face up reads z = +9.81 |
| 2 | gyroscope | rad/s, counter-clockwise positive around each axis |
| 3 | magnetometer | microtesla |
| 4 | light | lux, axis 0 |
| 5 | pressure | hPa, axis 0 |
| 6 | proximity | cm, axis 0 |
| 7 | gravity | m/s², gravity alone |
| 8 | linear_acceleration | m/s², without gravity |
| 9 | rotation | unit quaternion x, y, z, w (axes 0..3) relative to east-north-up |
| 10 | steps | steps since the device started, axis 0 |
| 11 | humidity | percent, axis 0 |
| 12 | temperature | air, degrees Celsius, axis 0 |

Readings are taken while the app is in front; a backend stops sensors while the app is paused
and restarts what was asked for when it resumes.

Kind 0 is invalid. Axis 4 distinguishes a real zero reading from no reading yet.
Android publishes each event's values before its reading count; readers acquire that
publication before loading a value. Separate calls can observe different events, so
the individual-axis API does not promise a coherent multi-axis snapshot. Availability
from `device_sensor_on` means hardware exists, not that registration or permission
has succeeded. Sensors requiring runtime permission (notably steps on Android 10+)
can remain at count 0; permission prompts belong to the next interface phase.

### Screen

A program that uses `@Screen` can adapt to how the device is held, so its app turns with the
device. A program without `@Screen` keeps a fixed orientation (portrait on phones).
On Android, orientation follows the current surface's aspect ratio. Configuration
is used before a surface exists or for a square surface; a stale asset-manager
configuration must not report portrait alongside landscape surface dimensions.

### Place

Fixes arrive about once a second while the app is in front and AXIOM has asked for them; the
backend stops the location service while the app is paused and when AXIOM stops asking. A program
tells "no fix yet" (what 4 = 0) and "not allowed" (what 5 = 0) apart from a real position at 0,0.

### Files

Files are the app's own: numbered, private to the app, made of 64-bit words, kept between runs.
There are no paths, so a program cannot reach anything outside its own storage.
On disk a file is `<n>.axw`, little-endian words, in the platform's private app folder
(Android: the activity's internalDataPath; Windows: the app's folder under `%LOCALAPPDATA%`).

Android reads, writes and enumeration accept regular files only and never follow a
numbered symlink. Directories, symlinks and special files are omitted by enumeration;
reads fault and writes return 0 for such entries. Deletion unlinks the numbered
entry itself and never follows a symlink target.

## GPU scenes

An app with a graphics card can hand whole scenes to it and still write every pixel's colour in
EXONOMS. The app defines a pixel function, and axs compiles it a second time for the card:

- `ui_pixel(x, y, u, v, z, face)` answers the colour of one pixel as 0xRRGGBB, or -1 for "leave it".
  A see-through polygon may also answer 0xTTRRGGBB with T from 1 to 127: a transparent colour,
  laid over what is behind it with opacity (255 - 2T)/255 (glass, smoke). T = 0 is opaque.
  `x`, `y` are the pixel, `u`, `v`, `z` what the scene gave the polygon's corners (interpolated in
  perspective, rounded to whole numbers), `face` the polygon's face word. It and every definition it
  calls may use only whole numbers within 32 bits, lets, matches, calls (no recursion), `native_load`
  and `native_get`; anything else is a compile error (33), and so is a `ui_pixel` without exactly
  six parameters (34). A division by zero or a load outside the buffer fails, and the card shows
  that pixel magenta.
- `ui_gpu(w, h)`: the host calls it before `ui_init` when it can run the pixel function, and again
  when the size changes. The card draws w x h pixels (at most the frame's W x H: on a small screen,
  the pixels the screen really shows) for the W x H frame; the scene's coordinates stay W x H and
  `x`, `y` are the card's pixels. An app that is never told draws its frames the usual way, so the
  same app runs everywhere.
- The scene: state slot 28 holds the buffer word S where the scene starts (0: no scene). Word S is
  the number of polygons, S+1 the buffer words the scene uses (all words 0 .. used-1 are handed to
  the card), S+2 the background colour; then per polygon its face word, its corner count n (3 or
  more, convex; + 1024 when the pixel function may leave some of its pixels, a see-through
  polygon) and per corner x, y in 16ths of a pixel, z (mm, > 40), u, v.

The host shows a frame only once: after showing it, it writes -1 - S to slot 28, so a negative
slot 28 means "nothing new" and the screen keeps its picture (no work for the card, no memory
traffic) until the app draws again and writes slot 28 anew. Each frame it shows, the host clears to the background, draws the solid polygons' depths first
(no pixel function), then runs the pixel function only where a solid polygon is the nearest (each
pixel once), then the see-through polygons with a depth test (nearest z wins), then lays the app's own frame on top:
pixels the app left at 0 (`native_clear(0)`) are see-through. Copying that frame (8 MB at
1920 x 1080) to the card costs time, so state slot 29 can name its version: when slot 29 is above 0
and the same as at the last shown frame, the host keeps the copy the card already holds; 0 (the
default) means copy it every time. An app that changes its frame must change slot 29 too. The colours are the CPU's colours: the
export `ui_pixel` runs the same function on the CPU, and `web/wasm/gpu-check.mjs` compares the two
at every polygon's corners and centre.

Backends: the browser (`web/wasm/gpu.mjs`, WebGL2: axs writes GLSL ES 3.00 into the module's
custom section `axiom.glsl`). Android and Windows draw without it for now (they never call `ui_gpu`).

## Verification of the first Android interface

On 2026-12-04 the original branch's 13 local tests passed independently. Review
added regressions for sensor kind 0, regular-file isolation (real directories,
symlinks and FIFOs, including descriptor cleanup), and escaped manifest labels.
The expanded 18 tests pass locally, executing emitted ARM64 in Unicorn and using
real host filesystem operations. No app Java or C, runtime interpreter, or new
permanent build dependency was added; Python and Unicorn remain bootstrap/test tools.

The first hosted emulator run, 47308629873, delivered sensor readings into AXIOM's
saved file but failed its exact-value assertion: requested 9.6 m/s² arrived as
9.600013. The check now tolerates 100 millionths (0.0001 m/s²) while still requiring
the right signs, units, nonzero reading count, orientation and dimensions. Local
mutation checks accept that recorded sample and reject wrong units, wrong signs
and missing readings. This does not change AXIOM's numeric conversion.

A subsequent emulator check reproduced a stale configuration: width/height were
1920/1080 while the reported orientation remained portrait. A regression fails
on that combination before the surface-orientation fix and passes afterwards.
The file-isolation check also decodes ARM64 open flags independently of the
emitter; a wrong x86 `O_NOFOLLOW` mutation is caught. Target constants follow
Android's ARM64 UAPI, where `O_NOFOLLOW` is octal 0100000.

The `device` label selects one focused emulator workflow. It also suppresses the
other full Android app/emulator and ARM64 benchmark jobs for that PR; their normal
behaviour remains available without the label or by explicit dispatch. The device
workflow uploads compact diagnostics only on failure, with two-day retention.
GPS, permission prompts, Windows and Apple backends remain outside this first PR.

## Planned

- Haptics, sound out (Android AAudio), Unicode/IME text entry, predictive Back, multi-touch
  and automatic process-death restoration.

## Backends

| Backend | Sensors | Screen | Files | Place | Status |
|---|---|---|---|---|---|
| Android (ARM64) | ASensorManager on the main looper | AConfiguration, window size; turns with the device | Linux syscalls in internalDataPath | LocationManager + permission prompt through JNI framework calls (no app Java) | built; emulator-checked |
| Windows 11 (x86-64) | most PCs: none (answers 0); Windows sensor API later | window size, DPI, landscape/portrait from the window | Win32 files under `%LOCALAPPDATA%` | Windows location API later (answers 0) | planned |

## Metadata migration

The pinned EXONOMS module [`axiom.device_metadata`](../../../compiler/modules/axiom/device_metadata.axc)
provides build-time metadata, not runtime device access. The device API remains `axiom.device`.

| Existing Python definition | EXONOMS replacement |
|---|---|
| `interface.py`: `CALLS`, `EFFECTS` | `device_calls(registry_text)` projects all `device_*` app calls from `registry/registry.json`; `device_effects(calls)` derives distinct effects from the same calls. As in Python, a call exposes its first registry effect. |
| `interface.py`: `STATE`, `SENSORS`, `SENSOR_KINDS`, `SCREEN` | `state_codes()`, `sensors()`, `sensor_kinds()`, `screen_selectors()` preserve indexes/IDs, names, and units. |
| `interface.py`: `FILE_LIMIT`, `WORD_LIMIT` | `file_limit()`, `word_limit()`, with inclusive file numbers, exclusive word indexes, and `file_cursor_valid` allowing the `device_file_next` starting cursor `-1`. |
| `interface.py`: `UI_OPTIONAL_ARITY` | `optional_callbacks()` lists each name and arity. |
| `android/device.py`: `ANDROID_TYPE`, `ANDROID_TYPES`, map assertion | `android_sensor_map()`, `android_type_slots()`, `android_mapping_valid(mapping)` cover the same IDs, key coverage and bound, and reject ambiguous reverse mappings. The emitter still uses its existing definitions. |
| `core/native/device/__init__.py` | Empty Python package marker; no behavior to port. The EXONOMS module is resolved by its pinned name, not through a package initializer. |

The registry is authoritative for capability names, arities and effects. Until axs supports
native typed JSON decoding, the EXONOMS projection reads the checked-in `app_calls` layout
(one object per line, starting with `code`, `name`, `arity`, `effects` in that order); it is
not a general JSON parser. The reader takes registry text so the caller owns the declared file
read. The native test suite reads the live registry and compares results with an independent
snapshot of the Python contract and Android mapping. If the contract changes intentionally,
review the snapshot and both implementations together until cutover.

The **Device metadata parity** CI job runs the EXONOMS metadata tests and the existing shared
checker fixtures. From the repository root, with the tools built by `sh tools/test/build.sh`:

```sh
tools/test/build/axiom-test --timeout=30 core/native/device
tools/test/build/axiom-test --checker core/native/self/checks
```

Keep `interface.py` and the empty `__init__.py` until the Android caller cutover: `android/device.py`
still imports `interface`, and `android/direct.py` still reads `device.ax.UI_OPTIONAL_ARITY`.
This slice does not change the Android emitter or the self-hosting runner.
