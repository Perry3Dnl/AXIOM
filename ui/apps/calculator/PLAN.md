# AXIOM Calculator (Android) - plan and design for objective O-0006

Objective O-0006: *Develop a complete, usable Android calculator application using the native
EXONOMS ecosystem. The application should demonstrate the strengths of EXONOMS as a programming
platform. The company is free to determine its features, design, architecture and
implementation. Deliver a verified, installable application that I can use on my phone.*

This plan fixes the features, the numeric and screen design, the module architecture, the
verification method and the route by which the installable APK reaches the owner. The
session-sized follow-up tasks are in `ui/apps/calculator/TASKS.md` (verified as W-0283) and are
summarised at the end; that file is the authoritative source for their acceptance conditions.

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
   the documented 63-bit value limit, malformed input, and a result whose exact text is too wide
   for the display each produce a named, visible state (`divide by zero`, `overflow`, `invalid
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
  rational (or a documented exact integer scaling) held in signed 63-bit integers with
  explicit magnitude limits, not a hardware float. Exactness is the product feature, the same idea as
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

- **Value representation.** A reduced rational: signed numerator `n` and positive denominator `d`,
  both signed 63-bit integers - the portable AXIOM scalar width: `docs/TESTING.md` line 57 says
  tests use integers within 63 bits and `core/native/self/README.md` line 132 stores a value as
  `2v` (so integers are 63-bit) - reduced to lowest terms after every operation, with `0` stored
  as `0/1`. The `{num, den}` field names match `compiler/modules/axiom/fractions.axc`, whose
  `Fraction` is `{num: I, den: N}` with the denominator held in the non-negative type (its
  checks are in `compiler/tests/axiom/fractions_test.axc`); the engine does not pin that
  module - the direct-native path compiles plain source-prefixed files - and carries
  C-1218's `{num: I, den: I}` record with its own checked contract. The header of `engine.axc`
  documents the exact limits chosen by the implementer (a magnitude cap such as 10^9 on `n` and
  `d` keeps every intermediate product at most 10^18 and every sum over a common denominator at
  most 2*10^18, below 2^62 - 1 = 4611686018427387903).
- **Division stays non-negative.** AXIOM's android-native profile rejects negative division at
  runtime (`ui/platforms/android-native/README.md`), while `axs` `//` and `%` are Euclidean
  (`docs/AI_GUIDE.md` section 4); the same engine runs in both, so `gcd` is Euclid on
  non-negative values only, which both profiles accept (section 10, item 6).
- **Overflow is pre-checked, not trapped.** Because AXIOM's checked arithmetic faults on overflow,
  every operation bounds its operands before combining them (for example multiply only when
  `|a| <= LIMIT // |b|`, add over a common denominator only when the reduced result is known to
  fit) and otherwise returns the named failure `overflow`. A calculator must never crash or wrap.
- **Operations.** Construct from integer and decimal text (decimal means `n * 10^-k`, reduced
  exactly), add, subtract, multiply, divide, negate, compare/equality, and format to display text.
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
  the quantum app: the dark tokens `surface`, `panel`, `ink`, `muted`, `accent`, `on_accent`,
  `danger`, `on_danger`, `track` of `ui/themes/axiom/theme.axt`, named `bg()`, `panel()`,
  `ink()`, `muted()`, `accent()`, `on_accent()`, `danger()`, `track()` in
  `ui/apps/quantum/quantum.axc` (`bg()` reads `surface`; no `background` token exists).
- **Layout (180x320, portrait).**
  - Top strip: small title `AXIOM Calculator` and state word (`exact`, or the failure name).
  - Expression line: right-aligned entry text, latest typing visible; long expressions scroll or
    clip from the left at the documented limit.
  - Result line: larger/bolder right-aligned exact result or named failure.
  - Keypad: 5 rows x 4 columns of rectangular keys with a 2-4 px gap, sized around 42 x 34
    logical px with the bottom row reaching the bottom safe area:
    `C  (  )  /` / `7 8 9 *` / `4 5 6 -` / `1 2 3 +` / `0 . <- =`.
    This is the same 20-key set and the same 5 rows x 4 columns count as C-1218's earlier
    keypad; only the arrangement and the clear/backspace labels differ (section 10).
  - Text uses the 5x8 glyph cell with 1 px spacing of `ui/apps/quantum/quantum.axc`
    (`draw_glyph`, `ch`, which advances 6 px: 30 characters per line at 180 px); a character
    that would cross the right edge is skipped because filling outside the frame is a native
    fault.
  - Hit testing: one pure `key_rect(k)` computes each key's rectangle and is the single source
    of truth for both drawing and hit testing; touch coordinates are mapped to the key
    rectangle containing the point; touches outside all keys are ignored; the key under the
    last touch is drawn highlighted for a few frames so feedback is visible.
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
- `engine.axc` and `expr.axc` use only `I`, records, lists and Text: no `Q` values, no `Ch`
  literals, no failure arms, no platform calls; their state is a plain record passed in and
  returned, while `calculator.axc` keeps its UI state in native buffer words (C-1218's
  constraints, kept).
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

## 10. C-1218 reconciliation (carry-over onto main)

C-1218 wrote an earlier 218-line `ui/apps/calculator/PLAN.md`; main's 322-line plan (W-0280,
tasks in `TASKS.md` W-0283) was written independently for the same path, so applying C-1218's
change produced an add/add conflict on the whole file. The resolution keeps main's newer,
`TASKS.md`-aligned plan as the body and records every C-1218 decision here as **kept**
(carried into the body), **superseded** (main's later decision stands) or **deferred** (out of
the first delivery). C-1218's facts were checked against the repository; two internal
inconsistencies in C-1218 and one wrong token name are corrected below rather than carried.

1. **Exact rational arithmetic and canonical form** (reduced `p/q`, `q > 0`, `gcd(|p|, q) = 1`,
   zero as `0/1`, overflow a named failure): **kept**, sections 1 and 3.
2. **Expression entry** (standard precedence, parentheses, unary minus, left associativity,
   `=` evaluates the whole line): **kept**, sections 1 and 4; `p/q` typed with `/` is the `/`
   operator, not a separate fraction literal.
3. **Two-form display** (exact fraction plus decimal expansion by long division, 12 fractional
   digits then `...` when non-terminating, tapping the result toggles the large line) and
   **history tape** (last 3 expressions, tap to reload): **superseded/deferred**. Main's
   formatting rule (section 3: integer, terminating decimal, otherwise reduced fraction,
   `result too long` when too wide) and main's exclusion of a calculation history list
   (section 1) stand for the first delivery; the 12-digit long-division expansion, the
   fraction/decimal toggle and the history tape are later work.
4. **Editing keys** `AC` (clear all) and `DEL` (delete last symbol): semantics **kept**;
   labels **superseded** by main's `C` and backspace `<-` (section 5, `TASKS.md` T3).
5. **Failures** `div_zero`, `bad_expression`, `too_large`, shown as `Error: ...` with the
   previous result left intact: failure set **kept**, presentation **superseded**. Main shows
   its named failures verbatim (`divide by zero`, `invalid expression`, `overflow`,
   `result too long`; sections 1 and 4); the engine failures are `zero divisor`, `overflow`,
   malformed input and `too long`. `div_zero` maps to `zero divisor`/`divide by zero`,
   `bad_expression` to malformed input/`invalid expression`, `too_large` to `overflow` (and
   main adds `too long`/`result too long` for text width). Leaving the previous result intact
   is not adopted: the failure owns the result line, `C` clears it, and a result-too-long
   failure keeps the typed expression for editing.
6. **Numeric model**: `{num: I, den: I}` signed 63-bit record, `gcd` by Euclid on non-negative
   values only (android-native rejects negative division at runtime,
   `ui/platforms/android-native/README.md`; `axs` `//` and `%` are Euclidean, `docs/AI_GUIDE.md`
   section 4), multiply pre-checked with `|a| <= LIMIT // |b|`, decimal entry exact
   (`0.125 -> 125/1000 -> 1/8`), state record passed in and returned, UI state in native buffer
   words: **kept**, sections 3 and 6. The portable width is signed 63-bit (`docs/TESTING.md`
   line 57: integers within 63 bits; `core/native/self/README.md` line 132: a value is `2v`, so
   63-bit), so main's earlier "64-bit" wording is corrected to 63-bit and its example cap
   changed from 10^12 to 10^9: 10^12 * 10^12 overflows 63 bits, while a cap of 10^9 keeps
   products <= 10^18 and sums <= 2*10^18 below 2^62 - 1 = 4611686018427387903. The `{num, den}`
   field names match `compiler/modules/axiom/fractions.axc`, whose `Fraction` is
   `{num: I, den: N}` with the denominator held in the non-negative type (checks in
   `compiler/tests/axiom/fractions_test.axc`); the engine keeps C-1218's `{num: I, den: I}`
   record as its own checked contract and does not pin that module, because the direct
   path compiles plain source-prefixed files.
7. **Screen and input**: 180x320 logical frame, `--fps-cap 60`, 5x8 glyph cell with 1 px spacing
   (30 characters per line): **kept**, section 5. `--buffer-words 18432` is **superseded**:
   main sizes the buffer in the file header and allows a smaller documented value (section 5);
   18432 is the quantum app's reference at the same frame size.
8. **Display geometry**: C-1218's display area `y = 0..71` has five bands: expression line
   (`y = 4..11`), large result line (`y = 16..29`), other form line (`y = 34..41`), error text
   or last history entry (`y = 48..55`), and the tap target for the result lines (`y = 60..71`).
   That is three value text rows plus an error/history row and a tap-target band, not five
   value lines. **Superseded** by main's layout (section 5: top strip, expression line, result
   line, keypad); with the two-form display, history tape and toggle deferred, the other-form
   row, the history/error row and the tap-target band do not exist, and the failure name is
   shown on the result line and in the state word.
9. **Keypad**: C-1218 has a 4-column x 5-row grid of 20 keys, `( ) DEL AC` / `7 8 9 /` /
   `4 5 6 *` / `1 2 3 -` / `0 . = +`, cells 45x48, faces 41x44 inset 2 px, a 6 px glyph grid.
   Main (section 5, `TASKS.md` T3) has the **same 20-key set** and the **same 5 rows x 4
   columns** in a different arrangement, `C ( ) /` / `7 8 9 *` / `4 5 6 -` / `1 2 3 +` /
   `0 . <- =`, with keys about 42 x 34 px and a 2-4 px gap. Main's arrangement, labels and
   approximate key size **stand**; C-1218's exact cell/face numbers are **superseded** by
   section 5, whose `key_rect(k)` records the real rectangles and whose hit testing matches
   `TASKS.md` T3's bounded touch hit boxes. C-1218's keypad band
   `y = 76..319` is also arithmetically inconsistent with its own 5 rows of 48 px
   (76 + 5*48 = 316, not 319); that number is not carried.
10. **`key_rect(k)` as the single source of truth** for drawing and hit testing: **kept**,
    section 5.
11. **Theme colours**: C-1218 wrote "the dark-mode palette already used in
    `ui/apps/quantum/quantum.axc` (matching `ui/axui/theme.py`): background, panel, ink, muted,
    accent, on_accent, danger". **Kept with correction**: `ui/axui/theme.py` is the theme
    module/tooling, not a palette; the shared theme `ui/themes/axiom/theme.axt` defines the
    dark tokens `surface`, `panel`, `ink`, `muted`, `accent`, `on_accent`, `danger`, `on_danger`,
    `track` (there is no `background` token), and `ui/apps/quantum/quantum.axc` names its
    colour functions `bg()`, `panel()`, `ink()`, `muted()`, `accent()`, `on_accent()`, `danger()`
    and `track()`, where `bg()` reads `surface`. Main section 5's `axiom.theme` dark palette
    statement stands.
12. **Input and events**: `ui_init`, `ui_frame`, `ui_touch` as in `quantum.axc`, no clock reads,
    sensors or files in v1: **kept**, section 5.
13. **Glyph table and drawing pattern** copied from `quantum.axc`; skip characters that would
    cross the right edge because filling outside the frame is a native fault: **kept**, section
    5.
14. **Module architecture**: C-1218 proposed two files (`engine.axc` containing the parser too,
    and `calculator.axc`) plus new `check_app.py` and `check_emulator.py`: **superseded**.
    Main splits engine and parser (`engine.axc`, `expr.axc`, two test programs, `calculator.axc`;
    sections 6 and 9, `TASKS.md` T1-T3). The new Python drivers are not added: `AGENTS.md`
    rules 0 and 7 forbid new Python test code, so T3/T4 reuse the existing AXIOM/Unicorn and
    emulator tooling or record the gap as a blocker (section 7.5). `README.md` and
    `.github/workflows/calculator-app.yml` deliverables are **kept** as planned in section 6's
    file map (neither exists in the tree yet).
15. **Engine API sketch** (`rat`, `gcd`, `add`/`sub`/`mul`/`div`, `enter`/`del`/`clear`,
    `evaluate`, `decimal`, `fraction`, `toggle`; codes `ok`/`div_zero`/`bad_expression`/
    `too_large`): **superseded** by the split and the exported contracts main's `TASKS.md` fixes
    (T1 engine, T2 parser/evaluator/formatter), with the failure names mapped in item 5;
    `decimal` and `toggle` are deferred with the two-form display.
16. **Direct-native path chosen over the Gradle UI platform path**, for the reasons C-1218 gives
    (direct APK without Java/dexer, `audit.py`, existing ARM64 compile and prerelease): **kept**,
    section 6.
17. **Verification plan**: `axcheck`, AXIOM unit tests, boundary check (pure modules call no
    platform and do no arithmetic in the UI), direct compile, host ARM64 run, emulator
    tap-through with screenshots/logcat, package audit and no regressions: **kept**, section 7,
    with these differences: the build prefixes both `engine.axc` and `expr.axc` and uses
    `--buffer-words <N>`; the emulator tap sequence also covers main's `12+34*2=` = `80` and
    `0.1+0.2` = `0.3`, and C-1218's `1/3=`, `(1/3+1/3)*3=`, `1/0=`, `DEL`, `AC` steps can be
    added as extra T4 checks; C-1218's new `check_app.py`/`check_emulator.py` are not added
    (item 14).
18. **Prerelease publishing**: tag `axiom-calculator-preview`, assets `AXIOM-Calculator.apk`,
    `SHA256SUMS.txt`, screenshots and `NOTES.md`, uninstall-old-preview, `adb install`:
    **kept**, section 8; `TASKS.md` T5 fixes the asset list as `AXIOM-Calculator.apk`,
    `SHA256SUMS.txt` and the screenshots, with the notes in the release body, so a separate
    `NOTES.md` asset is not required; `adb install --abi arm64-v8a AXIOM-Calculator.apk` is
    compatible and belongs in `README.md`.
19. **Out of scope for v1** (sqrt, `%`, exponentiation, scientific functions, unit conversion,
    persistence across restarts) and **open questions** (none blocking; persistence through
    `device_file_write`/`device_file_read`, sqrt and landscape/larger text deferred; W-0283
    splits the plan into tasks): **kept**, sections 1 and 9 and `TASKS.md`.
