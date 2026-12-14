# Experimental compact sequence storage

The logical sequence is unchanged. Physical storage can be:

* Generic tagged Val slots for all value kinds.
* Byte slots for integers 0..255.
* int64 slots for other machine integers.
* Virtual positive-step int64 arithmetic range (length, first value, step).
* Bit slots for tables of 0/1 (8 per byte).

SEQ literals and comprehension builders start as byte storage, promote monotonically as required, and materialize an arithmetic range when written. The generic paths still accept every value kind. Reads use seq_get; copying a packed table preserves its representation when possible. All writes keep reference counting and copy-on-write. Promotion does not change logical capacity or cell accounting; a virtual range is charged exactly the same logical cells as a materialized range. Real allocation failure is environmental. The range cardinality guard also avoids wraparound for the full signed 64-bit interval, which now correctly reaches the existing range size limit rather than wrapping to zero.

Bulk fill is a separate guarded bytecode loop optimization: a constant byte comprehension over a virtual range can reserve the same final logical capacity and fill it in one operation. It retains logical step charges and the final loop register state. As with earlier fusion, it is disabled under cost/budget. The existing constant scatter and sum fusion have direct packed byte paths; nonmatching shapes, arbitrary-precision integers and unsupported writes follow the normal VM instructions.

The compact representation itself changed no syntax, opcodes, public runtime ABI, compiler output, native ABI or DHMP. (A later C-generating native ABI that read these layouts has since been removed under native-only, #168.)

## Reproducible A/B controls

* AXIOM_VM_NO_COMPACT=1: old generic representation and materialized ranges.
* AXIOM_VM_NO_FILL=1: compact representation, but constant comprehension fill disabled.
* AXIOM_VM_NO_FUSION=1: disable all loop fusion (including fill).
* AXIOM_VM_NO_BITS=1: byte slots instead of bit slots for 0/1 tables (see below).

The same executable and bytecode run with these switches. Compare native-generic (previous fusion enabled), native-compact-nofill, and native (all enabled). The optimized C byte-array reference is unchanged. Native entries are actual native calls, not virtual step charges. Costs and cell budgets retain the existing logical model; wall-time budgets can naturally respond to faster execution.

The change touches all sequence reads, so the differential tests cover byte/int64/boxed promotion, signed range boundaries, aliasing and repeated writes, nested sequences, booleans, Unicode/UTF8, slicing, sorting, scan, bounds, cells and steps. The CI also runs conformance, budget, scatter, native, loop fusion and sanitized representation tests. Not all physical builders are compact yet (text, slice, sort and host observations may still allocate generic slots); this is an incremental representation change.

## Packed concatenation (2026-12-07)

The hosted VM's CAT now keeps scalar inputs packed: bit + bit stays bit-packed, any byte input widens
bits to bytes, and any int64 or virtual range input uses int64 output. Byte/byte and int64/int64 joins
copy their backing arrays in bulk. Ranges materialize into int64 slots. If either input uses generic
tagged values, the output stays generic and retains each boxed element as before. Empty generic inputs
also use that conservative fallback. Text remains generic.

The result always owns a fresh backing store. Neither input is modified or borrowed, including when
the two inputs are the same object. Capacity, object counts, logical cells and step charges are
unchanged. Later writes retain the existing promotion and copy-on-write rules. There is no syntax,
bytecode, native ABI or language-contract change. AXIOM_VM_NO_COMPACT=1 retains the generic path.

See `benchmarks/memory/README.md` for measurements, diagnostic counters and remaining work. These are
hosted-VM results; the standalone ARM64 allocator and Android engine are separate implementations.

## Bit slots (0/1 tables)

A constant fill of 0 or 1 over a range (`[0 | i <- 0..n]`, `[1 | i <- 0..n]`) stores the table as bits;
everything it held before the fill must be 0/1 too. Writing any other value promotes it (bit → byte →
int64 → generic, monotone), so the logical sequence never changes. The fused constant scatter sets or
clears bits (strided over a range), and the fused additive fold (`sum`) is a population count. Logical
slots and cells are those of the byte table (one cell per slot), so `cost()` and cell budgets are
unchanged; only physical memory shrinks 8×. Bits past the length may be stale and are never read.

A sieve written with byte flags is therefore bit-packed physically: the odd sieve to 10^8
(`benchmarks/prime-count`) went from 0.28 s and 50 MB to 0.15 s and 7.5 MB, and the segmented sieve
(`benchmarks/segmented-sieve`) is compared with a C bit window. `AXIOM_VM_NO_BITS=1` keeps byte slots
(A/B control); the differential tests run with and without it.

## Fused loops from the first iteration

A planned loop (fill, constant scatter, additive fold) is now also entered at its test when execution
falls into it, not only at its first backward jump, so a short inner loop (a few writes per scatter
element) runs no interpreted iteration at all. Steps are charged exactly as before (two per iteration).
