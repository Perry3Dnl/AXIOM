# Review of blocked item W-0238 (recovery review W-0328)

## Actual blocker

W-0238 was blocked with "2 worker sessions in a row ended without measurable progress". The
contribution records show the two sessions were infrastructure failures, not failed attempts:

- C-0918 (Gemini): `unavailable: rate_limit` (HTTP 429), spent 0, no artifact.
- C-0979 (DeepSeek via Deploy): checkpoint after 7 minutes, spent 3, retained patch
  sha256 `30c6a3800b26a8b9f903f2c6dfd8e61fcad5ab604dc999684e198bc07795ba4c`.
- C-1113 (GLM): `unavailable: credits` (HTTP 429), spent 0, artifact listed with the same sha.
- C-1142 (Gemini): interrupted, spent 37, artifact listed with the same sha.

The latest retained patch `/work/in/review.patch` (provenance C-1142) is the same sha as the
C-0979/C-1113 artifacts. It adds a complete 230-line `conformance/native_reports.axc` that ports
`verify_native_reports` from `conformance/run_conformance.py`, including SHA-256 (from
axcheck.axc), the JSON cursor helpers, the 12-pair `(target, lowering)` matrix, the format /
`source_sha256` / `translated` checks and the Android and host execution checks.

## State of the retained patch

Run on the retained patch at the base commit:

    /work/tools/bin/axcheck conformance/native_reports.axc

fails at line 229 (`as` keyword used as a variable name). Fixing each error in a scratch copy
exposed the next, so at least these four checker errors exist in the retained patch:

1. line 229: `as = program_args();` -- `as` is a keyword; use another name.
2. lines 212 and 215: `@Bytes[tb("conformance/platform.axc")]` and `@Bytes[tb(f)]` -- `@Bytes`
   takes a Text path; use `@Bytes["conformance/platform.axc"]` and `@Bytes[f]`.
3. line 207: `elems(bs, getpos(bs, 0, "results"))` -- `getpos` returns `I`; check `< 0` and cast
   with `as N`.
4. line 223: `>Out body ++ (...)` -- `body` is `Seq[N]`; `>Out` expects Text or Bytes.

Not present in the retained patch: the synthetic-receipt tests (axiom-test and axs1+qemu-aarch64),
the `platform-conformance.yml` verify-job switch, and the `docs/NO_PYTHON.md` entry.

The retained patch therefore is genuine substantive work, not a failed approach, and the block
was caused by unavailable/interrupted sessions. The remaining work is bounded: repair four
checker errors, test the verifier on a passing tree and each failure case, then switch CI and
update the docs.

## Decision

Retry W-0238 with a changed approach: apply the retained patch (sha `30c6a380...`) as the
starting point instead of rewriting the verifier from `run_conformance.py`, gate each edit with
`axcheck` (and native compile with `axs1` + `qemu-aarch64`) before running the synthetic receipt
fixtures, then switch the verify job in `platform-conformance.yml` and update `docs/NO_PYTHON.md`.

Note: W-0236 (part of W-0157) and W-0294 (part of W-0236) describe the same verifier
(see open suggestion S-0056); the retry should reuse this work rather than start a parallel port.
