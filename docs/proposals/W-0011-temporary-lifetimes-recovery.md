# W-0011 recovery review: temporary lifetimes in `axs`

**Decision: split.** W-0011 asks for a measurable, safe lifetime improvement with
native correctness tests. It was blocked by three sessions ending without a
result: C-0078 reported an OpenAI rate limit, C-0083 reported no Claude credits,
and C-0086 exited without a result but retained a patch. The records do not
say why C-0086 failed to report. None of these events established a compiler
blocker. This review does not complete W-0011 or adopt C-0086's implementation.

## What the retained patch shows

The offline bundle identifies the patch as C-0086 in `review-patch-from`;
`git apply --check` succeeded against the bundled base. The patch adds six
assertions in an AXIOM test and walks the flattened, resolved `axs` op list.
For each `LOAD`, it scans ahead up to 16 ops for a same-slot `STORE` or a
`RET`, bailing out at a label, jump, failure, frame entry or other access to
that slot. It handles the less obvious direct readers: parameter checks and
both operands of `IDXS`. The rewritten list goes to both ARM64 and WebAssembly
emission. The patch includes no measurement report.

In the current emitter a slot and its loaded stack value both own a reference;
`MOVE` instead transfers ownership and clears the slot. For concatenation,
removing the extra owner can let the left sequence grow in place. The patch's
fold test exercises repeated replacement, while the other cases check an
aliased snapshot, both branch paths and a capture reused across a backedge.
That is useful behavior coverage, but it does not directly establish which
loads were moved or catch every future opcode that reads a slot.

## Checks run in this review

- Baseline `axcheck` accepted both the patched compiler source and the retained
  test source. The local engine bootstrap compiled the patched `axs`. Two more
  generations under `qemu-aarch64` were byte-identical to that executable.
- Baseline and patched `axs` each compiled the same checked fixture to ARM64
  ELF and WebAssembly. All six assertions passed in each of the four runs
  (ELFs under `qemu-aarch64`, Wasm through `node web/wasm/run.mjs`). The tests
  therefore do not distinguish optimized from unoptimized code by output.
- `readelf -l` showed the executable segment file extent shrink from `0xc564`
  to `0xc198`. Both segments start at offset 0 and `axs` starts instructions
  at `0x200`, so subtracting the header and dividing by four gives **12,505
  → 12,262 emitted ARM64 instruction words** (including runtime and test
  code). Both ELF files remained 56,904 bytes because the data offset stayed
  at `0xd000`. Wasm module bytes went from 54,170 to 53,603. These are static
  measurements, not executed instruction counts or peak memory measurements.

This was a focused offline check, not a full backend regression run. Live PR
and issue context, including PR #15, was unavailable in the bundle.

## Two independently testable follow-ups

1. **Lock in lifetime behavior on the unchanged compiler.** Reuse and refine
   the retained AXIOM fixture. Run it through the shared checker and the
   ordinary ARM64 and Wasm test workflows; assert repeated accumulator
   replacement, the original snapshot and extended value, both join paths,
   and repeated reads of a captured sequence. No compiler change is needed
   for this deliverable.
2. **Optimize one exact ARM64 accumulator update.** In the native path only,
   consider the contiguous pattern `LOAD s; LOAD i; SEQNEW 1; CAT; STORE s`
   with `i != s`, which the existing singleton sequence parser and fold body
   lowering can generate. Transfer the first load to the stack instead of
   retaining. In this window there is no intervening slot read of `s` or
   control transfer on the success path; the `STORE` replaces the cleared
   slot before the loop backedge. Other owners still prevent in-place
   mutation. Do not change other patterns or Wasm lowering. Compare baseline
   and candidate ARM64 instruction words on a small, independently checked
   fold fixture with identical expected output, and include an alias
   near-miss that must not be rewritten (read `s` again before replacement).
   This deliverable must be verifiable without task 1's suite.

Keep W-0011 blocked until both follow-ups are verified. Reopen it for integration
and rerun the lifetime suite against the integrated change. The broad C-0086
pass is evidence of opportunity, not the proposed implementation for the split.
