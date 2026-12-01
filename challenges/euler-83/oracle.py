"""Independent references for Project Euler 83 (Path sum: four ways). TEST CODE ONLY, plain Python.

Deliberately different from solver.axc: no priority queue on a flat table and no settle semantics.
- min_path: alternating directional sweeps (Gauss-Seidel). Each round relaxes every cell from its
  left, right, upper and lower neighbour in four passes that run along that direction, so a change
  travels a whole row or column in one pass; repeat until a round changes nothing.
- brute_force: every simple path from the top-left to the bottom-right cell, by depth-first search.
  Exponential, for grids of at most 12 cells. A minimal path never revisits a cell (all cells are
  positive), so the minimum over simple paths is the answer.
"""


def parse(text):
    """Rows of comma-separated non-negative integers; spaces and CR ignored, blank lines skipped."""
    rows = []
    for line in text.replace("\r", "").replace(" ", "").replace("\t", "").split("\n"):
        if line:
            row = []
            for f in line.split(","):
                if not (f.isascii() and f.isdigit()):
                    raise ValueError(f"not a number: {f!r}")
                row.append(int(f))
            rows.append(row)
    if not rows:
        raise ValueError("no rows")
    if any(len(r) != len(rows[0]) for r in rows):
        raise ValueError("ragged")
    return rows


def min_path(grid):
    h, w = len(grid), len(grid[0])
    inf = float("inf")
    d = [[inf] * w for _ in range(h)]
    d[0][0] = grid[0][0]
    changed = True
    while changed:
        changed = False

        def relax(r, c, rr, cc):
            nonlocal changed
            v = d[rr][cc] + grid[r][c]
            if v < d[r][c]:
                d[r][c] = v
                changed = True

        for r in range(h):
            for c in range(1, w):
                relax(r, c, r, c - 1)
            for c in range(w - 2, -1, -1):
                relax(r, c, r, c + 1)
        for c in range(w):
            for r in range(1, h):
                relax(r, c, r - 1, c)
            for r in range(h - 2, -1, -1):
                relax(r, c, r + 1, c)
    return d[h - 1][w - 1]


def brute_force(grid):
    h, w = len(grid), len(grid[0])
    assert h * w <= 12
    best = [float("inf")]
    seen = set()

    def walk(r, c, s):
        if (r, c) == (h - 1, w - 1):
            best[0] = min(best[0], s)
            return
        for rr, cc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
            if 0 <= rr < h and 0 <= cc < w and (rr, cc) not in seen:
                seen.add((rr, cc))
                walk(rr, cc, s + grid[rr][cc])
                seen.discard((rr, cc))

    seen.add((0, 0))
    walk(0, 0, grid[0][0])
    return best[0]
