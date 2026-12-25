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
2. **More text forms**: `enc`/`dec` of `Hex2`, `BoolText` (dec) and `Utf8`;
   text bytes are not reclaimed yet. `split(t, c)` is closed (see above) and
   `compiler/tests/axiom/split_test.axc` now passes 11 checks, including the
   previously golden-output cases; text indexing, slicing and folding work on base
   axs1 (`compiler/tests/axiom/text_index_test.axc`, 14 checks, ASCII and mixed-width
   UTF-8), and `join(xs, sep)` works in the axs prelude
   (`compiler/tests/axiom/join_test.axc`, 12 checks).
3. **Effects not yet native**: random numbers (`SAMP`, `RND`), files (`FREAD`), JSON, devices,
   mailboxes and the other platform services. Measured 2026-12-22 for the axs path (W-0168):
   `@File` and `>File` are native there; `tools/test/tests/registry_file_test.axc` reads the
   43453-byte `registry/registry.json` and writes and reads back a derived file under `axiom-test`
   (native ARM64). Since 12-25 `enc(Json, …)` and `dec(Json[T], …)` are native too (see the JSON row).
4. **Exact integers beyond int64** (#145/#146): such results stop with exit 3.
5. **Budgets**: since 12-25 `budget({steps, cells, ms}, () -> e)` and `cost(() -> e)` are native (ARM64; see the Budgets row). WebAssembly refuses them.
6. **Character literal syntax**: axs has no character literal (like `,`), so a Ch
   separator is written as `","[0]` (for example `split(t, ","[0])`).


The x64 emitter (`core/native/x64`) and the Android scalar compiler cover a smaller profile than the
ARM64 bytecode compiler and are not counted here.

## axs coverage for Python backend retirement (W-0059)

The measurements above are for the older ARM64 bytecode compiler, not `axs`. In particular,
"closed" for that compiler does not imply that the equivalent program passes on `axs`.

**Join:** `axs` compiles the shared prelude's `join(xs, sep)` fold to native ARM64 or WebAssembly
without a new opcode. Run `sh tools/test/build.sh`, then
`tools/test/build/axiom-test compiler/tests/axiom/join_test.axc` (also with `--wasm`). Prefix the
runner with `qemu-aarch64` on x86-64. The test covers the empty sequence, singleton, empty elements,
empty and multi-character separators, and Unicode text.

**Text positions:** `compiler/tests/axiom/text_index_test.axc` passes fourteen checks on ARM64
using `axiom-test` (use `--wasm` for WebAssembly). It checks character-based indexing, slicing with
clamped and inverted bounds, and folding over mixed-width UTF-8 text. A separate ARM64 probe indexed
`"é"` at position 1; it exited 1, preserving output before the index and skipping later output.
Character literal syntax is a separate gap.

**Split:** `axs` compiles the shared prelude's `split(t, c)`: `compiler/tests/axiom/split_test.axc`
passes eleven checks on ARM64 (empty text, no separator, adjacent and edge separators, a lone
separator, Unicode parts and separator, part count over a mixed-width text). Character literal
syntax is still a separate gap, so the test passes `sep[0]`.

Keep W-0059 open. These are proposed child items, not assigned work item IDs. To reproduce a refusal,
check an AXIOM probe with `axcheck`, then feed its source and output paths to `axs1`. The examples
below were accepted by the checker; observations are from the ARM64 runner. Where a name appears in
`conformance/cases.json`, use that case as the starting point for a checked AXIOM regression.

| Child scope | First observation | Exit criteria |
|---|---|---|
| Exact integers | Native ARM64 since 12-24: a value beyond 63 bits is a big integer (kind 5/6, limbs base 2^30), its arithmetic written in EXONOMS in the prelude (`rt_bigop`); literals, + - * // %, comparisons, ==, shl/shr, bitlen, band/bor/xor of non-negative values, as N, enc/dec(Dec) (`compiler/tests/native/big_integers_test.axc`, Euler 99). Since 12-25 // and % are Euclidean for big operands of every sign too (they were floor division before), shifts take any count (shr by a huge count is 0 or -1), and powmod, isqrt, bitwise and bitlen have their own tests (`powmod_test`, `isqrt_test`, `bitwise_test`, `bitlen_test`). Big division is slow (isqrt of a 4,096-bit value takes about 45 s under qemu): the speed follow-up. WebAssembly still stops with exit 3 and refuses literals beyond 63 bits. | Assert exact arithmetic, comparisons and decimal round-trips on both sides of the tagged range, including results produced at runtime. |
| `powmod`, `isqrt`, `a..b by k` | Native ARM64 since 12-24: `powmod(b, e, m)` (`!Div0` for m = 0, exact for any size) and `isqrt(n)` are EXONOMS definitions in the axs prelude; `a..b by k` ranges work in comprehensions, `fold`, `sum` and `len` (`compiler/tests/native/powmod_isqrt_by_test.axc`, Euler 59, 60, 684). WebAssembly takes them only while the values stay within 63 bits. | Compare `powmod` against repeated multiplication and `isqrt` against r^2 <= n < (r+1)^2 beyond 63 bits. |
| `settle` | Native ARM64 since 12-24: the table and a binary heap (keys, push order, indexes) live in the loop's own slots, so writes are in place; equal keys pop first in, first out; `!Bound` after m calls of g, `!Oob` for a seed or candidate outside the table (`compiler/tests/native/settle_test.axc`, Euler 83). Since 12-25 `settle_order_test.axc` checks it against its definition written in EXONOMS (40 random digraphs, tie order, seeds, the call limit, big keys, grids), and the checker rules are checker cases `settle_*`. | Budgets: charge settle's work once axs has budgets. |
| Exact rationals | Native ARM64 since 12-24: `a / b` gives a reduced rational (kind 7, items [numerator, denominator], the sign on the numerator; an integral value is an integer), its arithmetic written in EXONOMS in the prelude (`rt_qdiv`, `rt_qop`); + - * /, comparisons, ==, enc(Dec) as `n/d`, `!Div0`, `as N` is `!Range` for a non-integral value, numerators and denominators of any size (`compiler/tests/native/rationals_test.axc`, the 24 Game). WebAssembly refuses `/` (message 39). Before: `rational-reduced` was refused at `/` with "not compiled yet". | Assert reductions, signs, mixed operations, comparisons and conversions; include values beyond the tagged range once available. |
| Failure arms | Native ARM64 since 12-24 (try records in axs; `compiler/tests/native/failure_arms_test.axc`). WebAssembly still refuses them. Before, matching `!Div0` from a helper was refused with "expected a pattern". | Assert matching across calls, catch-all, propagation without a matching arm, and output order. Verify that realization errors are not caught as semantic failures. |
| Sort | Native since before 12-24: `sort(x -> x % 3, [5, 3, 4, 6, 1])` gives the stable order `[3, 6, 4, 1, 5]` (key inline, ordering in the prelude's `rt_sortby`). | Assert the stable order `[3, 6, 4, 1, 5]`, additional key domains and preservation of key calls, failures and effects. |
| Function values | Native ARM64 since 12-24: lambdas (with captured names) and definitions passed by name to the program's own definitions, called there, passed on, used in loops and recursion (`compiler/tests/native/function_values_test.axc`). WebAssembly refuses them (message 38). axcheck does not judge a function parameter handed to a built-in loop (`fold(0, xs, f)`) yet. | Assert values returned from definitions once axcheck accepts calling them. |
| Budgets | Native ARM64 since 12-25. A program that uses `budget` or `cost` counts a step per function entry, per loop round of the built-ins and per backward jump, like the engine (count(10) takes 33). Live cells are counted in the allocator (2^class words per block) with a peak for `cost`. Budgets nest (up to 28 deep): an exhausted outer budget passes through inner handlers, even `!_`; inner steps count for the outer budget. `ms` reads the clock. Programs without budgets pay nothing. `compiler/tests/native/budget_test.axc` (14 checks: the 33/32 limit, nesting, cells, time, and that `cost` gives the smallest steps and cells budgets that suffice for 10 programs). WebAssembly refuses budgets (message 41). | No record/replay of the clock for `ms` yet; step counts of built-ins other than until, fold, sum and comprehensions are not yet compared with the engine's. |
| Remaining Text profile | Character literals compile since 12-24 (`compiler/tests/axiom/char_test.axc`: ASCII, non-ASCII, escapes, patterns, split). Before, `main = >Out enc(BoolText, 'x' == 'x')` was refused with "unexpected character". | Assert character literals and patterns with ASCII and non-ASCII input, including malformed-literal rejection; audit historical codec and Text lifetime gaps independently of `split`. |
| JSON | Native ARM64 since 12-25: `axcheck --hints=FILE` writes each site's JSON descriptor, axs (given a `--hints=FILE` input line; `compile-checked.sh` and `axiom-test` pass it) writes the encoder or reader in EXONOMS over a small library it adds only to programs with a JSON site. Escaping, empty Text vs. empty list, nested lists, sorted fields, `"n/d"` fractions, reading with skipped fields, `Json` parts kept as text, `!Parse` cases (`compiler/tests/native/json_test.axc`, 16 checks). A site inside a module is refused (message 40) until hints cover modules. | Cover JSON sites in modules; WebAssembly reading (it refuses `/`, which the reader uses for decimals). |
| Structured values | A helper accepting a sequence and returning it in a record compiled; comparing the extracted sequence to `[1, 2]` returned `true`. | Port or explicitly account for the remaining historical cross-function cases before claiming parity, including mixed result kinds. |
| Platform effects | Historical interpreter gaps, not a current axs inventory. | Audit each service on the relevant targets. Do not infer JSON, random, device or mailbox support from already-working file operations. |

**Consumer cutover is a separate gate.** `git grep -n 'bytecode_native'` finds direct calls and
imports as well as docs and comments. `git grep -n -e '--engine' -e 'benchmark_coverage.py'` finds
indirect entry points. At least these executable paths still need verification after migration:

- MCP `axiom_run` in `tools/mcp/axiom_mcp.axc` invokes the Python backend before trying `axs`;
  exercise the MCP run path when it uses only the checked replacement.
- Android `direct.py --engine` imports the backend dynamically; verify the app/library build and
  platform behavior, not just Linux ELF output. The Android workflows call this entry point.
- Direct ARM64 coverage, memory reports, GPU checks, EAM workflows and benchmark drivers import the
  backend or call a test that does. Retarget each live check with equivalent assertions before removal.

Re-run the reference audit and the replacement callers before deleting the backend. A successful
feature test by itself does not meet the consumer acceptance condition.
