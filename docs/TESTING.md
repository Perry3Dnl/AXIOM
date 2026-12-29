# Testing AXIOM with AXIOM

## Tests written in AXIOM: axiom.test and axiom-test

AXIOM code is tested by AXIOM code, compiled to native code. Nothing in the framework or its runner
is Python or C. The shared checker (AGENTS.md rule 3) the runner calls before compiling is axcheck,
the checker written in AXIOM (`core/native/self/axcheck.axc`, stage 4 of `core/native/self/README.md`).

A test is an ordinary program. It names the module `axiom.test`, lists checks and reports them:

```text
t => axiom.test#fffa9012b3381fdb >Out
s => axiom.structured#8a483a3571eef7ea

main = t.report("axiom.structured", [
  t.eq_ints("matrix_product 2x3 by 3x2", s.matrix_product([1, 2, 3, 4, 5, 6], [1, 0, 0, 1, 1, 1], 2, 3, 2), [4, 5, 10, 11]),
  t.eq_int("1 + 2", 1 + 2, 3),
  t.is_true("10 is even", even(10))])
```

Checks (each makes a record `Check = {name, ok, got, want}`): `is_true`, `is_false`, `eq_int`, `eq_bool`,
`eq_text`, `eq_ints`, `eq_texts`. `report(suite, checks)` prints `PASS name` or `FAIL name` with what
it got and expected, then `suite: P passed, F failed`, and ends with the failure `!Failed` (exit
code 1) when a check failed. Get the current header with `tools/test/build/axcheck --interface axiom.test`.

A test can also say what the whole program must do, with comment lines (the format of
`docs/ai/examples`): `#< line` is a line of its input, `#> line` a line of its expected output
(then the output must be exactly those lines), `#exit N` its exit code (default 0). That tests
programs that read input, that must fail (`#exit 1`), or the report itself
(`tools/test/tests/report_fails_test.axc`). More lines, used by the axs case programs in
`compiler/tests/axs`:

- `#arg text`: an argument for the program (one line each).
- `#fresh`: run it in an empty folder of its own instead of the current folder.
- `#timeout S`: this program may run S seconds (when more than `--timeout`), for a heavy test.
- `#with path/to/file.axc` (from the repository root, repeatable): compile the test program followed by that file. For definitions that are not a module (no `export`), such as the physics kernels in `core/physics/spatial/`.
- `#absent name` and `#kept name 1,2,3`: afterwards that file must not exist, or must hold exactly
  these bytes (none after the name: an empty file).
- `#wasm-exit N`: the exit code for WebAssembly, where it differs (`3` where the web realization
  stops at 63 bits). With exit 3 the output only has to be a start of the `#>` lines.
- `#refused text`, `#native-refused text`, `#wasm-refused text`: axs must refuse the program (on every
  target, for ARM64 or for WebAssembly) with a message that holds the text.
- `#dynamic`: axs links the executable with the dynamic loader and libc.so.6 (its `--dynamic` input line), so
  `native_c(16 + 97, name, flags, …)` is dlopen and `native_c(16 + 98, handle, name, …)` dlsym, as in the
  Android library. Under qemu the runner adds `-L /usr/aarch64-linux-gnu` (apt install libc6-arm64-cross).

### Running tests

    sh tools/test/build.sh                                   # axs1 and the runner, both native
    tools/test/build/axiom-test --path=tools/test/fixtures tools/test/tests compiler/tests/axiom
    tools/test/build/axiom-test --wasm --path=tools/test/fixtures tools/test/tests compiler/tests/axiom tools/test/wasm

On x86-64, run the runner with `qemu-aarch64` in front; it runs axs and the tests under qemu too.
A folder means every `*_test.axc` file in it and below it; a file is run whatever its name. For each
program the runner (`tools/test/axiom_test.axc`, an AXIOM program built by axs) checks it with the
shared checker, compiles it with axs (an ARM64 executable, or WebAssembly with `--wasm`, run by
`node web/wasm/run.mjs`), runs it under a time limit (`--timeout=S`, default 60) and judges the exit
code and output. It prints one line per program, the program's own output when it fails, and a
summary, and exits 1 if anything failed. Options: `--root=DIR` (the repository, default the current
folder), `--axs=PATH`, `--path=DIR` (another module root, for the checker and axs), `--verbose`.

`--checker` runs checker cases instead (`core/native/self/checks`): each file is a program the checker
must refuse, run through axcheck, the checker written in AXIOM (`--axcheck=PATH`, default
`tools/test/build/axcheck`). Its `#> ` lines are the expected messages without the leading
`path: `, and `#exit 1` says it is refused.

### How good is a test: `--score`

A test that passes says little by itself: it may check almost nothing. `axiom-test --score` measures a
test with a program, not with an opinion. It makes one small mistake at a time in a copy of the tested
code (`<` becomes `<=`, `+` becomes `-`, `10` becomes `11`, a text changes, a `need` check is left out),
runs the test against that copy, and counts how often the test notices.

    tools/test/build/axiom-test --score compiler/tests/axiom/structured_test.axc
    tools/test/build/axiom-test --score --path=company/modules --mistakes=20 company/tests/records_test.axc

It prints every mistake the test missed, with its place and line, then the result:

```text
missed company/modules/exonoms/company.axc:87 in okid: <= became <
    len(bs) > 0 and len(bs) <= 32 and ...
tests: company/tests/records_test.axc
tested: exonoms.company
mistakes: 20 of 623 possible, order 0
caught: 16
missed: 4
not counted: 9 refused by the checker or compiler, 0 without effect
score: 80
```

The score is caught of 100 mistakes that count. To raise it, add a check that tells the right code from
the mistake, usually a value on each side of a border. 100 is not always possible: a few mistakes change
nothing anyone can see (a larger safety limit of an `until`).

| Option | Meaning |
|---|---|
| `--of=NAME` | what is tested: a module, the path of its file, `module.definition`, a `#with` file, or `file.axc:definition` (repeatable). Without it: every module and `#with` file the tests name, except `axiom.test` |
| `--beside=PATH` | tests that exist already; `added:` then says how many mistakes only the scored tests catch. Tests that do not pass, or do not name the tested code, are left out |
| `--mistakes=N` | how many mistakes to try (default 40), spread over the tested code |
| `--seed=N` | another order, so other mistakes when there are more than N; the same seed gives the same result |
| `--least=N` | exit 1 below this score |

Several tests given together are scored as one suite. What does not earn points:

- A definition the test never uses counts as missed (`never used:` lists them). Name the target with
  `--of` when a test is meant for a part of a module.
- A helper in the test that repeats the tested code, also under other names (20 tokens or more), only
  compares the code with itself: mistakes there count as missed (`copied:` lists them).
- A test that takes in none of the tested code scores 0 with a `reason:` line and exit 1.
- A test that fails on the code as it is, or passes once and then fails, scores 0 with a `reason:` line and
  exit 1. Either the test is wrong or it found a real fault; look before throwing it away.

Only code that is compiled into the test can be scored: modules and `#with` files. A test that starts an
already built program is not. The mistakes come from `axiom.test.mistakes`; each takes one checker run,
one compilation and one test run, so 40 take about a minute for a small module under qemu.

Where tests live: `tools/test/tests` (the framework's own tests, with fixture modules in
`tools/test/fixtures`), `compiler/tests/axiom` (tests of the `axiom.*` modules) and `tools/test/wasm` (app-call tests, run only with `--wasm`). Expected values
come from plain definitions written out in the test, never from the module's own helpers
(verification rule: generator and verifier share no helpers). CI: `.github/workflows/axiom-test.yml`.

What a test can use is what axs compiles (`core/native/self/README.md`): integers within 63 bits,
records, sequences, text, files and input, modules. Not yet: rationals, big integers, failure arms
(so a test cannot catch a failure in-process; give it its own program with `#exit 1`), `sort`.

### Native app calls (native_load and friends): WebAssembly and setup

axs compiles app calls (`native_*`, `device_*`) for the WebAssembly target only; an ARM64 `.elf`
build is refused with "app calls (native_*, device_*) are compiled for the WebAssembly target only".
The host sets the app buffer with `setup(width, height, words)` before `run`. `runAxiom` in
`web/wasm/axiom-wasm.mjs` calls `setup(4, 4, 16)` (`runSetup`: a 4x4 frame and a 16-word buffer)
before `run`, so `axiom-test --wasm` and `web/wasm/run.mjs` give a program a small buffer: a
`native_load`/`native_store` at word 0..15 works and word 16 or above fails with exit 1 (an AXIOM
failure), as on Android. An app that needs another size calls `setup` itself, as `app.html` does.

In a module without a UI the buffer sits at the bottom of the value stack (axs places the frame
and buffer from the data end), so the call argument slots are words 0 and 1. A test that stores a
word uses index 2 or above and reads it back at once, before a later call changes those slots; see
`tools/test/wasm/native_load_test.axc`. Because these calls compile only for WebAssembly, such tests
live in `tools/test/wasm`, which only the `--wasm` step of `.github/workflows/axiom-test.yml` runs.

axiom-test compiles one file. To compose several production `.axc` files into one test program,
concatenate them with their single `main` last, then compile and run:

    cat part1.axc part2.axc main.axc > test.axc
    printf "test.axc\ntest.wasm\n" | tools/test/build/axs1   # .elf when no app calls are used
    node web/wasm/run.mjs test.wasm                          # setup(4, 4, 16) before run

axs1 does not set the execute bit on the ELF output: run `chmod +x test.elf` before executing it or
under `qemu-aarch64` on x86-64. `tools/test/build/axiom-test --timeout=S test.axc` compiles, sets the
mode and runs it for you; a program with app calls gets the same "WebAssembly target only" refusal.

## The engine runner (transitional)

    make -C tools/check fast      # or: full

The runner, `tools/check/check.axc`, is an AXIOM program. It reads `tools/check/manifest.txt` and
runs every listed program with `run_program`. Each program's output and status are compared with
the files the manifest names, and each test prints PASS or FAIL. A failure also prints the command
that reproduces it. The runner ends with the failure `!Failed`, so the host exits non-zero, if
anything failed.

## run_program

    run_program(path, input, steps, cells) : {out: Text, status: Text, steps: N}

This runs the compiled AXIOM program in the file at `path` (opcode 84 RUN, provisional).

- **Isolated.** The child's only host services are its stdin, which is `input`, and its stdout,
  which is returned as `out` (at most 16 MB). It has no File, Net, Clock, Rnd, Scr or relay
  authority, `offers()` reports that, and it cannot start further programs.
- **Bounded in steps and cells.** The child stops after `steps` steps or `cells` net live cells
  (`BUDGETS.md`). Both are first capped by what the caller's active budgets have left. The child gets
  at most one step past the remaining steps, and at most the remaining cells, because its objects are
  live while it runs. Its recursion shares the caller's stack budget. Afterwards its steps count
  toward every budget the caller has active. When the child exhausts a caller budget, the caller gets
  `!Budget` from the innermost exhausted budget, whatever the child asked for. A loose inner budget
  cannot catch a tight outer one. When the child's own limit is strictly smaller, the result is the
  child status `F_RESOURCE_LIMIT`. On a tie (the request equals what the caller has left) the caller
  wins and gets `!Budget`, for steps and cells alike. A `budget()` inside the child is the child's
  own: it never becomes the caller's `!Budget`.
- **Not a wall-clock or OS sandbox.** Steps and cells are the engine's abstract units (`BUDGETS.md`),
  not time. Built-ins cost no steps but are bounded by their sizes, so a child's wall time depends on
  what it does. A caller's `ms` budget is not sampled while a child runs. The isolation is the
  engine's: the child has no host services. It is not a process or OS boundary. Run untrusted
  programs under an OS limit as well.
- **status** is `"ok"`, the child's unhandled failure (`"!Oob"`, `"!Budget"`, a user failure such as
  `"!TooSmall"`), or the host issue that ended it (`"F_RESOURCE_LIMIT"`, `"F_HOST_OUTPUT"`,
  `"F_PROGRAM_FORMAT"`, ...). A child's failure is data for the caller, not a failure of the caller.
- **Effects of the caller:** `@File` (reading the program), and the failures `!Deny`, `!Io`,
  `!Range` (a limit of 2^50 or more) and `!Parse` (output that is not UTF-8).
- **Replay.** Only the file read is recorded. The child is deterministic given its bytes and
  input, so `--replay` reruns it from the recording without the file being present.

`compiler/tests/run_program/` tests all of this:
- faults and user failures
- the step and cell limits, deep recursion
- missing authority, nesting, the child's own budgets
- a non-program file, a missing file
- repeatability and the exact step edge
- caller budgets: a 10^12-step request under a 1,000-step caller budget, a 10^9-cell request
  under a 1,000-cell budget, which of two nested caller budgets fails, and the cell tie rule
  (a request one below, equal to and one above the caller's room, plus a child's own cell budget
  at the tie)

The Makefile runs it under `timeout 120`. It passes under ASan and
UBSan, and its record/replay was checked with the child file removed.

## Adding a test

Put the program next to its expected output and add one manifest line:

    tier name program stdin expected status steps cells

`tier` is `fast` (default runs) or `full`. Paths are from the repository root, and `-` means no
input. `status` is the expected `run_program` status. Give `steps` and `cells` enough headroom for
the test. A test that needs more steps or cells fails at that limit.

Current fast tests: `step1`, `step2`, `module_report` (the module-system example) and `ui_lab`
(GPT's hosted UI fixture: hit boundaries, state replay and sampled pixels of the real
`ui/renderer/lab.axc`). `ui_lab` is composed from the production sources by a Makefile rule
(`tools/check/ui_lab.axc`, generated, not checked in) until tests can import them as modules.

## Transitional parts

Everything a test checks is AXIOM, but these pieces are not AXIOM yet:

- **The `.axc` → `.axiom` step** uses `compiler/axc.py` until AXIOM compiles itself (`axs`, #112).
- **The Makefile glue**, including composing `ui_lab.axc` from the production UI sources.
- **Tests that need more than stdin and stdout.** These are the native ARM64 executables under
  qemu, Android packaging, and tests that read files. They still use their Python scripts, which
  remain as legacy oracles until an AXIOM equivalent passes.

## Native scalar checks (transitional)
`make -C tools/check native` reads `tools/check/native-manifest.txt`. Each entry composes actual production AXIOM source with an AXIOM `native_test()` entry returning zero on success or a diagnostic code on failure. The temporary Python adapter only compiles and executes emitted ARM64 instructions via the existing Unicorn harness and reports status. No mathematical oracle resides in the adapter. This is not yet a native implementation of `run_program`; native result collection is still transitional. Existing independent Python reference tests remain active until equivalent AXIOM coverage is verified. Do not extend the interpreted execution backend.

## Challenge verifiers written in AXIOM

`axiom-test --timeout=60` runs each challenge's `verify_test.axc` as a separate invocation, for
example `challenges/euler-78/verify_test.axc` and `challenges/euler-14/verify_test.axc`. Build oracle
state with `grow`/`scan` so each row is replaced or appended in place: a fold-over-sequences oracle
(carrying the growing sequence in a `fold` state or rebuilding the sequence at each fold step) copies
the list every step and is too slow for n=2000 challenge oracles under the 60 s CI timeout. The
euler-78 coin-change oracle (one `grow` per coin row) and the euler-14 plain-walk oracle (one `grow`
per start) both reach n=2000 in a few seconds.
