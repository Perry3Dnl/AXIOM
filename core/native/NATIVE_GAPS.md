# What the interpreter still runs that native code does not (#168)

The interpreter (`axiom_adapter/axiom_vm2.c`) can only be deleted once the native compilers cover
what it still runs. This list says where native coverage stands and which gaps are largest, so the
next slices go to the biggest ones first. It is a measurement, not a claim of completion.

## How it was measured (2026-12-15)

Every `.axc` in the repository with a `main` (72 files) and every conformance case in
`conformance/cases.json` (56) was compiled with `compiler/axc.py`, then given to the direct ARM64
bytecode compiler (`core/native/arm64/bytecode_native.py`). Programs that compiled were run under
qemu-aarch64 and compared with the interpreter (repository files) or with the case's expected result
(conformance). Files that `axc` itself refuses (12 repository files that need module or capability
context, 5 conformance cases that test compile errors) are left out.

| Corpus | Before this slice | After |
|---|---|---|
| Repository programs (60 that axc compiles) | 4 compile natively, 7 crash the native compiler | 19 compile, 0 crash |
| Conformance cases (51 that axc compiles) | 5 correct | 7 correct, 1 stops at the int64 limit (exit 3) |

Every program that now compiles gives the interpreter's output and exit status, except two recursion
tests (`compiler/tests/deep.axc`, `run_program/deep.axc`) where the interpreter stops at its own
measured C-stack limit and native code, with a larger stack, finishes with the exact answer.

## Closed in this slice

- Crashes: the GPU loop finder raised Python errors on loops whose result is a captured value and on
  `SEND` (no operands). These programs are now judged like any other.
- `main`: integer arithmetic of run-time values (`f(1) + f(2) * f(3)`), checked so a result beyond
  int64 stops with exit 3 instead of wrapping; text `++` (bytes made at run time in the memory chunk).
- Input: no line at all is `!Empty` (exit 1); `dec(Dec, text)` of anything that is not an optional `-`
  and digits is `!Parse` (exit 1). Before, both stopped with exit 3 and a message pointing to the interpreter. That message no longer
  names the interpreter: exit 3 now only says the exact result is beyond this native realization.

## Remaining gaps, largest first

1. **Text inside functions** (about 25 programs and cases): text literals, `enc`, `dec`, `++`,
   slices, `len` of text and `enc(BoolText, ...)` are only native in `main`. Next slice.
2. **`main` is a special case** (about 22): it takes literals, calls, arithmetic, text and input only.
   Lists, records, closures, branches (`and`/`or`), failure matching, `as U8`, rationals and JSON in
   `main` are rejected. The goal is to compile `main` like any other function once functions can
   perform output.
3. **Values passed from `main`** (about 8): a list or record built in `main` and passed to a function
   ("a structured parameter no native caller passes").
4. **Exact integers beyond int64** (#145/#146): such results stop with exit 3. Large literals in
   `main` are rejected at compile time.
5. **Rationals in functions** (`DIV`, about 6).
6. **Failure matching** (`e ? !F -> ...`, `TRYF`, about 6).
7. **Budgets** (`budget(...)`, steps and cells) are not counted natively.
8. Values without one kind ("no single kind": a parameter or result that is sometimes a list and
   sometimes a number, about 4).

The x64 emitter (`core/native/x64`) and the Android scalar compiler cover a smaller profile than the
ARM64 bytecode compiler and are not counted here.
