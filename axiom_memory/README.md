# AXIOM native memory prototype

This C11 implementation tests the adopted single-threaded memory model. It is an implementation of one runtime subsystem, not AXIOM's language, instruction format, compiler, or AI model. AXIOM programs are not generated as C. No tracing garbage collector is used.

## Implemented

- Stable allocation handles with generation checks on release and slot reuse.
- Ordered block maps: logically contiguous data may occupy nonadjacent physical blocks.
- Growth claims additional blocks without moving existing payload blocks.
- Shrinking returns whole trailing blocks immediately; partial blocks remain owned.
- An occupancy bitmap and free-block stack support local allocation and release, without a global liveness scan.
- Released payload bytes are not erased. One initialization bit per payload byte prevents reads of unwritten/reused bytes.
- Truncation invalidates removed bytes even when a partial block is retained, so regrowth cannot reveal old contents.
- Failed growth due to insufficient blocks leaves the original allocation intact.
- Bounds checks avoid offset-plus-length overflow. Reads validate the complete requested range before modifying caller output.

## Checked and established reads

`ax_read` is the checked path: it verifies initialization of every requested byte, for memory whose state is not known. `ax_read_established` is for allocations the caller has written completely since allocation (the runtime writes every value fully right after allocating it). It validates the reference and range once and copies whole blocks, skipping the per-byte initialization check. Builds compiled with `-DAX_VERIFY_ESTABLISHED` still verify that invariant; the sanitizer test builds use it.

## Run

```sh
make test
make sanitize
```

Requires a C11 compiler and make. Sanitizers require compiler/runtime support.

The tests exercise noncontiguous growth, preservation of unrelated allocations, shrink/regrow, stale references, reused block initialization, exhaustion, out-of-range access, empty allocations, and 10,000 deterministic operations against a separate reference model. Failed host metadata allocation is handled but is not fault-injected by these tests.

## Representation and limits

The caller chooses block size, block count, and maximum live allocation slots at pool creation. This prototype has a fixed physical arena; exhaustion returns a host status corresponding to an eventual AXIOM failure. It does not impose a language-level digit width. Multiple arenas and pool expansion are not implemented.

The physical arena, free lists, metadata, and block maps use host `malloc`, `calloc`, `realloc`, and `free`. Those are native allocation primitives, not a tracing GC. Only metadata maps may move during growth. The byte payload remains in its original blocks. Freed map metadata returns to the host allocator; payload blocks remain in the AXIOM arena for reuse.

Allocation entries and references use the host's `size_t` plus a 64-bit generation counter. This is a prototype backend choice, not a universal AXIOM number width. Exhausted generations retire the slot rather than wrap. References are scoped to the memory pool supplied to each call and are not portable serialized references. Destruction invalidates the entire pool.

The API is single-threaded and byte-oriented. Allocations must be released explicitly by the caller; the eventual contract-based lifetime engine is not implemented. The caller must not forge handles or supply invalid host pointers. There is no raw payload pointer API, so resizing cannot leave an exposed payload pointer dangling.

The initialization bitmap costs one bit per payload byte, separate from one occupancy bit per block. Block maps, allocation entries, and free stacks also consume memory. No zero-overhead or constant-time-for-all-sizes claim is made: growth and release touch affected blocks; reads and writes touch affected bytes. Setup and explicit destruction can traverse pool metadata, but there is no collection pass during ordinary resizing.

## Still to build

Instruction dispatch, value semantics, automatic owner/scope release, type contracts, host services, dynamic arena growth, metadata failure injection, performance benchmarks, exact arbitrary-precision arithmetic, calculator division, trained AI integration, and the binary format. No multiprocessing or concurrency is included.

The calculator design direction is exact finite decimals and fractions where needed, with a configurable approximation precision (working proposal: 34 significant decimal digits). Rounding policy still needs agreement. These numeric capabilities are not implemented in this memory prototype.

Host `AxStatus` enum members are implementation statuses only; numeric AXIOM F-code assignments remain open. `AX_OK` means the memory operation completed. Missing values (`Null`) belong to the future value layer; invalid references and unavailable storage are failures, not Null.
