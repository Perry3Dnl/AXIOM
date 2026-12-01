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

Current status: source implemented; no native transport, control handshake exchange, security, AXIOM compiler binding or interoperability run claimed. Test vectors cover the byte layout and rejection classes; they are not yet compared against a live reference implementation.

Next: reference conformance vectors, Linux raw IPv6 and Windows/Linux UDP carrier, bounded session setup, byte-sequence AXIOM bindings, then authenticated profile and a two-process interoperability demo.
