# Project Euler 107: Minimal network

Problem: https://projecteuler.net/problem=107

A 40-vertex weighted network is given as an adjacency-matrix file (`-` for no edge). Find the largest
saving from removing edges while every vertex stays connected: the total weight of the network minus the
weight of a minimum spanning tree.

The answer is not stored in this public repository (Project Euler asks that answers not be published),
and neither is the network file. Download it from
https://projecteuler.net/resources/documents/0107_network.txt into this folder (or pass `--network PATH`).
`e107file("0107_network.txt")` in a one-line `main` prints the answer.

## Method (`solver.axc`)

Everything runs in AXIOM on the engine, from reading the file to the final saving.

- `e107rows` reads the rows with `@File[path]` and `split`; each field is `-` (no edge, kept as -1) or
  `dec(Dec, …) as N`. Tab, CR and space are dropped and blank lines skipped.
- `e107edges` checks the matrix (no rows `!Empty`; not square, not symmetric or an edge on the diagonal
  `!Shape`; a negative weight `!Range`) and lists the edges `{w, a, b}` with a < b.
- **Kruskal with `amend`** (new, below). The table is a union-find forest in one `Seq[I]`: `t[x] < 0` means
  x is a root of a set of `-t[x]` vertices, otherwise `t[x]` is x's parent. `e107path` walks from a vertex
  to its root with `grow`. One step (`e107join`) takes the next lightest edge, points every vertex on both
  paths at its root (path compression), and if the roots differ puts the smaller set under the larger one
  (union by size) and adds the weight. The state `{w, k}` is the tree weight and the number of edges taken;
  `k + 1 != n` at the end is `!Disconnected`.
- `e107prim` is the cross-check without union-find: dense Prim in an `until` loop, rebuilding the
  distance list each round.

## Capability added for this challenge: `amend(t0, s0, xs, f)`

A fold over `xs` whose state is a table plus a value, where the loop owns the table:

- `f(t, s, x) : {s: S, w: Seq[{i: N, v: T}]}` reads the table as written so far (borrowed) and the state,
  and returns the new state and a list of **writes**. Each write `{i, v}`, in order, sets `t[i] = v`.
  Returns `{s, t}`. An index outside the table is `!Oob`.
- **Meaning:** exactly `fold({t: t0, s: s0}, xs, …)` that rebuilds `t` from the writes each step. `f` never
  mutates anything; it hands its changes back as a value. A state that holds `t` is a snapshot.
- **Cost:** each write is one in-place SETX, because no one else holds the table while it is written.
  A plain `fold` over `{t, s}` copies the table every step: 3,000 unions took 4.3 s that way and 0.12 s
  with `amend`. 300,000 unions on 200,000 elements take 2.2 s including compilation.
- Why not `scatter`: its writes are one value function per listed index, `t[i] = f(t[i], x)`, with no
  state. Union-find needs one step that reads chains of entries, decides, and writes several entries with
  different values, and a running total.
- **Compiler-only, no new opcode** (LEN, IDX, GET, SETX, CALL, REC), so the native backend has nothing to add.

Tests: `compiler/tests/native/amend_test.axc` (13 checks, in AXIOM: 40 random cases where order is observable against
the definition written as a plain fold, union-find on 30 random graphs against a components count, no
steps, no writes, Text tables, `!Oob` for indices 2 and -1, failures of `f`, value semantics including a
state that holds the table, big integers, 30,000 unions on 20,000 elements, agreement with the plain fold)
and six checker cases `core/native/self/checks/amend_*_test.axc`.

## Independent verification (`verify_test.axc`, EXONOMS)

The oracle uses neither union-find nor a sorted edge list: each step it scans every edge that leaves the
tree so far and takes the lightest. Tiny networks are also checked against every set of n − 1 edges that
connects all vertices. `axiom-test challenges/euler-107/verify_test.axc` checks the statement's 7-vertex
example (saving 150, printed in the problem), 40 random connected networks of 1 to 40 vertices (weights
1..3 for many ties up to 1..999) with both Kruskal and `e107prim`, 30 tiny networks against every edge
subset, disconnected networks and networks in exactly two connected pieces (`!Disconnected`), four file
layouts (LF, CRLF, no final newline, spaces and blank lines), nine malformed files (failure arms tell
`!Shape`, `!Parse`/`!Range` and `!Empty` apart) and a missing file (`!Io`). Changing the solver's
`need r.s.k + 1 == g.n` to `need r.s.k + 2 >= g.n` makes four checks fail. CI runs it (workflow
challenges.yml). The Python `verify.py` and `oracle.py` were removed on 12-24 (EXONOMS-only rule).
