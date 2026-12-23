# W-0018 recovery review (W-0025)

**Defer W-0018, not complete. Keep the pinned game root.** The retained fixture
builds and reproduces the Node comparison. The missing evidence is a run in an
actual browser, not a new algorithm, fixture, or compiler change. No authorized
browser runner was available to this review. Another session in the same image
cannot close the gap, and further Node runs would add no meaningful evidence.

## Checkpoint and evidence review

- C-0096 stopped without a complete result but left a patch. C-0097 reported
  resuming it, adding workload-count and checksum assertions, and reproducing
  results in Node. C-0104 added a compiler-free browser handoff. This review
  inspected and temporarily applied the supplied C-0104 patch (three files
  under `benchmarks/procrastinate-isqrt/`); the earlier contributions were
  reviewed from their records, not separately replayed.
- The fixture uses the same pinned `axiom.game.math` as Procrastinate. Its
  Newton candidate preserves the clamp to `[0, 2^60 - 1]`; the fixture checks
  the result against floor inequalities on the clamped value, not just
  agreement with the baseline. The distance grid samples relative positions
  around the weather anchor. The raster cases use the game's touch-overlay
  radii and thickness and compare extents before clipping. They do not
  measure frame writes, upload, or frame time.
- On Linux x86-64 (AMD EPYC 9645), `tools/mcp/build.sh`, `compiler/axc.py`,
  `axcheck`, and `axs1` built the fixture as documented. The rebuilt module's
  SHA-256 was `fe132ea4adc794af07406f13c0b21f5e4f55253c79d961068f8e2a0da11db6e2`,
  matching C-0104. `node web/wasm/run.mjs` (v22.12.0) exited 0 with 681
  signed/clamp/square cases, 1,911 distances, and 844 raster rows. All six
  pairs per workload matched: 161,432,400 for distance and 637,000 for raster
  per timing window of 20 batches.

| Node replay | Current range (µs) | Newton range (µs) | Work per batch: current trials / Newton seed steps + quotient trials | Newton peak kernel activations |
| --- | ---: | ---: | ---: | ---: |
| Distance | 71,726–81,450 | 12,923–13,535 | 57,330 / 23,710 + 7,352 | 14 |
| Raster | 53,642–57,851 | 7,664–8,220 | 43,140 / 10,241 + 4,641 | 9 |

These are source-level work counts, not instruction counts. The memory proxy
compares the baseline's 31 two-field record constructions per root (not
simultaneously live) with Newton's scalar recursive activations and no kernel
records. It does not measure memory bytes or imply a browser speedup.

The registered `isqrt(n:N) : N` is not the signed saturating game interface.
The retained probe passed both checkers, but `axs1` exited 1 with
`unknown definition` at `isqrt` and no output for either `.wasm` or `.elf`. The separate
ARM64 emitters contain implementations; they are not the game's lowering path.
No compiler or game changes are needed to run the retained comparison.

## Reopen only with a browser runner

Browser command lookup and a filesystem search under `/usr`, `/opt`, `/root`,
and `/work` found no Chromium, Firefox, or WebKit browser. Node could not
resolve Playwright or Puppeteer (including their core packages). The checked-in
Procrastinate workflow runs its Wasm performance test in Node; historical
Chromium runs documented in `web/wasm/README.md` do not establish current runner
availability. The C-0104 tarball was not supplied to this review, but the exact
module bytes were reproducible from its patch.

Once an authorized browser runner is confirmed, give it the digest-matching
module plus the unchanged `web/wasm/run.html` and `web/wasm/axiom-wasm.mjs` from
the checkpoint base. Serve them over loopback and open
`run.html?wasm=qualify.wasm`. Record the browser version, OS/CPU, headed or
headless mode, module digest, exit status, counts, both work lines, and all six
paired timing samples per workload. Use the in-fixture timings rather than the
page's startup-inclusive elapsed time. This is one bounded verification run;
it does not require a compiler on the browser machine or a rewrite of the
fixture. Do not infer a game-level benefit from this kernel comparison alone.
