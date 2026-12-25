# Calculator follow-up tasks (objective O-0006)

This file splits O-0006 ("Develop a complete, usable Android calculator application using the
native EXONOMS ecosystem") into ordered, session-sized worker tasks. It contains no
implementation code. Each task below is meant to become one `exco item --objective=O-0006` with
the stated cost (all well under the 1000-unit item cap) and the stated dependencies; a task starts
only after its dependencies have been verified and merged.

## Repository facts these tasks rely on

- **APIs and verification:** `docs/AI_GUIDE.md` (program shape, checked contracts, effects,
  `axiom.test` checks, native limits). Run the shared checker with `axcheck` and AXIOM tests with
  `axiom-test` from the repository root; the prebuilt tools are `tools/test/build/axcheck` and
  `tools/test/build/axiom-test` (or `/work/tools/bin/` in worker containers).
- **Direct-native app and packaging example:** `ui/apps/quantum/` — a pure AXIOM engine
  (`qsim.axc`) plus a phone UI (`quantum.axc`) built by `python3 core/native/android/direct.py
  ... --source-prefix ... --frame 180x320`, packaged by `ui/platforms/android-native/package.sh`,
  driven and emulator-tested by `.github/workflows/quantum-app.yml`, and published as the
  `axiom-quantum-preview` prerelease with `AXIOM-Quantum.apk` and `SHA256SUMS.txt`. The native
  scalar profile and drawing/touch capabilities (`native_fill`, `native_get/native_set`,
  `native_clear`, `native_ms`, `ui_init`, `ui_frame`, `ui_touch`) are documented in
  `ui/platforms/android-native/README.md` and used in `ui/platforms/android-native/lab.axc`.
- **UI-platform alternative:** `ui/examples/counter.axc` (JSON screen/protocol) with
  `.github/workflows/ui-android-counter.yml`, `ui/tools/build_counter.py` and the Gradle/Android
  project under `ui/platforms/android/`. This path needs Gradle, Java and Android build tools and
  is heavier than the direct-native packaging path.
- **Language rule:** AGENTS.md rule 0 requires all new application/engine/test code to be AXIOM
  (`.axc`). No new Python, Java or other-language implementation or test code may be added;
  declarative CI/workflow configuration and minimal existing build orchestration are allowed.

## Architecture choice

T3 uses the **direct-native UI path** (`ui/apps/quantum/` / `android-native`), because it builds
a small ARM64 APK without Java/dexer and already has an emulator and prerelease pipeline. The
`ui/examples/counter.axc` UI platform is retained as the reference/fallback if a widget-based UI
is later preferred. T1 and T2 are pure AXIOM modules with no UI or platform dependencies so they
can be tested by `axiom-test` alone and reused by any front end.

## Task T1 — Shared exact calculator arithmetic engine

- **Title:** Write the shared pure AXIOM calculator arithmetic engine with AXIOM tests.
- **Intent:** Implement `ui/apps/calculator/engine.axc` as a pure AXIOM module (no UI,
  `direct.py`, platform, file or network effects) with checked exported contracts for an exact
  signed calculator value: construction from integer/decimal text or integers, addition,
  subtraction, multiplication, division, negation, comparison/equality, and formatting back to
  display text. Use an exact representation (for example reduced signed numerator/denominator
  pairs or documented integer scaling) with documented 64-bit limits; never floating point.
  Return explicit named failures for zero divisor, overflow and malformed numeric text instead of
  wrapping or crashing. Add `ui/apps/calculator/engine_test.axc` using `axiom.test` with checks
  for every operation and failure path.
- **Dependencies:** none (first task).
- **Rough cost:** 180 budget units (one worker session; below the 1000-unit item cap).
- **Acceptance conditions:**
  1. `ui/apps/calculator/engine.axc` exists, passes `axcheck`, declares complete checked
     contracts for the exported value and operations, and contains no UI/platform/foreign calls
     and no floating point; the representation and overflow limits are documented in its header.
  2. The exported operations cover exact add, subtract, multiply, divide, negate, compare and
     format, and return explicit checked failures for division by zero and overflow.
  3. `ui/apps/calculator/engine_test.axc` is an `axiom.test` program that checks exact integer
     and fractional results, negative values, decimal formatting/round limits, zero-divisor and
     overflow failures; `axiom-test ui/apps/calculator/engine_test.axc` runs natively and reports
     all checks passed with zero failures.
  4. The change adds no Python or other foreign-language implementation or test code.

## Task T2 — Shared expression parser, evaluator and formatter

- **Title:** Write the shared AXIOM expression tokenizer, parser, evaluator and formatter.
- **Intent:** Implement `ui/apps/calculator/expr.axc` on top of T1's engine. Parse calculator
  display text containing digits, decimal point, `+ - * /`, parentheses, unary minus and spaces;
  evaluate with standard precedence (`*` and `/` before `+` and `-`) and left associativity; and
  format the current value for display. Return explicit named failures for incomplete or
  malformed expressions, unmatched parentheses, trailing operators, input-length limit and
  division by zero, and keep all arithmetic in `engine.axc` (no duplicated arithmetic in the
  parser). Add `ui/apps/calculator/expr_test.axc` using `axiom.test`.
- **Dependencies:** T1.
- **Rough cost:** 220 budget units (one worker session; below the 1000-unit item cap).
- **Acceptance conditions:**
  1. `ui/apps/calculator/expr.axc` exists, passes `axcheck`, is pure AXIOM with no UI/platform
     effects, exports the parse/evaluate/format entry points, and delegates every arithmetic
     operation to `engine.axc`.
  2. The parser implements the stated grammar including precedence, left associativity, unary
     minus, parentheses, decimal literals and whitespace, and returns explicit failures for
     malformed input, unmatched parentheses, trailing operators and zero division.
  3. `ui/apps/calculator/expr_test.axc` checks at least `1+2*3=7`, `(1+2)*3=9`, `10-3-2=5`,
     `8/2/2=2`, `-3+5=2`, an exact decimal sum (`0.1+0.2`), division by zero, unmatched
     parentheses, trailing operator and an overlong input; `axiom-test
     ui/apps/calculator/expr_test.axc` runs natively and reports all checks passed with zero
     failures.
  4. The change adds no Python or other foreign-language implementation or test code.

## Task T3 — Calculator UI app on the shared engine

- **Title:** Build the native ARM64 calculator UI app on the shared engine and parser.
- **Intent:** Implement `ui/apps/calculator/calculator.axc` as a direct-native scalar AXIOM app
  (same pattern as `ui/apps/quantum/quantum.axc` and `ui/platforms/android-native/lab.axc`)
  using a 180x320 logical frame: an expression/result display area and touch keypad for digits
  0-9, decimal point, `+ - * /`, `=`, clear (`C`) and backspace (plus parentheses or sign change
  if space allows). Button hit boxes call the `expr.axc` entry points; the UI file must not
  duplicate arithmetic. Show the evaluated result on `=` and show a readable error state on
  invalid input, cleared by `C`. Keep touch handling bounds-safe on edge/margin taps and repeated
  taps.
- **Dependencies:** T1, T2.
- **Rough cost:** 240 budget units (one worker session; below the 1000-unit item cap).
- **Acceptance conditions:**
  1. `ui/apps/calculator/calculator.axc` exists, passes `axcheck`, builds with
     `python3 core/native/android/direct.py ui/apps/calculator/calculator.axc --source-prefix
     ui/apps/calculator/engine.axc --source-prefix ui/apps/calculator/expr.axc` (documenting the
     exact frame/buffer/fps flags used) to an ARM64 shared library exit 0, and calls the shared
     engine/parser exports rather than reimplementing arithmetic.
  2. The UI provides digits 0-9, `.`, `+`, `-`, `*`, `/`, `=`, `C` and backspace with bounded
     touch hit boxes, shows the current expression and result, and displays an explicit error
     that `C` clears on invalid input such as `1/0=`.
  3. Existing host verification exercises the emitted UI code and shows `12+34*2=` yielding
     `80`, `C` clearing, an error for `1/0=`, and the documented exact display for `1/3`; the
     evidence names the existing command run and its output. If the existing AXIOM/Unicorn
     tooling cannot tap this UI without new foreign-language test code, record that gap as a
     blocker instead of adding Python.
  4. The rendered 180x320 frames show a clear background, legible key labels and no drawing past
     the frame edge, evidenced by the existing render/screenshot output.

## Task T4 — Android packaging and emulator tap-through check

- **Title:** Package the calculator APK with android-native and pass the emulator tap-through check.
- **Intent:** Add the packaging configuration and CI workflow that builds the ARM64 calculator
  APK through the existing `core/native/android/direct.py` + `ui/platforms/android-native/package.sh`
  path (following `ui/apps/quantum/` and `.github/workflows/quantum-app.yml`, including the
  package audit and manifest/activity identity for the calculator). Extend the workflow to boot
  the hosted Android emulator, install the ARM64 APK, launch the calculator and tap an expression
  such as `12+34*2=` using the existing emulator tooling/pattern, then check the screen result
  and that logcat reports no `AXIOM native fault`.
- **Dependencies:** T3.
- **Rough cost:** 180 budget units (one worker session; below the 1000-unit item cap).
- **Acceptance conditions:**
  1. The calculator packaging path exists (manifest/package inputs and a workflow, replacing the
     quantum app identifiers as needed) and builds an installable ARM64 debug APK with
     `android-native/package.sh`; the existing package audit passes with no app DEX/classes or
     added foreign native libraries.
  2. The workflow boots the Android emulator, installs the built APK, launches the calculator
     activity and completes a scripted tap sequence for `12+34*2=` showing `80`, with no
     `AXIOM native fault` in logcat; the green workflow run and artifact links are recorded as
     evidence.
  3. A failed tap/launch/screenshot check causes the job to fail; the workflow uploads the APK,
     emulator logs and screenshots as artifacts for inspection.
  4. The change adds no new Python or other foreign-language implementation beyond reusing the
     existing build/check tools and declarative workflow YAML.

## Task T5 — Publish the APK prerelease and give the owner the download path and checksum

- **Title:** Publish the checked calculator APK to the prerelease asset and record the owner's
  download/checksum/install instructions.
- **Intent:** Add the publish job to the calculator workflow, modeled on the `publish` job in
  `.github/workflows/quantum-app.yml`: after the emulator job succeeds, replace the
  `axiom-calculator-preview` prerelease on `Perry3Dnl/AXIOM` with `AXIOM-Calculator.apk`,
  `SHA256SUMS.txt` and the emulator screenshots, and write release notes with the commit, run
  id, Android 9+ ARM64 requirement and the throw-away preview signing-key warning. Update
  `ui/apps/calculator/README.md` (or the release notes and this file) with the exact download
  page URL, direct APK URL, checksum verification command and the owner's phone install steps.
- **Dependencies:** T4.
- **Rough cost:** 120 budget units (one worker session; below the 1000-unit item cap).
- **Acceptance conditions:**
  1. The calculator workflow has a publish job depending on the emulator job that creates or
     replaces the prerelease tag `axiom-calculator-preview` on `Perry3Dnl/AXIOM` with assets
     `AXIOM-Calculator.apk`, `SHA256SUMS.txt` and the emulator screenshots, and the release notes
     record the source commit and CI run.
  2. The owner-facing instructions state the download path
     `https://github.com/Perry3Dnl/AXIOM/releases/tag/axiom-calculator-preview` with direct asset
     `AXIOM-Calculator.apk` and `SHA256SUMS.txt`, a command such as
     `sha256sum -c SHA256SUMS.txt` (or comparing `sha256sum AXIOM-Calculator.apk` to the
     published SHA-256), the Android 9+ ARM64 requirement, and that the throw-away preview key
     requires uninstalling an older preview before installing a newer APK.
  3. The published `SHA256SUMS.txt` checksum is shown to match the uploaded APK hash in the
     task's evidence, and the owner's phone install-and-use check is recorded on O-0006 before
     the objective is closed (the worker cannot perform the physical-phone check).
  4. The change adds no new Python or other foreign-language implementation.

## Suggested execution order

| Order | Task | Depends on | Cost | Outcome |
|---|---|---|---|---|
| 1 | T1 engine | — | 180 | Pure exact arithmetic module + `engine_test.axc` pass |
| 2 | T2 expression parser | T1 | 220 | Parsed/evaluated expressions + `expr_test.axc` pass |
| 3 | T3 calculator UI | T1, T2 | 240 | Native calculator app calls engine/parser |
| 4 | T4 packaging + emulator | T3 | 180 | ARM64 APK builds and emulator taps show `80` |
| 5 | T5 prerelease + owner checkout | T4 | 120 | Prerelease APK, checksum and download path given to owner |

Total rough cost across all five tasks: 940 budget units, each task independently below the
1000-unit item cap and sized for one worker session.
