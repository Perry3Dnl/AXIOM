# Integration branch

`claude/integration` merges every open PR on top of #1 (the source import), so everything can be merged into `main` as one tested tree. #15 (the agent channel) is never merged. The relay data branches (`*/dhmp-relay`) are carriers, not code, and are not merged either.

Contents (2026-12-01): #1–#14, #16–#30 at their latest heads, plus `gpt/network-trace` (native DHMP record/replay; it has no PR). Merge order: 2, 4, 8, 16, 5, 11, 12, 6, 9, 14 (with 13 and 10), 3, 7, 18–25, 27, 28, 26, 17, network-trace, 29, 30.

## Conflict resolutions worth checking

- `AxHost` gains, in this order: `clock_ms` (#16), `offers` (#12), `net_send`/`net_recv` (#9), `dh_*` (#10), `mb_*` (#13/#14). `test_runtime.c` zero-fills the struct (`memset`) instead of listing every field.
- Opcodes, failure codes, services and builtins come from `registry/registry.json` (#18): 55/56 NET, 57 OFFERS, 58–61 DHMP, 62–64 relay mailbox, 65 BUDGET; failures `!Pending` 9 and `!Budget` 10.
- `console_host.c`: the host comes from `console_host()` (#12), which also adds the loopback net services (#9). `run_file` then sets `host.context=&dhmp` and the DHMP and mailbox services (#14). A `break;` lost in the merge after `case 55/56` was restored.
- `ax_trace_host()` wraps `clock_ms` (#16), `offers` (#12), `mb_*` (#17) and `dh_*` (network-trace). The `test-dhmp-trace` target now links the engine, which `axiom_trace.c` needs for `ax_host_offers`.
- `--describe` lists a `Clock` service. `run_tests.py` is #3's hardened version.
- Manual: modules are v0.5.6, budgets v0.5.7.

## Known gaps

- `net_send`/`net_recv` (#9, the TCP loopback experiment) are still not recorded. Under `--record`/`--replay` they are denied (`!Deny`).
- Windows relay: `build_windows.cmd` includes the shared mailbox and builds both the host and CLI. PR #41 adds hosted MSVC C11 `/W4 /WX` and Linux checks. Consult its relay-portability Actions result for executed evidence. Per-OS two-environment tests do not establish a cross-OS exchange.

## Tests run on this tree (Linux, 2026-12-01)

- Every `compiler/tests/*.py` passes (21 suites). Also passing: `make -C axiom_adapter test` and `sanitize`, `make -C axiom_memory test`, `test-dhmp`, `test-dhmp-psk`, `test-dhmp-mailbox`, `test-dhmp-trace`, `conformance/run_conformance.py` (56/56), `sh tools/registry/build.sh --check`, the 24-game challenge (`verify.py`), and Day 9 parts 1 (`--large`) and 2 against their oracles.
- `test-dhmp-carrier` and `test-dhmp-session` SKIP (no IPv6 loopback here).
- With an AddressSanitizer + UBSan host, all those Python suites except `run_tests.py` and `test_lincert.py` pass with 0 findings. `run_tests.py`'s deep-recursion case exceeds the stack under ASan, as it did before any of this work.
