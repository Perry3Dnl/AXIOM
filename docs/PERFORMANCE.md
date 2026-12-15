# Why C is still faster, and what memory management changes (2026-12-02)

For the subsequent hosted-VM memory profiling and packed-concatenation work (2026-12-07), see
[`benchmarks/memory/README.md`](../benchmarks/memory/README.md). The measurements below are historical.

Measured in the 4-core Linux cloud sandbox (gcc 13, best of 3 unless noted). Profiles: callgrind
instruction counts of the engine, and the C that the former `axnative.py` generated (removed under
native-only, #168), read instruction by instruction.

## The gaps

| Workload | C | AXIOM | ratio |
|---|---:|---:|---:|
| N-Queens 16, 8 symmetries, 1 thread (native) | 1.49 s | 2.62 s | 1.75× |
| N-Queens 16, 8 symmetries, 4 threads (native) | 0.36 s | 0.65 s | 1.8× |
| Segmented sieve 10^9, 2^22 window (native) | 0.75 s | 0.78 s | 1.04× |
| Segmented sieve 10^9, 2^18 window (native) | 0.65 s | 1.90 s | 2.9× |
| Segmented sieve 10^10, 2^22 window (native, one run) | 8.2 s | 10.3 s | 1.26× |

## Where the time goes

**N-Queens (native): memory management is not the cause.** The native search allocates nothing: records,
closures and ranges are plain machine values, there is no reference counting, no boxing, and no bounds
check (there are no arrays). Two things make up the gap:

1. *Exactness checks, about 13%.* Every function entry and loop iteration decrements the step counter in
   memory (`c->left--`, three times per placed queen), and additions and shifts that the range analysis
   cannot prove safe keep an overflow branch. Removing all of them (unsafe, measured only) takes 1 thread
   from 2.62 s to 2.25 s.
2. *How the program has to be written, the remaining ~1.5×.* The C solver keeps the board in a mutable
   array (`board[y] = bit`, one store) and reads six constants from a struct. AXIOM has no mutable array in
   native code, so `nqueens.axc` threads the board through the recursion as two integers of 5-bit hash codes
   (a multiply, a shift and a branch per queen, and a decode at every complete board) and passes 12
   arguments per call, six of which never change (the x86-64 ABI puts six of them on the stack: eight pushes
   per call). Threads scale the same as in C (4.0× vs 4.2× on 4 threads), so thread overhead is not a factor.

**Segmented sieve (native): the marking is C-speed; the per-(prime, segment) bookkeeping is interpreted.**
With a large window the AXIOM run is within 4% of C: the engine's fused scatter marks bits in the same loop
C uses. With small windows (many segments) each base prime costs, per segment, an interpreted scatter step,
a native call (setjmp, argument conversion), a range object, and the offsets comprehension, about 0.3 µs.
That is interpreter dispatch (the bytecode is decoded from varints at every instruction, every value is a
16-byte tagged `Val` with a reference-count check on each register write), not allocation: after the
changes below, allocation no longer appears in the profile and the wall time is unchanged.

**Interpreted code: here memory management mattered.** Before this change every interpreted call did a
`calloc` and `free` of its register file, every record three allocations (header, values, names), every
closure two, and every sequence, record, closure or big number header a `calloc`/`free`. In callgrind, malloc,
calloc and free were about 5% of a native sieve run and much more of call-heavy interpreted code.

## What changed (engine only, `axiom_adapter/axiom_vm2.c`; no bytecode, ABI or semantic change)

1. **Register frames from a reusable stack.** Calls nest strictly, so each frame is the top of a chunk the
   VM owns (16,384 values per chunk, kept until the end of the run). One `memset` replaces `calloc` + `free`.
2. **Pooled object headers.** Freed headers up to 256 bytes go to per-size free lists (16-byte classes, at
   most 4,096 kept per class, per engine thread) and are reused zeroed. Cells, cell budgets, `cost()` and
   every result are unchanged: the pool changes where memory comes from, not what is counted. It is off
   under AddressSanitizer (so use-after-free stays detectable) and with `AXIOM_VM_NO_POOL=1`, the A/B switch.
3. **Records and closures in one block**: header, values and field names in one allocation instead of three
   (records) or two (closures).
4. **One test for "is this value reference counted"** (a bit mask over the kind) instead of five comparisons,
   on every register write and copy.

## Results (best of 3, same machine, same bytecode)

| Interpreted program | before | after | faster |
|---|---:|---:|---:|
| Euler 14, `e14best(300000)` | 0.759 s | 0.541 s | 29% |
| N-Queens 12, mirror (`until` with records) | 0.374 s | 0.277 s | 26% |
| Euler 301, `e301brute(3000000)` | 0.529 s | 0.474 s | 10% |
| Euler 72, `e72count(1000000)` | 0.587 s | 0.525 s | 10% |
| Euler 78, `e78table(1000000, 8000)` | 0.239 s | 0.217 s | 10% |
| Segmented sieve 10^8, interpreted | 0.159 s | 0.146 s | 8% |

Native runs are unchanged within noise (N-Queens allocates nothing; the sieve's remaining cost is
dispatch). Sieve 10^10: 10.6 s before, 10.3 s after, C 8.2 s (single runs).

## What would close the remaining gaps

- **N-Queens:** hoist parameters that are passed unchanged through a recursion into one native context
  (removes the stack arguments), let native code own a small scratch array (the board as `board[y]`, as in
  C), and charge loop steps in batches where an early bail is allowed. Together these target most of the
  1.75×.
- **Sieve with small windows:** a native or fused comprehension over packed tables, so the offsets update
  and the scatter step per base prime run without interpreted instructions.
- **Interpreter in general:** decode the bytecode once into fixed-width instructions (no varint decoding
  per instruction).
