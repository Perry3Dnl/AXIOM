# AXIOM on the GPU

AXIOM decides by itself which parts of a program run on the GPU. The programmer writes no
annotation. AXIOM writes the GPU code itself, as SPIR-V words, with no shader language and no
glslang. Results stay exact: integers only, and every check that the facts can't rule out stays in.
Everything here is written in EXONOMS:

| part | file |
|---|---|
| SPIR-V writer | `compiler/modules/axiom/gpu/spirv.axc` (`axiom.gpu.spirv`) |
| sites, widths, lowering, exact reference, cost model | `compiler/modules/axiom/gpu/kernel.axc` (`axiom.gpu.kernel`) |
| finding the sites in a program | `core/native/self/axcheck.axc`, section "GPU sites" (`axcheck --hints`) |
| the Vulkan host, called from the program's own machine code | `compiler/modules/axiom/gpu/vulkan.axc` (`axiom.gpu.vulkan`) |
| rewriting each site into a GPU call with its CPU path | `core/native/self/axs.axc`, section "GPU sites (automatic offload)" |

## What goes to the GPU

A GPU is thousands of small, slow cores. It wins when the same short calculation runs on many
items that don't depend on each other. axcheck looks for these loop shapes:

| shape | example | why it is safe to split |
|---|---|---|
| map | `[(x * 7 - 3) % m \| x <- 0..n]` | each item is written to its own place |
| fold with `+`, `xor`, `bor`, `band` | `fold(0, a..b, (s, x) -> xor(s, h(x)))` | the grouping can't change the answer |
| fold that keeps the larger or smaller | `fold(s0, xs, (s, x) -> s < h(x) ? ...)` | max and min don't depend on grouping either |
| filter | `[e(x) \| x <- xs, p(x)]` | each item says whether it is kept; the CPU places the kept ones in order |
| 2-D grid, row by row | `[cell(g, w, i) \| i <- 0..len(g) - 1]` reading `g[i - w]`, `g[i + 1]` | each cell reads the old grid and writes only its own new value |
| particle step | `[ps[i] + vs[i] + (ps[i - 1] + ps[i + 1]) // 8 \| i <- 0..len(ps) - 1]` | items read the old lists and each writes only its own new value |
| repeated step | `fold(ps, 1..k, (qs, t) -> step(qs))`, step one map | each run of the step is a map site (the list is copied to the GPU and back every run) |

The item is integer arithmetic with choices; calls to functions are inlined (`h` above). A choice
becomes a select: the GPU works out both sides and keeps one, and every operation remembers the
condition under which the CPU would really run it, so a check on the side not taken never sends the
site back. The source is a range (the GPU computes `x` itself) or a list of integers. An item may
also read lists made before the loop, by index, also inside a call that takes the list as a
parameter. Anything else stays on the CPU, and `axcheck
--hints` says why (an `R` line): early exits, loops inside an item, effects, order-dependent folds
such as `s * 3 + x`, and records.

## How AXIOM decides

1. **Facts.** The checker proves the interval of every value in the item from the range's bounds
   and the captured values.
2. **Width.** The kernel uses 32-bit integers when every value provably fits 32 bits, which phone
   GPUs run fastest, else 64 bits. A device without 64-bit integers gets the checked 32-bit kernel.
3. **Checks.** An operation whose exact result isn't proven to fit gets an overflow check; a
   divisor that may be 0 gets a zero check.
4. **Cost.** The cost model gives a break-even item count. Below it the CPU runs the loop; the
   rewritten program compares the item count with it at run time.

`axcheck --hints=FILE prog.axc` writes one `G` line per site (kind, widths, break-even, the kernel
as hex words) and one `R` line per loop that stays on the CPU, with the reason.

## Exactness: the GPU is never trusted

A failed check doesn't stop the kernel. It sets a flag word. When the flag is set, the host
discards the GPU's answer and the CPU runs the whole site exactly as it would have, producing the
same result or the same failure at the same item. `//` and `%` are Euclidean. A fold's partial
results are combined on the CPU.

## The host

`axiom.gpu.vulkan` opens `libvulkan.so.1` (or `libvulkan.so` on Android) with dlopen once, creates
an instance, the first device, a compute queue and a command pool, and for each run makes the
buffers, the shader module and the pipeline, dispatches 64 invocations per workgroup and reads the
fail word first. Without Vulkan, `state()` is 2 and every site runs on the CPU. axs builds such
programs with `--dynamic` (Linux) or as an Android library; the control words and bindings are
described at the top of `kernel.axc`.

## Evidence

`tools/test/build/axiom-test core/gpu/tests ui/apps/gpu` (workflow gpu.yml, on lavapipe, Mesa's
software Vulkan):

- `spirv_test.axc`, `kernel_test.axc`: the writer, widths, exact reference values, the cost model;
  every kernel passes `spirv-val`.
- `sites_test.axc`: which loops of `sites_sample.axc` axcheck offers to the GPU, and why not.
- `vulkan_test.axc`: kernels run on lavapipe, compared with the exact reference.
- `offload_test.axc`: whole programs with no GPU code; axs rewrites their loops, the GPU answers
  each one (folds, a sum over a captured list, a filter, a 2-D grid through a call, a particle
  step reading neighbours, a step repeated 5 times), and the answers equal the same loops run on
  the CPU.
- `ui/apps/gpu/app_test.axc`: the GPU test app through its UI entries: 1,000 items stay on the
  CPU, 10,000 and 100,000 go to the GPU, all exact. gpu-app.yml runs the same app on an Android
  emulator.

## Next

1. **Repeated steps that stay on the GPU:** today each run of a repeated step copies the list to
   the GPU and back; the old Python host kept it there between runs (two descriptor sets swapped).
2. **A real phone's GPU:** on the CI emulator the app ran every size on the CPU, so the GPU path
   on Android is still to be seen on a phone.
3. **Calibration:** measure launch cost and throughput per device on first use.
