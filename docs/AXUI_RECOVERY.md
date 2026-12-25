# W-0070 recovery review (W-0093)

**Update 2026-12-25:** the compiler itself is now EXONOMS (`ui/axui/axui.axc`, built by `ui/axui/build.sh`), with
every output checked byte for byte against outputs captured from the Python version (`ui/axui/tests/golden`).
`axui.py`, `html_target.py` and `tests/test_html_target.py` are deleted, and the non-native cases of
`test_axui.py` moved to `ui/axui/tests/*_test.axc`. The other Python files stay only for the Unicorn run of
the emitted code (`tests/native_run.py`, the native cases of `test_axui.py`) and the emulator taps
(`ui/apps/android/check_ui_test.py`). The review below describes the state before that.

**Decision: split.** Keep W-0070 blocked until both child tasks have been
independently verified, then reopen it for integration. No Python was removed
and no replacement is claimed by this review.

## What blocked the original work

W-0070 combines 13 Python files (2,897 lines), input and theme semantics,
layout and accessibility proofs, two output targets, platform behavior tests,
and caller/CI cutover. C-0233 inventoried the files and CI but ran no test;
C-0241 recorded color and native text concerns, then stopped without a port;
C-0250 left a glyph table but stopped before compiling it (ARM64 executable run
directly on the x86-64 worker, then legacy compiler invoked without `-o`). The
recorded block is three sessions without an accepted result, not a finding that
UI cannot run in EXONOMS. Repeating the full item would again couple parser,
math, backend, and platform verification work before any one of them can land.

The supplied patch provenance is C-0250 and its SHA-256 is
`4de3b627fee3ff5a5ee809196093e4da98a589958d8833ed2620397cfb2d8750`.
It applies with a trailing blank line warning and adds only `font.axc`. The
wrapped `axcheck` runs, but a standalone check of the module reports no `main`.
In a temporary copy with an AXIOM `main` comparing `mask('A')` to the draft
constant, `axcheck` accepted the program but `axs1` rejected line 11 at the
first character pattern (`unexpected character`). This is not a glyph parity
test and does not establish that every approach to glyph realization is blocked.
`font.py` also provides the supported alphabet, dimensions/advance, and missing
glyph behavior; verify those as well as the masks before adopting the draft.
No patch is carried forward by this review.

## Checks run

- The supplied `base.sha` is `9b5b6443995aa7bcb7a08722eb56219e9c9a806d`;
  the inspected worktree reports `42b4d19efb56faefd3b8283fe4dca778c915fcff`.
  Evidence refers to the inspected worktree, not a presumed historical checkout.
- `python3 -m unittest discover -s ui/axui/tests -v`: 16 cases passed;
  `NativeTests.setUpClass` failed to import Unicorn. The separate HTML run
  (`-p test_html_target.py`) passed all three tests.
- Legacy `axui.py ui/apps/perry/ui_test.axu --report -o <temp>/ui_test.axc`
  passed, emitting 79,484 bytes and reporting 543 contrast pairs and coverage
  of every whole width from 320u through 1440u at three font scales. A separate
  10-second attempt to produce the Android shared object with `direct.py`
  timed out; no Android or native behavior parity is asserted.
- `/work/tools/bin/axiom-test --timeout=10 tools/test/tests/checks_test.axc`
  passed eight assertions on native ARM64. This is a runner smoke only.

## Two independently testable children

Use a pinned, checked EXONOMS contract for the resolved screen tree and report.
`check.compile_app` already numbers the parsed app, resolves element metadata,
and reports range, label, contrast and layout results; both targets consume
that checked state. Define the boundary before porting, with shared fixture
values and no Python implementation behind it. The input/check child needs no
output target; the output child needs no new parser or checker implementation.

1. **Port input and static proofs to EXONOMS.** Own `common.py`, `theme.py`,
   `screen.py`, `layout.py`, `check.py`, `color.py`, `font.py` and the non-native
   cases of `test_axui.py`. Start with a runnable bounded glyph or lexer test,
   not another full inventory. Verify the native producer against `.axu` and
   theme inputs with expected checked-tree fields, diagnostics and resolved
   RGB/contrast outcomes. Require pin and style parity, glyph coverage,
   negative range/label/tap/overlap/overflow results and a separate exhaustive
   width oracle for the interval proof. Exercise threshold-adjacent colors,
   not just a frozen table of the Perry theme. `docs/NO_PYTHON.md` records native
   rational/text gaps; prove the chosen representation on the native toolchain
   or flag the missing capability with a reproducer for W-0059. Do not accept a
   parser that silently narrows inputs or a color calculation that changes a
   contrast ruling.
2. **Port output targets and native behavior verification.** Own `emit.py`,
   `html_target.py`, `tests/native_run.py`, `tests/test_html_target.py` and the
   native cases of `test_axui.py`. Use checked-tree fixtures for the web demo,
   negative/escaping cases and Perry UI, independent of child 1. Pin baseline
   observations from the current output and actual emitted ARM64 instructions;
   test new output with a controlled clock and framebuffer, not a reimplementation
   of UI behavior. Preserve static HTML determinism, responsive fit, escaping
   and unsupported-feature rejection; native touch/drag, slot and pixel state,
   transition, scroll and idle/redraw work checks, and screenshot diagnostics.
   Establish the ARM64 execution/measurement harness before replacing Unicorn
   (an emulator can be a test environment, not a production execution path).
   The current sandbox cannot establish that old native baseline; use an
   environment with the existing oracle when capturing it. Do not quietly
   replace instruction checks with wall time or run only a source snapshot.

## Parent integration gate

Connect the verified stages through the replacement for `axui.py` (including
CLI report/JSON, theme, explain, uses, search paths, both targets and failure
behavior). Switch both host and app jobs in `ui-test-app.yml` and the Windows
`core/native/windows/build-demo.sh` caller; the app job's Android package and
emulator coverage stays. Keep the `direct.py`/Android emitter and Windows
packaging migrations distinct from deleting AXUI, and coordinate downstream
UI platform checks with W-0071. Once both branches are verified and integrated,
run the replacement CI and caller checks, map all 13 Python files to their
replacements in the PR, delete them, and update `docs/NO_PYTHON.md` with the
verified cutover. Until then the Python oracles and callers stay in place.
