# AXIOM native data (AXD) — proposed contract

AXD is persistent AXIOM data, not a program file or an architecture-specific memory dump. The proposed extension is .axd. The engine converts external representations into AXIOM values at import and back only on explicit export. Raw Bytes remain uninterpreted until a decoder is requested.

## Minimum v1 scope

- Versioned binary envelope, distinct from executable AXIOM magic.
- Self-describing exact integers, rationals, booleans, Unicode text, bytes, finite sequences and records. No machine pointers, handles, closures or device state.
- Canonical minimal integer magnitudes, positive reduced rational denominators, explicit lengths and stable record field ordering; no fixed machine-word limits on values.
- Validate all lengths, nesting, tags and Unicode before publishing values; apply existing resource budgets. Unknown versions and malformed values fail explicitly.
- Preserve exact values across architectures; physical AAM storage may differ. Reuse compatible packed buffers when ownership and alignment allow. Do not require memory mapping or a new allocator for v1.
- Native save/load must reuse the File effect, host authority, safe replacement and replay. No separate filesystem layer.
- Binary format is not encryption. A third party can implement its specification.

## Implementation sequence

1. Raw byte import plus existing byte export.
2. Specify wire tags, canonical lengths and typed decoder behavior with independent test vectors before assigning a stable format version.
3. Implement native encode/decode using existing numeric and sequence representations; round-trip arbitrary precision and malformed-input tests.
4. Integrate with file operations; optimize block access and AAM-compatible mapping only with measured evidence.

Proposed syntax is not yet a language contract: `@File[path, Native]` and `>File[path, Native] value`. Typed loading must preserve static checking; decide whether an explicit target domain is required before implementation. This document deliberately does not freeze wire tags, extension semantics, or native syntax.
