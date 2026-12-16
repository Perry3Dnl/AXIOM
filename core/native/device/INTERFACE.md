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

The pointer queue holds `cap` events; normal events use at most `cap-1`, so one slot is always
free for a cancel. On overflow the queued events are kept, `lost` is set, and a cancel is added
only if a gesture is active; down, up and cancel are never dropped silently. A drain returns the
events and `lost` and clears `lost`, after which a new down is accepted. With `scale` 0 (no
drawable surface) presentation stops, no pointer events are delivered and state is kept.
Android follows it: entries `ui_touch(x, y)` (up), optional `ui_cancel()` (a gesture was cancelled
by the system or by an overflow) and optional `ui_lost()` (called once after a drain that found
the loss flag), next to `ui_move(x, y, gesture)` for the newest position (moves are coalesced:
only the newest position is delivered). Up, move and cancel of no active gesture are ignored.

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

- Haptics, sound out (Android AAudio), keys/back button, multi-touch.

## Backends

| Backend | Sensors | Screen | Files | Place | Status |
|---|---|---|---|---|---|
| Android (ARM64) | ASensorManager on the main looper | AConfiguration, window size; turns with the device | Linux syscalls in internalDataPath | LocationManager + permission prompt through JNI framework calls (no app Java) | built; emulator-checked |
| Windows 11 (x86-64) | most PCs: none (answers 0); Windows sensor API later | window size, DPI, landscape/portrait from the window | Win32 files under `%LOCALAPPDATA%` | Windows location API later (answers 0) | planned |
