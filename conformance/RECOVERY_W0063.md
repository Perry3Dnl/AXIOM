# W-0085 recovery review: conformance runner (W-0063)

**Decision: split the language-case runner from the native platform matrix.**
Keep W-0063 blocked until both replacements are independently verified. Neither
this review nor a passing run of the legacy script is a Python-removal result.

## What blocked the work

The pinned item record says three sessions ended without a result. C-0202 ran
out of provider credits before the port, C-0203 hit a request limit, and C-0218
ended with a transient CLI exit. None reports a port, a failed parity check, or
an implementation blocker. The review attempts C-0228 and C-0267 also hit
request limits; C-0277 and C-0283 ended with CLI exits and left inventory work
open; C-0342 failed before API execution. W-0085's unblock record attributes
startup failures to a host bug fixed in site PR 108; that fix was not inspected
here. No `review.patch`, provenance file, or `previous.patch` was supplied in
`/work/in`. There was no prior implementation to replay. GitHub was unavailable.

## Local evidence

- Built the **existing** host with `make -C axiom_adapter axiom-host`. Ran the
  existing script against it: **56/56** expected results both normally and
  with `--annex`, zero known divergences. The catalog has 31 success, 20
  runtime-failure, and five compile-error cases. Selecting `hex2` passed one
  case; an unknown ID exited 2.
- Ran the existing `--native-target auto` twice on Linux x86-64, once per
  lowering. Both passed with source SHA-256
  `7b5ed218ef57b1da40b186c5ce8a3e4fef4241d047e65cb2f4361bd61ac3f3ba`.
  `--native-reports` rejected those two receipts as incomplete (exit 1,
  ten missing pairs). No other hosted targets were executed in this review.
- Extracted `hello`, `exact-big-product` and `div0-integer` verbatim from the
  catalog with `jq`, built each with `compile-checked.sh` and the supplied
  `axs1`, marked the images executable, and ran them under QEMU. `hello`
  printed `hello` and exited 0. `exact-big-product` exited 3 without output;
  `div0-integer` exited 1 but emitted no structured `!Div0` issue on either
  stream. Exit status alone cannot stand in for the failure assertion.
  These are present-day cutover gaps, not explanations for the old sessions.
- `axcheck conformance/platform.axc` refused the bare fixture for lack of
  `main`. The old emitter checks the source with a target wrapper; the new
  path must also validate the fixture and its entry contract, not bypass the
  shared checker.

## Two independently testable replacements

1. **EXONOMS language-case runner.** Read the unchanged `cases.json` and
   separate case verdicts from compiler/runner invocation. First test the
   verdict logic with EXONOMS fixtures; then prove it against a checked,
   Python-free compiler/execution path for all 56 cases. Keep case selection
   and unknown-ID errors, bounded execution, exact stdout, nonzero runtime
   status with the expected structured issue and pre-failure output, and
   compiler refusal with no artifact and a reason-specific diagnostic.
   Exercise XFAIL and XPASS with fixture cases even though the current
   catalog has no divergences. Preserve the `--annex` provenance-mode
   invariance check with a verified implementation; accepting the flag as a
   no-op does not count. Keep any still-supported engine-host coverage in the
   three consumer workflows (`artp-exact-optimization.yml`, `prime-count.yml`,
   `relay-portability.yml`); a new backend's pass does not prove the old host
   passed. Use `tools/test/axiom_test.axc` and `tools/parity/parity.axc` as
   examples of EXONOMS orchestration, not as drop-in replacements. Native
   coverage (W-0059), structured failures, provenance support and suitable
   host tooling are cutover prerequisites. This item can be tested without
   platform images or receipts.
2. **EXONOMS native platform matrix and receipt gate.** Replace
   `--native-target` and `--native-reports` around the unchanged
   `platform.axc`. Test receipt aggregation in isolation with EXONOMS
   fixtures for the complete set, missing/duplicate or unexpected entries,
   mismatched source/schema, failed or build-only results, translated hosts
   and incorrect host/Android ABI evidence. Then retarget
   `platform-conformance.yml` and verify all 12 real receipts: both
   lowerings on Linux x86-64/ARM64, Windows x86-64, Intel/ARM macOS and
   Android x86-64. Keep standalone native execution, the checked
   effect-free zero-argument integer entry and the nonzero exit guard
   (including values beyond the OS exit-code width), build-only/non-run
   distinctions, source and executable hashes, bounded launches, Android
   serial/ABI checking and remote cleanup. Preserve the other CLI targets,
   including explicit Android ARM64, without counting them as hosted CI
   executions. Reuse target work (W-0065/W-0066 and macOS packaging); do not
   rewrite emitters in the harness. The documented `run_process` support is
   Linux ARM64 only, so plan host-compatible tooling or minimal declarative
   CI orchestration of native images, rather than assuming the Linux runner
   itself runs on Windows/macOS or treating a translated run as evidence.
   This item can be tested without the language-case driver.

After both verify, map every old command to its replacement, remove
`conformance/run_conformance.py`, update the workflow path filters and current
usage docs, and record the slice in `docs/NO_PYTHON.md`. Do not delete the
legacy checks on the strength of either child alone.
