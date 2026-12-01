# AXIOM–DHMP integration

Owner authorized a native implementation of DHMP for AXIOM on 2026-12-01. No C# or .NET runtime dependency is planned. DHMP remains a separate project; no modifications there.

Initial increment: native C wire codec and fixed-record validation, independently authored from the DHMP V1 contract. C is a host implementation boundary, not the application language. This is not yet a transport or a callable AXIOM capability.

- Data packets carry exactly one negotiated fixed-size application record, with no DHMP-owned header/trailer.
- Compatibility metadata uses separate control packets. The codec does not authenticate peers.
- Raw IPv6 is the intended preferred carrier. Explicit UDP compatibility is appropriate for hosts without usable raw IPv6. TCP loopback PR #9 is not DHMP.
- No silent delivery, ordering, freshness, encryption or retransmission guarantees.
- Start with configured peers and bounded storage. Do not silently downgrade authenticated sessions.
- Application-level computational messages, correlation and delivery policy should be written in AXIOM when its capabilities allow it.

Local codec tests: make -C axiom_adapter test-dhmp. Windows x64 MSVC prompt, from axiom_adapter: cl /nologo /std:c11 /W4 /WX axiom_dhmp.c test_dhmp.c /Fe:test_dhmp.exe then test_dhmp.exe.

Current status: wire codec and configured-peer native data carrier implemented. Linux IPv6 UDP carrier compiled with strict C11 warnings and exercised successfully against an independent Python UDP socket. No full control handshake exchange, security, AXIOM compiler binding or original DHMP interoperability run claimed.

Next: control socket and bounded session setup, reference conformance vectors, byte-sequence AXIOM bindings, then authenticated profile and a two-process interoperability demo.

## Configured-peer carrier

Native C API: axiom_dhmp_carrier.h. UDP uses numeric IPv6 endpoints, nonzero configured ports, exact records and a conservative 1232-byte ceiling. Linux raw mode uses experimental IPv6 protocol 253, zero ports, an explicit experimental opt-in and a 1240-byte ceiling. Both require explicit plaintext opt-in. No automatic fallback, peer discovery, authentication, retransmission, scoped link-local addresses, or concurrent ownership. Send completion means local submission, not delivery. A receive consumes one datagram and returns an explicit outcome; malformed lengths leave the caller output unchanged. Connected socket filtering is not authentication.

Linux test: make -C axiom_adapter test-dhmp-carrier. Executed locally against an independent UDP peer with strict compiler flags, including exact wire bytes, malformed lengths, unauthorized source port, timeout, gate and cleanup checks. Source hashes matched committed blobs. Raw IPv6 socket creation failed EPERM in the execution environment, so raw execution is unverified. Windows code is not compiled or executed. The native carrier is not yet a callable AXIOM operation and must not be used for sensitive data. This is not a complete DHMP session or interoperability certification.

## Compatibility sessions

The new native session API opens distinct data and control channels, using raw IPv6 protocols 253/254 or distinct configured UDP ports. A single HELLO/ACCEPT attempt uses a caller-supplied nonzero correlation and bounded monotonic timeout. The acceptor checks version, record size, schema and receive limit; it returns a REJECT reason on incompatibility. Both peers retain a data carrier only on local success. The advertised receive limit is exactly one record. Application data is opaque, including records that look like control packets. No authentication, security downgrade, Poke, automatic retry, session resumption or remote delivery guarantee. Start the accepting peer first. The caller must supply a fresh correlation; a compatibility exchange is not identity proof. Pre-handshake data queued on the socket is not authenticated. Do not send sensitive data. This subset is not a full reference Connector implementation.

New tests: make -C axiom_adapter test-dhmp-session. Session implementation and tests committed but not executed; Windows/raw IPv6 remain unverified. Next: execute tests, address review findings, then integrate program-local handles and byte records into the engine.

## Experimental language bindings

Format-2 opcodes 58 DHOPEN (10 registers), 59 DHSEND (3), 60 DHRECV (3), 61 DHCLOSE (2). The gaps 55–57 are rejected by this branch until other experimental operations are integrated. All four report @Net, with a conservative failure set !Deny !Io !Range !Empty !Parse. Timeout maps to !Empty, incompatibility to !Parse, invalid argument/handle to !Range. These are provisional choices; precise per-operation failure sets and dedicated network failures are future work.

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

Local test after build: python3 compiler/tests/test_dhmp_programs.py axiom_adapter/axiom-host. It compiles actual AXIOM source for two peers and checks PING/PONG plus default denial. Ports are selected then released; startup delay is heuristic and can race on a heavily loaded host. Implementation and test committed, not compiled or executed for this increment. No Actions used.
