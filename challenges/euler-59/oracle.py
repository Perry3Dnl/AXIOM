"""Independent references for Project Euler 59 (XOR decryption). TEST CODE ONLY, plain Python.

Deliberately different from solver.axc: parsing with str.split/int, a full search over all 26^3 keys
(no column decomposition) with a different English score (lowercase letters and spaces only, with
control characters penalised), and a separate plaintext sanity check.
"""


def parse(text):
    """Comma-separated byte values; whitespace anywhere is ignored. Raises ValueError otherwise."""
    fields = "".join(text.split()).split(",")
    out = []
    for f in fields:
        if not f.isdigit() or not f.isascii():
            raise ValueError(f"not a number: {f!r}")
        v = int(f)
        if v > 255:
            raise ValueError(f"not a byte: {v}")
        out.append(v)
    return out


def decrypt(cs, key):
    return bytes(c ^ key[i % len(key)] for i, c in enumerate(cs))


def score(plain):
    s = 0
    for p in plain:
        if p == 32 or 97 <= p <= 122:
            s += 1
        elif p < 32 or p >= 127:
            s -= 5
    return s


def best_key(cs):
    """Exhaustive: every key of three lowercase letters; the best score, alphabetically first on a tie."""
    best = None
    for a in range(97, 123):
        for b in range(97, 123):
            for c in range(97, 123):
                k = (a, b, c)
                s = score(decrypt(cs, k))
                if best is None or s > best[0]:
                    best = (s, k)
    return bytes(best[1])


def solve(cs):
    key = best_key(cs)
    return key, sum(decrypt(cs, key))


def looks_english(plain):
    """Printable ASCII only, and common words occur."""
    if any(p < 32 and p not in (10, 13) or p >= 127 for p in plain):
        return False
    words = plain.decode("ascii").lower().split()
    return sum(w in ("the", "of", "and", "a", "to", "in", "is") for w in words) >= max(3, len(words) // 20)
