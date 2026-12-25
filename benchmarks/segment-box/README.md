# W-0019: closed segment–AABB vs. renderer shadow culling

Run from this checkout with `sh benchmarks/segment-box/run.sh`. It bootstraps
`axs1` and `axcheck` with the existing `tools/test/build.sh` if needed (requires
`qemu-aarch64` on non-ARM64 Linux), checks the EXONOMS fixture, compiles it to
Wasm, and runs it with the repository's Node host. It also diffs the private
`gsep` and helper definitions against their fixture snapshot and checks that
`gblock` uses doubled half-extents for the plain box branch. No renderer or
shared-core production code is changed. PR #15 and live PR/issue status were
not available offline.

## Contract and oracle

`closed` tests whether any point of `l + t*v`, `0 <= t <= 1`, lies in the
closed box `[-h,+h]`. Inputs are integer coordinates in the box frame; the
caller translates the start and supplies nonnegative half-extents. Touching
counts, reversed endpoints agree, and zero segment lengths and zero extents
are valid. No geometric epsilon, rounding, or division. The test compares
midpoint projections on the three box axes and the three crosses of a box axis
with the segment direction. These are the pairwise generator normals of the
box-minus-segment Minkowski sum. In degenerate cases the zero axes impose no
extra constraint; the same weak inequalities follow by taking the limit of
boxes with positive extents.

The oracle instead intersects the parameter interval with three slabs, using
positive-denominator rational bounds ordered by cross products. A parallel
axis either leaves the interval unchanged or rejects it. It covers closed
face, edge and vertex contact (including endpoint contact), parallel misses,
point segments, point and flat boxes, and reversal. `axiom.test` reports 26
passing checks. In both workloads, `closed` agreed with the slab oracle and
never disagreed with its reversed query. The shadow snapshot agreed with the
separate slab run on the *quantized* segment in both directions for every
workload input. The comparisons use exact bounded integer calculations on
these fixtures, not a floating reference. The closest renderer alternative,
`map_hit` with `slab_lo/hi` in `render.axc`, returns a quantized depth for a ray
rather than a closed segment decision. No matching reusable predicate was
found in the bundled EAM modules or native EXONOMS sources.

## Shadow semantics and discrepancies

For `rd == 0`, `gsep` keeps the doubled midpoint `m = 2*l + v` but uses
`s = floor(39*v/40)` componentwise. In doubled space it tests the closed
segment from `m-s` to `m+s` against `[-2*h,+2*h]`. Without floor, its endpoints
are at `t=1/80` and `t=79/80` (not 1/40 from each end as the `gsep` comment
says). The floor moves each original-space endpoint by less than half a unit
per coordinate relative to that ideal inset, inward or outward depending on
sign and endpoint. This can change direction as well as length. In particular
`floor(-x)` is not `-floor(x)` for nonintegers, so traversal order can matter.
`gbox` also separately floors yaw-transformed start and displacement by
1024. Those errors are each less than one unit per transformed coordinate
relative to using the same integer rotation coefficients without floor. This
qualification starts **after** that conversion and does not include error
from the rotation coefficients themselves.

Results (synthetic workload, not captured gameplay):

| Corpus | Queries | Closed hits | Shadow hits | Closed hits lost / misses gained | Closed hits lost to ideal inset | Ideal inset hits lost / misses gained by floor | Shadow changes on reversal |
|---|---:|---:|---:|---:|---:|---:|---:|
| Scene-like mm offsets, extents, and three yaw settings | 4,096 | 1,027 | 1,012 | 15 / 0 | 15 | 0 / 0 | 0 |
| Dense small-coordinate grid, including degenerate extents | 7,350 | 2,005 | 1,296 | 709 / 0 | 1,095 | 9 / 395 | 1,004 |

Zero gained hits versus closed on the two corpora is not a general property.
The fixture checks `l=(-2,-1,0), v=(7,3,0), h=(0,0,0)`: the original
segment misses the origin, but the quantized one hits. Conversely,
`l=(-1,-2,0), v=(3,6,0), h=(0,0,0)` hits in the ideal inset but misses after
floor. For `l=(2,0,0), v=(-1,0,0), h=(1,1,1)`, forward hits and reverse misses.

## Integer bounds

Let `L=max |l_i|`, `V=max |v_i|`, `H=max h_i` after projection, `M=2L+V`, and
`K=2^30`. Since `|s_i| <= V`, a sufficient envelope for the shadow predicate
(and ordinary signed 32-bit floor lowering of its arithmetic) is:

- `39V + 39 <= 2^31-1`: the shrink numerator fits, including a possible
  subtraction of 39 for negative inputs in constant-division lowering.
- `2H+V < K` and `4HV < K`: bounds the negative axis and cross-axis gaps by
  the corresponding box/segment support terms.
- `3M+6MV < K`: bounds the sum of positive gaps, which is at most
  `3M+3(2MV)`. Also bounds each midpoint, cross product term and determinant.

Together these keep `gabs`/`grelu` arguments inside `(-K,K)` and the final
`gmin` input difference (`sep-1`) there too. This is sufficient, not tight:
`safe` checks both directions of both corpora, not all in-game coordinates.
The raw determinant `40000*39000 = 1,560,000,000` fits i32 but exceeds the
helper domain; the fixture demonstrates a grazing hit that the helper-based
Wasm shadow source gets wrong outside that domain. A larger product
`90000*29250 = 2,632,500,000` does not even fit i32. Neither check simulates
GPU overflow. `gbox`'s earlier subtraction, rotation multiply/add and floor
are outside `safe`; e.g. absolute input offsets bounded by `D` and
coefficients by 1024 would need `2048D+1023 <= 2^31-1` as a separate sufficient
bound for each horizontal numerator and floor adjustment, after making the
subtractions safe.

`closed` does not have the `K` helper bound. A signed-i32 realization of this
implementation still needs, for example, `max(M, 2H+V, 2MV, 4HV) <= 2^31-1`
for its absolute values, supports and intermediate products and differences.
Use checked widening or a proven input domain, not implicit wrapping. These
bounds start after computing `l`, `v`, and `h`. The EXONOMS signature alone
does not establish unlimited precision in the current Wasm realization.

## Matched cost

Node v22.12.0, Linux x86_64 (AMD EPYC 9645); both kernels in the same checked
Wasm program, same prebuilt 4,096 scene queries in the same order, 256 rounds
(1,048,576 calls per sample). Both warm up for 8 rounds; each timed checksum
is tested against its own slab oracle. Timing (`native_us`) includes the
identical fold/record traversal and excludes corpus generation and oracle
passes. Samples collected in order closed/shadow, shadow/closed,
closed/shadow:

| Kernel | Microseconds (three samples) | Median | Checksum |
|---|---:|---:|---:|
| Closed | 285,978; 282,837; 284,968 | 284,968 | 262,912 |
| Shadow | 410,734; 412,165; 406,495 | 410,734 | 259,072 |

Work proxy (source operations, not instructions): each has six separating-axis
projections. Counting the full expressions with helpers expanded, the closed
predicate has 21 multiplies and no floor divisions, and shadow has 43
multiplies and 19 floor divisions. This does not count additions, comparisons,
loop overhead, or any strength reduction. Memory proxy: both consume the same
prebuilt 4,096 × 9 scalar input fields without copying the corpus in the timed
fold; both predicates use constant-sized scalar temporaries with no per-query
collections; the loop carries one scalar checksum. These are logical storage
counts, not peak bytes, register pressure, or allocator measurements. The
closed kernel was faster in this Wasm run, but the kernels answer different
questions and the timing says nothing about rendered frame time or GPU cost.

## Reuse decision

Qualify the closed predicate for **general integer geometry**, with explicit
coordinate/width and closed-contact semantics; promote to an EAM module only
with a consumer and a checked realization of its numeric contract. Do **not**
replace `gsep` with a test of the original segment. If later sharing the core
with the renderer, retain the renderer-specific projection and quantized
endpoints (and use doubled box-local coordinates, or an equivalent midpoint
interface), then verify shader parity and cost before changing dispatch.

Only Wasm execution of the source formulation was tested. Untested: actual
GLSL generation/driver behavior (especially signed floor and overflow), GPU
performance, full `gbox` input ranges and rotation/candidate selection from
real scenes, rendered shadows or self-shadowing, sunlight shadow-map depth
and filtering, and `rd != 0`/`gcyl` rounded, tapered and foliage behavior.
A renderer change would need discrete GPU/CPU parity checks at limit and
grazing inputs plus real-scene visual/cost regression, not just this fixture.
