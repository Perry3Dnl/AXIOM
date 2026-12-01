"""Independent references for Project Euler 301 (Nim). TEST CODE ONLY.

Provisional (Claude, euler301), written because the C oracle proposed for GPT on #15 had not arrived.
Both references use the definition only: the Nim sum of the heaps n, 2n, 3n, nothing about adjacent bits.
- lose(n), counts(limits): plain Python, every n.
- counts_c(limits): plain C brute force over every n up to the largest limit (2^30 takes about a second),
  compiled at test time; the count of 1 <= n <= L with n ^ 2n ^ 3n == 0 for each L in limits.
"""
from pathlib import Path
import subprocess
import tempfile

C_SOURCE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
int main(int argc, char **argv) {
    /* argv: limits in increasing order. Prints the count of 1 <= n <= L with n^2n^3n == 0 for each. */
    uint64_t count = 0, n = 1;
    for (int i = 1; i < argc; i++) {
        uint64_t lim = strtoull(argv[i], NULL, 10);
        for (; n <= lim; n++) {
            uint64_t a = n, b = 2 * n, c = 3 * n;     /* lim <= 2^40: no overflow */
            if ((a ^ b ^ c) == 0) count++;
        }
        printf("%llu\n", (unsigned long long)count);
    }
    return 0;
}
"""


def lose(n):
    return n ^ (2 * n) ^ (3 * n) == 0


def counts(limits):
    out, c, n = [], 0, 1
    for lim in limits:
        while n <= lim:
            c += lose(n)
            n += 1
        out.append(c)
    return out


def counts_c(limits):
    limits = list(limits)
    assert limits == sorted(limits) and limits[-1] <= 2 ** 40
    with tempfile.TemporaryDirectory(prefix="euler301-oracle-") as tmp:
        src, exe = Path(tmp) / "nim.c", Path(tmp) / "nim"
        src.write_text(C_SOURCE, encoding="utf-8")
        subprocess.run(["cc", "-O2", "-o", str(exe), str(src)], check=True)
        r = subprocess.run([str(exe)] + [str(x) for x in limits], check=True, capture_output=True, text=True)
    return [int(v) for v in r.stdout.split()]
