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
ASN ASU8 ASI BAND BOR BXOR SHL SHR POWMOD BITLEN ISQRT REC GET CLOS CALL RANGE LEN IDX SEQ CAT`, and which calls only other
translated functions. A kind analysis over the bytecode must prove the kind of every register the function reads
(registers that may be unset on some path get a definedness flag). The kinds are:

| Kind | Native form |
|---|---|
| integer | one int64 |
| Boolean | one int64, 0 or 1 |
| record of these, e.g. `{free: N, total: N}` | its fields as separate int64 values; nothing is allocated |
| function value created in native code, e.g. `x -> x.k + n` | its target is known statically; its captures are separate values, and a call of it is a direct call |
| range `a..b by k` | (first, step, count); `len` and indexing are arithmetic; no list is built |
| sequence argument (`Seq[I]` passed in by the interpreter) | one pointer to a read-only descriptor of the engine's packed table (bytes, int64, bits or a range); `len` and indexing (out of range bails) only |
| sequence built in native code (`[a, b]`, `xs ++ ys`, integers) | (region, n, stamp): the first n cells of a region in a per-thread arena; see "Sequences built in native code" |
| table built and changed in native code (a comprehension, `scatter`, `t[i] = v`) | (header, n): one block of bits, bytes or int64, the width chosen from the values it can hold; see "Tables" |

Parameter and result kinds come from the body's own uses and from the translated callers. So the loop
that `until`, `fold` or a comprehension compiles to, together with its lambdas and its record state, runs
as plain machine code: GPT's `until` version of N-Queens allocates nothing natively.

The engine enters native code at functions whose parameters are integers, Booleans or sequences, and
whose result is an integer, a Boolean or a range. A sequence parameter is inferred when the body indexes
it or takes its length and nothing else gives it a kind, and only in **loop-free** functions (per-element
callbacks: a `scatter` step that looks up `ps[q]` and returns `o[q]..hi by p`, a comprehension body).
A loop over a whole table passed in by the engine stays interpreted, where the VM runs its common shapes
fused over the packed storage; a table the function builds itself is native (see "Tables"). At entry the engine passes a sequence only if
its storage is packed (byte, int64, bit or range); a generic table (big integers, text, records) is
interpreted. The table is borrowed: the caller holds it and native code neither writes nor allocates.
A range result is built by the engine exactly as RANGE builds it (same storage, same cells); such a
function counts as allocating, so it is not entered while cells are observed. A parameter the body never
reads is accepted with any value (`'x'`). Functions that take or return records or function values are
only called from other native code. Library ABI 3 (`axiom_native.h`): parameter kinds `s`/`x`, result
kind `r` in `ctx->out`.

Not translated (yet): sequences of anything but integers, `grow` tables, tables returned or stored in records, text,
`==` on records, effects, failure matching inside the function (`try`; the caller can still match a
failure: see below), `cost`, `budget`, rationals.

### Sequences built in native code

A search that carries its path (`board ++ [b]`, `path ++ [q]`) copies the whole path at every step in
the interpreter. C would keep one array and overwrite row k on the way down. Native AXIOM gets the C
array's speed without ever changing a value:

- `xs ++ [v]` writes v into the cell right after xs, in xs's own region. Siblings in a search
  (`xs ++ [a]`, then `xs ++ [b]`) reuse the same cell, because by then the first is no longer read.
- That reuse is only right while nothing still reads the sequence whose cells were overwritten, and
  that is checked rather than assumed: every write stamps its cells with the region's next clock value
  and sets the region's top (the end of the cells written last). A sequence (region, n, stamp) is intact
  exactly while n is at most the top and its last cell carries a stamp no newer than its own. An
  overwrite below its end either lowers the top below n, or, to grow back past n, rewrites its last
  cell with a newer stamp. Every read, `len` and `++` checks this; a sequence that is not intact bails,
  and the interpreter, which copies, runs the call. So `x = b ++ [1]; y = b ++ [2]; x[3]` is correct
  too: natively it bails at `x[3]`.
- A region that runs out of room gets one larger successor, made once; a sequence that outgrows its
  region is copied to the start of that successor, which is then reused like any region. A search that
  crosses the boundary copies once per step across it and allocates nothing more.
- Regions live in a per-thread arena (at most 256 MB, else bail) that every entry from the engine starts
  empty. No entry takes or returns a native sequence, so none outlives the native call. A sum whose
  terms capture a native sequence stays serial (the arena belongs to one thread). Building a sequence
  counts as allocating, so such functions are not entered while cells are observed.

Self-avoiding walks of 17 steps (46,466,676 walks, the path as a sequence, `seen` scans it): 465 s
interpreted, 2.9 s native, 1.3 s for the same search in C with one array. N-Queens with the board as a
sequence runs as fast as the earlier version that packed the board into two words of 5-bit hash codes
(3.5 s against 3.4-3.5 s at N = 16), and its source no longer needs the hash trick.

### Tables

A table that a function builds (`[1 | i <- 0..k]`), changes (`scatter`, which compiles to `t[i] = v`
in a loop) and reads (`t[i]`, `len`, `sum`) is one block of memory, (header, n), in the per-thread arena.

- **Width from proof, not from a type.** The translator's range analysis finds every value the function
  can store. Only 0 and 1: one bit per item. Up to 255: bytes. Otherwise int64. A store that could still
  leave the width (a value the analysis bounded only loosely) is checked and bails. A sieve's table of
  0/1 flags is eight times smaller than C's byte array, so at 10 million it stays in the processor's
  caches. This is the engine's own bit table, chosen the same way.
- **In place only where nothing else can see it.** Liveness shows whether any other register that may
  hold a table is still read after a write. If none is, the write is in place, as the interpreter does
  when the reference count is 1. Otherwise the table is copied first, so `u = scatter(t, ...)` leaves
  `t` unchanged.
- **Lent, not shared.** A call receives the table as a borrowed read-only sequence (also inside a record
  or a closure's captures). A table may be returned, kept in a record (a `fold`'s state) or captured by
  a closure. A callee only returns tables it made, never what it borrowed: a function whose result could
  hold a borrowed sequence stays interpreted, since the caller's table behind it could later change in
  place. The width travels in the table's header: code reading a table it did not make reads the width
  there; code that made it knows it as a constant.
- **Origins instead of counts.** Every table is labelled with the instructions that may have made it (a
  literal, a copying write, a call's result), through moves, records, closures and loops
  (`table_origins` in `compiler/axfacts.py`). Two registers whose origins are disjoint never hold the same
  table. A write is in place when no register still live may hold the same table; a table is freed where
  its register dies (also on the edge out of a loop) when no register still live may hold it. What is not
  proven free is freed when the engine next enters native code. Stack sequences that die at the top of the
  arena give their room back the same way. So a `fold` whose state carries a table runs in constant
  memory: each step's new table replaces the old one, which is freed.
- **Whole loops at once, with the steps counted up front.** Three loop shapes run as one operation when
  the budget left covers all their steps (otherwise the loop runs item by item and runs out at the same
  step as the interpreter):
  - a comprehension of a constant over a range fills its items with one `memset`;
  - a `sum` over a table counts bits 64 at a time, or adds bytes without an overflow check per item
    (fewer than 2^56 bytes cannot overflow), checking the total once;
  - a scatter's writes over a range `a..b by p`: a range runs one way, so its two ends inside the table
    prove every index between them. The loop then reads, calls the value function and writes with no
    check per item. The value function must take no steps of its own (no loop, no call).
- **The step budget in a register.** A table write is a byte store, and C lets a byte store alias anything,
  so with the budget in memory every iteration would store it and load it back. Each looping function now
  keeps its budget in a local, writes it back before a call, a return or a steps-out, and needs nothing on
  a bail (the engine reruns the call from its own count).

Prime count at 10 million (`benchmarks/prime-count`, x86 sandbox, best of 15, whole process):

| | odd sieve | dense sieve |
|---|---|---|
| native, first table version (bytes, per-item checks) | 78 ms | 108 ms |
| native, bits + whole-loop shapes + budget in a register | 10.0 ms | 20.5 ms |
| interpreter (its fused loops over bit tables) | 9.9 ms | 19.9 ms |
| C reference (byte flags, `cc -O3`) | 20 ms | 42 ms |

**Constants beyond int64.** Arithmetic on literals is computed exactly at translation time, as the
engine's unbounded integers (`fold_constants`, shared with the range analysis). `0 - shl(1, 63)` is
-2^63 even though `shl(1, 63)` does not fit in int64: a constant beyond int64 needs no code when only such
folded instructions read it. Before, it bailed.

Segmented sieve (`benchmarks/segmented-sieve`, same machine): with tables in the `fold` state, returned by
`baseprimes` and captured by the marking closures, `segbytes` and `segbits` run as one native call.

| | segbytes 10^8 | segbytes 10^9 | segbits 10^7 |
|---|---|---|---|
| native before (callbacks only) | 106 ms | 2.0 s | 2.7 s |
| native now | 68 ms | 0.76 s | 0.14 s |
| C reference, bit window | 63 ms | 0.77 s | 8 ms |

`segbits` builds a list of every mark position before scattering it into words, so it does far more work
than its C counterpart; `segbytes` is the program that matches C's loop.

Native and interpreter now tie on prime count because both run the same three loops over the same bit table. The
native gain is that the whole function, not only those loops, is machine code. Programs whose loops are
not one of the three shapes are where this will show.

### Shared facts (`compiler/axfacts.py`)

The analyses above (kinds, exact intervals, table widths, liveness, alias classes of tables, the call
graph) live in `compiler/axfacts.py`, apart from any code generation, so that every native backend reads
the same proofs about the same bytecode: this one (C through gcc) and the direct ARM64 compiler in
`core/native/arm64`. Each fact is a proof. A backend may add runtime guards, and it decides what a failed
guard does: here a bail (the interpreter reruns the call exactly), in a direct backend the AXIOM failure
or a refusal to compile. `python3 compiler/axfacts.py prog.axiom` prints the facts as JSON: per function,
the kind of every register, its interval before every instruction, the table width, `live_out` and the
functions it calls.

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
- After a bail, the next 2^b entries of that function are interpreted (b = its bails so far, at most
  30), then native code is tried again. A call pattern that keeps bailing costs one wasted native attempt
  per doubling. A function whose large calls need big integers while its small calls fit keeps running
  the small ones natively, including inside the interpreted large call: `fib(100)` is interpreted only
  near the top of the call tree, where the values pass 2^63, and the subtrees below run natively.
- Running out of steps is not a bail. Native code checks the step budget only at backward jumps,
  entries on call cycles and returns, so it notices late, but nothing it did on the way failed (a failure
  bails at once). The interpreter would run the same steps and stop where the budget ends, so the engine
  fails the budget there itself (`!Budget`, exactly as the interpreter would, step count included)
  instead of interpreting the call again, and the function stays native. A search that tries many
  budgeted attempts keeps its speed: 300 budgeted runs that mostly run out took 2.6 s (each one
  interpreted again) and now take 0.13 s.
- `powmod(b, e, m)` on int64 arguments always fits (the result is below |m| ≤ 2^63) and uses 128-bit
  products, so it bails only where the interpreter fails or rejects: `m = 0` (`!Div0`) and `e < 0`.
- `bitlen(n)` on an int64 always fits (at most 63); it bails only on `n < 0`, which the checker rejects.
- `isqrt(n)` on an int64 always fits (below 2^32); it bails only on `n < 0`, which the checker rejects. On
  x86-64 and ARM64 the processor's square root instruction (on a double) gives a guess, and two integer
  loops correct it to the exact answer, so rounding in the double can never change the result.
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

- **Step checks.** Every step is still counted, but only some are checked against the budget. A step
  decrements `c->left`, which may go below zero (as `int64_t`; the wrapper sets aside any budget above
  2^62 for the call, so it never wraps). The check sits where execution can repeat: every backward jump,
  the entry of every function on a call cycle, and every return to the engine or to a parallel sum.
  Between two checks only a bounded acyclic path runs, so a run that takes more steps than the budget
  allows still bails, and the interpreter reruns it and stops at exactly the right step. A run that
  returns has taken exactly the steps it would have taken interpreted. A function entry's step is taken by
  the caller just before the call, so it merges with the caller's own steps.
- **Inlined lambdas.** An unchecked function on a call cycle (the lambda of an `until` or `fold` whose
  body recurses) is marked always-inline. The checked function that calls it then calls itself directly
  in C, and the C compiler inlines that recursion a few levels deep, as it does for the C reference.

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
  start a thread. The remaining items are taken in chunks (about 32 per thread, one at a time when there
  are fewer) from a shared counter by `AXIOM_THREADS` threads (default: the processors online;
  `AXIOM_THREADS=1` turns this off). Each thread computes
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

### Parallel until: a recursion that adds up independent results

A backtracking count is usually written as a loop over choices that adds up what each choice leads to:

```
until(x -> x.free == 0,
      x -> {free: band(x.free, x.free - 1),                    # the next choice
            total: x.total + count(..., band(x.free, 0 - x.free), ...)},   # what this one leads to
      {free: free, total: 0}, rows).total
```

Nobody split this into tasks by hand, but its meaning already allows it. `axnative.py` recognizes an
`until` whose step function is straight-line code returning a record in which:

- one field (the sum) is the old sum plus terms, through a chain of additions, and is read nowhere
  else, not by the step and not by the condition;
- every other field (the driver: here `free`) is computed without calls and without the sum.

Then the loop is two loops. The driver runs alone first, which is cheap: it lists the states the loop
passes through and checks the condition and the `until` limit at each, as the loop would. The terms are
then computed for those states in parallel, exactly as in a parallel `fold`, and added to the sum. The
term of a state is the step function run with the sum set to 0, so it is the same code. Steps are the
same as in order: the driver takes the condition and backward-jump steps and each term the step
function's entry and everything below it. Any bail bails the whole call (the interpreter runs the loop in
order), and a step budget that runs out in the driver is a plain bail too, since a term still to come
might fail first.

Each recursive call is such a loop, so where should it split? Any loop may go parallel once it has taken
2,000,000 steps (`AXIOM_PAR_WARM`), so the first loop that turns out to be big splits, and everything
below it runs sequentially in the threads. Testing that at every loop of a deep recursion would cost
the tight inner levels about 15%, so the test is only in a second copy of each function on such a cycle
(`f..._s`), which calls go to within 12 levels of the engine's entry; deeper calls go to the plain
version, which is the code that ran before. On 4 cores, N-Queens N = 16 with the plain mirror search
(`nqmirror`, no hand-made tasks) went from 4.0 s to 1.3 s, with the same count and step count; one
thread is unchanged within noise. Sites whose state or captures hold a native sequence stay serial.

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

## Measurements (2026-12-02, Linux sandbox, 4 cores, gcc, best of 3)

N-Queens, `benchmarks/nqueens` (full table and method there). AXIOM native against C with the same
algorithm; counts checked against the known values; AXIOM includes host start-up.

| N | C mirror | AXIOM mirror | C 8 symmetries | AXIOM 8 symmetries | C 4 threads | AXIOM 4 threads |
|---:|---:|---:|---:|---:|---:|---:|
| 15 | 0.719 s | 0.821 s | 0.293 s | 0.501 s | 0.076 s | 0.131 s |
| 16 | 4.418 s | 5.096 s | 2.030 s | 3.357 s | 0.500 s | 0.861 s |
| 17 | 33.32 s | 39.05 s | 14.30 s | 24.11 s | 3.51 s | 6.11 s |

Mirror is now 1.15x C (1.46x before this round, 1.8x two rounds ago); 8 symmetries 1.65x (1.79x).

### Where the time goes (mirror, N = 16, one thread)

The C reference was rebuilt with AXIOM's run-time duties added one at a time (`benchmarks/nqueens/duties.c`,
same machine, best of 5):

| C mirror solver plus ... | time | |
|---|---:|---|
| nothing (the reference) | 4.6 s | |
| `until`'s iteration bound and a rows parameter | 4.8 s | +4% |
| a context pointer and depth check | 4.7 s | noise |
| a checked step budget at every step (as AXIOM did) | 6.2-6.5 s | +35% |
| the same steps, checked only once per call | 4.8 s | +4% |
| overflow-checked sums | +0.4-0.7 s | |
| no recursive inlining by gcc | +1.2 s | |

AXIOM generated code sat on the "checked at every step, no recursive inlining" line (6.7 s): the C it
emits is as good as hand-written C with the same duties. This round removed the two big items without
changing any count: deferred step checks (6.7 to 6.4 s) and inlining the `until` lambdas so gcc unrolls
the recursion (6.4 to 5.1 s). Things measured and left out: hoisting the 6 constant parameters of the
8-symmetry search (1%, within noise, not worth the analysis), and proving the `until` counter and the
sum cannot overflow (no measurable gain once the steps were cheap).

The 8-symmetry solver keeps a 1.65-1.8x gap. Its board was two 64-bit words with a hash per row (about
8% of its time; C writes `board[row] = bit`); it is now a plain sequence kept in place natively (see
"Sequences built in native code"), at the same speed: the stamp checks cost what the hashing did. gcc
also does not inline its 12-parameter recursion the way it does the C one.

## Next steps

1. `grow` tables and tables passed between native functions by value; bounds proofs for loops that are
   not one of the whole-loop shapes (an index proven inside the table by the loop's own range).
2. Facts from the checker (bounds proven by `need`, ranges, `N`) to remove overflow checks where the
   bytecode alone cannot prove them.
