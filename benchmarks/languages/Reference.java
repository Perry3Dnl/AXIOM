// Java port of the C references in benchmarks/{segmented-sieve,nqueens,matrix-product}.
// Same algorithms, same data layout, same output. Reference only. 64-bit values are
// handled as unsigned where C uses uint64_t (all values here stay below 2^63).
//   java Reference bytes N SPAN | bits N WORDS | queens N | matrix N R SEED
import java.util.ArrayList;
import java.util.Arrays;

public final class Reference {
    static long isqrt64(long n) { long x = 0; while ((x + 1) * (x + 1) <= n) ++x; return x; }

    static long sieve(boolean bytes, long n, long words) {
        if (n < 2) return 0;
        long k = (n - 1) / 2, r = isqrt64(n), rk = r >= 3 ? (r - 1) / 2 : 0;
        byte[] c = new byte[(int) (rk + 1)];
        long[] pr = new long[(int) (rk + 1)], off = new long[(int) (rk + 1)];
        int np = 0;
        for (long i = 1; i <= rk; ++i) {
            if (c[(int) i] != 0) continue;
            long p = 2 * i + 1;
            for (long j = (p * p - 1) / 2; j <= rk; j += p) c[(int) j] = 1;
            pr[np] = p; off[np] = (p * p - 1) / 2; ++np;
        }
        long count = 1;
        if (bytes) {
            int span = (int) words;
            byte[] f = new byte[span];
            for (long lo = 0; lo <= k; lo += span) {
                long hi = lo + span - 1 < k ? lo + span - 1 : k;
                Arrays.fill(f, (byte) 0);
                for (int q = 0; q < np; ++q) {
                    long p = pr[q], j = off[q];
                    for (; j <= hi; j += p) f[(int) (j - lo)] = 1;
                    off[q] = j;
                }
                long marked = 0;
                for (int i = 0; i < span; ++i) marked += f[i];
                count += hi - lo + 1 - marked - (lo == 0 ? 1 : 0);
            }
            return count;
        }
        long span = 64 * words;
        long[] w = new long[(int) words];
        for (long lo = 0; lo <= k; lo += span) {
            long hi = lo + span - 1 < k ? lo + span - 1 : k;
            Arrays.fill(w, 0L);
            if (lo == 0) w[0] = 1;
            for (int q = 0; q < np; ++q) {
                long p = pr[q], j = off[q];
                for (; j <= hi; j += p) { long b = j - lo; w[(int) (b >>> 6)] |= 1L << (b & 63); }
                off[q] = j;
            }
            long bits = hi - lo + 1, full = bits >>> 6;
            for (int i = 0; i < full; ++i) count += 64 - Long.bitCount(w[i]);
            if ((bits & 63) != 0) count += (bits & 63) - Long.bitCount(w[(int) full] & ((1L << (bits & 63)) - 1));
        }
        return count;
    }

    static final class S {
        long mask, topbit, sidemask, lastmask, endbit;
        int bound1, bound2, sizee;
        final long[] board = new long[64];
        long c8, c4, c2;
    }

    static void check(S s) {
        long[] B = s.board; int be = s.sizee; int own, you; long bit, ptn;
        if (B[s.bound2] == 1) {
            for (ptn = 2, own = 1; own <= be; own++, ptn <<= 1) {
                bit = 1;
                for (you = be; B[you] != ptn && B[own] >= bit; you--) bit <<= 1;
                if (B[own] > bit) return;
                if (B[own] < bit) break;
            }
            if (own > be) { s.c2++; return; }
        }
        if (B[be] == s.endbit) {
            for (you = be - 1, own = 1; own <= be; own++, you--) {
                bit = 1;
                for (ptn = s.topbit; ptn != B[you] && B[own] >= bit; ptn >>>= 1) bit <<= 1;
                if (B[own] > bit) return;
                if (B[own] < bit) break;
            }
            if (own > be) { s.c4++; return; }
        }
        if (B[s.bound1] == s.topbit) {
            for (ptn = s.topbit >>> 1, own = 1; own <= be; own++, ptn >>>= 1) {
                bit = 1;
                for (you = 0; B[you] != ptn && B[own] >= bit; you++) bit <<= 1;
                if (B[own] > bit) return;
                if (B[own] < bit) break;
            }
        }
        s.c8++;
    }

    static void bt2(S s, int y, long l, long d, long r) {
        long bm = s.mask & ~(l | d | r), bit;
        if (y == s.sizee) {
            if (bm != 0 && (bm & s.lastmask) == 0) { s.board[y] = bm; check(s); }
            return;
        }
        if (y < s.bound1) bm &= ~s.sidemask;
        else if (y == s.bound2) {
            if ((d & s.sidemask) == 0) return;
            if ((d & s.sidemask) != s.sidemask) bm &= s.sidemask;
        }
        while (bm != 0) {
            bm ^= s.board[y] = bit = -bm & bm;
            bt2(s, y + 1, (l | bit) << 1, d | bit, (r | bit) >>> 1);
        }
    }

    static void bt1(S s, int y, long l, long d, long r) {
        long bm = s.mask & ~(l | d | r), bit;
        if (y == s.sizee) { if (bm != 0) s.c8++; return; }
        if (y < s.bound1) bm &= ~2L;
        while (bm != 0) {
            bm ^= bit = -bm & bm;
            bt1(s, y + 1, (l | bit) << 1, d | bit, (r | bit) >>> 1);
        }
    }

    static long symTask(int n, int t) {
        S s = new S();
        s.sizee = n - 1; s.topbit = 1L << (n - 1); s.mask = (1L << n) - 1;
        int first = t / n, k = t % n;
        if (first < n - 3) {
            s.bound1 = first + 2;
            long bit = 1L << s.bound1;
            s.board[0] = 1; s.board[1] = bit;
            long l = (2 | bit) << 1, d = 1 | bit, r = bit >>> 1;
            long bm = s.mask & ~(l | d | r);
            if (2 < s.bound1) bm &= ~2L;
            if (n == 3) return 0;
            for (int i = 0; i < k && bm != 0; i++) bm &= bm - 1;
            if (bm == 0) return 0;
            long b = bm & -bm;
            if (2 == s.sizee) s.c8++; else bt1(s, 3, (l | b) << 1, d | b, (r | b) >>> 1);
            return 8 * s.c8;
        }
        int b1 = first - (n - 3) + 1;
        s.sidemask = s.lastmask = s.topbit | 1;
        s.endbit = s.topbit >>> 1;
        for (int i = 1; i < b1; i++) { s.lastmask |= s.lastmask >>> 1 | s.lastmask << 1; s.endbit >>>= 1; }
        s.bound1 = b1; s.bound2 = n - 1 - b1;
        if (s.bound1 >= s.bound2) return 0;
        long bit = 1L << b1;
        s.board[0] = bit;
        long l = bit << 1, d = bit, r = bit >>> 1;
        long bm = s.mask & ~(l | d | r);
        if (1 == s.sizee) return 0;
        if (1 < s.bound1) bm &= ~s.sidemask;
        else if (1 == s.bound2) {
            if ((d & s.sidemask) == 0) return 0;
            if ((d & s.sidemask) != s.sidemask) bm &= s.sidemask;
        }
        for (int i = 0; i < k && bm != 0; i++) bm &= bm - 1;
        if (bm == 0) return 0;
        long b = bm & -bm;
        s.board[1] = b;
        bt2(s, 2, (l | b) << 1, d | b, (r | b) >>> 1);
        return 8 * s.c8 + 4 * s.c4 + 2 * s.c2;
    }

    static long queens(int n) {
        if (n < 4) return n == 1 ? 1 : 0;
        long total = 0;
        for (int t = 0; t < (n - 3 + (n - 1) / 2) * n; t++) total += symTask(n, t);
        return total;
    }

    static long matrix(int n, int r, long seed) {
        long[] u = new long[n * r], v = new long[n * r], a = new long[n * n], bt = new long[n * n], out = new long[n * n];
        for (int i = 0; i < n * r; i++) { u[i] = (i * 7L + seed * 3) % 17 - 8; v[i] = (i * 11L + seed * 5) % 19 - 9; }
        for (int i = 0; i < n; i++) for (int j = 0; j < n; j++) bt[j * n + i] = ((long) (i * n + j) * 13 + seed * 7) % 23 - 11;
        for (int i = 0; i < n; i++) for (int j = 0; j < n; j++) {
            long s = 0; for (int t = 0; t < r; t++) s += u[i * r + t] * v[j * r + t]; a[i * n + j] = s;
        }
        for (int i = 0; i < n; i++) for (int j = 0; j < n; j++) {
            long s = 0; for (int k = 0; k < n; k++) s += a[i * n + k] * bt[j * n + k]; out[i * n + j] = s;
        }
        long sum = 0;
        for (int i = 0; i < n * n; i++) sum += out[i] * (1 + i % 97);
        return sum;
    }

    public static void main(String[] a) {
        switch (a[0]) {
            case "bytes" -> System.out.println(sieve(true, Long.parseLong(a[1]), Long.parseLong(a[2])));
            case "bits" -> System.out.println(sieve(false, Long.parseLong(a[1]), Long.parseLong(a[2])));
            case "queens" -> System.out.println(queens(Integer.parseInt(a[1])));
            case "matrix" -> System.out.println(matrix(Integer.parseInt(a[1]), Integer.parseInt(a[2]), Long.parseLong(a[3])));
            default -> System.exit(2);
        }
    }
}
