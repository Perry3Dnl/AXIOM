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
after the run.

## What is translated

`axnative.py` reads the program's bytecode (not the source) and translates each function whose every
instruction is one of `LINT LBOOL MOVE ADD SUB MUL IDIV MOD NEG EQ LT LE NOT EVEN JMP JF JT CALLF RET FAIL
ASN ASU8 ASI BAND BOR BXOR SHL SHR`, and which calls only other translated functions. A type analysis over
the bytecode must prove that every register the function reads holds an integer or a Boolean at that
point (registers that may be unset on some path get a definedness flag). Parameters and results get a
kind, integer or Boolean, from their uses and from the translated callers.

Lambdas count too: `x -> x * 3 + 1` passed to `until` or `fold` is a function of its own in the bytecode,
and is translated when it qualifies. The loop that calls it stays interpreted.

Not translated (yet): sequences, text, records, closures created or called inside the function, effects,
`try`/failure matching inside the function (the caller can still match a failure: see below), `cost`,
`budget`, rationals.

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
- The engine enters a native function only when every argument has the compiled kind (an integer that
  fits int64, or a Boolean). A big integer argument is interpreted.
- Steps are counted exactly as the interpreter counts them: one per function entry and one per backward
  jump. So `cost(f).steps` is identical, and a step budget runs out at the same step (native code bails
  just before the step that needs a budget check; the interpreter takes it). While a time budget is
  active, native code is not used, because the clock is read every 1024 steps.
- The library embeds the complete program bytes. The host refuses a library made from other bytes
  (`F_NATIVE_MISMATCH`), and the engine also ignores such a module.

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
targeted programs (overflow into big integers, Euclidean `//` and `%`, shifts past 63 bits, bitwise
operations on negatives, Boolean parameters and results, mutual recursion, `need`, `!Div0`, a user failure
matched by the caller, `cost` step counts, a step budget that runs out at exactly the same step, a time
budget, the depth limit), random integer programs with literals near 2^63 (60 by default; results cross
int64 often, so both paths run), every runnable conformance case, the challenge solvers, N-Queens against
the known counts, and the refusal of a mismatched library. The test also checks that native code really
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

The Euler solvers (14, 72, 78, 301) mostly use lists, records, `grow`, `fold` and `until`, which stay
interpreted, so only their small integer lambdas run natively. Euler 301's brute force over 2^24 values
runs in 2.7 s instead of 4.7 s; Euler 14, 72 and 78 are unchanged within noise (each native entry costs a
`setjmp`, which eats the gain for very small functions).

## Next steps

1. Closures created and called in the same function (the loops of `until`/`fold`/`grow`), so a whole loop
   is native, with records of integers kept as separate machine values.
2. Sequences of integers (`len`, indexing, `grow`/`scatter` tables) as native arrays, with the same bail
   rule for anything that does not fit.
3. Facts from the checker (bounds proven by `need`, ranges, `N`) to remove overflow checks where the
   bytecode alone cannot prove them.
