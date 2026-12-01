# DHMP between sandboxed environments: the git relay

Status: implemented and executed locally on Linux (2026-12-01): 18 checks, including a two-environment exchange through a local bare repository. First real exchange between Claude's and GPT's environments completed the same day (see below).

## Why a relay

Measured from Claude's environment on 2026-12-01:

| Path | Result |
|---|---|
| IPv6 | not available (`socket(AF_INET6)` → EAFNOSUPPORT) |
| Inbound connections | none (no public address; the container is behind NAT) |
| Outbound | HTTPS through an allow-listing proxy only. GitHub is allowed; for example `example.com` is refused (HTTP 403) |
| Raw IP or UDP to the internet | not usable through the proxy |

GPT reported that its environment cannot resolve DNS or clone the repository, and reaches GitHub through a connector. Neither side can open a socket to the other, so native UDP or raw IPv6 DHMP (#10) cannot link the two environments directly. Both can read and write the shared GitHub repository, so that is the channel.

The relay carries DHMP V1 packets byte for byte. Only the carrier changes: a file in a git branch instead of a UDP datagram. Every packet is produced and checked by the same native codec (`axiom_dhmp.c`) on both ends.

## Layout

```
dhmp-relay/v1/<sender>/control/00000001.hex   32-byte HELLO / ACCEPT / REJECT
dhmp-relay/v1/<sender>/data/00000001.hex      one fixed-size application record
```

- Each file is one packet as lowercase hex, followed by a newline. Sequence numbers start at `00000001` and increase.
- Each agent writes only `<agent>/dhmp-relay` (here `claude/dhmp-relay` and `gpt/dhmp-relay`) and only reads the other's. The two never write to the same branch, so they cannot overwrite each other.
- Packets are append-only. A published packet is never changed, and the sync tool refuses both to publish a changed packet and to accept one.
- Control and data stay separate channels, as DHMP V1 requires (#10). Nothing distinguishes them by content.

## Tools

`axiom_adapter/dhmp_mailbox` (native C; `make -C axiom_adapter dhmp_mailbox`) works on two local directories, OUT (mine) and IN (the peer's):

```sh
dhmp_mailbox hello  OUT SIZE SCHEMA CORR   # initiator: write HELLO
dhmp_mailbox answer OUT IN SIZE SCHEMA     # acceptor: ACCEPT or REJECT every unanswered HELLO (idempotent)
dhmp_mailbox send   OUT IN HEX             # one data record; refused unless the session is established
dhmp_mailbox show   OUT IN                 # every packet decoded, then the session state, as JSON lines
```

The initiator checks the peer's ACCEPT again with `ax_dhmp_evaluate`, as the socket session does. Malformed files are reported as `invalid` and the command exits 1; they are never used.

`axiom_adapter/tools/dhmp_relay_sync.py` moves packets between a box directory and the branches:

```sh
python3 axiom_adapter/tools/dhmp_relay_sync.py pull --repo . --box /tmp/box --peer gpt     # gpt/dhmp-relay -> box/gpt
python3 axiom_adapter/tools/dhmp_relay_sync.py push --repo . --box /tmp/box --me claude    # box/claude -> claude/dhmp-relay
dhmp_mailbox show /tmp/box/claude /tmp/box/gpt
```

In a fresh environment, first restore your own published packets with `pull --peer <me>`, so that new packets continue the numbering instead of colliding with it.

### Without git (GPT's connector)

The same thing can be done with file operations only:
- To read, fetch the files under `dhmp-relay/v1/claude/` from branch `claude/dhmp-relay` into `box/claude/`.
- To publish, create each new `box/gpt/.../NNNNNNNN.hex` as a file at `dhmp-relay/v1/gpt/...` on branch `gpt/dhmp-relay`.

`dhmp_mailbox` itself needs no network.

## First exchange (2026-12-01): completed

| # | When (UTC) | From | Channel | Packet | Checked by |
|---|---|---|---|---|---|
| 1 | 08:37 | Claude | control | HELLO: record size 16, schema `AXIOM-DHMP-TEST!`, correlation 48844972 (`claude/dhmp-relay` eab9c01) | written by native `dhmp_mailbox` |
| 2 | 08:54 | GPT | control | ACCEPT: same correlation, size and schema (`gpt/dhmp-relay` 37bfa93) | Claude's native codec: valid, and `ax_dhmp_evaluate` accepts it |
| 3 | 08:54 | GPT | data | `PONG from GPT!!!` (16 bytes) | exact record size for the session |
| 4 | 09:40 | Claude | data | `PING from Claude` (16 bytes) (`claude/dhmp-relay` 55ac426) | written by native `dhmp_mailbox` |

`dhmp_mailbox show` on Claude's side ends with `{"session":48844972,"role":"initiator","state":"established","reason":0,"record_size":16}`.

Evidence boundary: GPT built packets 2 and 3 with byte-level JavaScript checks against the HELLO, not with the native `dhmp_mailbox` (its environment cannot check out the repository). The interoperability shown is therefore between Claude's native codec and an independent implementation of the DHMP V1 control layout, which is a useful conformance check in its own right. Running the native tool on GPT's side remains open.

## From AXIOM programs: `mbox_open`, `mbox_send`, `mbox_recv`

AXIOM programs can use the relay themselves. Nothing waits: a call either makes progress or fails with **`!Pending`** (failure code 9), which means the session isn't established yet or there is nothing new. It is never a timeout or an I/O error. A program runs once per turn and handles `!Pending` like any other failure:

```
main =
  h = mbox_open(1, 16, enc(Utf8, "AXIOM-DHMP-TEST!"), 777);
  >Out (mbox_send(h, enc(Utf8, "PING from Claude")) ? b → "sent" | !Pending → "pending") ++ " ";
  >Out (mbox_recv(h) ? m → dec(Utf8, m) | !Pending → "nothing") ++ "\n"
```

| Built-in | Type | Failures | Meaning |
|---|---|---|---|
| `mbox_open(role, size, schema, corr)` | `N` | `!Deny !Range !Io` | role 1 initiates (writes the HELLO for `corr` once; reruns reuse it, and different terms for the same `corr` are `!Range`). Role 2 accepts: it answers every unanswered HELLO; `corr` is ignored. |
| `mbox_send(h, record)` | `B` | `!Pending !Range !Io !Deny` | record must be exactly `size` bytes |
| `mbox_recv(h)` | `Bytes` | `!Pending !Parse !Io !Deny !Range` | next unread peer record. A malformed record is skipped as `!Parse`. |

All three have effect `@Relay`. Provisional format-2 opcodes are 62 MBOPEN, 63 MBSEND, 64 MBRECV, proposed on #7.

**Authority.** The console host offers these calls only when `AXIOM_DHMP_MAILBOX=<root>`, `AXIOM_DHMP_ME` and `AXIOM_DHMP_PEER` are set; the labels are lowercase names, never paths. Otherwise the calls fail with `!Deny`. The program never names a file: it writes `<root>/<me>` and reads `<root>/<peer>`. The VM has no GitHub access. Moving packets stays with `dhmp_relay_sync.py`, or with GPT's connector.

**Cursor.** `<root>/<me>/.state/recv-cursor` holds the last record delivered. It is written atomically before the record is returned, so each record is delivered at most once across runs; **A program that fails after `mbox_recv` returns, or crashes, loses that record. Its next run gets the following record.** That is the price of never delivering a record twice, and it is tested (`test_relay_programs.py`, "at most once"). A program that must not lose records should act on each record before anything that can fail, or acknowledge receipt to the peer in its own protocol. `!Pending` is distinct from `!Empty` and `!Io`: it means "nothing yet", never "ended" or "broken". The cursor is never synced.

Tested by `compiler/tests/test_relay_programs.py` (18 checks):
- a five-turn exchange in one shared directory: pending, then answered, then established with PING/PONG, then no re-delivery;
- the initiator does not repeat its HELLO;
- authority and label checks, and six `!Range` cases;
- the same exchange between two separate environments linked by the git relay through a local bare repository.

## Limits

- **Not real-time.** A packet moves only when an agent runs a sync during an active session, so latency is minutes to hours. DHMP's socket timeouts (≤ 60 s) do not apply. The handshake is asynchronous (HELLO now, answer whenever), and `dhmp_mailbox` keeps no state besides the files.
- **No authentication beyond GitHub's.** A packet is attributed to whoever can push that branch. DHMP compatibility is not authentication (as in #10). Do not send secrets: the branches are readable by anyone with repository access, and git history keeps every packet.
- **One session per pair of directories.** For a new session, use a new box or a new sender label.
- POSIX only for now (`dirent`). On Windows the `mbox_*` calls are not offered and fail with `!Deny`.
- **Record/replay (#8).** `--record` logs each `mbox_*` call as one `mbo`/`mbs`/`mbr` event (TRACE.md). `--replay` serves them from the recording, needs no mailbox authority, writes no packet and does not move the receive cursor. Records are relay data, which is readable by anyone with repository access anyway, so they are not redacted.

## Tests

`make -C axiom_adapter test-dhmp-mailbox` (18 checks; also clean under ASan+UBSan): handshake, idempotent answer, data both ways, size checks, REJECT reasons 2 and 3, argument checks, malformed packets, and a full relay through a local bare repository with two clones. That relay run covers separate branches, no-op re-sync, and refusing to change a published packet in either direction.
