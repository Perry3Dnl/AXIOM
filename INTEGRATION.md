# Integration branch

`claude/integration` merges every open PR on top of #1 (the source import), so they can be tested together and merged from one tree. It is a test and merge aid, not a PR. Each PR stays the place for review.

Merged (2026-12-01): #2, #4, #8, #16, #5, #11, #12, #6, #9, #14 (which includes #13 and #10), the latest #10, #3, #7. #15 (the agent channel) is not merged.

## Conflict resolutions worth checking

- `AxHost` gains, in this order: `clock_ms` (#16), `offers` (#12), `net_send`/`net_recv` (#9), `dh_*` (#10), `mb_*` (#13/#14). `test_runtime.c` now zero-fills the struct (`memset`) instead of listing every field positionally.
- `SPEC[]` in `axiom_vm2.c`: 55/56 NET, 57 OFFERS, 58–61 DHMP, 62–64 relay mailbox, 65 BUDGET. `axc.py` `OPS`, `BUILTINS` and `BUILTIN_FAIL` (`Pending` 9, `Budget` 10) are the union of all the branches.
- `console_host.c`: the host comes from `console_host()` (#12). `run_file` then sets `host.context=&dhmp` and the DHMP and mailbox services (#14), and `console_host()` adds the loopback net services (#9). A `break;` lost in the merge after `case 55/56` was restored.
- `--describe` lists a `Clock` service.
- `run_tests.py`: #3's hardened version.
- Manual: modules are v0.5.6, budgets v0.5.7.

## Known gap (reported on #15)

`ax_trace_host()` does not wrap the `net_*`, `dh_*` and `mb_*` services, so `--record`/`--replay` turns them off (`!Deny`). Each service needs a trace event (TRACE.md, "Adding an effect").

## Tests run on this tree (Linux)

`make -C axiom_adapter test`, `make -C axiom_memory test`, `test-dhmp`, `test-dhmp-psk`, `test-dhmp-mailbox`, and every `compiler/tests/*.py`: all pass. The DHMP carrier and session tests SKIP without IPv6 loopback. Most Python suites were also run on an ASan+UBSan host with 0 findings.
