# ARTP preliminary performance — 2026-12-02

GitHub-hosted run: https://github.com/Perry3Dnl/AXIOM/actions/runs/46861024467
Tested benchmark commit: 2ac6c9dfc8063bba0ed819721c3767dc7d8c05e8 (PR merge checkout).
Complete phase-level artifact (7-day retention): https://github.com/Perry3Dnl/AXIOM/actions/runs/46861024467/artifacts/15593486702
Durable per-process summary samples: PERFORMANCE-samples.json.

Correctness verification passed again: 39 exact comparisons, budget recovery and mass/area conservation. All completed A/B/C performance cases produced identical final-state hashes; small cases were also checked against the independent Fraction oracle. No local benchmark execution or engine changes.

## Method

Exact P0, horizontal fixtures, 2 frames, one warm-up followed by 5 measured fresh processes per case. Each table entry is the median of the five per-process mean frame times. Monotonic host timestamps bracket AXIOM initialization and each frame. All simulation calculations execute in the AXIOM VM; the host only observes phase markers. Initialization, compilation and final state projection/JSON/output are measured separately from frame intervals. Instrumentation includes cost() counters, markers and small statistics bookkeeping. This is an instrumented VM measurement, not a pure-kernel or native-backend claim.

Static material construction computes the shared A/B/C constants once. The measurement program retains its initial scene and per-frame cost records. Memory is the Linux /proc/self/status VmHWM peak for the VM address space, including bytecode decoding and serialization. An earlier pilot used getrusage, which inflated small-case RSS with the launcher's inherited pre-exec memory; the published run corrects that.

| Triangles N | Points/triangle R | Total points | A ms/frame | B ms/frame | C ms/frame | C versus A: time reduction | C peak RSS MiB |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 1 | 10 | 1.219 | 1.167 | 1.145 | 6.1% | 1.8 |
| 10 | 10 | 100 | 11.772 | 11.156 | 10.990 | 6.6% | 2.8 |
| 100 | 1 | 100 | 11.775 | 11.184 | 11.107 | 5.7% | 2.8 |
| 100 | 10 | 1000 | 116.991 | 111.104 | 108.601 | 7.2% | 12.4 |
| 1000 | 1 | 1000 | 116.392 | 110.917 | 110.065 | 5.4% | 12.6 |
| 1000 | 10 | 10000 | 1171.965 | 1106.911 | 1086.082 | 7.3% | 107.4 |
| 10000 | 1 | 10000 | 1169.205 | 1109.369 | 1097.638 | 6.1% | 110.0 |

A evaluates force coefficients; B reuses cached force coefficients and inverse mass; C reuses acceleration coefficients. C's throughput at N=1000, R=10 is about 9,207 point updates/second. Stored state numerator and denominator widths reached 143 bits after two frames in these fixtures.

## Limits and incomplete tiers

The C-only N=10, R=1, 10-frame exact run exceeded the external 6-second process timeout on its warm-up. It yielded no completed timing sample; this is not !Budget and not a correctness pass. The 60/100-frame cases were skipped after that failure. No measured long-horizon result establishes its precise bottleneck.

The 100,000-point, 100,000-triangle and 1,000,000-triangle tiers were skipped under the 10,000-point cap. Process address space was limited to 768 MiB; the harness had a 150-second wall budget and the job a five-minute timeout. The published run completed 21 case/variant combinations with five samples each. No extrapolation to untested tiers is supported.

P95 in the raw results uses nearest rank over only five per-process means, so it equals the maximum and is not a robust tail-latency estimate. Hosted runner noise, fixed A/B/C ordering, counters and observer overhead limit speed comparisons. P1/P2 precision modes, allocation/normalization counters, constant-reuse counters, parallel execution and long-horizon performance remain unimplemented/unmeasured. Logical steps/cells and per-frame timestamps are in the full artifact; peak logical cells are phase growth, not RSS bytes.
