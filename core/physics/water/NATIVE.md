# Water solver, native port (Android direct ARM64)

`native.axc` is the water solver of PR #110 (`solver.axc`) written in the scalar profile that
`core/native/android/direct.py` compiles straight to ARM64: integer functions, folds over ranges, and the
one word buffer (`native_load` / `native_store`). It adds no physics and no compiler feature. Nothing in it
is interpreted, generated C or Java, or hand-written assembly.

- `test_native.py` runs the same scenes through `solver.axc` on the C engine and through `native.axc` as
  ARM64 code in Unicorn, and compares every number each tick.
- `wnKick(i, vy)` wakes one packet with a vertical velocity: the hook for touches and pushes.
- `native_scaling.py` counts the ARM64 instructions each tick executes, for pools of growing size.

```sh
make -C axiom_adapter axiom-host                       # the C engine, for the reference side
python3 core/physics/water/test_native.py              # about 6 minutes (emulated ARM64 is slow)
python3 core/physics/water/native_scaling.py --ticks 2
```

No APK and no CI job. The UI is not connected yet (see "Not done").

## Parity

Each tick compares x, y, u, v, the kept pressure, the rest counters, the neighbour counts, and the tick's
awake, moved, pair and reset counts. At the end it also compares the nine largest-intermediate bounds.

| scene | packets | ticks | covers | result |
|---|---|---|---|---|
| bare | 79 (water, 1 air) | 200 | air in water, no added mass (C = 0), sleep off | bit-identical |
| column | 68 (20 water) | 420 | settling, group sleep (tick 78), asleep ticks; at tick 150 two surface packets pushed down: trial wake (up to 10 awake), asleep again at tick 200 | bit-identical |
| mixed | 104 (water, 1 air, 2 × 2 wood dropped in) | 320 | added mass, rigid body, kept-pressure resets, K = 3 | bit-identical |

## Layout

One buffer of `wnWords()` = 224,321 words (1.7 MiB) for `wnCap()` = 1024 packets:

| words | what |
|---|---|
| 0..63 | header: packet count, wood range, wall x limit, scene parameters, tick results, bounds (20..28) |
| 64.. | 40 arrays of `wnCap()` words: phase, wall weight, x, y, u, v, kept pressure, rest counter, neighbour count, and per-tick scratch |
| then | 4 neighbour arrays of `wnCap() × 40`: neighbour index, kernel value, gradient x, gradient y; then the counts |
| then | grid: 96 × 96 cell starts and fill cursors |

The size grows as about 201 words per packet plus 18,000. A 12,640-packet pool would need about 2.56 M
words (20 MiB). `direct.py`'s command line allows 147,456 words today, so the full pool needs that limit
raised. The tests set it directly.

A packet keeps at most 40 neighbours. More sets an overflow flag (header 13), and the tests fail on it.
The reference has no cap. A fold index may not pass 1,000,000, so the list offsets limit a pool to 25,000
packets.

## Precision and overflow

- Every value and every rounding is the reference's, so the results are the same bits.
- The profile's `//` and `%` refuse negative operands. Truncating, rounding and floor division are written
  as sign-split helpers (`wnTrunc`, `wnDiv`, `wnFloor`).
- The profile has no `isqrt`. `wnSqrt` is exact integer Newton from above: 16 steps from 11,586 for pair
  distances (checked for every n below 2^20 and at the ends), 40 steps from 2^31 below 2^62 (checked on
  200,000 random values and every n below 2^16).
- The reference's largest intermediate is `c · 2^36` at 2^60, 3 bits under the limit. AXIOM integers never
  wrap, so the reference would stay exact past 2^63. The ARM64 code checks every add, subtract and
  multiply, and stops with a fault instead. A fault cannot give a wrong position; it ends the program.
- The bounds are recorded in the header, as in the reference.

## Cost

ARM64 instructions per tick, counted in Unicorn, K = 4:

| pool | movable | awake tick | per movable packet | asleep tick |
|---|---|---|---|---|
| 4 × 4 | 16 | 3.7 M | 231 k | 213 |
| 8 × 6 | 48 | 8.6 M | 178 k | 213 |
| 12 × 8 | 96 | 15.7 M | 164 k | 213 |
| 16 × 10 | 160 | 26.5 M | 166 k | 213 |
| 20 × 12 | 240 | 37.3 M | 156 k | 213 |

- The awake cost grows linearly with the packet count. The 96 × 96 grid adds a fixed 0.5 M per tick.
- At about 155 k per packet, a 12,640-packet pool awake costs about 2 G instructions per tick. That is
  roughly 0.5 to 1 second per tick on a phone core: about 30 to 60 times too slow for 60 ticks per second
  while everything is awake. Asleep, a tick costs nothing.
- Where it goes: each pair is rebuilt K + 3 times per tick (with a square root each), and each constraint
  round walks every neighbour three to five times. The code `direct.py` emits keeps every intermediate on
  the stack, and every call is a full frame. Binding row addresses once in the hot loops cut the cost by
  39 % (8 × 6 pool), with the same bits.

## Not done

- **The UI contract.** The buoyancy app (`ui/apps/buoyancy`) drives `core/physics/dddb/dynamic.axc` through
  `init_scene`, `physics`, `spawn_log`, `wake_scene`, the drag slots and `drag_velocity`. This port does
  not plug into it yet. That needs a log made of wood packets that can be dragged, and the app's pixel
  scale, and it should follow a decision on the speed above.
- **Speed.** The levers are in the compiler (keeping values in registers, inlining small functions, a
  hardware square root guess with exact correction) and in the solver (fewer pair rebuilds per tick, the
  trial halo only where awake packets are).
