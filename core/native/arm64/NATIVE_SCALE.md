# Native ARM64 distinct-point batch scaling

Run: https://github.com/Perry3Dnl/AXIOM/actions/runs/46881002658
Implementation commit: b7e22fa3a294810903ba8119efd4d8ae76ca85ec.
Tested merge checkout: 0117d6976b9e6cc93fcb377b96425569e60e0f6f.
Execution: direct aarch64 hosted runner; no QEMU or C AXIOM engine in the native job.
Artifact: https://github.com/Perry3Dnl/AXIOM/actions/runs/46881002658/artifacts/15602878631 (one-day diagnostic retention).
Full durable samples: NATIVE_SCALE-samples.json.

## Result

| Points per batch | Passes per sample | Median ms/batch | Updates/second | Input + output MiB |
|---:|---:|---:|---:|---:|
| 10 | 10,000 | 0.010 | 962,594 | 0.002 |
| 100 | 1,000 | 0.104 | 960,070 | 0.018 |
| 1,000 | 100 | 1.042 | 959,375 | 0.183 |
| 10,000 | 10 | 10.454 | 956,609 | 1.831 |
| 100,000 | 1 | 106.596 | 938,119 | 18.311 |

Throughput stays close to one million updates/s across this ladder. At 100,000 distinct points, one update per point takes 106.596 ms, approximately 938,119 updates/s. That exceeds the literal 100,000 updates/s target for these one-step batches. It does not mean 100,000 points can be updated at 144 FPS.

## Dataset and native execution

Each input point has x=i, y=2*(i%3)-2, z=0 and velocity (1,-1,1). Thus all point positions are distinct and the batch mixes water, the water boundary and air. Material is homogeneous: rho=800, h=1/10, U=1, R=1. The original solver's exact acceleration-coefficient variant C performs the update.

The executable obtains input/output memory using the native Linux mmap syscall, fills the distinct input array natively, loads each point from that array and stores its result in a separate output array. Each point state occupies 96 bytes (p and v, each with three numerator/denominator int64 pairs). No C allocator/runtime, generated C, interpreter or QEMU is involved.

The source backend inlines the original make_static/accel/advance functions into three guarded kernels for the finite depth fixtures. Other point fields are loaded from memory and guarded to those fixtures. The varying x coordinate has a checked range 0..N-1. Conservative numerator/denominator bounds prove arithmetic intermediates fit the current scalar implementation; unsupported dynamic comparisons/divisors and unsafe ranges reject. The compiler does not insert precomputed point answers.

This adds a native batching harness around the compiled AXIOM update. It does not implement the general AXIOM scene/run driver or general dynamic sequence loops.

## Timing and checks

Each case uses one warm-up and five measured fresh processes. Small batches repeat unchanged input passes until 100,000 total updates per sample; the 100,000-point case performs one pass. CLOCK_MONOTONIC is read with direct syscalls around the update loops. Timed work includes input loads, output stores, fixture/range guards, loop costs and first-touch output-page faults. Mapping, input generation, material setup and binary stdout export are excluded.

Every returned output point in every measured sample and warm-up was checked against an independent Fraction force/mass oracle, including its distinct x coordinate. The output buffers have stable hashes across repetitions. Conservative dynamic-range acceptance/rejection checks passed. The previous native single-point, patched-input and QEMU/encoding suites also passed in the same workflow.

For the 100,000-point case, the input/output mappings total 18.311 MiB and the native scalar stack frame is 9,824 bytes. Setup median was about 2.852 ms, measured separately. Raw timings, initialization durations, buffer hashes and code/stack sizes are in the samples file.

## Limits

These are independent one-step updates. Each pass reads the original input array; output is not fed back into a second simulation frame. Therefore rational widths do not grow across passes. Results are not evidence of evolving-state throughput, arbitrary materials/velocities, large general scenes, rendering or phone performance. Exact scalar int64 limits still apply; multi-limb arithmetic and evolving-state execution remain to implement.

The binary output consists of a 48-byte little-endian header (six uint64 values: magic, point count, pass count, elapsed ns, initialization ns, row size), followed by output rows in p.x,p.y,p.z,v.x,v.y,v.z order. Each component is a signed int64 numerator and unsigned uint64 positive denominator.
