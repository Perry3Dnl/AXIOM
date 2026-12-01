"""Independent oracle: byte sieve and priority queue; never feeds AXIOM."""
from pathlib import Path
import heapq
import sys

def oracle(targets):
    limit = 8_030_000
    sieve = bytearray(b"\x01") * (limit + 1)
    sieve[:2] = b"\x00\x00"
    for p in range(2, 2835):
        if sieve[p]:
            sieve[p*p::p] = b"\x00" * ((limit-p*p)//p+1)
    heap = [p for p, flag in enumerate(sieve) if flag][:max(targets)]
    assert len(heap) == max(targets)
    heapq.heapify(heap)
    result = {0: 1}
    product = 1
    for i in range(1, max(targets)+1):
        p = heapq.heappop(heap)
        product = product * p % 500500507
        heapq.heappush(heap, p*p)
        if i in targets:
            result[i] = product
    return [result[t] for t in targets]

targets = [0, 1, 4, 100, 500500]
expected = oracle(targets)
actual = list(map(int, Path(sys.argv[1]).read_text().splitlines()))
assert expected[:3] == [1, 2, 120], expected
assert actual == expected, (actual, expected)
print("PASS independent heap oracle:", list(zip(targets, actual)))
