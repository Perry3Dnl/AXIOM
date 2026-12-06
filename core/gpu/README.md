# AXIOM on the GPU

AXIOM decides by itself which parts of a program run on the GPU. The programmer writes no
annotation. AXIOM writes the GPU code itself, as SPIR-V bytes, with no shader language and no
glslang. Results stay exact: integers only, and every check that the facts can't rule out stays in.

## What goes to the GPU

A GPU is thousands of small, slow cores. It wins when the same short calculation runs on many
items that don't depend on each other. AXIOM looks for two loop shapes in compiled bytecode:

| shape | example | why it is safe to split |
|---|---|---|
| map | `[ (x * 7 - 3) % m \| x <- -n..n ]` | each item is written to its own place |
| fold with `+`, `xor`, `bor`, `band` | `fold(0, a..b, (s, x) -> s + h(x))` | the grouping can't change the answer |
| fold that keeps the larger or smaller | `fold(s0, xs, (s, x) -> s < h(x) ? h(x) : s)` | max and min don't depend on grouping either |
| filter | `[ e(x) \| x <- xs, p(x) ]` | each item says whether it is kept; the CPU places the kept ones in order |
| 2-D grid, row by row | `[ cell(g, w, i) \| i <- 0..len(g)-1 ]` reading `g[i - w]`, `g[i + 1]` | as a particle step: the grid is one list |
| repeated step | `fold(ps, 1..k, (qs, t) -> step(qs))`, step one map over `0..len(p)-1` | the GPU runs the step k times, each run reading the last one's output; the list comes back once |
| particle step | `[ ps[i] + vs[i] \| i <- 0..len(ps)-1 ]`, neighbours `ps[i - 1]`, `ps[i + 1]` | items read the old lists and each writes only its own new value |

The item is integer arithmetic with choices. Calls to functions are inlined (`h` above). A
choice (`c ? a : b`, `if`, `need`) becomes a select: the GPU works out both sides and keeps one.
Every operation remembers the condition under which the engine would really run it, so a check on
the side not taken (a zero divisor, an overflow, a failed `need`) never sends the site back. The
source is a range, which costs nothing to send because the GPU computes `x` itself, or a list of
integers. An item may also read lists made before the loop, by index (`ps[i - 1]`, `len(ps)`): up
to four such lists go to the GPU as read-only buffers. An index outside the list fails where the
engine would read it (`!Oob`): the GPU flags it and the CPU reruns the site. A list item past 32 bits sends a 32-bit site back to the CPU. A filter's GPU results are (value, kept) pairs. The native code appends the kept values in
input order, so the list is the engine's. Anything else stays on the CPU with a stated reason:
early exits, loops inside an item, effects,
order-dependent folds like `s * 3 + x`, and records.

## How AXIOM decides

1. **Facts.** `compiler/axfacts.py` proves the interval of every register. A range's bounds give the
   interval of `x`, and the intervals of every value in the item follow exactly.
2. **Width.** The kernel uses 32-bit integers when every value provably fits 32 bits, which phone
   GPUs run fastest. Otherwise it uses 64 bits. A device without 64-bit integers gets a checked
   32-bit kernel.
3. **Checks.** An operation whose exact result isn't proven to fit gets an overflow check. These are
   sign tests for `+` and `-`, and the full double-width product for `*`. A divisor that may be 0
   gets a zero check. `MIN // -1` gets a check.
4. **Cost.** `cost_model` compares the CPU's time per item (all cores) with the GPU's time per item
   plus copying, against the cost of one GPU launch. The result is a break-even item count. When
   the facts cap the item count below it, the site never goes to the GPU (`small` in the tests).
   Otherwise the program carries both paths and compares `n >= breakeven` at run time. The
   profile figures (`PROFILES`) are starting values. The host should measure the real device on
   first use and replace them.

`python3 core/gpu/kernel.py prog.axiom [--spv DIR] [--profile phone]` prints every loop and the
decision about it.

## Exactness: the GPU is never trusted

A failed check doesn't stop the kernel. It sets a flag word (an atomic OR). When the flag is set,
the host discards the GPU's answer and the CPU runs the whole site exactly as the engine would,
producing the same big integers or the same failure at the same item. `//` and `%` are Euclidean,
as in `axiom_vm2.c euclid`. A fold's partial results are combined on the CPU with exact
arithmetic.

## Host contract (what the machine-code host must do)

The host is the code that calls Vulkan:

1. Create one Vulkan instance, device and compute queue per process. Enable `shaderInt64` when the
   device has it.
2. Create the following per kernel: a shader module from AXIOM's SPIR-V, a set layout with three
   storage buffers (0 control, 1 input, 2 output), a pipeline layout and a compute pipeline.
3. Do the following per run:
   - **Check widths.** If a captured value, a list item or a range end doesn't fit the kernel
     width, the CPU runs the site.
   - **Charge the budget first.** The step and cell cost of a site is exact and known before the
     run (language manual: `[e | x <- xs]` costs len(xs) plus the steps of `e`). If the budget
     can't cover it, the CPU runs the site and fails at exactly the right item.
   - **Fill the control words.** These are u32 words: 0-1 `lo`, 2-3 `step`, 4 `count`, 5 `fail`
     (set to 0), 6 the number of invocations (the loop stride), and 8+2k the captured values.
   - **Dispatch.** Use 64 invocations per workgroup. Add a barrier from shader writes to host reads,
     then wait.
   - **Read `fail` first.** If it isn't 0, the CPU runs the site.

`vkrun.py` follows this contract through Python ctypes. It is a **test checker only**: no AXIOM
program uses it. The real host emits these calls as machine code (see "Next").

## Evidence

Run `python3 core/gpu/test_gpu.py`. It needs libvulkan and a driver. Mesa's software driver
(lavapipe, the `mesa-vulkan-drivers` package) needs no GPU. Use `--no-gpu` to run only the
analysis checks.

- **Sites.** Six programs are found with the expected shape and width, and two are refused with a
  reason.
- **SPIR-V.** Every kernel passes `spirv-val --target-env vulkan1.1`, in both 64-bit and 32-bit-only
  form.
- **Exact results.** Random and edge-case inputs are checked: negative divisors, zero divisors, and
  values at the 32-bit and 64-bit limits. Every GPU answer equals Python's exact integers. Every
  time the GPU handed a site back, the exact computation really did overflow the width or fail.
- **Engine.** The C engine runs whole programs, and its printed answers equal the GPU's.
- **Mutations.** Three planted bugs must be caught: removing the overflow checks, a truncating
  `%` (C's sign rule), and checks that ignore their condition (so a zero divisor on the side not
  taken would wrongly send the site back).
- **32-bit-only device.** The same checks are repeated on a device without 64-bit integers.

While this was being built, the tests caught a wrong opcode for the atomic OR (it was the atomic
XOR, so two failing items cancelled out).

## The machine-code host (ARM64)

`core/native/arm64/bytecode_native.py` gives every chosen site a GPU path. AXIOM programs need
no special code for this, because the engine picks the path. The steps:

- **Rewrite.** `lowering.Lowered.gpu_site` puts a `GPU` instruction in front of the loop. When it
  answers, a fold combines the value into the state, and a map appends the results with the loop's
  own counter and `PUSH`. When it declines, the original loop runs.
- **Host.** `core/gpu/host_arm64.py` emits the host as ARM64 words: `gpu:init`, `gpu:buffer` and
  `gpu:site<k>`.
- **Imports.** The executable imports only `dlopen` and `dlsym` from the system's libc. On first
  use it opens `libvulkan.so.1`, takes `vkGetInstanceProcAddr`, and asks that for everything else.
  A system without Vulkan runs every site on the CPU.
- **Setup data.** Every Vulkan setup record sits ready in a data segment at a fixed address
  (`RW_BASE`). The pointers between records are known when the program is compiled, so the code
  only fills in handles.
- **Run-time test.** The `n >= breakeven` test runs in `gpu:site<k>`. Programs without GPU sites
  are still fully static executables.

`python3 core/gpu/test_native_gpu.py` runs 28 programs three ways: in the C engine, as an
executable with Vulkan (lavapipe; under qemu-aarch64 when not on ARM64), and with no Vulkan
driver. All three must agree. In the Vulkan run, the GPU must answer exactly in the cases where it
can. Those cases are folds with `+` and `xor`, 32-bit and 64-bit maps, Euclidean `%` with a
negative divisor, inlined calls, captured values, choices, `need`, max and min folds, maps and
folds over lists, particle steps that read neighbours, a 2-D grid, filters (including one that keeps nothing), and a step repeated 30 times on the GPU (two
descriptor sets swap the list and the output each run; a check failing in any run sends the whole
fold back to the CPU, which here overflows exactly as the engine does). An index past the end goes back to the
CPU and fails there as in the engine. In the other cases the site goes back to the
CPU: an overflow (exit 3), a zero divisor (`!Div0`, exit 1) and an empty range.

## Position-independent host, and Android apps

The host's records travel inside the code as a template. The first GPU call copies them into fresh
memory (mmap) and adds that memory's address to each word that holds an address (found by laying
the records out twice, at two bases). The address is kept in a slot, and inside the host x27 holds
it, so the same code runs wherever it is loaded. A program's slot, `dlopen` and `dlsym` are its own
stubs. In an Android app (`direct.py --engine`, bytecode_native library mode), `EngineProgram`
provides `gpu_slot` (the app's state word `GPU_SLOT`) and `gpu_dlopen`/`gpu_dlsym` (imported from
`libdl.so`), and the host opens `libvulkan.so`. Without Vulkan every site runs on the CPU
(`test_direct.py test_gpu_site_without_vulkan`, run in Unicorn).

A function that the native compiler copies into its callers keeps its GPU path (`callee_code` in
`lowering.py`).

## Next

1. **Android.** Check the app path on a real phone's GPU (an APK with a GPU-shaped app).
2. **x86-64.** The same host, once there is an x86-64 bytecode backend.
3. **More shapes.** Repeated steps over several lists (positions and speeds together), and
   particle steps over records (several lists per particle today). A function the native
   compiler inlines loses its GPU path today (`mk` in `repeat-zero-steps`).
4. **Self-hosting.** Port the SPIR-V writer and the host into `axs`.
5. **Calibration.** Measure launch cost and throughput on first use, per device, instead of using
   `PROFILES`.
