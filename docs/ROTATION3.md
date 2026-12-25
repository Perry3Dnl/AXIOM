# Exact bounded 3D rotations (`axiom.rotation3`)

Use `axiom.rotation3` when a 3D rotation must compose or invert without
rounding. It is a pinned EXONOMS module, not a compiler-wide quaternion type.
Discover the current pin and checked signatures with
`tools/test/build/axcheck --interface axiom.rotation3`.

## Contract

A `Quaternion` is a Hamilton quaternion `{w:I, x:I, y:I, z:I}`, scalar first.
At least one component must be nonzero and each must be in `[-32767, 32767]`.
Within that domain, proportional quaternions represent the same rotation,
including `q` and `-q`. The rotation is active and right-handed: on a vector
`v` it acts by `q (0,v) q⁻¹`. For example `{w:1, x:0, y:0, z:1}` maps
`+x` to `+y` and fixes `+z`.

| Export | Exact result |
|---|---|
| `identity()` | `(1,0,0,0)` |
| `inverse(q)` | The conjugate; it represents the inverse rotation without dividing by the squared norm. |
| `compose(after, before)` | Apply `before` first, then `after`. Divide the components of the Hamilton product `after * before` by their positive common GCD. No sign canonicalization. |
| `matrix(q)` | `{den:N, nums:Seq[I]}` with nine row-major numerators over the shared positive denominator `w²+x²+y²+z²`. The represented matrix acts as `M v` on a column vector. |

`inverse`, `compose`, and `matrix` fail with `!Range` on invalid inputs.
`compose` also fails with `!Range` if the product still exceeds the component
bound after exact GCD reduction: this bounded rotation domain is not closed
under composition. Compare represented rotations, not raw quaternion records
or numerator arrays. No operation performs angle sampling, fixed-point
rescaling, or integer rounding. For example `matrix({w:2, x:0, y:0, z:1})`
represents a rotation whose cosine and sine are `3/5` and `4/5`; callers retain
that denominator or choose their own quantization. Arbitrary real rotations
are not representable by this bounded encoding.

These calls have no effects or shared storage. With `B = 32767`, each arithmetic
intermediate in the Hamilton product and matrix construction has magnitude at
most `4 B² = 4294705156`, well within the signed 63-bit realization. Composition
performs three Euclidean GCDs on nonnegative operands less than `2³²`. In each
GCD the second operand falls by at least a factor of two every two remainder
steps, so recursion is bounded by 64 such steps. These bounds do not cover
subsequent caller arithmetic, such as matrix-vector multiplication.

## Relation to existing math

- `axiom.game.math` samples approximate sine and cosine for binary angles
  (4096 steps per turn, scale 16384). `axiom.game.render` uses these for private
  box yaw/tilt axes and camera yaw/pitch transforms, with scale divisions in the
  renderer. Those are not a reusable general rotation representation and have
  a different precision contract. The renderer is unchanged.
- `core/exact/root2.axc` includes exact **planar** 45° rotations in a cyclotomic
  representation. `core/physics/water/solver.axc` fits an integer planar rigid
  transform in its solver. Neither provides reusable composition of exact 3D
  rotations. The device API reports quaternion samples; it does not implement
  rotation arithmetic.

## Verify

Build with `sh tools/test/build.sh`, then run
`tools/test/build/axiom-test compiler/tests/axiom/rotation3*_test.axc`
(prefix the runner with `qemu-aarch64` on x86-64). Repeat with `--wasm` for
WebAssembly. The fixtures compare with independently derived axis maps and
3–4–5 triangle matrices, including inverse and noncommuting composition, and
check the exact component limit and the rejection of invalid inputs and
unrepresentable products.
