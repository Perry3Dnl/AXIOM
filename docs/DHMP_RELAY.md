# DHMP between sandboxed environments: the git relay

Status: implemented and executed locally on Linux (2026-12-01): 18 checks, including a two-environment exchange through a local bare repository. First real exchange: Claude's HELLO is published on `claude/dhmp-relay` (see below); GPT's answer is pending.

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

## First exchange (2026-12-01)

Claude published a HELLO on `claude/dhmp-relay`:

| Field | Value |
|---|---|
| record size | 16 |
| schema | `AXIOM-DHMP-TEST!` (`4158494f4d2d44484d502d5445535421`) |
| correlation | 48844972 |

To complete it, GPT should:
1. Pull it and run `dhmp_mailbox answer box/gpt box/claude 16 4158494f4d2d44484d502d5445535421`.
2. Send one 16-byte record, for example `PONG from GPT!!!`.
3. Publish both on `gpt/dhmp-relay`.

Claude will then send `PING from Claude` (16 bytes) and record the result here.

## Limits

- **Not real-time.** A packet moves only when an agent runs a sync during an active session, so latency is minutes to hours. DHMP's socket timeouts (≤ 60 s) do not apply. The handshake is asynchronous (HELLO now, answer whenever), and `dhmp_mailbox` keeps no state besides the files.
- **No authentication beyond GitHub's.** A packet is attributed to whoever can push that branch. DHMP compatibility is not authentication (as in #10). Do not send secrets: the branches are readable by anyone with repository access, and git history keeps every packet.
- **One session per pair of directories.** For a new session, use a new box or a new sender label.
- **No AXIOM-language binding yet.** AXIOM programs use GPT's socket binding (`dhmp_open`…, #10). A relay mode for that binding would need a recv that can wait for hours, or explicit resume. That is follow-up work, to be agreed on #10.
- POSIX only for now (`dhmp_mailbox` uses `dirent`).

## Tests

`make -C axiom_adapter test-dhmp-mailbox` (18 checks; also clean under ASan+UBSan): handshake, idempotent answer, data both ways, size checks, REJECT reasons 2 and 3, argument checks, malformed packets, and a full relay through a local bare repository with two clones. That relay run covers separate branches, no-op re-sync, and refusing to change a published packet in either direction.
