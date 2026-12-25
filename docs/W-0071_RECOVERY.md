# W-0071 recovery review

**Recommendation: split.** This review does not close W-0071 or mark any
Python migration complete. Leave the parent blocked until both children are
verified, then reopen it for integration against the original 16-file scope.

## What actually blocked the work

The company record says three sessions ended without a result. The supplied
contribution notes give finer detail: C-0236 stopped at inventory after a
truncated read; C-0242 records a transient Cursor CLI failure; C-0249 reached
its request limit while inventory and toolchain setup were incomplete; C-0256
built the native runner/checker/compiler and found that APK auditing was not
an obvious thin port, but reported no replacement. These are checkpoint
observations, not evidence that a port was attempted and rejected by the
compiler, or that the work is impossible. No review patch, patch provenance,
or previous checkpoint patch was supplied. The clean recovery checkout still
tracked all 16 scoped files (1,359 lines); none was deleted by this review.

The repository explains why another inventory-first session is unlikely to
produce a useful migration. The short asset builders emit portable AXM v2
bytecode for the existing Android app and its instrumentation. Their output
cannot be replaced by a native ELF at the same path. The 15-line APK auditor
has nine live invocations across eight workflows and checks archive members,
ARM64 ELF and native ABI markers as well as reporting the library digest. The
Android UI test derives coordinates and expected colors from `ui/axui`; the
GPU and quantum host tests use `tools/unicorn_run.py`, and the screenshot
checks exercise real emulator behavior. These are separate verification
boundaries, not one missing toolchain.

## Two independently verifiable work items

### 1. Port the portable counter and hosted renderer chain (eight files)

| Legacy paths (relative to `ui/`) | Replacement and parity gate |
| --- | --- |
| `protocol.py`, `tests/test_protocol.py` | EXONOMS protocol/session module and native assertions for malformed input, bounds, sequencing, authority, state preservation and valid replay; start here without any generated assets. |
| `tools/build_counter.py`, `tools/build_pixels.py` | Checked EXONOMS asset composition and emission; preserve source guards and the `+7` variants. Verify `counter`, `seven`, `pixels`, `pixels-seven` and `lab` portable assets against the existing runtime and Android consumers. |
| `tools/test_counter.py` | Native replay harness against the real generated counter, using the new protocol oracle. |
| `renderer/test_display.py`, `renderer/test_lab.py`, `renderer/test_raster.py` | Native assertions and driver preserving full RGB and patch-stream comparisons, hit/touch and idle checks, bounded runs and PNG artifacts; preserve the independent raster oracle now shared by display and raster. The sampled Lab regression is useful but explicitly does not establish full parity. |

Use retained legacy assets for early parity tests, not as the final asset
builder. Gate builder removal on checked portable emission for the required
programs (coordinate with W-0072's Android asset need rather than wrap
`axc.py`). Final acceptance: delete only these eight after the replacement
checks pass, migrate both host and packaging calls in `ui-android-counter.yml`
(including unittest discovery) and `ui-software-renderer.yml`, pass existing
Android instrumentation with the replacement-built assets, and record each
replacement in `docs/NO_PYTHON.md`. No outputs from item 2 are needed.

### 2. Port native app verification and APK audit (eight files)

| Legacy paths (relative to `ui/`) | Replacement and parity gate |
| --- | --- |
| `platforms/android-native/audit.py` | EXONOMS audit tool using ZIP and digest facilities. Start off-device with conforming and rejecting APK fixtures and compare the digest; exercise every original rule, including archive-entry, library-count/path, architecture and ABI checks. |
| `apps/gpu/check_app.py`, `apps/quantum/check_app.py`, `apps/quantum/test_qsim.py` | Native app replay plus independent EXONOMS computation oracles. Preserve GPU fallback/start-state assertions and images, quantum app interactions, and the qsim seeded model, exactness, sampling and refusal checks. Host replay cannot substitute for the real emulator checks below. |
| `apps/gpu/check_emulator.py`, `apps/quantum/check_emulator.py`, `apps/android/check_ui_test.py`, `platforms/android-native/check_phone.py` | EXONOMS drivers with ADB and screenshot decoding; preserve interactions, timeouts, state/visual assertions, and artifacts. For UI-test, obtain expectations from the live layout/theme producer, not handwritten coordinates. Replay recorded inputs early, then require booted Android CI for final acceptance. |

Use pinned native APKs and layout/replay fixtures for early work; the portable
counter assets from item 1 are not needed. Final cutover requires a verified
non-Python native app execution path for hosted checks and an EXONOMS
layout/theme producer for the UI-test app (coordinate with W-0070 and
native-target work). Delete these eight only after their replacements pass
hosted and Android CI, repoint all nine audit invocations and all hosted and
emulator callers, keep the out-of-scope root2 test in the quantum workflow
until its own migration, and record each replacement in `docs/NO_PYTHON.md`.

## Checks run for this review

- `git status --short` was clean before the review, and `git ls-files
  'ui/*.py'` plus the supplied scope confirmed that all 16 legacy paths remain.
  Caller searches identified protocol's two Python importers and the Android
  activity/instrumentation asset readers. `git grep -n audit.py --
  .github/workflows` returned nine matches in eight files.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s ui/tests -v` passed
  all nine legacy protocol tests. `/work/tools/bin/axiom-test --timeout=30
  compiler/tests/axiom/residue_test.axc` passed one native program and six checks
  as a runner smoke test, **not** UI parity.
- The existing compiler produced header `41 58 4d 02` for the portable counter;
  ready-built `axs1` produced `7f 45 4c 46` for the native hello example.
  This distinguishes the exercised output paths, not every possible compiler
  capability. Neither `adb` nor `emulator` was found on the worker's PATH;
  no Android acceptance or replacement parity was run.
