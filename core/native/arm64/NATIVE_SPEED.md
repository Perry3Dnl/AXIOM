# Native ARM64 single-point speed results

Run: https://github.com/Perry3Dnl/AXIOM/actions/runs/46879166571
Implementation commit: 9a00acd3c82214ba3005972c9abc49593f44349c.
Tested PR merge checkout: c83f114f00b9950eb946ccead083d8c3536c34ba.
Execution: native aarch64 GitHub runner (CPU part 0xd49), without QEMU or the C AXIOM engine.
Full native artifact: https://github.com/Perry3Dnl/AXIOM/actions/runs/46879166571/artifacts/15600294081 (one-day diagnostic retention).
Durable full timing samples: NATIVE_SPEED-samples.json.

## What was measured

The unchanged original solver's advance() is inlined once into the emitted ARM64 kernel. A native counted loop executes that kernel 100,000 times per process, with one warm-up and five measured processes per case. The material and initial point are constructed before the loop. Each iteration starts from that same initial point: p=(0,y,0), v=(1,-1,1), rho=800, h=1/10, U=1. The native output of every sample matched the independent exact force/mass oracle.

The ELF reads CLOCK_MONOTONIC using Linux clock_gettime syscalls immediately around the loop. Process startup, material/state initialization and final JSON/output are outside the measured interval. Loop overhead is included, not subtracted. An empty-counter control measured 0.29846 ns/iteration; the timer loop therefore cannot explain microsecond physics times.

## Median timing

| Medium | Variant | Microseconds per update | Updates per second |
|:---|:---:|---:|---:|
| water | A | 1.159 | 862,672 |
| water | B | 0.981 | 1,019,585 |
| water | C | 0.960 | 1,041,599 |
| boundary | A | 1.150 | 869,309 |
| boundary | B | 0.975 | 1,025,862 |
| boundary | C | 0.955 | 1,046,609 |
| air | A | 1.296 | 771,611 |
| air | B | 1.118 | 894,223 |
| air | C | 1.101 | 908,358 |

Variant C achieved approximately 1.04 million updates/s in water and 908,000/s in air. The 100,000 updates/s target is exceeded **for this cache-hot, independent one-step kernel**.

## Scope and limits

This is a native speed measurement of the currently supported single-point path, using exact fractions whose numerators/denominators/intermediates fit the bounded int64 implementation. It is not a changing-state simulation: state is reset between iterations, so rational widths do not grow over time. It does not measure large distinct-point memory working sets, rendering, phones or sustained 144 FPS. Do not extrapolate these figures to a full scene or compare them as a speedup against prior C-interpreter timings from other hardware and two-frame workloads.

P95 nearest rank over only five samples equals the maximum and is not a robust tail-latency estimate. Raw elapsed times, initialization times, process wall times, ELF hashes and code/stack sizes are preserved in NATIVE_SPEED-samples.json. The production compiler only gained a finalization method used by the timing harness; it did not gain a general source-language loop implementation.

The timing wrapper emits native clocks and a counted loop around the original arithmetic/branch code; it does not call libc or a C library, generated C, an interpreter or QEMU. The ARM64 job also passed the 54 exact single-point fixtures and patched-input execution test. The separate QEMU/encoding regression job passed.
