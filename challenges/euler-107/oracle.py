"""Independent references for Project Euler 107 (Minimal network). TEST CODE ONLY, plain Python.

Deliberately different from solver.axc: no union-find, no sorted edge list, no amend semantics.
- saving: Prim's algorithm on the adjacency matrix (dense, O(n^2)): grow one tree from vertex 0,
  keeping the lightest known edge to every outside vertex. Returns None if the network is not connected.
- brute_force: every set of n - 1 edges, kept when it connects all n vertices (a spanning tree);
  the lightest one. Exponential, for networks of at most 7 vertices and 12 edges.
The saving is the total weight of the network minus the weight of a minimum spanning tree.
"""
from itertools import combinations


def parse(text):
    """Rows of comma-separated fields, '-' for no edge (None); spaces, tabs and CR ignored, blank lines skipped."""
    rows = []
    for line in text.replace("\r", "").replace(" ", "").replace("\t", "").split("\n"):
        if line:
            row = []
            for f in line.split(","):
                if f == "-":
                    row.append(None)
                elif f.isascii() and f.isdigit():
                    row.append(int(f))
                else:
                    raise ValueError(f"not a weight: {f!r}")
            rows.append(row)
    n = len(rows)
    if n == 0:
        raise ValueError("no rows")
    if any(len(r) != n for r in rows):
        raise ValueError("not square")
    if any(rows[i][j] != rows[j][i] for i in range(n) for j in range(n)) or any(rows[i][i] is not None for i in range(n)):
        raise ValueError("not symmetric, or an edge on the diagonal")
    return rows


def total(m):
    n = len(m)
    return sum(m[i][j] for i in range(n) for j in range(i + 1, n) if m[i][j] is not None)


def saving(m):
    n = len(m)
    inside = [False] * n
    best = [None] * n
    best[0] = 0
    tree = 0
    for _ in range(n):
        v = None
        for i in range(n):
            if not inside[i] and best[i] is not None and (v is None or best[i] < best[v]):
                v = i
        if v is None:
            return None
        inside[v] = True
        tree += best[v]
        for i in range(n):
            w = m[v][i]
            if not inside[i] and w is not None and (best[i] is None or w < best[i]):
                best[i] = w
    return total(m) - tree


def brute_force(m):
    n = len(m)
    edges = [(m[i][j], i, j) for i in range(n) for j in range(i + 1, n) if m[i][j] is not None]
    assert n <= 7 and len(edges) <= 12
    if n == 1:
        return total(m)
    best = None
    for subset in combinations(edges, n - 1):
        adj = {v: [] for v in range(n)}
        for _, a, b in subset:
            adj[a].append(b)
            adj[b].append(a)
        seen, stack = {0}, [0]
        while stack:
            for u in adj[stack.pop()]:
                if u not in seen:
                    seen.add(u)
                    stack.append(u)
        if len(seen) == n:
            w = sum(e[0] for e in subset)
            best = w if best is None else min(best, w)
    return None if best is None else total(m) - best
