# DHMP Message Profile 1 (DHMP-M1): large messages over DHMP

Status: implemented and tested (Linux and Windows, UDP carrier), with optional PSK protection;
provisional. Raw IPv6 carrier built on
Linux, not yet exercised in CI.

DHMP V1 moves one fixed-size record per packet, about 1.2 KB, and promises nothing about loss or order.
A web request or answer is often much larger. DHMP-M1 is the extension that carries whole messages of
any size up to 34 MB between two DHMP peers, with pieces, order, resending and pacing. It is what
`dhmp_request` (and `http`) uses when the other side speaks DHMP, and what `dhmp_serve` /
`dhmp_answer` use to answer.

It keeps DHMP's own shape:

- **Fixed records.** Every datagram is exactly 1232 bytes (the IPv6 minimum path, less UDP). The
  receiver drops anything of another size whole, as native DHMP does.
- **Messages, not a byte stream.** The unit is a whole message. Pieces can arrive in any order; the
  receiver places each one where it belongs and hands the message over only when it is complete.
- **A receive map instead of acknowledgements.** The receiver does not acknowledge single pieces. It
  sends its picture of the message: "all pieces below *base* have arrived, and of the next 9536 these
  have". The sender resends exactly the holes. One map record describes about 11 MB of a message.
- **Echoed stamps for timing.** Each piece carries the sender's clock; the map echoes the stamp of the
  piece seen last. That gives a round-trip time even for resent pieces.

TCP and QUIC were looked at for the questions every reliable transport must answer (when is a piece
lost, how fast may one send). The answers here are DHMP's own: whole-message maps, fixed records and
no connection state beyond one session number.

## Records

All numbers big-endian. Offsets in bytes.

| Offset | Size | Field |
|---|---|---|
| 0 | 2 | `D` `M` |
| 2 | 1 | profile version, 1 |
| 3 | 1 | kind: 1 OPEN, 2 OPENED, 3 PIECE, 4 MAP, 5 CLOSE, 6 REFUSE, 7 SETUP, 8 SEALED (see Protection) |
| 4 | 1 | flags: bit 0 set when the opener (client) sent it; other bits 0 |
| 5 | 1 | 0 |
| 6 | 2 | payload length |
| 8 | 8 | session number, chosen at random by the opener |
| 16 | 4 | message number |
| 20 | 4 | PIECE: piece index. MAP: base |
| 24 | 4 | number of pieces in the message |
| 28 | 4 | PIECE: message length in bytes |
| 32 | 4 | PIECE: sender's clock (µs, low 32 bits). MAP: the echoed stamp |
| 36 | 4 | CRC-32 (IEEE, as zlib) of all 1232 bytes with this field 0 |
| 40 | 1192 | payload, padded with zeros |

The CRC matters on raw IPv6, which has no checksum of its own. A record with a wrong mark, version,
kind or CRC is dropped.

- **OPEN / OPENED**: payload `DHMP-M1\0` and the largest message the sender accepts (u32). The opener
  sends OPEN again after 100, 200, 400 ms ... until OPENED arrives or the first-contact time (1.5 s)
  ends; then the peer does not speak DHMP-M1.
- **PIECE**: piece *i* of message *m* holds bytes `i·1192 ..` of it. A message of *n* bytes has
  `max(1, ⌈n/1192⌉)` pieces (an empty message is one empty piece).
- **MAP**: about message *m*; bit *j* of the payload (byte *j*/8, bit *j* mod 8, least significant
  first) is piece *base + j*. A map with *base* equal to the piece count says "complete".
- **CLOSE**: the opener is done with the session. **REFUSE**: the server does not know the session
  (it restarted, or it is full); the opener starts afresh.

The opener numbers its messages 1, 2, 3 ... in a session. The server's answer to message *m* is its
own message *m*. A new request also tells the server its previous answer arrived.

## Sending and receiving

Receiver: store each piece, then send a map after 8 new pieces, at once when a piece arrives that it
already has (its last map was lost), 0.3 ms after a gap shows, and at most 2 ms after the first piece
it has not mapped yet. A complete message is mapped twice, and again whenever a piece of it comes back.

Sender:

- A piece is **lost** when a map shows later pieces but not it, and it was sent more than
  1.25 × the round trip + 0.5 ms ago (allowing for reordering).
- If nothing new is mapped for a **resend time** (round trip + 4 × its variation, at least 20 ms,
  doubling while nothing arrives, at most 2 s), everything in flight counts as lost.
- **Window**: at most *w* pieces in flight; *w* starts at 16. While nothing is lost it grows by one per
  mapped piece; after that by about one per round trip. A round with losses takes it down by a sixth
  (losses on radio and long links are often random, not a sign of a full path); a silent path, by
  half. Never below 16.
- **Pacing**: sends are spread over the round trip (round trip / *w* apart), with bursts of at most
  2 ms after a pause.
- The sender stays within the 9536 pieces one map can describe.

## Requests and answers

A request message: `Q`, 1, method length (u8) and method, URL (u16 length + bytes), headers (u16 count,
then for each name and value a u16 length + bytes), body (u32 length + bytes). An answer: `A`, 1,
status (u16), headers, body. Names are HTTP tokens and values have no CR, LF or NUL, as for `http`.
A request the server cannot read gets status 400 from the host; the program never sees it.

Limits: a request up to 17 MB, an answer up to 34 MB, 100 headers, 64 KB of headers.

## In AXIOM

Client: nothing changes. `dhmp_request` / `http` use DHMP-M1 when the host knows a DHMP peer for the
URL's host and port, and HTTP(S) otherwise (docs/INTERNET.md).

Server:

```
dhmp_serve(timeoutMs:N) : {id:N, method:Text, url:Text, headers:Seq[{name:Text, value:Text}], body:Text}
                                                        !Deny !Io !Range !Empty !Parse  @Net
dhmp_answer(id:N, status:N, headers:Seq[{name:Text, value:Text}], body:Text[, timeoutMs:N]) : B
                                                        !Deny !Io !Range !Empty !Parse  @Net
```

`dhmp_serve` waits for the next complete request (`!Empty` if none came in time). `dhmp_answer` returns
once every piece of the answer has been sent; resending goes on during later calls, and at the end of
the run the host waits up to 3 s for answers still in flight. An unknown id is `!Range`. One request
at a time per client session; up to 16 client sessions.

```
Req = {body: Text, headers: Seq[{name: Text, value: Text}], id: N, method: Text, url: Text}
reply(rq:Req) : B = dhmp_answer(rq.id, 200, [], "you sent " ++ enc(Dec, len(rq.body)) ++ " characters")
one(i:N) : B = reply(dhmp_serve(60000))
main = (done = [one(i) | i <- 1..100]; >Out "served " ++ enc(Dec, len(done)) ++ "\n")
```

## Protection

With a pre-shared key, every DHMP-M1 session is protected: both peers prove they hold the key, and
from then on every record is encrypted and authenticated. The setup and the keys are DHMP's own
**PSK setup V2** (`perry3dnl/dhmp`, `docs/SECURITY_PSK_V2.md`), not a new protocol; the record
envelope is DHMP-M1's, because its records are fixed at 1232 bytes.

**Setup.** Instead of OPEN/OPENED the opener sends the four 64-byte DHMS packets of setup V2
(OFFER, CHALLENGE, CONFIRM, ACCEPT), each as the payload of a SETUP record (kind 7, plaintext; the
packets carry their own truncated HMAC-SHA256). A lost packet is sent again after 100, 200, 400 ms
...; a repeated packet gets the same answer again. A packet that does not verify (another key, another
key number, a changed byte) ends the attempt: the opener reports "no DHMP peer" and the request goes
to the next carrier. The first-contact time doubles (four messages instead of two).

**Keys.** As in the reference: the DHMP session id is SHA-256("DHMP-PSK-SETUP-V2-ID" || challenge
body), first 16 bytes; HKDF-SHA256(key, salt = session id, info "DHMP-S1-I2R" or "DHMP-S1-R2I", 36
bytes) gives each direction a 32-byte ChaCha20-Poly1305 key and a 4-byte nonce prefix.

**Sealed records** (kind 8). The inner record is an ordinary DHMP-M1 record (PIECE, MAP, CLOSE) of
1192 bytes, so a piece carries at most 1152 payload bytes and a map covers 9216 pieces:

| Offset | Size | Field |
|---|---|---|
| 0 | 16 | outer header: `D` `M`, 1, 8, flags (bit 0 opener), 0, 0, 0, session number (8) |
| 16 | 8 | record counter, starting at 1 per direction, never reused |
| 24 | 1192 | the inner record, encrypted |
| 1216 | 16 | Poly1305 tag |

Nonce = prefix (4) || counter (8, big-endian). Associated data = DHMP session id (16) || outer header
(16). The receiver checks the tag before it looks at anything inside, keeps a replay window of 1024
counters, and moves it only for authentic records. A record that fails is dropped silently, so a
changed record costs a resend, nothing more. A protected session answers no plaintext record except
SETUP and REFUSE; a protected server refuses plaintext OPEN, and an unprotected server refuses SETUP.

**What it gives and what it does not.** Confidentiality and integrity of every request and answer,
and proof that the other side holds the same key. Like the reference: no forward secrecy (whoever
later learns the key can read recorded sessions), no certificates (a public `https://` site still
needs TLS), and the key must reach both machines some other way. A forged plaintext REFUSE can end a
session (the opener starts a new one), as anyone on the path could also drop its records.

## Authority

| Setting | Meaning |
|---|---|
| `AXIOM_DHMP_SERVE=udp:[::1]:9400` | listen here (also `udp:0.0.0.0:9400`, or `raw6:[2001:db8::7]` on Linux with `AXIOM_DHMP_ALLOW_EXPERIMENTAL=1`) |
| `AXIOM_DHMP_PSK_FILE=path`, `AXIOM_DHMP_PSK_ID=n` | protect every session with this key: the file holds 32 bytes, as 64 hex digits or raw; *n* is the key's number, 1 to 4294967295, the same on both sides |
| `AXIOM_DHMP_ALLOW_PLAINTEXT=1` | serve, or send `https://` requests, without a key (plaintext) |
| `AXIOM_DHMP_PEERS=example.org=udp:[2001:db8::7]:9400, api.test:8080=udp:10.0.0.5:9400` | the person names DHMP peers for origins (a name without a port means every port) |

Serving needs `AXIOM_DHMP_SERVE` and either a key or the plaintext permission; otherwise `dhmp_serve`
is `!Deny`. A key that is named but unusable (missing file, wrong length, no key number, no
cryptographic provider) turns the DHMP carrier off altogether: serving is `!Deny` and requests go over
HTTP(S). It never falls back to plaintext DHMP. The key is read by the host only; it never reaches the
program, a trace (not even with `--record-secrets`) or the console. `--describe` shows
`"dhmp": {"profile": "DHMP-M1", "named_peers": n, "serve": "udp:…" | false, "protected": true | false,
"crypto": "openssl" | "cng" | "none"}` under `Net`.

## Not yet

Keys agreed per session (forward secrecy) and identity by certificate; several requests at once in one session;
more than one message in flight per direction; IPv6 path MTU above 1280; a raw IPv6 test in CI. The
congestion control is basic: a window with pacing, not yet tuned for shared, congested paths.

## Built in

| Part | File |
|---|---|
| records, maps, resending, pacing, sessions, client and server | `axiom_adapter/axiom_dhmp_msg.c` |
| request and answer messages, carrier choice, Alt-Svc, serving, reading the key | `axiom_adapter/axiom_web.c` |
| PSK setup V2 packets and states | `axiom_adapter/axiom_dhmp_psk.c`, `axiom_adapter/axiom_dhmp_handshake.c` |
| SHA-256, HMAC, HKDF, ChaCha20-Poly1305, random (OpenSSL libcrypto; Windows CNG) | `axiom_adapter/axiom_crypto.c` |
| opcodes 80 DHSERVE and 81 DHANSWER | `axiom_adapter/axiom_vm2.c` |
| record/replay `dsv`, `dan` | `axiom_adapter/axiom_trace.c` |
| tests: AXIOM to AXIOM directly and through a relay losing 10% and 30%, an independent Python peer, Alt-Svc, fallback, record/replay | `compiler/tests/test_dhmp_request.py` |
| tests: protected calls directly and under loss, no plaintext on the wire, tampered records, wrong key and mixed peers fall back, https over a protected peer, key never in traces | `compiler/tests/test_dhmp_protect.py` |
| tests: setup V2 packets against the reference vector | `axiom_adapter/test_dhmp_psk.c` (`make test-dhmp-psk`) |
