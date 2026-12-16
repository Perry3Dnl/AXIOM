"""Python (CPython) port of the C references in benchmarks/{segmented-sieve,nqueens,matrix-product}.
Same algorithms, plain loops, standard library only (no NumPy, no slice tricks), so it
measures the language, not C helpers. Reference only.
  python3 reference.py bytes N SPAN | bits N WORDS | queens N | matrix N R SEED
"""
import sys


def isqrt64(n):
    x = 0
    while (x + 1) * (x + 1) <= n:
        x += 1
    return x


def sieve(use_bytes, n, words):
    if n < 2:
        return 0
    k = (n - 1) // 2
    r = isqrt64(n)
    rk = (r - 1) // 2 if r >= 3 else 0
    c = bytearray(rk + 1)
    pr, off = [], []
    for i in range(1, rk + 1):
        if c[i]:
            continue
        p = 2 * i + 1
        j = (p * p - 1) // 2
        while j <= rk:
            c[j] = 1
            j += p
        pr.append(p)
        off.append((p * p - 1) // 2)
    count = 1
    if use_bytes:
        span = words
        f = bytearray(span)
        lo = 0
        while lo <= k:
            hi = lo + span - 1 if lo + span - 1 < k else k
            for i in range(span):
                f[i] = 0
            for q in range(len(pr)):
                p = pr[q]
                j = off[q]
                while j <= hi:
                    f[j - lo] = 1
                    j += p
                off[q] = j
            marked = 0
            for i in range(span):
                marked += f[i]
            count += hi - lo + 1 - marked - (1 if lo == 0 else 0)
            lo += span
        return count
    span = 64 * words
    w = [0] * words
    lo = 0
    while lo <= k:
        hi = lo + span - 1 if lo + span - 1 < k else k
        for i in range(words):
            w[i] = 0
        if lo == 0:
            w[0] = 1
        for q in range(len(pr)):
            p = pr[q]
            j = off[q]
            while j <= hi:
                b = j - lo
                w[b >> 6] |= 1 << (b & 63)
                j += p
            off[q] = j
        bits = hi - lo + 1
        full = bits >> 6
        for i in range(full):
            count += 64 - w[i].bit_count()
        if bits & 63:
            count += (bits & 63) - (w[full] & ((1 << (bits & 63)) - 1)).bit_count()
        lo += span
    return count


def sym_task(n, t):
    B = [0] * 64
    sizee, topbit, mask = n - 1, 1 << (n - 1), (1 << n) - 1
    cnt = [0, 0, 0]  # c8, c4, c2
    sidemask_ = lastmask_ = endbit_ = bound1_ = bound2_ = 0

    def check():
        be = sizee
        if B[bound2_] == 1:
            ptn, own = 2, 1
            while own <= be:
                bit, you = 1, be
                while B[you] != ptn and B[own] >= bit:
                    bit <<= 1
                    you -= 1
                if B[own] > bit:
                    return
                if B[own] < bit:
                    break
                own += 1
                ptn <<= 1
            if own > be:
                cnt[2] += 1
                return
        if B[be] == endbit_:
            you, own = be - 1, 1
            while own <= be:
                bit, ptn = 1, topbit
                while ptn != B[you] and B[own] >= bit:
                    bit <<= 1
                    ptn >>= 1
                if B[own] > bit:
                    return
                if B[own] < bit:
                    break
                own += 1
                you -= 1
            if own > be:
                cnt[1] += 1
                return
        if B[bound1_] == topbit:
            ptn, own = topbit >> 1, 1
            while own <= be:
                bit, you = 1, 0
                while B[you] != ptn and B[own] >= bit:
                    bit <<= 1
                    you += 1
                if B[own] > bit:
                    return
                if B[own] < bit:
                    break
                own += 1
                ptn >>= 1
        cnt[0] += 1


    def bt2(y, l, d, r):
        bm = mask & ~(l | d | r)
        if y == sizee:
            if bm and not (bm & lastmask_):
                B[y] = bm
                check()
            return
        if y < bound1_:
            bm &= ~sidemask_
        elif y == bound2_:
            if not (d & sidemask_):
                return
            if (d & sidemask_) != sidemask_:
                bm &= sidemask_
        while bm:
            bit = -bm & bm
            B[y] = bit
            bm ^= bit
            bt2(y + 1, (l | bit) << 1, d | bit, (r | bit) >> 1)

    def bt1(y, l, d, r):
        bm = mask & ~(l | d | r)
        if y == sizee:
            if bm:
                cnt[0] += 1
            return
        if y < bound1_:
            bm &= ~2
        while bm:
            bit = -bm & bm
            bm ^= bit
            bt1(y + 1, (l | bit) << 1, d | bit, (r | bit) >> 1)

    first, k = divmod(t, n)
    if first < n - 3:
        bound1_ = first + 2
        bit = 1 << bound1_
        B[0], B[1] = 1, bit
        l, d, r = (2 | bit) << 1, 1 | bit, bit >> 1
        bm = mask & ~(l | d | r)
        if 2 < bound1_:
            bm &= ~2
        if n == 3:
            return 0
        i = 0
        while i < k and bm:
            bm &= bm - 1
            i += 1
        if not bm:
            return 0
        b = bm & -bm
        if sizee == 2:
            cnt[0] += 1
        else:
            bt1(3, (l | b) << 1, d | b, (r | b) >> 1)
        return 8 * cnt[0]
    b1 = first - (n - 3) + 1
    sidemask_ = lastmask_ = topbit | 1
    endbit_ = topbit >> 1
    for _ in range(1, b1):
        lastmask_ |= lastmask_ >> 1 | lastmask_ << 1
        endbit_ >>= 1
    bound1_, bound2_ = b1, n - 1 - b1
    if bound1_ >= bound2_:
        return 0
    bit = 1 << b1
    B[0] = bit
    l, d, r = bit << 1, bit, bit >> 1
    bm = mask & ~(l | d | r)
    if sizee == 1:
        return 0
    if 1 < bound1_:
        bm &= ~sidemask_
    elif 1 == bound2_:
        if not (d & sidemask_):
            return 0
        if (d & sidemask_) != sidemask_:
            bm &= sidemask_
    i = 0
    while i < k and bm:
        bm &= bm - 1
        i += 1
    if not bm:
        return 0
    b = bm & -bm
    B[1] = b
    bt2(2, (l | b) << 1, d | b, (r | b) >> 1)
    return 8 * cnt[0] + 4 * cnt[1] + 2 * cnt[2]


def queens(n):
    if n < 4:
        return 1 if n == 1 else 0
    return sum(sym_task(n, t) for t in range((n - 3 + (n - 1) // 2) * n))


def matrix(n, r, seed):
    u = [(i * 7 + seed * 3) % 17 - 8 for i in range(n * r)]
    v = [(i * 11 + seed * 5) % 19 - 9 for i in range(n * r)]
    bt = [0] * (n * n)
    for i in range(n):
        for j in range(n):
            bt[j * n + i] = ((i * n + j) * 13 + seed * 7) % 23 - 11
    a = [0] * (n * n)
    for i in range(n):
        for j in range(n):
            s = 0
            for t in range(r):
                s += u[i * r + t] * v[j * r + t]
            a[i * n + j] = s
    out = [0] * (n * n)
    for i in range(n):
        for j in range(n):
            s = 0
            for k in range(n):
                s += a[i * n + k] * bt[j * n + k]
            out[i * n + j] = s
    total = 0
    for i in range(n * n):
        total += out[i] * (1 + i % 97)
    return total


def main(argv):
    x = [int(a) for a in argv[2:]]
    mode = argv[1]
    if mode == 'bytes':
        print(sieve(True, x[0], x[1]))
    elif mode == 'bits':
        print(sieve(False, x[0], x[1]))
    elif mode == 'queens':
        print(queens(x[0]))
    elif mode == 'matrix':
        print(matrix(x[0], x[1], x[2]))
    else:
        sys.exit(2)


if __name__ == '__main__':
    main(sys.argv)
