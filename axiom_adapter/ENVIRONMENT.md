# Environment queries

Status: both increments implemented and executed on Linux (2026-12-01). Windows relay portability is checked by the GitHub-hosted workflow in PR #41.

An AI writing an AXIOM program should not have to guess what the machine it runs on offers. `axiom-host --describe` answers that before any program is written or run. It prints one JSON object and exits 0:

```json
{"host":"axiom-host","os":"linux","formats":[1,2],"format2_opcodes":{"min":1,"max":54},
 "limits":{"program_bytes":4194304,"trace_bytes":268435456},
 "services":{"Out":{"offered":true},"Rnd":{"offered":true},
             "In":{"offered":true,"terminal":false},"In.secret":{"offered":true,"hidden":false},
             "File":{"offered":true,"write":true,"read":true},"Scr":{"offered":false,"built":false}},
 "trace":{"format":1,"record":true,"replay":true}}
```

| Field | Meaning |
|---|---|
| `formats`, `format2_opcodes` | Program formats and the opcode range this engine accepts. A program using a higher opcode is rejected at load. |
| `limits` | Largest program file, and largest trace accepted by `--replay`. |
| `services.X.offered` | Whether using device X can succeed at all. `false` means the program will get `!Deny`. |
| `In.terminal` | Whether stdin is an interactive terminal. When it is false, input is redirected, and `In.secret.hidden` is false because there is no echo to hide. |
| `Scr.built` | Screen support was compiled in (the `axiom-host-x11` build). `offered` also requires a display that can be opened now. |
| `trace` | Record/replay support and trace format (`TRACE.md`). |

## How the answers are found

Every answer comes from a probe that has no visible effect: one byte of entropy is drawn and discarded, the display is opened and closed without grabbing it, and stdin is checked with `isatty` (`GetConsoleMode` on Windows). No file is created and no input is read.

## Limits

- **A snapshot, not a promise.** The display can go away, and a file write can still fail with `!Io` or `!Deny` for that particular path. `offered: true` means a call can succeed, not that it will.
- **`File` is shown as offered without a probe**, because checking every path is not possible. `read: true` since `@File[path]` (provisional opcode 73): reading is offered too, and a missing file is a `!Io` of that read, not a missing service.

## Asking from inside a program: `offers`

```
yn(b:B) = b ? true → "yes" | false → "no"
main = >Out "screen: " ++ yn(offers("Scr")) ++ "\n"
```

`offers("S") : B`, with effect `@Env` and no failures. It answers whether service S can be used right now, so a program can take another path instead of failing with `!Deny`. The name must be a text literal from this list, and anything else is a compile error:

| Name | Service id | `true` when |
|---|---|---|
| `"Out"` | 1 | output is offered |
| `"Rnd"` | 2 | an entropy byte can be drawn (probe) |
| `"Scr"` | 3 | screen support is built in and a display opens (probe) |
| `"In"` | 4 | line input is offered |
| `"In.secret"` | 5 | hidden input is offered (when stdin is not a terminal, typing is not hidden; `--describe` shows this) |
| `"File"` | 6 | file writing or reading is offered |
| — | 7 | reserved for Net (#9/#10) |
| `"Clock"` | 8 | a monotonic millisecond clock is offered, so `budget({ms: …}, …)` will not fail with `!Deny` |
| `"Relay"` | 9 | the relay mailbox is configured (`AXIOM_DHMP_MAILBOX`, `AXIOM_DHMP_ME`, `AXIOM_DHMP_PEER`, docs/DHMP_RELAY.md). It says nothing about whether the peer has answered: `mbox_*` can still give `!Pending` |

How it works: format-2 opcode **57 OFFERS** (`ru`: destination, service id), allocated provisionally in the AGENT_COORDINATION.md table. The engine answers `false` when the host lacks the service's callbacks. Otherwise it asks the optional `AxHost.offers` callback, which must have no visible effect. The console host's callback runs the same probes as `--describe`, so a program and `--describe` give the same answers for services 1–6 (this is tested). `--describe` lists Relay using the same configuration checks, without creating directories or packets.

The answer is an observation, so `--record` stores it as an `env <id> <0|1>` event, and `--replay` serves the recorded answer. A program recorded with a display therefore replays its "screen available" path on a host without one.

**Limits:** the answer is a snapshot. A display can disappear between `offers("Scr")` and `@scr0`, so the later call can still fail with `!Deny` and the program must still handle it. An engine without opcode 57 rejects such programs at load.

Tests: `python3 compiler/tests/test_describe.py axiom_adapter/axiom-host` (8 checks) and `python3 compiler/tests/test_offers.py axiom_adapter/axiom-host` (12 checks).
