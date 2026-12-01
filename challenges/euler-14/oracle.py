"""Independent references for Project Euler 14. TEST CODE ONLY.

Deliberately without the memo table the AXIOM solver builds:
- chain(n): walks n -> n/2 | 3n+1 all the way to 1 and counts the terms, in Python. Exact big ints.
- table_c(n): the same plain walk for every start 1..n, in C (compiled at test time with the system
  compiler), with a guard against 64-bit overflow. Returns [0, len(1), ..., len(n)]. No memo, no
  stopping-time shortcut: about 10^8 steps for n = 10^6, well under a second.
- best(lengths, n): the start 1 <= i <= n with the most terms, the smallest on a tie.
"""
from pathlib import Path
import subprocess
import tempfile

C_SRC = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
int main(int argc, char **argv) {
    long n = atol(argv[1]);
    printf("0\n");
    for (long s = 1; s <= n; s++) {
        uint64_t x = (uint64_t)s; long k = 1;
        while (x != 1) {
            if (x & 1) { if (x > (UINT64_MAX - 1) / 3) { fprintf(stderr, "overflow at %ld\n", s); return 1; } x = 3 * x + 1; }
            else x >>= 1;
            k++;
        }
        printf("%ld\n", k);
    }
    return 0;
}
"""


def chain(n):
    if n < 1:
        return 0
    k = 1
    while n != 1:
        n = n // 2 if n % 2 == 0 else 3 * n + 1
        k += 1
    return k


def table_c(n):
    with tempfile.TemporaryDirectory(prefix="euler14-oracle-") as tmp:
        src, exe = Path(tmp) / "collatz.c", Path(tmp) / "collatz"
        src.write_text(C_SRC, encoding="utf-8")
        subprocess.run(["cc", "-O2", "-o", str(exe), str(src)], check=True, timeout=120)
        r = subprocess.run([str(exe), str(n)], check=True, capture_output=True, text=True, timeout=600)
    out = [int(t) for t in r.stdout.split()]
    assert len(out) == n + 1
    return out


def best(lengths, n):
    b, v = 1, lengths[1]
    for i in range(2, n + 1):
        if lengths[i] > v:
            b, v = i, lengths[i]
    return {"start": b, "terms": v}
