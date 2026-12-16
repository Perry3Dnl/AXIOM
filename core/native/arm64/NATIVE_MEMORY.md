# Native ARM64 memory: measurement and page return (#152)

Roadmap: `memory.004` (fragmentation measurement) and `memory.005` (chunk reclamation).
Backend: the direct ARM64 bytecode compiler (`bytecode_native.py`), which places objects the way the
engine does: power-of-two size classes, a free list per class, objects carved from the top of the
current memory chunk, new chunks from the system when one is full.

## How it is measured

`python3 core/native/arm64/native_memory.py [--policy]` builds each workload in the compiler's
measurement mode (`bytecode_native.STATS`). That executable counts what its own memory manager does,
in words below its stack floor, and at a normal exit it walks its free lists, asks the kernel which
of its chunk pages are resident (`mincore`) and writes the report to file descriptor 3. Ordinary
builds contain none of this. Every number below comes from the executable, not from a model.

The report keeps these apart, as #152 asks:

| Field | Meaning |
|---|---|
| peak live | largest total of objects handed out and not yet freed (header + capacity) |
| free-list | bytes of objects waiting on the free lists at exit, found by walking them |
| carved | bytes taken from chunks so far (chunk starts up to where each was left) |
| resident | chunk pages in physical memory at exit (4 KiB pages) |
| mapped | reserved address space (first arena 1 GiB, then 1 GiB chunks); not RAM |
| chunk tails | unused ends of chunks left behind when a new chunk was needed |
| given back | bytes returned to the system by the policy below |

The report is checked in `test_bytecode_native.py` (`memory-report`): after a churn workload the
free lists, walked at exit, hold exactly the bytes carved from chunks, nothing is live, frees equal
allocations, and the printed answer equals the interpreter's. Two independent sources (the chunk
pointers and the free lists) have to agree.

Not measured yet: spare capacity inside live objects (lengths are written after allocation and a
live object is not reachable from the report), text bytes (#168 moves them to their own chunks),
and objects released by arena marks (`MARK`/`RELEASE`), which are not subtracted from "live".

## Policy: give large pages back, keep the next one

Releasing a value makes its storage reusable; it never promised erasure or a return to the system.
Before this change nothing was ever returned, so a program that once held a 4,000,000-item list
kept about 62 MiB resident until it exited.

Now, when an object of at least `RECLAIM_CELLS` (32,768 cells, 256 KiB) is freed, the whole 64 KiB
blocks inside its cells are returned with `madvise(MADV_DONTNEED)`. Its header and address range
stay, so the free lists and every pointer stay valid. A returned page reads as zero when the object
is taken again, and every object's maker writes the cells it uses. A free object is marked (length
word -1) so the call is made once per free. 64 KiB alignment works on 4, 16 and 64 KiB page systems.

The newest free object of each size class up to `RECLAIM_KEEP_CELLS` (131,072 cells, 1 MiB) keeps
its pages: it is the one the next allocation of that size takes, so a loop that makes and drops the
same list does not fault its pages in again every time. When a second one joins it, the older one is
returned. Larger objects are returned at once.

## Results (qemu-aarch64 on x86-64, 2026-12-15, median of 3)

Resident MiB at exit, and seconds (qemu timings are only indicative; page faults cost differently
on hardware):

| Workload | No return | Chosen policy | Return everything | Keep newest of every size |
|---|---:|---:|---:|---:|
| mixed-churn: lists of 100..50,099 items, 2,000 times | 0.88 / 0.635 s | 0.88 / 0.652 s | 0.37 / 0.761 s | 0.88 / 0.756 s |
| repeat-x1: that churn 200 times | 0.88 / 0.072 s | 0.88 / 0.073 s | 0.37 / 0.088 s | 0.88 / 0.081 s |
| repeat-x10: 2,000 times | 0.88 / 0.634 s | 0.88 / 0.680 s | 0.37 / 0.793 s | 0.88 / 0.694 s |
| large-churn: 300,000 items, 200 times | 6.29 / 0.987 s | 2.12 / 1.093 s | 0.55 / 1.494 s | 6.29 / 0.984 s |
| peak-then-small: 4,000,000 items once, then small lists | 62.52 / 0.094 s | **2.30** / 0.098 s | 0.74 / 0.114 s | 62.52 / 0.105 s |
| growing-list: one item at a time to 30,000 | 0.40 / 0.008 s | 0.40 / 0.010 s | 0.18 / 0.011 s | 0.40 / 0.008 s |

What the numbers say:

- Repeating a workload does not grow memory: x1 and x10 end with the same 0.88 MiB and the same
  15 fresh objects; every later list reuses a freed one (27,321 reuses).
- Size-class fragmentation is bounded by the doubling: carved bytes are 1.33x the peak live bytes in
  these workloads (1.00 vs 0.75 MiB; 64 vs 48 MiB), and no chunk tails were left behind.
- After a peak, the chosen policy keeps 2.30 MiB instead of 62.52 MiB, at no measurable cost.
- Returning everything saves another 0.5 to 1.6 MiB but costs 20 to 50% on churn, because the
  same pages fault back in on every round. Keeping only the newest object of each size up to 1 MiB
  avoids that for small and medium lists. For lists above 1 MiB made and dropped in a loop
  (large-churn) the chosen policy costs about 10% under qemu in exchange for a third of the memory.

Full samples, including every counter and the free-list contents: `NATIVE_MEMORY-samples.json`.

## Still open

- Whole chunks are never unmapped. Pages are returned, which is what costs RAM; returning address
  space needs every free object in a chunk to be known free and unlinked first.
- Chunk tails, arena-mark releases and text chunks are not returned.
- Measured under qemu only; an ARM64 device run would give real fault costs.
- Android apps (library mode) share `drop` and the page return but not the report. The x64 emitter
  has its own memory code with neither yet.
