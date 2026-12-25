# Project Euler 59: XOR decryption

Problem: https://projecteuler.net/problem=59

A text of ASCII codes was encrypted by xor'ing each byte with a repeating key of three lowercase
letters. The cipher is given as a file of comma-separated numbers. Find the key, decrypt the text and
report the sum of its ASCII values.

The answer is not stored in this public repository (Project Euler asks that answers not be published),
and neither is the cipher file. Download it from
https://projecteuler.net/resources/documents/0059_cipher.txt into this folder.
`e59file("challenges/euler-59/0059_cipher.txt")` in a one-line `main` prints the answer.

## Method (`solver.axc`)

Everything runs in AXIOM on the engine, from reading the file to the final sum.

- `e59file(path)` reads the file with **`@File[path]`** (new, see below), `e59bytes` drops whitespace
  and parses it with `split(…, ',')`, `dec(Dec, …)` and `as U8`. A malformed field is `!Parse`, a value
  over 255 is `!Range`, a missing file is `!Io`.
- **Column decomposition.** Key letter j only touches bytes j, j + 3, j + 6, … The score of a key (how
  many decrypted bytes are letters or spaces) is the sum of its three letters' scores on their own
  columns, so each letter is chosen independently: 3 × 26 candidates instead of 26³ = 17,576 keys.
  `e59letter` takes the best of 97..122 with a `fold` (first on a tie).
- `e59plain(cs, key)` decrypts with `xor`; `e59solve` returns `{key, sum}`.
- `e59all(cs)` is the brute force from the statement: all 26³ keys scored on the whole text and
  sorted. It is the cross-check, not the solution.

Measured (Linux, local build): `e59file` **14 ms**; the 26³ search in AXIOM **7 s**. On the real file
the best key scores 1,336 of 1,455 bytes and the runner-up 1,248, so the choice is not close.

## Capabilities added for this challenge

**`@File[path]` reads a file** (provisional opcode 73). Until now AXIOM could write files (`>File`)
but not read them, so input could only arrive by `@In.line`. The read is an observation, the mirror of
`>File`: `@File[path] : Text`, F {`!Deny`, `!Io`, `!Parse`}, E {`@File`}. It is one atomic read of the
whole file. `!Parse` means the bytes are not valid UTF-8. Host: a new optional `AxHost.read_file`
callback, appended last, so older hosts' positional initializers stay valid (missing means `!Deny`).
Record/replay: trace event `fread <r> <path> <bytes>`, and a replay answers from the recording
without touching the disk. `--describe` now reports `"File": {"read": true}`.

**`slice(xs, a, b)` and a linear `split`** (provisional opcode 74). `slice` is the elements at
positions a .. b−1 that exist, with bounds clamped, so it is total (Python's `xs[max(a,0):max(b,0)]`).
The prelude `split` was a `fold` that appended to a list held in its state record, which copied the
list at every separator: quadratic. It is now one comprehension for the separator positions and one
`slice` per part. The checker proves both index expressions in range, so `split` still has no failures.

| `split` of a 58,200-field file | time |
|---|---|
| before (fold) | 17.6 s |
| after (slice) | 0.04 s |

Tests: `compiler/tests/test_file_read.py` (24 checks: contents, every failure, signatures, record and
replay, a 3 MB file, `slice` against Python on 300 cases, `split` against `str.split` on 110 cases).

## Independent verification (`verify_test.axc`, EXONOMS)

`axiom-test challenges/euler-59/verify_test.axc` encrypts 12 pieces of English prose (in the test) with
12 known three-letter keys and requires `e59solve` to recover every key and the plain text's byte sum.
It also checks the parser on five layouts (plain, LF, CRLF, spaces, one number per line), five malformed
inputs (failure arms: `!Parse` for an empty field, a letter or an empty file, `!Range` for 256 and -2),
a missing file (`!Io`), and that the exhaustive 26^3 search `e59all` finds the column-wise key. Leaving the
last byte out of the sum makes the sum check fail. CI runs it (workflow challenges.yml). The Python
`verify.py` and `oracle.py` were removed on 12-24 (EXONOMS-only rule).
