# AXIOM–DHMP integration

Owner authorized a native implementation of DHMP for AXIOM on 2026-12-01. No C# or .NET runtime dependency is planned. DHMP remains a separate project; no modifications there.

Initial increment: native C wire codec and fixed-record validation, independently authored from the DHMP V1 contract. C is a host implementation boundary, not the application language. The subsequent increments below add native transport, sessions and experimental AXIOM bindings.

- Data packets carry exactly one negotiated fixed-size application record, with no DHMP-owned header/trailer.
- Compatibility metadata uses separate control packets. The codec does not authenticate peers.
- Raw IPv6 is the intended preferred carrier. Explicit UDP compatibility is appropriate for hosts without usable raw IPv6. TCP loopback PR #9 is not DHMP.
- No silent delivery, ordering, freshness, encryption or retransmission guarantees.
- Start with configured peers and bounded storage. Do not silently downgrade authenticated sessions.
- Application-level computational messages, correlation and delivery policy should be written in AXIOM when its capabilities allow it.

Local codec tests: make -C axiom_adapter test-dhmp. Windows x64 MSVC prompt, from axiom_adapter: cl /nologo /std:c11 /W4 /WX axiom_dhmp.c test_dhmp.c /Fe:test_dhmp.exe then test_dhmp.exe.

Current status: wire codec, configured-peer native data carrier, compatibility session and experimental AXIOM bindings implemented. The codec, Linux IPv6 UDP carrier and session tests pass locally, including bidirectional native peers. The full AXIOM program integration test, Windows, raw IPv6 and original DHMP runtime interoperability remain unverified.

Next: full compiler/runtime execution, reference conformance and authenticated profile, then remote-peer support.

## Configured-peer carrier

Native C API: axiom_dhmp_carrier.h. UDP uses numeric IPv6 endpoints, nonzero configured ports, exact records and a conservative 1232-byte ceiling. Linux raw mode uses experimental IPv6 protocol 253, zero ports, an explicit experimental opt-in and a 1240-byte ceiling. Both require explicit plaintext opt-in. No automatic fallback, peer discovery, authentication, retransmission, scoped link-local addresses, or concurrent ownership. Send completion means local submission, not delivery. A receive consumes one datagram and returns an explicit outcome; malformed lengths leave the caller output unchanged. Connected socket filtering is not authentication.

Linux test: make -C axiom_adapter test-dhmp-carrier. Executed locally against an independent UDP peer with strict compiler flags, including exact wire bytes, malformed lengths, unauthorized source port, timeout, gate and cleanup checks. Source hashes matched committed blobs. Raw IPv6 socket creation failed EPERM in the execution environment, so raw execution is unverified. Windows code is not compiled or executed. The carrier is exposed through the experimental loopback-only AXIOM bindings below. It must not be used for sensitive data. This is not a complete DHMP session or interoperability certification.

## Compatibility sessions

The new native session API opens distinct data and control channels, using raw IPv6 protocols 253/254 or distinct configured UDP ports. A single HELLO/ACCEPT attempt uses a caller-supplied nonzero correlation and bounded monotonic timeout. The acceptor checks version, record size, schema and receive limit; it returns a REJECT reason on incompatibility. Both peers retain a data carrier only on local success. The advertised receive limit is exactly one record. Application data is opaque, including records that look like control packets. No authentication, security downgrade, Poke, automatic retry, session resumption or remote delivery guarantee. Start the accepting peer first. The caller must supply a fresh correlation; a compatibility exchange is not identity proof. Pre-handshake data queued on the socket is not authenticated. Do not send sensitive data. This subset is not a full reference Connector implementation.

New tests: make -C axiom_adapter test-dhmp-session. Executed locally on Linux with the exact committed C sources and Python fixtures (Git blob hashes verified). Codec, carrier and session tests pass; the carrier and session also pass with UBSan and strict warnings. Windows/raw IPv6 and the original DHMP runtime remain unverified.

## Experimental language bindings

Format-2 opcodes 58 DHOPEN (10 registers), 59 DHSEND (3), 60 DHRECV (3), 61 DHCLOSE (2). The gaps 55–57 are rejected by this branch until other experimental operations are integrated. All four report @Net, with a conservative failure set !Deny !Io !Range !Empty !Parse. Timeout maps to !Empty, incompatibility or malformed peer records to !Parse, invalid argument/handle to !Range. These are provisional choices; precise per-operation failure sets and dedicated network failures are future work.

- dhmp_open(role:N, localData:N, remoteData:N, localControl:N, remoteControl:N, size:N, schema:Seq[U8], correlation:N, timeoutMs:N) : N
- dhmp_send(handle:N, record:Seq[U8]) : B
- dhmp_recv(handle:N, timeoutMs:N) : Seq[U8]
- dhmp_close(handle:N) : B

Role 1 initiates, 2 accepts. Schema is exactly 16 bytes. Initiator must provide a nonzero fresh correlation. Send/close return true on success. A single active session per CLI run; handles are monotonically allocated and not reused. Handles are ordinary natural numbers, not unforgeable capability tokens. The host grants authority only when AXIOM_DHMP_LOOPBACK=1; both IPv6 addresses are hardcoded to ::1. Only UDP is exposed to AXIOM initially. No remote address, raw mode or protected session is exposed yet. CLI closes the session on run exit. Other embedding hosts may implement the callbacks separately. Record/replay and OFFERS Net integration require follow-up with Claude; no compatibility is claimed with unmerged #8/#12.

Example (accepting peer swaps local/remote ports and uses role 2):

```text
main =
  p = dhmp_open(1, 47530, 47532, 47531, 47533, 4, enc(Utf8, "AXIOM-DHMP-TEST!"), 12345, 2000);
  sent = dhmp_send(p, enc(Utf8, "PING"));
  reply = dhmp_recv(p, 2000);
  closed = dhmp_close(p);
  >Out dec(Utf8, reply)
```

Local test after build: python3 compiler/tests/test_dhmp_programs.py axiom_adapter/axiom-host. It compiles actual AXIOM source for two peers and checks PING/PONG plus default denial. Ports are selected then released; startup delay is heuristic and can race on a heavily loaded host. Implementation and test committed; the full engine/compiler checkout was unavailable locally (GitHub DNS resolution failed), so the AXIOM test is not yet compiled or executed. The harness now runs default-denial, stale handle, short schema and compiler type checks even when IPv6 is unavailable, skipping only socket exchange. No Actions used.

## Control-plane review decisions and evidence (2026-12-01)

- Reference DHMP Control V1 explicitly aborts malformed/truncated control from the configured peer. Keep that behavior, rather than silently skipping malformed packets. A valid but mismatched correlation is ignored under the original deadline. The deadline is checked again after receive. Tests cover both paths and timeout after a stale-only response.
- Receive limit zero is structurally invalid, matching the reference control message validation. A positive advertised limit smaller than the record remains structurally decodable so compatibility evaluation can issue REJECT 4. A locally generated HELLO always advertises at least one complete record.
- ACCEPT is not a mutual commit: the accepting side may return success when its ACCEPT is lost and the initiating side times out. Local success does not prove remote session establishment or delivery. No automatic retries.
- The data socket is opened before negotiation to avoid dropping legitimate first packets from a peer that completes its side first. Plain V1 has no authenticated session identifier, so queued early/stale records cannot be attributed to the newly negotiated session. The caller must not interpret them as authenticated or fresh. Blind draining after ACCEPT could discard valid first packets. Do not rely on session isolation until the authenticated profile is implemented.
- Tests exercise actual IPv6 UDP sockets with a Python wire peer and two native C sessions (separate sockets), both directions. IPv4-mapped and wildcard endpoints, wrong lengths, malformed control and stale correlations are tested. Strict C11 build and UBSan pass for the codec/carrier/session subset. Git blob hashes checked against the branch. This does not certify full AXIOM execution, Windows, raw IPv6 or interoperability with the original DHMP implementation.
