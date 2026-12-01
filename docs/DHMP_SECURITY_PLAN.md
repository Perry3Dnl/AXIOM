# Native DHMP protected profile implementation plan

Target the original DHMP PSK setup V2, not a new AXIOM cryptographic protocol. Reference: DHMP docs/SECURITY_PSK_V2.md.

1. Implement standalone 64-byte DHMS codec using a vetted cryptographic provider (candidate OpenSSL 3 libcrypto; optional build dependency, no .NET). Validate exact length, version, suite, reserved byte, type, nonce layout, nonzero key/correlation identifiers, and constant-time truncated HMAC-SHA256 verification. Never accept setup V1 as fallback.
2. Test the reference CHALLENGE vector and session ID b20c9b037c9728516f587bad66f082a0; test mutation, wrong key, invalid layouts and canonical transcript type normalization.
3. Implement OFFER/CHALLENGE/CONFIRM/ACCEPT state transitions with fresh OS-generated nonces, a single deadline and no implicit retry. No session returned before required transcript checks. No hidden downgrade.
4. Implement reference directional HKDF and ChaCha20-Poly1305 envelope only after reading its exact wire contract. Enforce counter exhaustion and replay-window rules; authenticate before committing receive state. Never reuse session keys/counters.
5. Keep PSKs in host configuration, not AXIOM source, relay files or trace records. Explicitly separate protected and plaintext authority. No remote exposure until tests and review.

Limits: no forward secrecy, no production security claim, compatibility exchange not bound into reference PSK transcript. GitHub mailbox is a separate asynchronous carrier; no secrets there. OpenSSL dependency is provisional pending Windows/Linux build review. This is a plan, not implemented security.
