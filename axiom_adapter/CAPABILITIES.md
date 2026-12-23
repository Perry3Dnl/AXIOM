# AXIOM available capability inventory

Status and backend boundaries are explicit. The complete global ID scheme, dynamic registry, collection loader, and persistent promotion process are not implemented.

## Registered executable contracts in prototype registry revision 1

| ID | Development label | Inputs | Output | Effects and failure |
|---|---|---|---|---|
| 1 | core.even | Exact integer literal or integer slot | Boolean in destination slot | No allocation or external effects; literal borrowed from program storage, slot integer read in place |
| 2 | text.boolean | Boolean literal or slot | UTF-8 text in destination slot | Allocates owned text; may fail for memory; replaced owned text is released |
| 3 | host.write_text | Text constant or slot | No data output; completion status | Borrows text, writes to host stdout, may fail for memory/output; no implicit newline |
| 4 | core.finish | None | No data output | Ends the program; must be final |
| 5 | core.add | Two integers (literal or slot each) | Exact integer in destination slot | Arbitrary precision, no wraparound; allocates owned result; may fail for memory |
| 6 | text.decimal | Integer literal or slot | UTF-8 text in destination slot | Canonical decimal: optional '-', no leading zeros, "0" for zero; allocates owned text; may fail for memory |

Each has contract revision 1. IDs 5 and 6 and slot inputs for ID 1 were added additively on 2026-11-30: every previously valid program keeps its meaning. IDs here are actual **prototype-local** assignments. All other IDs previously discussed remain illustrative/unassigned. Null is a recognized value tag but none of these contracts accepts it.

## Native memory subsystem available beneath the value layer

`ax_memory_create`, `ax_memory_destroy`, `ax_allocate`, `ax_resize`, `ax_release`, `ax_read`, `ax_write`, and `ax_length` implement pool lifecycle, scattered storage, safe access, and reuse. `ax_free_blocks` and `ax_debug_block` are inspection tools. These are native C API names, not exposed AXIOM opcodes. The runtime owns constant and result allocations. General contract-driven ownership is not implemented.

## Planned core inventory without executable contracts or assigned IDs

Constants beyond current UTF-8 pool entries and integer literals; general copy, load, store; subtract, multiply, divide; comparisons; AND, OR, XOR, shifts; jumps and branches; general call/return; explicit allocation instructions; additional host services. The current finish supplies the termination capability. Proposed exact decimals, fractions, and approximation values are not implemented.

## Math Collection candidates

Exact rational division, decimal approximation, and rounding remain design candidates. Core operations must not be duplicated as forwarding wrappers. A collection operation is a predefined executable composition with useful behavior, not merely a label or an alias. No collection file format or composite executor is implemented in this milestone.

## Authoring and execution model

Use `FORMAT.md` for the experimental binary layout. `tools/host_fixtures_test.axc` is the AXIOM-written native-host fixture test: it encodes the 97 CLI fixture cases (exact output, huge integers including 1<<2000, Unicode, malformed files and the F_PROGRAM_FORMAT/F_VALUE_TYPE/F_CAPABILITY_UNAVAILABLE issue text, 5000 repeated replacements and every strict prefix of the demo program), runs `axiom-host` and checks exit code, stdout and stderr; it is not another application language or a source converter. There is no runtime lookup fallback from Math to Core: program references directly identify the existing capability. Host boundaries contain Windows API calls; shared execution and application bytes remain platform-independent.

## Computed integers (added 2026-11-30)

Integer slot values are stored in the memory pool as one sign byte followed by little-endian magnitude bytes without trailing zero bytes (zero = sign byte only). Literal integers remain borrowed zigzag varints. Operations accept either form. The internal slot representation is not a wire format and never appears in program files.

## Format 2 instruction set (2026-11-30)

Format 2 is a register machine used by compiled AXIOM-C; its operand layout is in `FORMAT.md` and in
`SPEC` (`axiom_vm2.c`) / `OPS` (`compiler/axc.py`). Opcodes:

| Group | Opcodes |
|---|---|
| Literals, moves | 1 LINT, 2 LTXT, 3 LBOOL, 4 MOVE, 50 LCH, 49 DEV |
| Exact arithmetic | 5 ADD, 6 SUB, 7 MUL, 8 DIV (rational), 9 IDIV, 10 MOD (Euclidean), 11 NEG, 48 EVEN |
| Comparison, logic | 12 EQ (structural), 13 LT, 14 LE, 15 NOT |
| Execution-layer control | 16 JMP, 17 JF, 18 JT, 27 CLOS, 28 CALL, 29 CALLF, 30 RET |
| Failures | 31 FAIL, 32 RAISE, 33 TRYF (call capturing a semantic failure) |
| Sequences, records | 19 SEQ, 20 LEN, 21 IDX, 22 CAT, 23 PUSH, 24 RANGE, 25 REC, 26 GET, 45 SORT |
| Narrowing, representations | 34 ASN, 35 ASU8, 36 ASI, 37 ENC, 38 DEC (Dec, Hex2, Utf8, BoolText), 54 JSON |
| Effects | 39 OUT, 40 RND, 46 SAMP, 47 SHUF, 41 SBEG, 42 SREG, 43 SIDX, 44 SEND, 51 INLINE, 52 INSECRET, 53 FWRITE, 57 OFFERS (environment query; 55–56 provisionally NETSEND/NETRECV in #9) |

Semantic failure codes: 1 !Div0, 2 !Oob, 3 !Parse, 4 !Range, 5 !Empty, 6 !Bound, 7 !Deny, 8 !Io, 16+ user-named.
