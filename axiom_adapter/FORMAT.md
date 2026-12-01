# Experimental AXIOM binary format 1

This is the first executable format for a straight-line prototype. It is not the final language specification. Binary integers use canonical unsigned base-128 varints: seven payload bits per byte, least-significant group first; bit 7 means another byte follows. The final payload group must be nonzero in multibyte encodings. Signed integer literals use zigzag: nonnegative n becomes 2*n, negative n becomes -2*n-1. Literal precision is not capped at a host integer width.

## File layout

| Field | Encoding |
|---|---|
| Magic and format version | Bytes `41 58 4D 01` (AXM, version 1) |
| Registry revision | Unsigned varint; must be 1 |
| Working slot count | Unsigned varint; current host limit 1024 |
| Constant count | Unsigned varint; current host limit 1024 |
| Each constant | Tag `01`, byte length varint, valid UTF-8 bytes |
| Required capability count | Unsigned varint |
| Each requirement | Capability ID varint, contract revision varint |
| Instruction sequence | Length-prefixed records through end of file |

Requirements are strictly ascending, unique, and must resolve to installed revision-1 contracts. Every referenced operation must be declared. There are no source imports or textual namespaces. The requirement table is compatibility metadata, not a layer of forwarding calls. Constant indices and working slots are zero-based. Program requirements may include unused installed capabilities in this prototype.

## Instruction layout

`[body byte length][capability ID][output slot IDs][tagged inputs]`

All numeric fields above are unsigned varints. Length excludes its own encoding. The registered contract specifies counts and types. There are no field names or method names in the record. Output destinations precede inputs. Inputs are read before the destination is replaced. Every record must end exactly after its specified fields. The final record must be `core.finish`; trailing data or a missing finish is rejected.

| Input tag | Following data |
|---|---|
| `00` | Working slot ID varint; must already contain a value |
| `01` | Arbitrary-length signed integer encoded as zigzag varint |
| `02` | Constant-pool index varint |
| `03` | Boolean false; no payload |
| `04` | Boolean true; no payload |
| `05` | Null; no payload; must be allowed by the contract |

Working slot types can change after overwrite; validation tracks the current type and initialization. Slots are not raw memory addresses. Memory handles remain runtime-owned and are not serialized as process-specific pointers.

## Executable example

With capability 1 (`core.even`) required, the record **`04 01 00 01 54`** writes the evenness of literal 42 to slot 0: four body bytes, capability 1, destination 0, integer tag 1, zigzag value 84 (`54` hex). It produces Boolean true. Capability 2 can format that Boolean into text; capability 3 writes the text; capability 4 finishes execution. See the fixture writer for complete files.

## Execution model

The loader validates the complete instruction sequence once (format, canonical lengths, capability requirements, slot bounds, slot initialization and operand types) before any effect. Execution then decodes the same immutable bytes with unchecked readers; no structural check is repeated. Integer values use the smallest exact runtime representation: native 64-bit when the value fits, otherwise arbitrary precision. The representation is invisible to programs.

## Failure boundary

Malformed files, missing capabilities, incompatible operands, memory exhaustion, and output failures return a structured host result. Format/type errors in the instruction sequence are detected before any output. A runtime failure stops execution; no subsequent instruction runs. Earlier external output is not rolled back. Successful process exit is 0; runtime/load failure is 1; incorrect CLI usage is 2. These exit codes are host conventions, separate from future numeric F-code identities.


# Binary format 2 (2026-11-30)

Files start with `AXM\x02`; format 1 files keep running unchanged. Layout (all integers unsigned canonical varints):

```text
"AXM" 0x02  registry revision (2)
constants:   count, then (byte length, UTF-8 bytes)      -- text literals, record field names, failure names
failures:    count, then (code >= 16, constant index)    -- user-named failures (!Overdraft ...)
functions:   count, then (parameters, registers, code length, code)
entry:       function index of main (0 parameters)
```

### Revision 3: annex (2026-12-01)

Registry revision 3 is revision 2 followed by an **annex**: zero or more chunks after `entry`, each `kind` (varint, > 0), `length` (varint), then `length` bytes. The idea comes from Perry's Lotus container: typed chunks that a reader skips when it does not know them. The engine checks only this structure (`F_PROGRAM_FORMAT` for kind 0 or a length past the end) and never reads the content, so an annex cannot change execution. Revision-2 files must still end exactly after `entry`. `axc` emits revision 2 by default and revision 3 with `--annex`.

| Kind | Content | Used by |
|---:|---|---|
| 1 | function names: count, then (length, UTF-8) per function index | `tools/flow.py` reports |
| 2 | source labels: count, then (length, UTF-8); empty for the root source | kind 3 |
| 3 | source positions: per function, count of rows, then (code offset, source label index, line, column); a row covers its offset up to the next row | `tools/flow.py` reports |
| 4 | registry digest: (length, UTF-8 hex) of the numbering SHA-256 in `registry/REGISTRY.md` | tools refuse a program built against another numbering |

Unknown kinds are reserved for tools. New kinds are added here.

Code is a register machine: opcode, then operands as given by the operand table generated from `registry/registry.json` (`SPEC` in `axiom_registry.h`, `OPS` in `compiler/axc_registry.py`; see `registry/REGISTRY.md`) — registers, constants, function indexes, zigzag integer literals, jump targets (byte offsets inside the function) and counted lists. Jumps and calls exist only at this execution layer; AXIOM-C source has no control flow.

Validation (once, before any effect): header and sections, UTF-8, operand ranges, jump targets at instruction starts, no falling off a function's end, exact arity of direct calls, closures not capturing more than their parameters. Execution decodes with unchecked readers. Value kinds are checked by tag at run time (no static verifier for control flow yet).

Values: integers (native 64-bit or arbitrary precision), exact rationals (always reduced; integral results are integers), Booleans, characters, sequences (Text = sequence of characters), records (fields by name), closures, devices. Lists, records and closures are reference-counted heap objects (not the block pool: see open issues).

Semantic failures: 1 !Div0, 2 !Oob, 3 !Parse, 4 !Range, 5 !Empty, 6 !Bound, 7 !Deny, 8 !Io, 16+ user-named. An unhandled one ends the program with `{"status":"failed","issue":"!Name",...}`. Environmental limits (memory, recursion beyond the measured stack budget) report `F_MEMORY_UNAVAILABLE` / `F_RESOURCE_LIMIT`.

Host services (`AxHost`): text output; entropy (`getrandom` on Linux, `BCryptGenRandom` on Windows); screen (X11 via `make axiom-host-x11`; server grabbed for the whole observation, so dimensions and pixels are one consistent state). Missing service = `!Deny`.
