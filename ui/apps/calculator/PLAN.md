# AXIOM Calculator - plan for O-0006

Status: design decision record only. No implementation code here; the work items that build it
follow this file. Existing repository paths cited below are checked against this commit; files
this plan creates are marked **(new)** and do not exist yet.

## 1. What the app is

An Android calculator that computes every result **exactly**, as a rational number, with no
floating point anywhere. It is a direct sibling of the AXIOM Quantum demo
(`ui/apps/quantum/README.md`, `ui/apps/quantum/quantum.axc`): the same native ARM64-only path,
the same screen-drawing and touch handling, a different exact engine.

It demonstrates the platform on a task every phone user knows: `0.1 + 0.2` is `3/10` (shown
`0.3`), `1/3 * 3` is exactly `1`, and `1/3` is shown both as `1/3` and as `0.333333333333...`.

## 2. Features (v1)

1. **Exact rational arithmetic**: `+ - * /` on integers, exact decimals (`0.1` means `1/10`)
   and fractions typed with `/`; results are always canonical reduced fractions `p/q` (`q > 0`,
   `gcd(|p|, q) = 1`).
2. **Expression entry with precedence and parentheses**: a full expression line (`2+3*4`,
   `(1/3+1/3)*3`), unary minus, left-associative same-precedence operators; `=` evaluates the
   whole line. No hidden rounding at any step.
3. **Two-form display**: the result is shown as an exact fraction in lowest terms and as an
   exact decimal expansion (long division, 12 fractional digits, exact results printed in full
   with no ellipsis, non-terminating results marked with `...`). Tap the result to toggle which
   form is on the large line.
4. **History tape**: the last 3 evaluated expressions with their exact results, tapping one
   reloads it into the expression line.
5. **Editing keys**: `AC` (clear all), `DEL` (delete last symbol).
6. **Defined failures, never a wrong number**: division by zero, a malformed expression and an
   operand that would overflow the 63-bit numerator/denominator are each shown as `Error: ...`
   and leave the previous result intact. Overflow is detected before the multiply, so the
   checked native profile never sees a wrapped value.
7. **Deliberately out of scope for v1**: `sqrt`, `%`, exponentiation, scientific functions,
   unit conversion, persistence across app restarts. Each is a later item, not a hidden TODO.

## 3. Numeric model

- A number is a record `{num: I, den: I}` (signed 63-bit integers, the only scalar width both
  `direct.py`'s native scalar profile and `axs` compile; see `docs/AI_GUIDE.md` section 9 and
  `docs/TESTING.md`).
- Canonical form after every operation: `den > 0`, `gcd(|num|, den) = 1`, `0` is `0/1`.
- `gcd` is Euclid on non-negative values, built from `/` and `%` only on non-negatives: the
  android-native profile rejects negative division at runtime, so signs are reduced to a flag
  before dividing and restored afterwards. This is a plan-level constraint on the engine, tested.
- Every multiply is preceded by a magnitude check (`a > LIMIT / b`) and every add/sub by a
  range check, so an overflow becomes the engine's `too_large` code, not a native fault.
- Decimal entry `0.125` is parsed exactly as `125/1000` and reduced to `1/8`; no binary floats
  enter the system.
- Decimal display is computed by exact integer long division: each step multiplies the
  remainder by 10 and emits one digit; a zero remainder ends the expansion, otherwise 12 digits
  are emitted and `...` is appended. No approximation from a float.
- The engine never stores this as global state: functions take a state record and return a new
  record. The UI layer is what keeps state between frames (native buffer words, as quantum does).

## 4. Screen and input design

Frame: `180x320` logical pixels, `--buffer-words 18432`, `--fps-cap 60` - the same geometry and
buffer budget the Quantum demo uses (`ui/apps/quantum/quantum.axc`), so the same shape of
frame finder and tap helper applies. A 5x8 glyph cell plus one pixel of spacing gives 30
characters per line.

- **Display area, y = 0..71**:
  - y = 4..11: expression line (ink on `bg`, 30 chars, scrolls so the caret end is visible);
  - y = 16..29: large result line, exact fraction `p/q` or decimal form (accent);
  - y = 34..41: the other form in muted ink (fraction or decimal);
  - y = 48..55: error text in `danger` colour, or the last history entry when there is none;
  - y = 60..71: tap target of the result lines to toggle fraction/decimal.
- **Keypad, y = 76..319**: 4 columns x 5 rows, cell 45x48, key face 41x44 inset by 2 px,
  6 px glyph grid, labels centered. One geometry function `key_rect(k)` (in the UI file) is the
  single source of truth for both drawing and hit testing.
  - Row 0: `(` `)` `DEL` `AC`
  - Row 1: `7` `8` `9` `/`
  - Row 2: `4` `5` `6` `*`
  - Row 3: `1` `2` `3` `-`
  - Row 4: `0` `.` `=` `+`
- **Colours**: the dark-mode palette already used in `ui/apps/quantum/quantum.axc` (matching
  `ui/axui/theme.py`): background, panel, ink, muted, accent, on_accent, danger.
- **Input**: `ui_init`, `ui_frame`, `ui_touch` as in `ui/apps/quantum/quantum.axc`. A touch
  press inside a key rect appends that key's symbol to the expression (or runs `DEL`/`AC`/`=`),
  calls the engine, and redraws on the next frame. No clock reads, no sensors, no files in v1;
  the only input is touch.
- **Text**: the glyph mask table and `draw_glyph` / `pen` / `ch` pattern are copied in the same
  shape as `ui/apps/quantum/quantum.axc` (characters that would cross the right edge are
  skipped, as there, because a fill outside the frame is a fault).

## 5. Architecture and module layout

Two files, with a hard boundary: **the engine has no UI, no effects and no device calls**; the
UI has no arithmetic of its own.

| File | Role |
|---|---|
| `ui/apps/calculator/engine.axc` **(new)** | Pure AXIOM calculator engine. Rational type and canonicalization, `gcd`, `add`/`sub`/`mul`/`div`, expression tokens and evaluator with precedence and parentheses, decimal entry parsing, decimal long-division formatting, the `del`/`clear`/`toggle` state transitions, and error codes (`ok`, `div_zero`, `bad_expression`, `too_large`). Uses only `I`, records, lists and text; no `Ch` literals, no failure arms, no rationals, no `native_*`/`ui_*`/`device_*` - i.e. inside the intersection of what `direct.py` and `axs` compile (see `docs/AI_GUIDE.md` section 9). |
| `ui/apps/calculator/calculator.axc` **(new)** | Shell. Glyph table, `key_rect`, drawing of display/history/keypad, touch dispatch, and marshalling of the engine's state record to and from reserved words of the native buffer (the pattern of the buffer-word map comment at the top of `ui/apps/quantum/quantum.axc`). Calls the engine; owns drawing and touch only. It is added to the build with `--source-prefix`, like `ui/apps/quantum/qsim.axc` is for Quantum. |
| `ui/apps/calculator/engine_test.axc` **(new)** | `axiom-test` program (`axiom.test`, `compiler/modules/axiom/test.axc`) checking the engine through its public functions. |
| `ui/apps/calculator/check_app.py` **(new)** | Unicorn host run of the emitted ARM64, in the shape of `ui/apps/quantum/check_app.py`: drives `ui_init`/`ui_touch`/`ui_frame` and checks the exact results the screen shows, saving screenshots. |
| `ui/apps/calculator/check_emulator.py` **(new)** | Hosted adb check on an Android emulator, in the shape of `ui/apps/quantum/check_emulator.py`: finds the 180x320 frame on screen, taps the real buttons, reads the display pixels back and checks the exact strings. |
| `ui/apps/calculator/README.md` **(new)** | What the app is, exact build command, install notes for the owner. |
| `.github/workflows/calculator-app.yml` **(new)** | CI and preview publishing, modelled line for line on `.github/workflows/quantum-app.yml`. |

Why the direct path and not the UI-platform path: the two existing routes are (a) the direct
ARM64 path - `core/native/android/direct.py` compiles the AXIOM source to
`libaxiom_native.so`, `ui/platforms/android-native/package.sh` wraps it in an APK and
`ui/platforms/android-native/audit.py` fails closed on any dex/class/java in the package - used
by `ui/apps/quantum` and `.github/workflows/quantum-app.yml`; and (b) the platform/UI path -
`ui/examples/counter.axc` describes a screen as a JSON UI tree built with `ui_text` /
`ui_button` / `ui_column`, routed through `ui/protocol.py` and `ui/renderer`, exercised by
`.github/workflows/ui-android-counter.yml` (with the Gradle host project in `android/` built by
`.github/workflows/android-app.yml`). The calculator takes route (a) because it needs a custom
keypad grid, a custom display and per-tap exact evaluation at frame rate, and because route (a)
publishes a directly installable APK with no Java or dexer in the chain. Route (b) stays the
right choice for form-like screens; nothing in this plan changes it.

### Engine API sketch (names and contracts, not code)

- `rat(num, den)` -> state/code: canonicalize; `0` denominator -> `div_zero`.
- `gcd(a, b)` on non-negatives.
- `add(a, b)`, `sub(a, b)`, `mul(a, b)`, `div(a, b)` -> `{num, den}` or `too_large` / `div_zero`.
- `enter(state, token)` -> new state (digits, `.`, operators, `(`, `)`, unary `-` at operand
  position); `del(state)`, `clear(state)`.
- `evaluate(state)` -> `{num, den, code}` using two precedence levels and a parenthesis stack
  over the token list; `bad_expression` on leftover operators, unbalanced parentheses or an
  empty operand.
- `decimal(state, digits)` -> digit text by exact long division; `fraction(state)` -> `p/q` text.
- `toggle(state)` -> which form is on the large line.

The engine follows the field shape of the pinned `axiom.fractions` module
(`compiler/modules/axiom/fractions.axc`, tested by `compiler/tests/axiom/fractions_test.axc`)
without pinning it: the direct path compiles plain source-prefixed files, not pinned modules, so
`engine.axc` keeps the same `{num, den}` convention and can move onto `axiom.fractions` later if
the direct path gains module support. That move is not part of O-0006 v1.

## 6. AXIOM / EXONOMS strengths the app shows

- **Checked exactness**: every result is a rational in lowest terms; `0.1 + 0.2 = 3/10`,
  `(1/3) * 3 = 1`, `1/3` is shown as `1/3` and `0.333333333333...`. No floating point exists in
  the app or in its tests.
- **Native ARM64 only, no interpreted fallback** (`core/native/NATIVE_ONLY.md`): the engine and
  the UI are one AXIOM source compiled straight to machine code by `core/native/android/direct.py`;
  the APK contains no dex, class or C (enforced by `ui/platforms/android-native/audit.py`).
- **Checked failures, not silent wraps**: overflow, division by zero and malformed input are
  reported as defined error codes.
- **Tests are AXIOM programs**: the arithmetic is verified by an `axiom-test` program
  (`docs/TESTING.md`), the same language as the app, with no new Python test code (AGENTS.md
  rule 7). Python appears only as orchestration: the emulator/Unicorn drivers and CI, which hold
  no arithmetic of their own - expected strings in the emulator script are literal data, not a
  second implementation.
- **Small and honest**: one 180x320 screen, one engine file, a documented feature cut.

## 7. Verification plan

Every item that implements part of this plan states which of these it ran; nothing is claimed
unexecuted.

1. **Checker (`axcheck`)**: the shared checker accepts the engine and the tests before native
   lowering (running `tools/test/build/axcheck ui/apps/calculator/engine.axc` **(new)**).
2. **Engine tests (`axiom-test`)**: `tools/test/build/axiom-test` on
   `ui/apps/calculator/engine_test.axc` **(new)**, covering at least: `+ - * /` on integers,
   negatives and fractions; canonical form and sign normalization; `0.1 + 0.2 = 3/10`;
   `(1/3) * 3 = 1`; `1/3 + 1/3 + 1/3 = 1`; `2+3*4 = 14` and `(2+3)*4 = 20`; unary minus and `-`
   after `(`; division by zero -> `div_zero`; unbalanced parentheses and trailing operator ->
   `bad_expression`; a product just below the 63-bit limit and one that must report
   `too_large`; decimal formatting of terminating (`1/8` -> `0.125`) and non-terminating
   (`1/3` -> 12 digits + `...`); `del`/`clear`/`toggle` transitions. Tests avoid failure arms
   and `Ch` literals, as `axs` requires (`docs/AI_GUIDE.md` section 9, `docs/TESTING.md`).
3. **Boundary check**: `ui/apps/calculator/engine.axc` **(new)** contains no `native_`, `ui_` or
   `device_` reference, and `ui/apps/calculator/calculator.axc` **(new)** contains no rational
   canonicalization or operator precedence logic.
4. **Compile check (native ARM64)**: the same command shape as the Quantum build documented in
   `ui/apps/quantum/README.md` and run by `.github/workflows/quantum-app.yml`, with the
   calculator's sources, package and label **(new build)**:
   `python3 core/native/android/direct.py --engine ui/apps/calculator/calculator.axc --source-prefix ui/apps/calculator/engine.axc --buffer-words 18432 --frame 180x320 --fps-cap 60 -o build/libaxiom_native.so --manifest build/AndroidManifest.xml --package nl.perry3d.axiom.calculator --label "AXIOM Calculator" --debuggable`
5. **Host ARM64 run (Unicorn)**: `python3 ui/apps/calculator/check_app.py calculator-unicorn`
   **(new)**, in the shape of `python3 ui/apps/quantum/check_app.py quantum-unicorn` from
   `.github/workflows/quantum-app.yml`, taps keys through the emitted ARM64 and checks the exact
   result the screen shows.
6. **Emulator check**: boot the hosted Android emulator with ARM64 translation exactly as
   `.github/workflows/quantum-app.yml` does (system image `system-images;android-30;google_apis;x86_64`,
   `-gpu software -accel on`), then
   `adb install --abi arm64-v8a axiom-calculator.apk`,
   `timeout 60 adb shell am start -W -n nl.perry3d.axiom.calculator/android.app.NativeActivity`,
   and `timeout 500 python3 ui/apps/calculator/check_emulator.py` **(new)**, modelled on
   `ui/apps/quantum/check_emulator.py` (its `PKG`, `shot`, `tap` and `geo` helpers). It taps
   `1 / 3 =`, `0 . 1 + 0 . 2 =`, `( 1 / 3 + 1 / 3 ) * 3 =`, `1 / 0 =`, `DEL` and `AC`, reads
   the frame pixels back and checks the displayed fraction and decimal lines and the error
   line; then check `adb logcat -d` for no `AXIOM native fault`, as the Quantum workflow does.
7. **Package audit**: `ui/platforms/android-native/package.sh build/libaxiom_native.so axiom-calculator.apk ci.jks build/AndroidManifest.xml`
   **(new build)**, then `python3 ui/platforms/android-native/audit.py axiom-calculator.apk`
   (fails on any dex/class/java) and `sha256sum axiom-calculator.apk`.
8. **No regression**: `.github/workflows/quantum-app.yml` and `.github/workflows/axiom-test.yml`
   stay green; the calculator adds files and one new workflow and edits no shared engine.

## 8. How the finished APK reaches Perry

Same mechanism as Quantum (`.github/workflows/quantum-app.yml`), a separate prerelease:

- `.github/workflows/calculator-app.yml` **(new)** runs the checks above on the pull request
  and, on `workflow_dispatch` or a same-repository pull request, publishes a prerelease tagged
  `axiom-calculator-preview` with assets `AXIOM-Calculator.apk`, `SHA256SUMS.txt`, the emulator
  screenshots and `NOTES.md` (built from the commit sha and run id, like the Quantum notes,
  using `gh release create ... --prerelease`).
- Perry downloads `AXIOM-Calculator.apk` and `SHA256SUMS.txt` from the prerelease page, runs
  `sha256sum -c SHA256SUMS.txt`, and installs the APK on an Android 9+ ARM64 phone.
- **Uninstall before install**: each CI build signs with a throw-away key, so an older
  "AXIOM Calculator" must be uninstalled before installing a newer build (the same note is in
  the Quantum release notes). `NOTES.md` states it on every release.
- With adb available, `adb install --abi arm64-v8a AXIOM-Calculator.apk` works too; the app is
  self-contained (no network, no extra permissions beyond the native activity).

## 9. Open questions

None blocking. Deferred by decision: persistence of history across restarts (quantum persists
its circuit with `device_file_write`/`device_file_read`; the calculator can copy that pattern in
a later item), `sqrt` and other functions, and a landscape or larger-text mode. The separate
item W-0283 turns this plan into ordered, session-sized implementation tasks.
