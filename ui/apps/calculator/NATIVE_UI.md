# Direct-native calculator UI: verified build constraints (W-0756, 2026-12-24)

Measured on the direct-native backends at this commit. These are facts about the platform, not
plans; they decide how `calculator.axc` can be written.

## The shared engine/parser cannot be compiled into a direct-native app

`engine.axc` and `expr.axc` are Text/record/Seq code (checked and tested by `axiom-test`). The two
direct-native profiles cannot host them:

1. Scalar profile (the pattern of `ui/apps/quantum/quantum.axc`,
   `ui/platforms/android-native/lab.axc`; `direct.py` `ScalarCompiler` requires every definition in
   the concatenated source to have at most 7 parameters of type I, N, U8 or B and a scalar result).
   `--source-prefix` concatenates its sources into one module, so
   `direct.py app.axc --source-prefix ui/apps/calculator/engine.axc --source-prefix ui/apps/calculator/expr.axc`
   fails twice: `expr.axc`'s header line lands after the first definitions
   (`axc_parse.CompileError: header lines ... go at the top of the file, before the first definition`),
   and its Text/record parameters have no scalar realization.
2. Engine profile (`direct.py --engine`, `axc --app` plus the native engine in library mode). Text
   is refused by the native engine's host library:
   `ValueError: native engine: library: text is not native in a host library yet`
   (`core/native/arm64/bytecode_native.py`, `compile_library`). An app that calls
   `x.evaluate(...)` from `expr.axc` therefore fails with
   `ValueError: native engine: ui_frame: not native (calls interpreted function ...)`.
   Records are native in that profile (an app function over a record compiles), so the gap is
   Text, not records.

Growing `core/native/android/direct.py` or `core/native/arm64/bytecode_native.py` is foreign-language
code growth and those paths are not in `tools/lang/allowed.txt` (AGENTS.md rule 0). A worker can
therefore not add Text to either profile; that needs the owner.

Consequence: a direct-native calculator app must be Text-free AXIOM (scalar profile). The
arithmetic and formatting it calls must live in a Text-free module written in AXIOM with an
integer interface (`I/N/U8/B` parameters only), kept in step with the documented results of
`expr_test.axc` (`12+34*2=` is `80`, `1/3` formats as `0.333333333`, `1/0` is the div0 error).

## Running the emitted UI needs Unicorn

The only host check that executes an emitted ARM64 UI library and taps it is
`core/native/android/test_direct.py` / `tools/unicorn_run.py`, both of which import `unicorn`.
The worker image has no `unicorn` module (`python3 -c "import unicorn"` ->
`ModuleNotFoundError`), and new Python test code is forbidden by AGENTS.md rule 0. Frame rendering
and tapping therefore report `requires:environment:host` until Unicorn is present or an
AXIOM-authored harness exists. `axcheck` and `axiom-test` work without it.

## Working command shapes

- Check: `/work/tools/bin/axcheck --path=. ui/apps/calculator/expr.axc` (only the missing `main`
  refusal).
- Test: `/work/tools/bin/axiom-test --timeout=180 --path=. ui/apps/calculator/expr_test.axc`.
- Build a scalar-profile app: `python3 core/native/android/direct.py APP.axc
  --source-prefix MODULE.axc --buffer-words N --frame 180x320 --fps-cap 30 -o OUT.so`
  (no `--engine`; `--engine` selects the library-mode native engine described above).
