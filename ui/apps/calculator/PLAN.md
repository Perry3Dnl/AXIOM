# AXIOM Calculator (Android) - plan and design for objective O-0006

Objective O-0006: *Develop a complete, usable Android calculator application using the native
EXONOMS ecosystem. The application should demonstrate the strengths of EXONOMS as a programming
platform. The company is free to determine its features, design, architecture and
implementation. Deliver a verified, installable application that I can use on my phone.*

This plan fixes the features, the numeric and screen design, the module architecture, the
verification method and the route by which the installable APK reaches the owner. The
session-sized follow-up tasks are in `ui/apps/calculator/TASKS.md` (verified as W-0283) and are
summarised at the end; that file is the authoritative source for their acceptance conditions.

This plan is the reconciliation (W-0722) of that verified plan with the earlier plan written for
W-0280 (C-1218) on a base without this file: every C-1218 decision is carried in below or
explicitly resolved in section 10, and where the two differ the decisions in `TASKS.md`
(verified as W-0283) govern. Status: design decision record only; no implementation code here.
Existing repository paths cited below are checked against this commit; files created by the plan
are T1-T5 deliverables and do not exist yet.

## 1. What the application does (features)

The first delivered app is an ordinary four-function phone calculator that is exact by
construction: it never uses floating point anywhere.

In scope for the first delivery:

1. **Exact arithmetic on decimal numbers.** Entry of integers and decimal numbers (for example
   `0.1`, `12.50`), with `+`, `-`, `*`, `/`, unary minus and parentheses. Standard precedence
   (`*` and `/` before `+` and `-`), left associativity, equals evaluates the whole expression.
2. **Exact results.** Every value is an exact rational number, so `0.1 + 0.2` displays exactly
   `0.3` and `1 / 3` displays its documented exact form (the reduced fraction `1/3`), never a
   rounded binary-float approximation such as `0.30000000000000004`.
3. **Honest failures instead of wrong answers.** Division by zero, arithmetic overflow beyond
   the documented integer limit (signed 63-bit `I`, `docs/TESTING.md`), malformed input, and a result
   whose exact text is too wide for the display each produce a named, visible state (`divide by zero`, `overflow`, `invalid
   expression`, `result too long`). Nothing wraps silently, nothing shows `NaN` or `Infinity`, and
   `C` always returns to the empty entry state.
4. **Usable touch keypad.** A portrait keypad on the phone screen with digits `0`-`9`, `.`, the
   four operators, `(`, `)`, clear (`C`), backspace and `=`, plus an expression line showing what
   was typed and a result line showing the exact value or the named failure. Taps give visible
   feedback; the layout is sized for a fingertip, not a mouse.
5. **A complete cycle the owner can install and use on his phone**: installable ARM64 APK, built
   by AXIOM CI after a merge, published as a GitHub prerelease asset with a checksum, and a
   documented download link (section 8).

Deliberately **not** in the first delivery (kept out to keep each task one session and the
verification honest):

- percent key, memory keys (M+/MR), calculation history list, scientific functions
  (roots, trigonometry, logarithms), degree/radian modes, thousands separators, themes;
- persistent history across app restarts, landscape layout, tablets or foldables;
- internationalisation beyond the English failure words above.

These are candidates for later objectives if the owner wants them; the engine and parser modules
are UI-independent so a later front end can reuse them.

## 2. Why this demonstrates EXONOMS strengths

- **Exact mathematics as the default.** The calculator's value type is a reduced signed
  rational (or a documented exact integer scaling) held in signed 63-bit AXIOM integers (`I`,
  `docs/TESTING.md`) with explicit magnitude limits, not a hardware float. Exactness is the product feature, the same idea as
  `core/exact/root2.axc` and `ui/apps/quantum/qsim.axc`.
- **Checked contracts and named failures.** The engine and parser export complete checked
  signatures (`docs/FUNCTION_CONTRACTS.md`): every input has a declared result or named failure.
  Zero divisor, overflow and malformed text are values, not crashes or silent wraparound.
- **Native ARM64 execution from AXIOM, with no runtime or interpreter.** The UI is a scalar
  AXIOM program compiled directly to ARM64 by AXIOM's own compiler and native engine
  (`core/native/android/direct.py`, the same direct-native path as the quantum demo) and
  packaged by `ui/platforms/android-native/package.sh` without Gradle, Java sources or a dexer.
  `ui/platforms/android-native/audit.py` verifies the APK contains no DEX or foreign code.
- **A clean shared core.** Arithmetic lives in a pure module with no UI, platform, file or
  network effects; the parser and formatter are pure too. Only the small UI file knows about
  drawing and touch. Any front end - or another EXONOMS project such as the units work in O-0009
  - can reuse the engine.
- **Tests written in AXIOM.** The engine and parser are checked by `axiom.test` programs run
  natively by `axiom-test` (`docs/TESTING.md`), not by a second implementation in another
  language.

## 3. Numeric design (engine)

- **Value representation.** A reduced rational record `{num: I, den: I}`: signed numerator `num`
  and positive denominator `den`, both signed 63-bit AXIOM integers (`I`, the scalar width both
  `core/native/android/direct.py` and `axs` compile; `docs/TESTING.md`), reduced to lowest terms
  after every operation (`den > 0`, `gcd(|num|, den) = 1`, `0` stored as `0/1`). The header of
  `engine.axc` documents the exact limits chosen by the implementer (a magnitude cap such as
  10^12 on `num` and `den` keeps every intermediate product inside the 63-bit range).
- **`gcd` only on non-negative values.** Euclid built from `/` and `%` on non-negatives: the
  android-native scalar profile rejects negative division at runtime
  (`ui/platforms/android-native/README.md`), so signs are reduced to a flag before dividing and
  restored afterwards. This is a plan-level constraint on the engine, tested.
- **No global engine state.** Functions take a state record and return a new record; the UI
  layer keeps the state between frames in native buffer words, as `ui/apps/quantum/quantum.axc`
  does.
- **Overflow is pre-checked, not trapped.** Because AXIOM's checked arithmetic faults on overflow,
  every operation bounds its operands before combining them (for example multiply only when
  `|a| <= LIMIT // |b|`, add over a common denominator only when the reduced result is known to
  fit) and otherwise returns the named failure `overflow`. A calculator must never crash or wrap.
- **Operations.** Construct from integer and decimal text (decimal means `n * 10^-k`, reduced
  exactly: `0.125` is `125/1000` and reduces to `1/8`), add, subtract, multiply, divide, negate,
  compare/equality, and format to display text.
  Division by an exact zero returns the named failure `zero divisor`.
- **Formatting rule (documented, exact, no rounding).**
  - an integer result prints without a decimal point (`42`, `-7`);
  - a rational whose reduced denominator has only factors 2 and 5 prints as an exact terminating
    decimal with trailing zeros removed (`3/10` prints `0.3`, `1/4` prints `0.25`), provided the
    exact text fits the documented display width;
  - any other rational prints as the reduced fraction `n/d` (`1/3`, `-22/7`);
  - if the exact text still exceeds the documented width, formatting returns the named failure
    `too long` rather than a rounded number; the screen shows `result too long` and keeps the
    typed expression so the user can edit it.
  - If a later item adds C-1218's second display form, the decimal expansion is computed by
    exact integer long division on the canonical rational (multiply the remainder by 10, emit one
    digit per step); the first delivery prints the forms above (T2).
- **No floating point** appears anywhere in the engine, parser or UI.

## 4. Expression design (parser, evaluator, formatter)

- **Input text** is the display string: digits, at most one decimal point per number, `+ - * /`,
  `(`, `)`, unary minus and spaces. Length is capped (for example 40 characters) and parenthesis
  depth is capped (for example 8); exceeding a cap is the named failure `too long`, not a stack
  overflow.
- **Standard precedence** (`*`, `/` before `+`, `-`), left associativity, unary minus binding
  tighter than binary operators (`-2 * 3` is `-6`, `2 * -3` is accepted).
- **Structure without unbounded recursion.** Tokenising is a fold over the input characters into
  a token buffer; parsing is a shunting-yard fold over the tokens into an operand/operator stack
  (or an equivalent iterative scheme) producing a postfix token list; evaluation is a fold over
  the postfix list calling only the engine's checked operations. This matches AXIOM's
  fold-oriented style and cannot recurse without bound on hostile input.
- **Failures** are named values: `invalid expression` (bad character, misplaced operator,
  unmatched parenthesis, empty expression, bare `.`), `too long` (input, depth or formatted result
  exceeds the documented limit), plus the engine's `zero divisor` and `overflow`. A failure stops
  evaluation and is displayed verbatim; `C` clears it.

## 5. Screen and interaction design

- **Direct-native scalar UI** in `ui/apps/calculator/calculator.axc`, built with
  `core/native/android/direct.py` at a logical frame of `180x320`, `--fps-cap 60`, with a native
  buffer sized in its header (the quantum app uses 18432 words at the same frame size; the
  calculator needs no quantum state, so its buffer can be smaller, documented in the file header).
  Drawing and touch use the same native calls as `ui/apps/quantum/quantum.axc` and
  `ui/platforms/android-native/lab.axc`: `ui_init`, `ui_frame`/`native_fill` style drawing and
  `ui_touch` polling, on a 180x320 logical frame with a dark palette following the values used in
  the quantum app (`axiom.theme` dark palette). Text uses the glyph mask table and
  `draw_glyph`/`pen`/`ch` pattern copied in the same shape as `ui/apps/quantum/quantum.axc`
  (characters that would cross the right edge are skipped, because a fill outside the frame is a
  fault).
- **Reference geometry carried from C-1218.** The same 180x320 frame, `--buffer-words 18432` and
  `--fps-cap 60` as the quantum app; a 5x8 glyph cell plus one pixel of spacing (30 characters
  per line), display area y = 0..71 and keypad y = 76..319 in 4 columns x 5 rows of 45x48 cells
  with 41x44 key faces inset by 2 px; the palette is the dark mode of `ui/axui/theme.py`
  (background, panel, ink, muted, accent, on_accent, danger). T3 keeps one geometry function
  `key_rect(k)` as the single source of truth for drawing and hit testing and fixes the final
  coordinates; the layout below governs the keys.
- **Layout (180x320, portrait).**
  - Top strip: small title `AXIOM Calculator` and state word (`exact`, or the failure name).
  - Expression line: right-aligned entry text, latest typing visible; long expressions scroll or
    clip from the left at the documented limit.
  - Result line: larger/bolder right-aligned exact result or named failure.
  - Keypad: 5 rows x 4 columns of rectangular keys with a 2-4 px gap, sized around 42 x 34
    logical px with the bottom row reaching the bottom safe area:
    `C  (  )  /` / `7 8 9 *` / `4 5 6 -` / `1 2 3 +` / `0 . <- =`.
  - Hit testing: touch coordinates are mapped to the key rectangle containing the point; touches
    outside all keys are ignored; the key under the last touch is drawn highlighted for a few
    frames so feedback is visible.
- **Editing rules.** Digits and `.` append to the current number only when the expression is empty
  or the previous character is an operator or `(`; a second `.` in one number is ignored (not a
  failure) or rejected consistently, as documented and tested; operators append; backspace removes
  the last character; `C` clears the expression and any failure; `=` evaluates and replaces the
  expression/result pair with the result ready for further operations (the previous result becomes
  the new expression entry); any key after a failure other than `C` and backspace recovers as
  documented and tested in T3.
- **Accessibility of size.** Key rectangles and fonts are chosen so the digits are readable on a
  phone without zooming; T4's emulator screenshots are the visual evidence.

## 6. Module architecture

```
ui/apps/calculator/
  PLAN.md          this plan
  TASKS.md         the verified split into session-sized tasks (W-0283)
  README.md        owner-facing: what it computes, how exactness works, how to install (T5)
  engine.axc       PURE exact rational arithmetic, checked exported contracts, named failures (T1)
  engine_test.axc  axiom.test checks for every operation and failure path (T1)
  expr.axc         PURE tokenizer, precedence parser, evaluator and formatter on engine.axc (T2)
  expr_test.axc    axiom.test checks for precedence, parens, unary minus, failures (T2)
  calculator.axc   direct-native scalar UI: input state, drawing, touch; calls expr.axc/engine.axc,
                   contains no arithmetic of its own (T3)
.github/workflows/calculator-app.yml   CI: checks, direct.py compile, package+audit, emulator taps,
                                       prerelease publish (T4/T5)
```

Rules the module boundaries enforce:

- `engine.axc` and `expr.axc` call no `native_*`, `device_*`, file, network or platform function
  and are compiled only by `axcheck`/`axiom-test`; they can be imported by any front end.
- `calculator.axc` owns all drawing and touch and duplicates none of the arithmetic or parsing;
  its state is the expression byte buffer, the result/failure state and the last-touched key.
- **Architecture choice.** The direct-native path (`core/native/android/direct.py` +
  `ui/platforms/android-native/package.sh`, as used by `ui/apps/quantum/`) is chosen over the
  Gradle `ui/` platform path (`ui/examples/counter.axc`, `.github/workflows/ui-android-counter.yml`,
  `.github/workflows/android-app.yml`): it produces a small ARM64 APK with no Java, dexer or
  Gradle dependency, has `audit.py` to prove no foreign code is present, already compiles and
  runs AXIOM's native engine on ARM64, and already publishes a prerelease APK. The Gradle UI
  platform stays the reference/fallback for widget-based apps; the calculator's pure modules
  would be reusable from it unchanged.
- **Package identity.** `nl.perry3d.axiom.calculator`, label `AXIOM Calculator`, APK file
  `axiom-calculator.apk`, manifest written by `direct.py --manifest` (with `--debuggable` for the
  emulator check, as the quantum workflow does).
- **Engine interface sketch (carried from C-1218; exact names and contracts fixed by T1/T2).**
  `rat(num, den)` canonicalizes (zero denominator -> `zero divisor`), `gcd(a, b)` runs on
  non-negatives, `add`/`sub`/`mul`/`div` return `{num, den}` or `overflow`/`zero divisor`,
  `enter(state, token)`/`del(state)`/`clear(state)`/`evaluate(state)` fold the UI state through
  the tokenizer/parser, and `format(value)` returns the display text or `too long`. C-1218's
  `toggle(state)` between fraction and decimal forms is deferred with the second display form
  (section 10). The engine is independent of `compiler/modules/axiom/fractions.axc`, whose
  `{num, den}` convention it matches, and stays inside what `direct.py` and `axs` compile.
- **Two-module layout of C-1218 superseded.** C-1218 put arithmetic, parsing and formatting in
  one `engine.axc` plus `calculator.axc`; this plan's verified split adds `expr.axc` (T2) so the
  parser and formatter are independently testable and reusable. C-1218's proposed new Python
  drivers `check_app.py` and `check_emulator.py` are not added as new foreign-language test code
  (AGENTS.md rules 0 and 7); verification reuses existing tooling, with a blocker recorded if a
  tap check cannot be done without new foreign code (T3).

## 7. How it is verified

Verification is layered so each failure is caught by the cheapest check that can catch it, and
the final real-phone check is the owner's.

1. **Static checks (every commit).** `axcheck` on `engine.axc`, `expr.axc`, `calculator.axc`
   (worker containers: `/work/tools/bin/axcheck <path>` run from the repository root; CI:
   `tools/test/build/axcheck`). Exported contracts are complete and checked; the checker refuses
   floating point and undeclared effects.
2. **AXIOM unit tests (every commit).** `axiom-test` runs the `axiom.test` programs natively:
   `tools/test/build/axiom-test ui/apps/calculator/engine_test.axc` and
   `tools/test/build/axiom-test ui/apps/calculator/expr_test.axc` (workers use
   `/work/tools/bin/axiom-test --timeout=180 <path>` from the repository root). Required result:
   all checks passed, zero failures. The tests cover exact integer and fractional arithmetic,
   negatives, `0.1 + 0.2 = 0.3`, `1/3` formatting, every named failure (zero divisor, overflow,
   malformed text, too long) and precedence/parentheses/unary-minus cases.
3. **UI input model tested in AXIOM.** Any part of input editing that can be expressed against
   pure functions (key press transition: state + key -> new state) is tested by an `axiom.test`
   program, so the tap model is verified without a device.
4. **Direct build and package (CI).** The workflow follows `.github/workflows/quantum-app.yml`
   step for step, with the calculator's paths and package:
   `python3 core/native/android/direct.py --engine ui/apps/calculator/calculator.axc
   --source-prefix ui/apps/calculator/engine.axc --source-prefix ui/apps/calculator/expr.axc
   --buffer-words <N> --frame 180x320 --fps-cap 60 -o build/libaxiom_native.so
   --manifest build/AndroidManifest.xml --package nl.perry3d.axiom.calculator
   --label "AXIOM Calculator" --debuggable`, then a `keytool` throw-away key,
   `ui/platforms/android-native/package.sh build/libaxiom_native.so axiom-calculator.apk ci.jks
   build/AndroidManifest.xml`, and `python3 ui/platforms/android-native/audit.py
   axiom-calculator.apk` (must pass: no DEX, no foreign code). The exact command recorded in the
   workflow and in T4's evidence is authoritative.
5. **Emulator tap-through (CI, same Android 30 x86_64 image with ARM64 translation as the
   quantum workflow).** Boot the hosted emulator, `adb install axiom-calculator.apk`, launch
   `nl.perry3d.axiom.calculator`, tap a known sequence through the fixed keypad (for example
   `1`, `2`, `+`, `3`, `4`, `*`, `2`, `=`) using the layout's coordinates, take screenshots
   (`adb exec-out screencap -p`) and read `adb logcat` for the AXIOM fault marker
   (`AXIOM native fault`). Pass requires: the app launches, the tap sequence `12+34*2=` shows
   `80` (and a second documented sequence shows `0.3` for `0.1 + 0.2`), no fault marker appears
   in logcat, and the screenshots are uploaded as artifacts. A failed launch, tap or check fails
   the job and uploads the APK, emulator log and screenshots. Tooling constraint: reuse the existing
   AXIOM/Unicorn or emulator tooling and keep checks in AXIOM tests or declarative workflow steps;
   do not add new Python or other foreign-language test code without owner approval
   (`AGENTS.md` rules 0 and 7). If the UI cannot be driven within that boundary, T4 records the
   gap as a blocker instead of adding foreign test code.
6. **Owner's real-phone check (final).** Perry installs the published prerelease APK (section 8)
   on his phone, tries a few calculations including `0.1 + 0.2` and `1 / 3`, and reports the
   result on O-0006. The objective closes only after this check and the APK evidence are recorded.

## 8. How the installable APK reaches the owner

**Today (repository fact).** APKs reach Perry as GitHub prerelease assets built by AXIOM CI after
a merge; `.github/workflows/quantum-app.yml` is the working example: after the emulator job
passes, it replaces the prerelease tagged `axiom-quantum-preview` with the APK and a
`SHA256SUMS.txt`. There is no download on the company dashboard yet (O-0007 covers that); the
calculator does not wait for it.

**For the calculator (T5).** Add a publish job to `.github/workflows/calculator-app.yml`,
gated on the emulator job succeeding, that:

1. creates or updates the GitHub prerelease tag `axiom-calculator-preview`;
2. attaches the assets `AXIOM-Calculator.apk` and `SHA256SUMS.txt` (and the emulator screenshots
   as PNGs), keeping the asset names stable across builds so one link always points at the latest
   verified build;
3. writes release notes naming the merged commit, the workflow run, the requirement
   (Android 9+ / API 28+, ARM64 phone), that the preview is signed with a throw-away CI key so an
   older preview must be uninstalled before installing a newer one, and what it computes
   (`0.1 + 0.2 = 0.3` exactly, `1/3` as a fraction).

**Owner's steps (recorded in `ui/apps/calculator/README.md` and in the T5 result).**

1. Open `https://github.com/Perry3Dnl/AXIOM/releases/tag/axiom-calculator-preview`.
2. Download `AXIOM-Calculator.apk` and `SHA256SUMS.txt`.
3. Run `sha256sum -c SHA256SUMS.txt` in the download folder; it must print
   `AXIOM-Calculator.apk: OK`.
4. On the phone, uninstall any earlier AXIOM Calculator preview, open the APK, allow install from
   this source when Android asks, and install.
5. Try `0.1 + 0.2` (expect `0.3`), `1 / 3` (expect `1/3`), `1 / 0` (expect `divide by zero`), and
   report on O-0006 whether it installs and calculates on the phone.

If the owner's device is not ARM64 or the install fails, the failure is recorded on O-0006 as new
work rather than hidden in a checkpoint.

## 9. Follow-up tasks (session-sized, from `ui/apps/calculator/TASKS.md`)

Each row is one `exco item --objective=O-0006`; its acceptance conditions are copied verbatim
from `ui/apps/calculator/TASKS.md` (verified as W-0283), which also fixes the interface between
the modules.

| Order | Task | Depends on | Rough cost | Outcome |
| --- | --- | --- | --- | --- |
| T1 | Write the shared pure AXIOM calculator arithmetic engine (`engine.axc`, `engine_test.axc`) | none | 180 | Exact rational engine with checked contracts, named failures; `axiom-test` all pass |
| T2 | Write the shared AXIOM expression tokenizer, parser, evaluator and formatter (`expr.axc`, `expr_test.axc`) | T1 | 220 | Precedence, parentheses, unary minus, formatting and failures; `axiom-test` all pass |
| T3 | Calculator UI app on the shared engine (`calculator.axc`) | T1, T2 | 240 | Direct-native 180x320 UI compiles; keypad edit model tested; calls engine/parser only |
| T4 | Android packaging and emulator tap-through check (`.github/workflows/calculator-app.yml`) | T3 | 180 | ARM64 APK builds, `audit.py` passes, emulator taps `12+34*2=` show `80`, no native fault |
| T5 | Publish the APK prerelease and give the owner the download path and checksum | T4 | 120 | `axiom-calculator-preview` prerelease with APK + `SHA256SUMS.txt`; owner steps recorded |

Total rough cost: 940 budget units, every task well under the 1000-unit item cap and intended to
fit one worker session. T1 and T2 are pure modules and can be implemented and verified by
`axiom-test` alone; T3, T4 and T5 each need the previous module in place. The interface each task
must keep is stated in `TASKS.md` (engine function names, parser entry point, UI state layout,
build command, prerelease asset names).

### Acceptance conditions of each task

The full, verbatim acceptance conditions are in `ui/apps/calculator/TASKS.md` (the authoritative
record for these items). In summary, every task carries the language rule as its last condition
(no new Python or other foreign-language implementation or test code, `AGENTS.md` rule 0), and:

- **T1 engine:** `engine.axc` exists, passes `axcheck`, has complete checked contracts, no
  UI/platform/foreign calls and no floating point, with representation and overflow limits
  documented in its header; operations cover add, subtract, multiply, divide, negate, compare and
  format with named zero-divisor and overflow failures; `engine_test.axc` is an `axiom.test`
  program covering integer/fractional results, negatives, decimal formatting/round limits and
  both named failures, and `axiom-test ui/apps/calculator/engine_test.axc` reports all checks
  passed with zero failures.
- **T2 parser/evaluator/formatter:** `expr.axc` exists, passes `axcheck`, is pure and exports the
  parse/evaluate/format entry points delegating all arithmetic to `engine.axc`; the grammar covers
  precedence, left associativity, unary minus, parentheses, decimal literals and whitespace with
  named failures for malformed input, unmatched parentheses, trailing operators and zero division;
  `expr_test.axc` checks `1+2*3=7`, `(1+2)*3=9`, `10-3-2=5`, `8/2/2=2`, `-3+5=2`, `0.1+0.2`,
  division by zero, unmatched parentheses, trailing operator and an overlong input, and
  `axiom-test ui/apps/calculator/expr_test.axc` reports all checks passed with zero failures.
- **T3 calculator UI:** `calculator.axc` exists, passes `axcheck`, builds with
  `core/native/android/direct.py` to an ARM64 shared library exit 0 with the exact
  frame/buffer/fps flags documented, and calls the shared engine/parser exports instead of
  reimplementing arithmetic; the keypad provides digits 0-9, `.`, `+ - * /`, `=`, `C` and
  backspace with bounded hit boxes, shows expression and result, and shows an explicit error
  that `C` clears on invalid input such as `1/0=`; existing host verification exercises the UI
  code and shows `12+34*2=` yielding `80`, `C` clearing, an error for `1/0=`, and the documented
  exact display for `1/3` (if the existing AXIOM/Unicorn tooling cannot tap the UI without new
  foreign-language test code, that gap is recorded as a blocker); rendered 180x320 frames show a
  clear background, legible key labels and no drawing past the frame edge.
- **T4 packaging and emulator:** the ARM64 APK builds through `direct.py` + `package.sh`,
  `audit.py` passes with no DEX or foreign code, and the CI emulator job installs the APK,
  launches `nl.perry3d.axiom.calculator`, taps `12+34*2=` to show `80`, sees no `AXIOM native
  fault` in logcat, and uploads the APK, logs and screenshots; a failed tap/launch/screenshot
  check fails the job.
- **T5 prerelease and owner checkout:** a publish job depending on the emulator job replaces the
  `axiom-calculator-preview` prerelease on `Perry3Dnl/AXIOM` with `AXIOM-Calculator.apk`,
  `SHA256SUMS.txt` and the emulator screenshots, with release notes naming the commit and CI run;
  the owner instructions give the download URL, asset names, the checksum command, the Android
  9+ ARM64 requirement and the uninstall-old-preview rule; the published checksum is shown to
  match the uploaded APK, and the owner's phone install-and-use check is recorded on O-0006
  before the objective closes.

## 10. Carry-over reconciliation: W-0280 (C-1218)

This plan is the result of carrying the verified W-0280 change (C-1218) onto current main (item
W-0722). C-1218 was written on a base without `ui/apps/calculator/PLAN.md`, so its addition of
that path conflicted with this plan; every C-1218 decision is accounted for here:

- Kept: design-record-only plan with new files marked new; exact rational record
  `{num: I, den: I}` in canonical lowest terms with `0` as `0/1`; signed 63-bit integer width
  (sections 1-3); `gcd` on non-negatives because android-native rejects negative division at
  runtime; pre-checked overflow and named failures (C-1218's `div_zero`/`too_large`/
  `bad_expression` resolve to `zero divisor`/`overflow`/`invalid expression`); exact decimal
  entry (`0.1` = `1/10`, no floats); the same 4x5 key set (labels resolve to `C` and backspace
  in section 5, T3); the 180x320 frame, `--buffer-words 18432`, `--fps-cap 60`, 5x8 glyph cell,
  30 chars per line, `key_rect(k)` as single source of truth and the `ui/axui/theme.py` dark
  palette (section 5); the engine interface sketch (section 6, exact names fixed by T1/T2); the
  verification facts (axcheck, engine tests including `0.1+0.2=0.3`, `(1/3)*3=1`, precedence,
  unary minus, `1/0`, unbalanced parens, trailing operator, boundary product, formatting,
  boundary check, compile command, emulator taps, package audit, `sha256sum`, no regression on
  `quantum-app.yml`/`axiom-test.yml`); the `axiom-calculator-preview` prerelease assets and the
  uninstall-old-preview rule (section 8, T4/T5); the open questions (none blocking; persistence,
  `sqrt`/functions, landscape/larger text deferred, sections 1 and 9).
- Deferred: the two-form display with exact long-division decimal expansion (12 digits then
  `...`) and its `toggle(state)`; the history tape of the last 3 evaluations. T2 keeps the
  section 3 formatting rule for the first delivery.
- Superseded: the two-file layout (one `engine.axc` plus `calculator.axc`) by this plan's
  verified three-module split adding `expr.axc` (T2); the new Python drivers `check_app.py` and
  `check_emulator.py` by AGENTS.md rules 0 and 7 (reuse existing tooling, record a blocker if a
  tap check cannot be done without new foreign code).
