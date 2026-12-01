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
