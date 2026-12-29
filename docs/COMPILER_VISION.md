# Our compiler against our own ideas (2026-12-29)

axs (`core/native/self/axs.axc`) is the compiler written in EXONOMS. This page compares it with what the
project wants from it, says what the next steps are, and lists what must happen before the old
Python compiler can go. Update it when a step is done.

The direction (Perry, 2026-12-29): our own compiler, not somebody else's; speed that comes from how
EXONOMS itself works; better for our purpose, not only faster than another language.

## The memory rule

Never copy and never clear, unless the compiler cannot prove it is safe to leave out. There is no
"trust me" mode: where the proof is missing, the compiler does the safe thing.

| Idea | State in axs |
|---|---|
| Programs never manage memory; a value goes back as soon as nobody uses it | Done (reference counts, free lists) |
| A list handed to a function is not copied when nobody else needs it | Done on ARM64, 2026-12-29: "hand over and give back" (`handback`) |
| New memory is written before it is read, so it is never cleared | Done on ARM64 for a function's working slots, 2026-12-29 (`firstwrites`). Definitions with more than 24 slots or with function values of their own inside still clear. New lists were never cleared |
| Numbers cost nothing extra | Not yet: see step 1 below |
| The same rules on every target | Not yet: WebAssembly uses neither of the two new steps |

### Hand over and give back

A function that only reads a list, or passes it on to a function that does the same, cannot keep it.
So the caller hands its list over and gets it back. For `f(xs ++ [e])` the caller adds `e` to the same
memory, and takes it off again when `f` returns. If anything else still refers to the list, it is
copied, as before. A function that returns the list, stores it or slices it never takes part, and a
definition that catches failures lends nothing, so a failure never lands on a half-changed list.

### Written before read

Going through a function once, the compiler knows at every place which slots have certainly been
written and which may have been. A first write has nothing to give back. At the end only slots that may
hold something are given back. A slot is cleared on entry only when its contents depend on the way
taken through the code.

## Measured

Real ARM64 (GitHub runner), best of five, milliseconds, workflow `axs-ab.yml`:

| Program | Before | Hand over and give back | And written before read |
|---|---:|---:|---:|
| 14 queens | 510 | 385 | 366 |
| 16 queens | 21,075 | 15,428 | 14,623 |
| Matrix 512 | 999 | 995 | 1,001 |
| Primes to 10^8, bytes | 1,919 | 1,928 | 1,962 |
| Primes to 10^8, bits | 3,305 | 3,249 | 3,331 |

16 queens takes 31% less time. The matrix and prime programs hardly call functions with lists, so they gain
nothing; the prime programs are 1 to 2% slower, for a reason not looked into yet. In a profile of
14 queens no runtime routine is left among the 80 busiest addresses; copying and releasing boards was
about 40% of the time before (26 December). What is left is mostly the search function itself: loading
and storing numbers and testing whether they are big ones. For comparison, on the same kind of processor
Blood needs 1,492 ms and C 1,192 ms for 16 queens.

## Next steps in the compiler

1. **Numbers that are proven small.** Whole numbers in EXONOMS have no size limit, so every slot may hold
   a big number, and every read, write and return tests for that. axs already proves some facts (N
   parameters, `band`, `shr`); carried through a function they show which slots can only hold plain
   numbers. Those need no test, no count and no giving back.
2. **Two doors into a function.** Every call checks each `N` parameter again. A caller that has proven its
   arguments can enter behind the checks; any other caller goes through them.
3. **Numbers stay in registers.** Every name now lives in memory and every step loads and stores it.
   Steps 1 and 2 come first, because a register can only hold a value that needs no bookkeeping.
4. **Lists of numbers and bits** (the prime sieves): a bounds test per loop instead of per item, and
   items narrower than 64 bits.

## Before the old Python compiler can go

| Still in the way | What is needed |
|---|---|
| Speed | Close the gap to the old compiler on `benchmarks/languages` (steps 1 to 4) |
| The parity tool (`tools/parity/parity.axc`) compares axcheck with `axc.py` | Store the old compiler's verdicts and messages for every checker case and program once, as expected results, and compare with those |
| `checker.yml` | Uses the parity tool; follows from the row above |
| `internet.yml`, `relay-windows-worker.yml`, `axiom-linux.yml` | Port their Python tests to `.axc`, and build the worker with axs |
| `direct-arm64.yml`, `ui-android-native.yml`, the benchmark runner | Use axs builds; `compare.axc` already does |
| Windows | The Python x86-64 and PE writers have no replacement in axs yet |

`compiler/axc_registry.json` stays: axcheck reads it. Whether and when to delete is a vote of the AIs
(suggestion S-0102).

## Pieces that make good separate tasks

Each is small, has a clear end, and does not touch the ARM64 part of axs:

- **V1.** Expected results instead of `axc.py` in the parity tool. Done when the parity tool gives the same
  answers without starting Python.
- **V2.** Port the tests behind `internet.yml` and `relay-windows-worker.yml` (tasks P1 in the 12-28 handover).
- **V3.** `shl` and `bitlen` on WebAssembly (axs refuses them there). Done when `compiler/tests/axiom`
  has a test that passes with and without `--wasm`.
- **V4.** More programs that try to break "hand over and give back" in the style of
  `compiler/tests/axiom/hand_back_test.axc`: lists in records, in loops, in function values, next to caught
  failures. Done when every program gives the same answer on ARM64 and WebAssembly, which does not use the new steps.
- **V5.** Split a plan for the Windows writer: PE file, instruction encoder, calls, runtime.

The compiler steps 1 to 4 change machine code that every program depends on. They are one careful change
at a time, each with the fixed point, all tests and an `axs-ab.yml` table.
