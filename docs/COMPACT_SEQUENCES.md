# Experimental compact sequence storage

The logical sequence is unchanged. Physical storage can be:

* Generic tagged Val slots for all value kinds.
* Byte slots for integers 0..255.
* int64 slots for other machine integers.
* Virtual positive-step int64 arithmetic range (length, first value, step).

SEQ literals and comprehension builders start as byte storage, promote monotonically as required, and materialize an arithmetic range when written. The generic paths still accept every value kind. Reads use seq_get; copying a packed table preserves its representation when possible. All writes keep reference counting and copy-on-write. Promotion does not change logical capacity or cell accounting; a virtual range is charged exactly the same logical cells as a materialized range. Real allocation failure is environmental. The range cardinality guard also avoids wraparound for the full signed 64-bit interval, which now correctly reaches the existing range size limit rather than wrapping to zero.

Bulk fill is a separate guarded bytecode loop optimization: a constant byte comprehension over a virtual range can reserve the same final logical capacity and fill it in one operation. It retains logical step charges and the final loop register state. As with earlier fusion, it is disabled under cost/budget. The existing constant scatter and sum fusion have direct packed byte paths; nonmatching shapes, arbitrary-precision integers and unsupported writes follow the normal VM instructions.

No syntax, opcodes, public runtime ABI, compiler output, native ABI or DHMP changes.

## Reproducible A/B controls

* AXIOM_VM_NO_COMPACT=1: old generic representation and materialized ranges.
* AXIOM_VM_NO_FILL=1: compact representation, but constant comprehension fill disabled.
* AXIOM_VM_NO_FUSION=1: disable all loop fusion (including fill).

The same executable and bytecode run with these switches. Compare native-generic (previous fusion enabled), native-compact-nofill, and native (all enabled). The optimized C byte-array reference is unchanged. Native entries are actual native calls, not virtual step charges. Costs and cell budgets retain the existing logical model; wall-time budgets can naturally respond to faster execution.

The change touches all sequence reads, so the differential tests cover byte/int64/boxed promotion, signed range boundaries, aliasing and repeated writes, nested sequences, booleans, Unicode/UTF8, slicing, sorting, scan, bounds, cells and steps. The CI also runs conformance, budget, scatter, native, loop fusion and sanitized representation tests. Not all physical builders are compact yet (text, concatenation, slice, sort and host observations may still allocate generic slots); this is an incremental representation change.
