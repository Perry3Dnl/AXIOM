# Memory allocation and copying (2026-12-07)

Status: implemented and locally executed on x86-64 Linux. This first pass measures the hosted VM
(`axiom_adapter/axiom_vm2.c`), not the standalone ARM64 allocator, Android engine, GPU, or whole apps.
The programs under test are AXIOM. Make/compiler glue remains transitional, as in `tools/check`.

## Reproduce the counters

```sh
make -C benchmarks/memory profile
# Optional sizes:
make -C benchmarks/memory profile N=65536 UPDATE_N=4096
```

This compiles a separate `axiom-host-memory` with `-DAX_MEMORY_STATS`. Set `AXIOM_MEMORY_STATS=1` to
emit one `AXIOM_MEMORY {json}` record to stderr for each VM run, after teardown. Stdout remains the
program's output. Ordinary `axiom-host` builds contain neither counters nor the reporting code.
Diagnostics are private host instrumentation, not an AXIOM capability or a semantic cost measurement.

| Counter | Meaning and limits |
|---|---|
| `objects`, `header_allocations`, `pool_hits` | Successful object creations, split between system allocation and header-pool reuse. Not bytes or all process allocations. |
| `retains`, `releases` | Boxed-value reference-count operations in the hosted VM. Scalar tag checks are not counted. |
| `backing_allocations`, `backing_reallocations` | Successful sequence backing allocations and reallocations, including promotion and fused fill. Virtual ranges have no backing allocation. |
| `backing_requested_bytes` | Cumulative requested sizes of successful backing allocations/reallocations. A reallocation counts its full new size; this is neither bytes copied nor live memory. |
| `backing_live_bytes`, `backing_peak_bytes` | Requested bytes of sequence backing stores owned now, and their peak within this VM run. Includes simultaneous old/new stores during promotion. Excludes allocator overhead/caches, headers, big-number limbs, frames, host buffers and transient movement inside `realloc`; not RSS. Live bytes should be zero after teardown. |
| `frame_calls`, `frame_chunks`, `frame_reserved_bytes`, `frame_zeroed_bytes` | Frame requests, new chunks, cumulative bytes reserved for those chunks, and bytes initialized for frames. Reserved bytes are not a peak or post-run retention measurement. |
| `concats`, `concat_elements`, `concat_backing_bytes` | CATs whose output allocation succeeded, their input element totals and requested output backing bytes. Includes text output concatenations. |
| `push_in_place`, `push_copies`, `set_in_place`, `set_copies` | Attempts at the in-place versus copying paths of PUSH and SETX; failed attempts are included. |
| `copy_elements_requested` | Elements scheduled to copy by CAT, PUSH and SETX. Can include an attempt whose allocation later fails. Excludes slice/sort/promotion copies and libc's internal movement. |
| `peak_vm_cells` | Peak abstract live cells within this VM, including constants. Not physical bytes or `cost()` growth relative to a call. |

Each nested `run_program` reports its own counters with `child:true`. Parent counters are saved and
restored, excluding child work. Peaks are per VM, not the concurrent parent-plus-child total.
All counters are unsigned 64-bit diagnostics; do not treat them as unbounded semantic guarantees.

## Workloads and acceptance

| Program | Work | Independent expected output |
|---|---|---|
| `concat-bytes.axc` | Join a byte collection to itself 32 times; read length and endpoints. | `32*(2*n+14)` |
| `concat-integers.axc` | Join the virtual range `300..299+n` to itself 32 times. | `32*(3*n+599)` |
| `update-snapshots.axc` | Preserve the initial collection while applying 128 single-slot updates through a fold. | Original sum `7*n`, updated sum `7*n+128`, size `n`. |

The first optimization preserves packed scalar storage across CAT. Byte/byte and int64/int64 joins
use bulk copies; mixed packed inputs use an appropriate common width, and bit/bit joins stay packed
even across an unaligned boundary. Boxed or generic inputs keep the original retaining copy.
The result owns fresh storage. Counts, logical capacity, cell budgets and steps remain unchanged.

`RESULTS.json` records raw timed samples and separate diagnostic measurements. The ordinary baseline
host is from commit `011c2b8`; the diagnostic baseline has the same instrumentation but restores that
commit's original CAT path. Both variants use identical bytecode and input, compiled with `cc -O2`.
Timings include process startup, input, and output. One warm-up is excluded, then seven runs are
measured in alternating before/after order without concurrent test/build jobs. These are narrow local
microbenchmarks, not end-to-end or cross-platform speed claims.

| Workload | Before, median ms | After, median ms |
|---|---:|---:|
| Byte concatenation, n=262144 | 46.45 | 2.55 |
| Integer/range concatenation, n=262144 | 52.18 | 32.63 |
| Snapshot control, n=8192 | 5.28 | 5.36 |

The control's small timing difference is not an optimization claim. Exact sample times are retained
in the JSON; repeat on the target machine before drawing application performance conclusions.

Across the 32 byte joins, CAT backing requests fall from **256 MiB to 16 MiB** (16x less). Integer/range
joins fall from **256 MiB to 128 MiB** (2x less). Small output text allocations are also included in the
raw counters. Peak owned sequence backing falls from about **8.25 MiB to 0.75 MiB** for the byte case,
and **8 MiB to 4 MiB** for the integer/range case. Object counts, boxed reference-count operations and
peak logical cells match between variants.

The snapshot workload is a control: its backing allocations and copy counts are unchanged. It still
takes 128 SETX copy paths, scheduling 1,048,576 table-element copies plus the small output text join.
Header pooling already serves 641 of its 658 object creations; additional header pooling is unlikely
to address that copying cost.

## Validation and next work

The fast AXIOM suite includes `compiler/tests/packed_concat.axc`: byte/int64/range/bit joins, signed
limits, empty inputs, nested boxed values, big integers, fractions, Unicode, later writes with saved
snapshots, and exact/one-cell-short budgets. The existing compact-sequence differential suite adds
60 randomized joins with an independent list oracle and compares compact/generic, fusion/fill/bit
switches, and hosted native-library execution. The budget and malformed-bytecode suites also pass.

ASan/UBSan checks run with leak detection disabled: this execution environment's ptrace setup prevents
LeakSanitizer from running. This does not constitute a leak-sanitizer pass. Diagnostic runs check
zero outstanding sequence backing bytes and parent/child counter isolation separately.

Next targets, in order:

1. Explain the snapshot workload's repeated copies; prove last-use ownership before reusing storage.
   Preserve existing snapshots and observable cell/step budgets.
2. Measure retained memory and allocation/copy traffic in the standalone ARM64/Android engine. Its
   size-class free lists, power-of-two capacities and 1 GiB growth chunks need separate instrumentation.
3. Measure mixed-size churn before changing size classes, releasing empty chunks or reducing reference
   counting. Do not infer native speed from the hosted-VM results above.

## Follow-up: packed snapshot copies (2026-12-07)

SETX previously rebuilt every copied sequence element through tagged-value access,
retaining and insertion, even when both source and replacement were packed integers.
It now bulk-copies packed byte/int64/bit storage when the replacement fits its current
representation, then updates one slot. Widening, virtual ranges and boxed values keep
the existing path. The destination still owns fresh storage. No new in-place reuse,
last-use transfer, allocation reduction or Android/native improvement is claimed.

`SNAPSHOT_RESULTS.json` compares published parent `70dc3f1` (the same tree as local
`98de3f7`) against this change with one warm-up
and eleven alternating ordinary-host runs, n=8192, no concurrent test/build activity.
The median snapshot workload falls from **5.38 ms to 1.65 ms** locally (about 3.3x).
It still copies the table 128 times; all diagnostic counters, including backing
allocation bytes, logical cells and retained/released values, are identical. These
are process-level hosted-VM measurements including startup and I/O.

The in-place guard still requires `d == a` and reference count 1. General last-use
reuse would need proof about caller registers, closures and live saved versions,
and must preserve observable `cost()`/cell-budget behavior. This change does not
weaken that guard.

`compiler/tests/packed_snapshot.axc` checks saved versions, first/last positions,
unaligned bit lengths, signed int64 extremes, promotions to byte/int64/boxed storage,
virtual ranges, nested values, and exact/one-cell-short budgets. It passes on both
the parent engine and this engine. The fast suite includes it; the differential
suite adds 60 seeded updates with an independent list oracle, comparing generic,
compact, bit/fill/fusion switches and hosted native-library execution. Both suites
pass locally. The differential suite also passes under ASan/UBSan with leak detection
disabled, as in the first pass; no LeakSanitizer pass is claimed.
