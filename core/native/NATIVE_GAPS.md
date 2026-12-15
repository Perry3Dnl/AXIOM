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

| Corpus | Before #205 | After #205 | After text in functions |
|---|---|---|---|
| Repository programs (60 that axc compiles) | 4 compile natively, 7 crash the native compiler | 19 compile, 0 crash | 26 compile |
| Conformance cases (51 that axc compiles) | 5 correct | 7 correct, 1 exit 3 | 26 correct, 1 exit 3 |

Every program that now compiles gives the interpreter's output and exit status, except two recursion
tests (`compiler/tests/deep.axc`, `run_program/deep.axc`) where the interpreter stops at its own
measured C-stack limit and native code, with a larger stack, finishes with the exact answer, and two
demos (`compiler/demo.axc`, `compiler/sum.axc`) whose first output needs integers beyond int64: they
stop with exit 3 (gap 4 below) where they used to be rejected at compile time.

## Closed in this slice

- Crashes: the GPU loop finder raised Python errors on loops whose result is a captured value and on
  `SEND` (no operands). These programs are now judged like any other.
- `main`: integer arithmetic of run-time values (`f(1) + f(2) * f(3)`), checked so a result beyond
  int64 stops with exit 3 instead of wrapping; text `++` (bytes made at run time in the memory chunk).
- Input: no line at all is `!Empty` (exit 1); `dec(Dec, text)` of anything that is not an optional `-`
  and digits is `!Parse` (exit 1). Before, both stopped with exit 3 and a message pointing to the interpreter. That message no longer
  names the interpreter: exit 3 now only says the exact result is beyond this native realization.

## Closed: text inside functions

- Text is a value of its own kind (`axfacts.TXT`: the bytes' address and length). Literals point at the
  program's constant bytes; `enc(Dec, n)`, `enc(BoolText, b)`, `++` and `>Out` work in every function.
  New bytes come from text chunks of their own (`TXT_TOP`/`TXT_LIMIT` below x28), apart from the
  counted list and table objects, so releasing list memory never touches text. Text bytes are not
  reclaimed yet: a program that makes text without end grows until memory runs out (exit 3).
- `main` is compiled like any other function whenever the shared facts prove it native, so it gets
  branches, comparisons, lists, records and closures like the rest. The restricted `main` remains only
  for programs that read input (`@In.line`, `dec`), until input is native in functions.
- A function whose value is only its effects (`show(n) = >Out ...`) returns a register nothing sets;
  the decoder sets it to 0 before the return, a value no AXIOM code reads.
- App calls (`APP`) in a Linux executable are rejected at compile time (they need a platform host);
  before, such a program compiled to a call of address 0.

## Remaining gaps, largest first

1. **More text**: `dec`, slices, `len` and `==` of text, `enc(Utf8, ...)`/`Hex2`, and input
   (`@In.line`) inside functions. Text in records (`{t: Text, v: Int}`) is not yet native.
2. **`main` with input** still uses the restricted form; failure matching (`TRYF`) in `main`.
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
