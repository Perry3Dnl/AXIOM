# Project Euler 83: Path sum: four ways

Problem: https://projecteuler.net/problem=83

An 80 × 80 matrix of positive integers is given as a file. Find the minimal path sum from the top-left
cell to the bottom-right cell, moving up, down, left or right; a path's sum includes every cell it
visits, both ends too.

The answer is not stored in this public repository (Project Euler asks that answers not be published),
and neither is the matrix file. Download it from
https://projecteuler.net/resources/documents/0083_matrix.txt into this folder.
`e83file("challenges/euler-83/0083_matrix.txt")` in a one-line `main` prints the answer.

## Method (`solver.axc`)

Everything runs in AXIOM on the engine, from reading the file to the final sum.

- `e83rows` reads the rows with `@File[path]`, `split` and `dec(Dec, …) as N`; tab, CR and space are
  dropped and blank lines skipped. `e83grid` flattens them into one list in row order (cell (r, c) at
  r · w + c); no rows is `!Empty`, ragged rows are `!Shape`.
- `e83nb(w, h, i)` lists the neighbours of cell i inside the matrix. Each index expression is proven
  non-negative by the checker from the comprehension's condition (`i - w` only when `i >= w`).
- **Dijkstra with `settle`** (new, below). The table starts at `big` (more than any path sum) everywhere,
  the seed is `{k: cells[0], i: 0}`, and settling cell i at sum k offers `k + cells[j]` to each
  neighbour j. All cells are positive, so each settles once: `m = len(cells)` calls.
- `e83sweeps` is the cross-check without a queue: Bellman–Ford, a whole-table relaxation sweep in an
  `until` loop until a sweep changes nothing.

Measured (Linux, local build): `e83file` **0.14 s** including reading and parsing the file;
`e83sweeps` 2.2 s. Both give the same sum.

## Capability added for this challenge: `settle(t0, q0, g, m)`

AXIOM had no priority queue or ordered map. `settle` is a priority-queue loop that owns its table and
its heap, the same design as `grow` and `scatter`:

- `t0 : Seq[I]` is the table of best keys; `q0 : Seq[{k: I, i: N}]` the seeds;
  `g(t, k, i) : Seq[{k: I, i: N}]` the candidates when index i is settled at key k (t is borrowed).
- An offer `{k, i}` is taken only if `k < t[i]`: then `t[i] = k` and it is queued. The loop pops the
  smallest key (equal keys first in, first out), skips an entry whose key is no longer `t[i]`, and
  otherwise offers every candidate of `g(t, k, i)` in order. Returns the final table.
- At most `m` calls of `g`, else `!Bound` (so negative cycles terminate); an index outside the table is
  `!Oob`.

It is **compiler-only, no new opcode**: the compiler emits a binary heap inline as three parallel lists
(keys, push order, indices) held in loop registers, so every SETX and PUSH on them is in place. A heap
value kept in an `until` state record would be copied on every push and pop, because the record and
the call both hold it.

Tests: `compiler/tests/native/settle_test.axc` and `settle_order_test.axc` in EXONOMS since 12-25 (against settle's definition written step by step), checker cases `core/native/self/checks/settle_*`. Before that the Python test (22 checks: Dijkstra on 40 random digraphs against `heapq`, a
case where any other pop or tie order gives another table, seeds, `!Oob`, `!Bound` at exactly m,
negative cycles, failures of g, budgets, value semantics, big-integer keys, a 300 × 300 grid in
0.6 s, and the checker's errors). Also clean under ASan+UBSan.

Since 12-24 axs (the compiler written in AXIOM) compiles `settle` too: the table and the heap live in
the loop's own slots, so every write is in place (`compiler/tests/native/settle_test.axc`).

## Independent verification (`verify_test.axc`, EXONOMS)

The references differ from both `settle` and the solver's Bellman-Ford sweeps: a Dijkstra without a
queue (each round scans every cell for the least unsettled sum) and, for grids of at most 12 cells,
every simple path from the first to the last cell. `axiom-test challenges/euler-83/verify_test.axc`
(7 checks) covers the statement's 5 × 5 example (2297, also by the sweeps), 40 tiny grids against every
simple path, 60 grids up to 20 × 20 with cells 1..3 (many ties), 1..50 and 1..9999, four layouts (LF,
CRLF, no final newline, spaces and blank lines), malformed text (`!Shape`, `!Parse`, `!Range` for a
negative, `!Empty`) and a missing file (`!Io`). Charging the settled cell instead of the neighbour, or
letting rows wrap, makes checks fail. CI runs it (workflow challenges.yml). The Python `verify.py` and
`oracle.py` were removed on 12-24 (EXONOMS-only rule); the real matrix is not stored here.
