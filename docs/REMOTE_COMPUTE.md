# Remote compute with evidence: request, compute, checked reply

Status: implemented and tested on Linux (2026-12-01): two mailbox environments linked by the git relay through a local bare repository (`compiler/tests/test_remote_compute.py`, 26 checks). Cross-OS milestone met the same day: a Linux requester and a Windows worker (manual workflow `relay-windows-worker.yml`, runs 46752810050 and 46752993779) exchanged session 4242 over GitHub, and F, R and G all came back `checked` with both sides `established`. See the runbook below.

One machine (the **requester**) asks another (the **worker**) to compute something. The worker returns the answer together with what the requester needs to check it. Every part that decides anything is an AXIOM program in `compiler/examples/remote/`:

| File | Role |
|---|---|
| `protocol.axc` | module: record layout, the tasks, the checks. Shared by both sides, so they cannot disagree about the format. |
| `pratt.axc` | module: Pratt primality certificates. The worker finds them; the requester checks them. |
| `send.axc` | requester: sends a batch of requests read from `@In` |
| `worker.axc` | worker: answers every request that has arrived, each under a step budget |
| `collect.axc` | requester: receives replies and gives each one an evidence level |

The transport is the DHMP relay mailbox (`docs/DHMP_RELAY.md`): `mbox_open/send/recv`, moved between machines by `dhmp_relay_sync.py` or any tool that copies the packet files. Nothing waits. Each program runs once per turn and either makes progress or reports that it is pending.

## Records

Every record is 128 bytes of ASCII text, padded with spaces (session schema `AXIOM-COMPUTE-01`, correlation 4242):

```
request   Q <id> <kind> <numbers>               Q 9 G 240 46
reply     A <id> <kind> <numbers> = <answer>    A 9 G 240 46 = ok 2 -9 47
cert      C <id> <m> <a> <q1> ... <qk>          C 14 9157 6 2 3 7 109
```

Certificate lines for a request are sent before its reply. The collector keeps them, per id, until the reply arrives.

The reply repeats the request, so the requester checks the answer against the question that was actually asked.

## Tasks

Each task is chosen so that checking an answer costs much less than finding it.

| Request | Worker computes | Reply | Requester checks |
|---|---|---|---|
| `F n` | smallest factor by trial division; for a prime, a Pratt certificate | `ok p q`, or `prime cert` after its `C` lines | p ≥ 2, q ≥ 2, p·q = n; or the certificate (below) |
| `R n` | integer square root (Newton) | `ok r` | r² ≤ n < (r+1)² |
| `G a b` | extended Euclid | `ok g x y` | g ≥ 1, g divides a and b, a·x + b·y = g. Together these prove g = gcd(a, b). |

The worker computes each answer, certificate included, under `budget({steps: 400000}, …)`. Running out gives the reply `budget`, never a partial answer. An unknown task gives `unknown`, and anything out of range (F 1, G 0 0) gives `refused`. No request can make the worker fail.

## Primality certificates (`pratt.axc`)

A line `C id m a q1 … qk` claims that m is prime. The claim holds when all of these are true:
- a^(m−1) ≡ 1 (mod m);
- a^((m−1)/q) ≢ 1 (mod m) for every listed q;
- the listed q are exactly the primes of m − 1, so that dividing them out of m − 1 leaves 1.

Then a has order m − 1 modulo m, which only a prime m allows (Lucas, Pratt). Every q must itself be proven prime: below 1000 by trial division, otherwise by a line of its own. Each q is smaller than its m, so checking every line once, with no recursion, proves the whole tree.

The requester's cost is a few modular exponentiations per line. The worker's cost is trial division of each m − 1. Example: 10000000019 is proven by 4 lines (10000000019, 73259, 36629, 9157). A broken certificate is `INVALID`; tested cases are a wrong witness, a missing prime, a large factor without a line, a composite, and a factor below 2. A `prime` reply without a certificate is only `reported`.

## Evidence levels (`collect.axc`)

| Level | Meaning |
|---|---|
| `checked` | the requester verified the answer itself, from the numbers alone. The worker does not need to be trusted. |
| `reported` | a claim the requester cannot check (`prime` without a certificate). It rests on the worker. |
| `refused` | the worker declined (over budget, unknown task, out of range) |
| `INVALID` | the answer is wrong, has the wrong shape, is malformed, answers a request that was not sent, is a second reply to the same request in this run, or carries a certificate that does not prove the claim |

The collector never fails on a reply: every problem becomes a verdict. This matters because the mailbox delivers each record at most once.

Static evidence about the worker itself: `tools/flow.py` on `worker.axiom` reports `>Relay: @Relay (data)` and nothing else. The replies depend only on what was received: no clock, no input, no entropy. A steps-only budget is deterministic, so the flow tool does not count it as a clock observation; an `ms` budget would be.

## Example

```
$ send     (stdin: 7 F 91; 8 R 50; 9 G 240 46; 10 F 97; 11 F 1000000000039; 12 Z 3; 14 F 10000000019)
pending  7 F 91          ← first turn: the worker has not answered the HELLO yet
...
$ worker   → answered 0  (answers the HELLO)
$ send     → sent     7 F 91 ...
$ worker
Q 7 F 91  ->  A 7 F 91 = ok 7 13
Q 11 F 1000000000039  ->  A 11 F 1000000000039 = budget
Q 14 F 10000000019  ->  C 14 10000000019 2 2 131 521 73259 | C 14 73259 2 2 36629 | C 14 36629 2 2 9157 | C 14 9157 6 2 3 7 109 | A 14 F 10000000019 = prime cert
...
answered 7
$ collect  (same stdin)
[7 F 91] checked   91 = 7 * 13
[8 R 50] checked   isqrt(50) = 7
[9 G 240 46] checked   gcd(240, 46) = 2 = 240*-9 + 46*47
[10 F 97] checked   97 is prime (below 1000, by trial division)
[11 F 1000000000039] refused   over the worker's step budget
[12 Z 3] refused   worker answered: unknown
[14 F 10000000019] checked   10000000019 is prime (Pratt certificate, 4 lines)
received 7
```

A dishonest worker (tested) gets `INVALID` for each of these:
- a wrong answer (`A 7 F 91 = ok 7 12`);
- a reply to a request that was not sent (`A 99 F 91 = …`);
- a second reply to the same request;
- a false certificate (`C 15 1000001 2 2 5` with `prime cert`).

Its uncertified `prime` is only `reported`.

## Runbook: Linux ↔ Windows

Labels name the machines (lowercase, no paths). Here the requester is `linux` and the worker is `windows`. Either side can take either role.

1. Both: build the host. On Windows, this needs the mailbox port. Then compile the three programs:
   `python3 compiler/axc.py compiler/examples/remote/worker.axc -o worker.axiom`, and likewise `send` and `collect`.
2. Both: set `AXIOM_DHMP_MAILBOX=<box dir>`, plus `AXIOM_DHMP_ME` and `AXIOM_DHMP_PEER`.
3. Repeat the turns, syncing before and after each:
   `python3 axiom_adapter/tools/dhmp_relay_sync.py push --repo . --box <box> --me <me>`, then `pull --peer <peer>`.
   1. linux `send` (pending)
   2. windows `worker` (answers the HELLO)
   3. linux `send` (sent)
   4. windows `worker` (computes)
   5. linux `collect` (checked)
4. Each machine writes only its own `<label>/dhmp-relay` branch.

**Acceptance for the milestone:** step 3.5 on the requester prints `checked` for the F, R and G requests computed on the other operating system, and both sides' `dhmp_mailbox show` reports the session `established`.

## Limits

- One batch per line, ids chosen by the requester. A reply is matched to a request by its id, kind and numbers.
- Replies are matched within one collector run: a second reply to the same request is `INVALID`, and certificate lines must arrive in the same run as their reply. A run reads up to 1024 records. The mailbox delivers each record at most once, so a reply from an earlier run is never re-counted.
- A certificate line that does not fit a record is dropped, and the answer is sent as plain `prime` (`reported`).
- No authentication beyond who can push the branch (as for the relay). A forged reply can only be wrong in a way the checks catch, or be a `reported` or `refused` claim, which is labelled as such.
- Numbers must fit the 128-byte record together with the echoed request. A reply that does not fit is sent as `A ? = too long`.
