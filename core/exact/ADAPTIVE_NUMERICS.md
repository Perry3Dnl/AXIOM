# Adaptive exact numerics

Status: incremental implementation, not a new language contract.

Mathematical semantics determine the value; representation and execution strategy are optimizer decisions. No arbitrary fixed language width for exact integers. Resource exhaustion is explicit; never silently wrap or approximate. Explicit fixed-width/approximate contracts, where supported, retain their semantics.

## Existing foundations and gaps

- axiom_adapter/axiom_num.c already implements signed variable-length integers with 32-bit limbs and some hardware fast paths. Limb width is an implementation choice, not a mathematical limit.
- axiom_memory is a separate deterministic allocation prototype, not yet integrated with all numerical paths.
- Direct native profiles have bounded scalar/rational paths. Hosted arbitrary precision is not evidence that native has equivalent support.
- core/exact/root2.axc and ui/apps/quantum/qsim.axc use bounded coefficients; the simulator is an application, not a first-class quantum type.

## Migration

1. Specialize existing arithmetic by operand magnitude, preserving exact results and the existing API. Initial multiplication change skips zero products and handles single-limb products in a machine word.
2. Measure allocations and throughput; investigate inline small values, reusable scratch space, capacity tracking, and limb width by target. Do not change ABI without auditing callers.
3. Define shared integer lowering contracts for hosted and native, including promotion on overflow, ownership, failure atomicity and budget behavior. Implement and test x64 and ARM64 paths without requiring a hosted interpreter.
4. Implement exact algebraic coefficient operations using the shared arbitrary-precision primitives; migrate quantum register storage and remove coefficient-width refusal only when equivalent safety is established. Exponential state-vector memory remains; investigate sparse and stabilizer paths where semantics permit.
5. Apply proven algebraic simplification, deferred normalization, operation fusion and parallel execution across applications. Preserve observable failures, side effects, measurement and resource contracts.

## Acceptance

Differential tests against independent integer and algebraic oracles, zero/sign/limb boundaries, allocation failure and lifetime tests, hosted/native parity and benchmarks split by operand size and workload. Report both wins and regressions. No speed claim without measurement. No new tracing GC or mandatory execution layer.

## Exact fraction records

`axiom.fractions` is a pinned module over integer arithmetic, not a change to
`Q`, `/` or the native rational ABI. Discover the current pin with
`python3 compiler/axc.py --interface axiom.fractions`.

- `normalize(n, d)` returns `{num:I, den:N}` representing `n/d`, with
  `den > 0` and coprime parts. Zero is always `{num:0, den:1}`.
- `multiply(a, b, c, d)` returns the same canonical form for `(a/b)(c/d)`.
  Both APIs fail with `!Div0` for a zero input denominator, even in a zero product.
- The exported record type does not enforce canonical form on manually constructed
  records. Pass their parts to these operations to get canonical results.

Normalization starts with the Euclidean remainder, so it does not have to take
an input's absolute value before reducing it. Multiplication first reduces each
fraction and then each opposite numerator/denominator pair. This exhausts all
four pairings: dividing out factors cannot introduce a common factor in a
previously coprime pair. The final products therefore need no further reduction.
For example, `4000000007/4000000009` times `-4000000009/4000000007` is `-1/1`
without forming either large product.

The API imposes no bit bound. In the current axs ARM64 and WebAssembly profiles,
integers are signed 63-bit, and unrepresentable intermediates or results stop with
exit 3, not rounding, wrapping or `!Div0`. Cross-cancellation avoids forming
oversized raw products, but each individually normalized input must still fit
for nonzero multiplication. For example, at that profile's minimum integer `m`,
`(m/-1)(-1/2)` has a representable result but the intermediate `m/-1` does
not fit. This module does not implement native big-integer promotion or provide
parity evidence for other target backends.

Verify with `sh tools/test/build.sh` followed by
`tools/test/build/axiom-test compiler/tests/axiom/fractions*_test.axc` (prefix
with `qemu-aarch64` on x86-64; pass `--wasm` for the WebAssembly profile).
The small-value oracle checks equality by cross multiplication and coprimality
by trial division, independently of the module's normalization algorithm.
