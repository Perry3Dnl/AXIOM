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

| Corpus | Before #205 | After #205 | After text in functions | After rationals | After failure matching |
|---|---|---|---|---|---|
| Repository programs (60 that axc compiles) | 4 compile natively, 7 crash the native compiler | 19 compile, 0 crash | 26 compile | 26 compile | 28 compile |
| Conformance cases (51 that axc compiles) | 5 correct | 7 correct, 1 exit 3 | 26 correct, 1 exit 3 | 34 correct, 1 exit 3 | 35 correct, 1 exit 3 |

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

## Closed: the rest of plain text, input, and the special-case main

- `==` of texts (same bytes), `len` of text (characters: UTF-8 continuation bytes are not counted),
  `dec(Dec, text)` and `@In.line` work in every function. A line is read byte by byte into a text
  chunk, so later lines stay unread for the next reader; no line is `!Empty`, bytes that are not
  UTF-8 (overlong forms, surrogates, above U+10FFFF) are `!Parse`, and a line of 65,536 bytes or
  more is beyond this realization (exit 3). The old main-only reader stopped at 32 bytes.
- The restricted `main` compiler (`entry()`, with its own reader, decimal parser, formatter and
  `++`) is deleted. Every program's `main` goes through the one function compiler; a `main` the
  shared facts do not prove native is rejected with the reason.

Coverage is unchanged by this slice (26 repository programs, 26 conformance cases): the programs it
helps also need one of the gaps below.

## Closed: rationals

- `a / b` makes an exact rational (`axfacts.Q`: numerator and denominator, each int64, kept in
  lowest terms with a positive denominator). `+ - *` and `/` of rationals, mixed with integers (an
  integer is n/1), `< <= == > >=`, `0 - q`, `q as I` (a `!Range` failure, exit 1, when the
  denominator is not 1) and `enc(Dec, q)` (`n` or `n/d`, as the interpreter writes it) work in every
  function. Division by zero is a failure (exit 1).
- Products are checked: a numerator or denominator that leaves int64 before reduction stops with
  exit 3 (beyond this realization), never wraps. Comparisons use full 128-bit products, so they are
  exact for every pair of int64 parts.
- The facts wait for an operand's kind before choosing integer or rational arithmetic, so `f(q + 1)`
  passes a rational, not a mix of kinds.
- Rational instructions get no interval facts and are never marked as needing no check.

Repository coverage is unchanged (the programs using `/` also need another gap); 8 more conformance
cases are now correct. Rationals in the Android library mode are rejected at compile time.

## Closed: failure matching

- `e ? v -> ... | !F -> ... | !_ -> ...` runs natively, however deep inside `e` the failure is
  raised. The shared facts (`axfacts.try_calls`) read the compiler's `TRYF` as a call, then `TRYOK`
  (did it return) and `TRYCODE` (the failure's code, a register of its own, so the call's result
  keeps one kind); the failure arms compare that code and `RAISE` it on if none matches.
- Every native failure now carries its code (`Div0`, `Oob`, `Parse`, `Range`, `Empty`, or a
  program's own `!Name`). A try call stores a try record in its frame (x19..x27, x29, sp, the
  record before it, the landing) and makes it the innermost one (`[x28 - 40]`). A failure goes to
  the innermost landing with its code, the callee-saved registers and the stack as they were at
  the call; with no record the program stops with exit 1 as before. Results beyond int64 or the
  native stack (exit 3) are not failures and are never caught; neither are reads the checker rules
  out (an unset register, a negative shift or bit length).
- Objects a failed call made are not freed (they stay allocated until exit); nothing reachable
  changes, since the failed call's values are never seen.
- A match arm whose value is an effect's (`!F -> >Out "..."`) moves the unit value 0.
- Try calls are Linux-executable only: the Android library mode rejects them.

## Closed: axs prelude split

- `split(t, c)` is in the axs prelude (`core/native/self/axs.axc`), defined as in
  `compiler/axc.py` and `axcheck.axc`: cuts from `t[i] == c`, pieces from `slice`.
  The separator is a codepoint (`","[0]`), and `compiler/tests/axiom/split_test.axc`
  checks empty input, no separator, consecutive and trailing separators and UTF-8 text
  with `axiom-test`; `axs3` and `axs4` are byte-identical (the fixed point holds).

## Remaining gaps, largest first

1. **Values passed between functions that the facts cannot type** (about 6): a list or record
   from `main` ("a structured parameter no native caller passes"), list equality, a parameter or
   result that is sometimes a list and sometimes a number.
2. **More text forms and `split`**: `enc`/`dec` of `Hex2`, `BoolText` (dec) and `Utf8`;
   `split(t, c)` on Text is still an open gap (W-0146 left it and this slice did not touch it);
   text bytes are not reclaimed yet. Text indexing, slicing and folding already work on base
   axs1 (`compiler/tests/axiom/text_index_test.axc`, 7 checks), and `join(xs, sep)` works in
   the axs prelude (`compiler/tests/axiom/join_test.axc`, 6 checks).
3. **Effects not yet native**: random numbers (`SAMP`, `RND`), files (`FREAD`), JSON, devices,
   mailboxes and the other platform services. Measured 2026-12-22 for the axs path (W-0168):
   `@File` and `>File` are native there; `tools/test/tests/registry_file_test.axc` reads the
   43453-byte `registry/registry.json` and writes and reads back a derived file under `axiom-test`
   (native ARM64). Typed JSON decode is still missing: `axcheck` accepts
   `dec(Json[{about: Text, user_failure_base: N}], text)` on registry.json, but `axs1` refuses it
   with `representations compiled: enc Dec, Utf8, BoolText; dec Dec, Utf8`. So a generator port
   cannot parse registry.json with `dec(Json[T], ...)` yet and needs a positional EXONOMS reader
   or axs JSON support.
4. **Exact integers beyond int64** (#145/#146): such results stop with exit 3.
5. **Budgets** (`budget(...)`, steps and cells) are not counted natively.
6. **Character literal syntax**: axs has no character literal (like `,`), so a Ch
   separator is written as `","[0]` (for example `split(t, ","[0])`).


The x64 emitter (`core/native/x64`) and the Android scalar compiler cover a smaller profile than the
ARM64 bytecode compiler and are not counted here.
