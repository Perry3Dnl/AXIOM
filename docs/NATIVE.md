# Native realization (experimental)

AXIOM separates meaning from execution cost. This is a second realization of the same program: the
integer functions of a compiled program run as machine code, and everything else stays interpreted.
It changes how fast a program runs, never what it computes or how it fails.

```sh
python3 compiler/axc.py prog.axc -o prog.axiom
python3 compiler/axnative.py prog.axiom -o prog.so --report    # needs a C compiler (cc, -O3)
axiom_adapter/axiom-host --native ./prog.so prog.axiom
```

`AXIOM_NATIVE_STATS=1` makes the host print `{"native":{"functions":F,"entries":E,"bails":B}}` on stderr
after the run: F functions the engine may enter natively, E entries from the interpreter, B bails.
`AXNATIVE_CFLAGS` adds C compiler flags (the tests use it to build the libraries with UBSan).

## What is translated

`axnative.py` reads the program's bytecode (not the source) and translates each function whose every
instruction is one of `LINT LBOOL MOVE ADD SUB MUL IDIV MOD NEG EQ LT LE NOT EVEN JMP JF JT CALLF RET FAIL
ASN ASU8 ASI BAND BOR BXOR SHL SHR POWMOD REC GET CLOS CALL RANGE LEN IDX`, and which calls only other
translated functions. A kind analysis over the bytecode must prove the kind of every register the function reads
(registers that may be unset on some path get a definedness flag). The kinds are:

| Kind | Native form |
|---|---|
| integer | one int64 |
| Boolean | one int64, 0 or 1 |
| record of these, e.g. `{free: N, total: N}` | its fields as separate int64 values; nothing is allocated |
| function value created in native code, e.g. `x -> x.k + n` | its target is known statically; its captures are separate values, and a call of it is a direct call |
| range `a..b by k` | (first, step, count); `len` and indexing are arithmetic; no list is built |

Parameter and result kinds come from the body's own uses and from the translated callers. So the loop
that `until`, `fold` or a comprehension compiles to, together with its lambdas and its record state, runs
as plain machine code: GPT's `until` version of N-Queens allocates nothing natively.

The engine enters native code only at functions whose parameters and result are integers or Booleans.
Functions that take or return records or function values are only called from other native code.

Not translated (yet): sequences other than ranges (`[...]`, `++`, `grow`, `scatter` tables), text,
`==` on records, effects, failure matching inside the function (`try`; the caller can still match a
failure: see below), `cost`, `budget`, rationals.

## Why the meaning cannot change

Native code computes with 64-bit integers, which are exact as long as values fit. It never decides an
outcome that the interpreter would decide differently, because of one rule: **anything else bails**.

- An operation whose exact result does not fit int64 (`+ - *`, `shl`, negation, `INT64_MIN // -1`), a
  literal beyond int64, a failure (`need`, `!Div0`, `as N`, ...), the depth limit (20,000, as in the
  interpreter), the stack budget, or a pending budget check: native code abandons the call with a
  `longjmp`.
- The engine then interprets that same call from its start, with the step count and depth it had before
  the native attempt. A translated function is pure (no effects, no allocation, nothing observable), so
  running it again from the start is indistinguishable from running it once. The interpreter produces the
  big-integer result, or the failure, exactly as it would have without the library.
- After a bail, the engine does not enter that function natively again during the run, so a call pattern
  that keeps bailing costs at most one wasted native attempt per function.
- `powmod(b, e, m)` on int64 arguments always fits (the result is below |m| ≤ 2^63) and uses 128-bit
  products, so it bails only where the interpreter fails or rejects: `m = 0` (`!Div0`) and `e < 0`.
- The engine enters a native function only when every argument has the compiled kind (an integer that
  fits int64, or a Boolean). A big integer argument is interpreted.
- Steps are counted exactly as the interpreter counts them: one per function entry and one per backward
  jump. So `cost(f).steps` is identical, and a step budget runs out at the same step (native code bails
  just before the step that needs a budget check; the interpreter takes it). While a time budget is
  active, native code is not used, because the clock is read every 1024 steps.
- Native records, function values and ranges allocate nothing, where the interpreter allocates cells.
  While cells are observed (inside `cost()`, or under a cells budget), a function the interpreter would
  allocate in is not entered natively, so `cost(f).cells` and cells budgets are identical. A range longer
  than the interpreter's sequence limit (2^28 items) bails.
- The library embeds the complete program bytes. The host refuses a library made from other bytes
  (`F_NATIVE_MISMATCH`), and the engine also ignores such a module.

### Checks that cannot fire are left out

Every check above exists to bail when the exact result would differ. `axnative.py` leaves a check out only
where it has *proven* that it can never fire, so the C operation then computes exactly the same value:

- **Value ranges.** An interval for every int64 value, by abstract interpretation of the bytecode over all
  translated functions: literals, `band` with a non-negative side, `bor`/`xor` of non-negative values,
  shifts, `need` and match conditions on the path (`rest == 0` false means `rest >= 1` on that path; a
  known `b <= a` makes `a - b >= 0`), and function results. Where the exact result of `+ - *`, negation,
  `// %` or a shift lies in int64 on every path, the overflow check is left out.
- **Parameters.** A function's parameter ranges are the union of what its native callers pass. A
  function the engine may also enter from interpreted code checks on entry that its arguments lie in those
  ranges (only the sign part: `>= 1`, `>= 0` or anything), and bails otherwise. So nothing outside native
  code is trusted, not even the checker's `N`.
- **Masked shifts.** `band(m, shl(x, k))` with `m >= 0` only uses the low 63 bits of `x * 2^k`, which the
  machine shift computes exactly even when `x * 2^k` itself is far beyond int64 (the N-Queens diagonal).
- **Depth and stack.** Only functions on a call cycle check the depth at entry (enough of them that every
  cycle passes through one; named functions before lambdas), with a margin for the acyclic chain they
  may call before the next check. The stack check became a depth check: each native frame is at most
  `AXN_MAX_FRAME` bytes (a bound computed per library from its value slots), so at the engine's entry the
  depth limit is lowered to what the remaining stack budget can hold. Lambdas of `until` and `fold` then
  carry only their step count, and the C compiler inlines them into their loops.

The step count is never left out: it is part of the meaning (`cost`, step budgets).
`compiler/tests/test_native.py` also runs with the libraries built under UBSan
(`AXNATIVE_CFLAGS="-fsanitize=undefined -fno-sanitize-recover=undefined"`), which turns any signed
overflow in a check that was wrongly left out into a failure.

## Parallel realization: sums over pure functions

AXIOM has no concurrency in its meaning (manual §13, issue 4), and needs none for this: a translated
function is pure, so *when* and *where* its calls run cannot be observed. One shape is realized in parallel:

```
fold(acc0, a..b by k, (s, x) -> s + t(x))      # t does not read s
```

Its meaning is `acc0 + t(x0) + t(x1) + ...` in exact integers, so the terms may be computed in any order
on any thread:

- `axnative.py` recognizes the loop `fold` compiles to, over a range, whose function returns `s + t` where
  `s` is read by nothing else (also `t + s`, and captured values such as `(s, i) -> s + f(n, i)`).
- The terms first run on the calling thread until they have taken 2,000,000 steps, so short loops never
  start a thread. The remaining items are taken one at a time from a shared counter by `AXIOM_THREADS`
  threads (default: the processors online; `AXIOM_THREADS=1` turns this off). Each thread computes
  `t(x)` with its own copy of the step budget and its own bail point.
- **The meaning cannot change.** Every term runs exactly the steps it runs in order (its control flow
  does not depend on `s`), so the steps of all threads plus one backward jump per item are added to the
  engine's count, and a step budget smaller than that total bails. Any bail on any thread (a failure in a
  term, a term or partial sum beyond int64, the depth limit, a budget) bails the whole call, after all
  threads have stopped, and the interpreter runs the original loop in order: it produces the first
  failure, the big integer or `!Budget` exactly as before. A loop inside a parallel term runs
  sequentially. Cells and time budgets already keep such code interpreted.
- `AXIOM_PAR_STATS=1` prints `{"par":{"threads":T,"warm":W,"items":I}}` on stderr for each parallel
  dispatch; `AXIOM_PAR_WARM` sets the warm-up steps (the tests use 0, so every such fold goes parallel).
- Threads are POSIX threads on Linux/macOS and `_beginthreadex` on Windows (untested). Each thread's
  stack is sized for the depth it may reach.

This is how the N-Queens benchmark uses all cores: `nqsym(n)` is a `fold` over independent tasks
(first-row x second-row choices), the way record-holding solvers split the search.

### The one documented difference: C stack

The interpreter also stops deep recursion when its C stack use passes a budget (2 MB on Linux), which
reports the environmental limit `F_RESOURCE_LIMIT`. That limit depends on the build: an ASan build of the
interpreter stops near depth 130 where an `-O2` build reaches several thousand. Native frames are much
smaller, so a native run can finish a recursion that the interpreter would abandon for lack of stack. It
is the same kind of difference as a machine with more memory. The reverse cannot happen: when native code
reaches its stack limit or depth 20,000, it bails and the interpreter decides. The semantic depth limit
(20,000 calls) applies to both.

## Trust

A native library is machine code that runs inside the host, like the host itself. Generate it from your
own program with `axnative.py`; do not load libraries from untrusted sources. Linux uses `dlopen`; the
Windows host uses `LoadLibraryW` (untested). The generated C uses GCC/Clang overflow builtins and has a
portable fallback for other compilers.

## Tests

```sh
python3 compiler/tests/test_native.py axiom_adapter/axiom-host [--fuzz N] [--seed S]
```

Every program runs interpreted and native, and stdout, stderr and the exit status must be identical:
targeted programs (`until` with a record state, `fold` over ranges with integer and record accumulators,
nested records, a function value passed to a definition, a range sum past int64, a range past the
sequence limit, `cost` and cells budgets around allocating code, `!Bound`, overflow into big integers, Euclidean `//` and `%`, shifts past 63 bits, bitwise
operations on negatives, Boolean parameters and results, mutual recursion, `need`, `!Div0`, a user failure
matched by the caller, `cost` step counts, a step budget that runs out at exactly the same step, a time
budget, the depth limit), random integer programs with literals near 2^63, folds over ranges and `until`
loops with record states (60 by default; results cross int64 often, so both paths run), every runnable conformance case, the challenge solvers, N-Queens against
the known counts (both versions), check removal at the edges (masked shifts by 0..200 on extreme values,
`a - b` under a known `b <= a`, entry guards for interpreted callers with negative arguments), parallel sums
(with captures, a failing term, a sum past int64, nested folds, a fold that is not a sum, and step budgets
one below and exactly at the parallel total), and the refusal of a mismatched library. The test also checks that native code really
ran (entries and bails), so a pass cannot come from everything silently staying interpreted.

## Measurements (2026-12-01, Linux sandbox, gcc, best of 3)

N-Queens, bitboard with mirror symmetry, written as two mutually recursive AXIOM functions (the version
in `compiler/tests/test_native.py`). C baseline: the classic bitboard loop, `gcc -O3`.

| N | solutions | C | AXIOM native | ratio | AXIOM interpreted |
|---:|---:|---:|---:|---:|---:|
| 12 | 14,200 | 0.005 s | 0.007 s | 1.4× | 0.49 s |
| 13 | 73,712 | 0.021 s | 0.032 s | 1.5× | |
| 14 | 365,596 | 0.108 s | 0.171 s | 1.6× | |
| 15 | 2,279,184 | 0.658 s | 1.16 s | 1.8× | 80.6 s |
| 16 | 14,772,512 | 4.20 s | 6.94 s | 1.7× | |

At N = 15 the native run is about 70× faster than the interpreter. The remaining gap to C splits into two
parts. The AXIOM program makes two calls per candidate (`nqrow` and `nqchoices`) where the C loop makes
one; the same two-function shape written by hand in C takes 0.80 s. The rest, about 1.4× over that C, is
the price of exact semantics: overflow checks, the step count, the depth and stack checks. Removing all of
them (unsafe, measured only) gives 0.95 s.

The same count written with `until` and a record state `{free, total}` (one function, no mirror symmetry,
so about twice the nodes): N = 12 in 0.011 s native vs 0.81 s interpreted, N = 15 in 2.2 s native.

The Euler solvers (14, 72, 78, 301) mostly use lists, records, `grow`, `fold` and `until`, which stay
interpreted, so only their small integer lambdas run natively. Euler 301's brute force over 2^24 values
runs in 2.7 s instead of 4.7 s; Euler 14, 72 and 78 are unchanged within noise (each native entry costs a
`setjmp`, which eats the gain for very small functions).

## Next steps

1. Sequences of integers (`len`, indexing, `grow`/`scatter` tables) as native arrays, with the same bail
   rule for anything that does not fit.
2. Facts from the checker (bounds proven by `need`, ranges, `N`) to remove overflow checks where the
   bytecode alone cannot prove them.
