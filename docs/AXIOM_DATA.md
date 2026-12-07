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

## Experimental wire primitives (not yet a complete AXD format)

Proposed envelope: octets 41 58 44 01 (hex), followed by one tagged value and no trailing data. The version is experimental; it must not be used for production persistence until the complete codec is validated.

Lengths use minimal unsigned LEB128. An integer payload consists of a sign octet (0 nonnegative, 1 negative), a magnitude byte count, and little-endian magnitude octets. Zero is 00 00; negative zero and a redundant high zero octet are invalid. Examples (payloads only):

| Value | Hex |
|---|---|
| 0 | 00 00 |
| -1 | 01 01 01 |
| 256 | 00 02 00 01 |

These primitives are implemented in axiom_adapter/axiom_axd.c using the existing AxBig representation. The integer width is determined by the value; host size_t bounds the addressable serialized buffer, not the mathematical domain. Callers must bound the input and account for allocation before publishing a value. The standalone vector tests are in axiom_adapter/test_axd.c; they are not yet executed or wired into the engine.

The preferred language interface is enc(Native, value) returning Bytes and dec(Native[T], bytes) returning T with explicit !Parse for incompatible or malformed data. It is not implemented yet. The explicit target type preserves AXIOM's static guarantees; native file shorthand can lower to these same operations. Full value tags, collection encodings, rational normalization checks and record validation remain to be implemented.

### Rational and character payloads

Rational values use consecutive integer payloads for numerator and denominator. A rational tag is valid only for a nonzero numerator, a positive denominator greater than one, and gcd equal to one. Integral values use the integer tag. The encoder borrows the runtime's already normalized values; the decoder validates normalization through existing axb_gcd, never approximates, and does not publish partially decoded values. Example -7/3: 01 01 07 00 01 03.

Characters use canonical unsigned LEB128 Unicode scalar values, excluding surrogate code points and values above U+10FFFF. These wire primitives and independent malformed-input vectors are implemented; the full tagged value codec remains pending. Run standalone vectors with make -C axiom_adapter test-axd. Execution evidence is still pending.
