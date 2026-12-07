# Testing AXIOM with AXIOM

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
