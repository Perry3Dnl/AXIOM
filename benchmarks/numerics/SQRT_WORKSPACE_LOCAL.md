# Local exact square-root and workspace experiment — 2026-12-07

Parent: 205919708a91774d865d7077348876771dba9965; original numerical source blob: 67dd119facadee2190a2306aeb9876f7674e9e89.
Scope: extracted, byte-matched numerical functions (not the full VM/runtime).
Local compiler: GCC 14.2.0, -O3, x86-64 Intel Xeon Platinum 8573C.
Pinned to one CPU, nine rotated-order timing trials per configuration, median ns/op.
Sixteen deterministic input values per size, equal repetition counts and matching
checksums. Baseline is the previously verified PR #140 implementation; seed-only
is an intermediate alternative, not a released engine.

| bits | reps | baseline ns | seed-only ns | workspace ns | speedup vs baseline |
|---:|---:|---:|---:|---:|---:|
| 96 | 131072 | 386.89 | 154.69 | 101.71 | 3.804 |
| 128 | 131072 | 481.57 | 202.89 | 114.88 | 4.192 |
| 256 | 32768 | 877.49 | 406.07 | 297.18 | 2.953 |
| 1024 | 8192 | 6404.17 | 3672.05 | 3344.31 | 1.915 |
| 4096 | 1024 | 79844.88 | 55085.93 | 52611.13 | 1.518 |
| 16384 | 64 | 1311160.89 | 941301.50 | 937494.50 | 1.399 |

A first unpinned run was noisy and showed a seed-relative regression at 4096
bits. The pinned repeat did not reproduce it. The largest seed-relative
difference is essentially parity; do not generalize timings to other targets.

Local tests: 4109 Python isqrt oracle cases per variant; 14930 signed divmod
oracle cases on the workspace candidate, immutable inputs and normalized
outputs; 896 square-root operations under ASan+UBSan without diagnostics.
The large square-root path now allocates its estimate and one scratch span
once; allocation counts and peak memory were not instrumented for this
experiment. No new mathematical width restriction or numerical ABI change.

Extracted baseline SHA-256:
0ab751f6c64cc95a8cadfc6da34700427e0d0c49bbfe4ea774ae5aa6a24c3157
Extracted candidate SHA-256:
5b0c04c17b211a40712a34a4f1acb18a8b7abd7e3bfb2aa2252fe9a78ebf6327

The full integrated translation unit, complete runtime and native target
parity have not yet been executed for this candidate. Keep it on a staging
branch until consolidated verification is justified. No Actions dispatch.
