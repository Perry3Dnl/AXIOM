# Diagnostics for self-correction

Status: implemented and executed locally (2026-12-02), `compiler/tests/test_diagnostics.py`.

AXIOM programs are written mostly by models that read the checker's errors and try again. An error is
useful to that loop when it says what was required, what was known, and a concrete case that breaks it.

## Checker errors

**Signature mismatch.** An exported definition whose body can fail or act beyond its signature:

```
f.axc: line 1:8: exported f can fail with !Range, which its signature does not declare (declared: none; inferred: !Range)
  !Range: `need m >= 2 !Range` at line 3:3 is not proven
    needs m >= 2; known: n >= 0, k >= 0, n == k + m; not ruled out: k = 0, m = 0, n = 0
  fix: add !Range to the signature, handle the failure inside, or prove the check
```

Effects read the same way: `(declared: none; inferred: @Net)` and `@Net: from a call to dhmp_close at line 1:52`.
A leading need on the parameters is reported as a precondition (callers that cannot prove it get the failure).

**Linear facts.** An `I` index, a range step, a shift count, a `powmod` exponent, a `bitlen` or `isqrt` argument and an
assertion `e : N` add `needs …; known: …; not ruled out: …` when the goal is linear in named values.

The counterexample comes from Fourier–Motzkin elimination with integer back-substitution over the facts
about named values, and is checked before it is shown: it satisfies every fact listed and breaks the goal.
It is a counterexample to what the checker knew, which can be less than what is true of the program; the
fix is then a `need`, a condition, or `as N` that states the missing fact. When no integer case is found
(none exists, or the search gives up) the line has no `not ruled out` part.

## Runtime failure sites

An unhandled failure is reported by the console host with the function index and byte offset of the
instruction that raised it, in the innermost interpreted call:

```
{"status":"failed","issue":"!Range","instruction":0,"function":1,"at":11}
```

`axc.py SOURCE --where=1:11 --program=PROGRAM.axiom` recompiles the source (the same source gives the same
bytes; `--program` checks that) and names the check:

```
{"format": "axiom-where/1", "function": "f", "line": 1, "col": 10, "kind": "need", "check": "need n <= 9 !Range", "fail": "!Range"}
```

A failure that was handled (`? !F -> …`) clears the site, so a later failure is never reported at a stale
place. The site is diagnostics only: `AxRunResult.failure_site`, `failure_function` and `failure_offset`
are appended to the result and never change execution. A failure raised inside native code is reported at
the interpreted call that entered it.

## Failure tags

Distinct failure modes get distinct names, so a caller can tell bad input from an exhausted method. User
failures cost nothing in the engine (they are named codes, not opcodes). The challenge solvers use
`!Range` only for input outside the domain; Euler 99 uses `!Precision` when 8,192 bits cannot separate two
powers, Euler 60 `!Unproven` past the Miller–Rabin proof bound and `!NotFound` when no answer lies below
the search limit, Euler 107 and 83 `!Shape` for a malformed matrix and `!Disconnected` for a network
without a spanning tree.
