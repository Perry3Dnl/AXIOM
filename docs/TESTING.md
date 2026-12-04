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
- **Bounded.** The child stops after `steps` steps or `cells` net live cells (`BUDGETS.md`). Its
  recursion shares the caller's stack budget. A child that loops forever ends with
  `F_RESOURCE_LIMIT`; it can never hang the caller. The child's steps count toward every budget the
  caller has active.
- **status** is `"ok"`, the child's unhandled failure (`"!Oob"`, `"!Budget"`, a user failure such as
  `"!TooSmall"`), or the host issue that ended it (`"F_RESOURCE_LIMIT"`, `"F_HOST_OUTPUT"`,
  `"F_PROGRAM_FORMAT"`, ...). A child's failure is data for the caller, not a failure of the caller.
- **Effects of the caller:** `@File` (reading the program), and the failures `!Deny`, `!Io`,
  `!Range` (a limit of 2^50 or more) and `!Parse` (output that is not UTF-8).
- **Replay.** Only the file read is recorded. The child is deterministic given its bytes and
  input, so `--replay` reruns it from the recording without the file being present.

`compiler/tests/run_program/` tests all of this: faults, user failures, the step and cell limits,
deep recursion, missing authority, nesting, the child's own budgets, a non-program file, a missing
file, repeatability, charging the caller's budget, and the exact step edge. It passes under ASan and
UBSan, and its record/replay was checked with the child file removed.

## Adding a test

Put the program next to its expected output and add one manifest line:

    tier name program stdin expected status steps cells

`tier` is `fast` (default runs) or `full`. Paths are from the repository root, and `-` means no
input. `status` is the expected `run_program` status. Give `steps` and `cells` enough headroom for
the test. A test that needs more fails; it never hangs.

## Transitional parts

Everything a test checks is AXIOM, but these pieces are not AXIOM yet:

- **The `.axc` → `.axiom` step** uses `compiler/axc.py` until AXIOM compiles itself (`axs`, #112).
- **The Makefile glue.**
- **Tests that need more than stdin and stdout.** These are the native ARM64 executables under
  qemu, Android packaging, and tests that read files. They still use their Python scripts, which
  remain as legacy oracles until an AXIOM equivalent passes.
