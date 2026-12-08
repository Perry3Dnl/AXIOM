"""Differential parity of direct.py's generic optimizer: OPTIMIZE=False against OPTIMIZE=True.

python3 core/native/android/test_optimize_parity.py            # local, a few minutes
python3 core/native/android/test_optimize_parity.py --quick    # small programs + short water runs

Every program is compiled twice from the same AXIOM source, once with the reference lowering and once
with the optimized lowering, and both images run in Unicorn (test_direct.Machine). After every call the
two runs must agree on: the returned x0, whether it faulted, the function named in the fault message
(an inlined buffer check may name its caller where the reference names none), the 32 native_get/set slots and every word of the native buffer. No result is predicted by Python: the
reference lowering is the oracle. Needs unicorn (as test_direct.py). No APK, no CI job, no device.

If direct.py has no OPTIMIZE switch (a branch without the optimizer) this fails with exit status 2:
a requested check never passes by skipping.
"""
import argparse
import re
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import direct  # noqa: E402

if __name__ == "__main__" and not hasattr(direct, "OPTIMIZE"):
    print("FAIL optimizer parity: direct.py on this branch has no OPTIMIZE switch")
    sys.exit(2)
from test_direct import Machine, backend, BASE, UC_HOOK_CODE  # noqa: E402

UI = "\nui_init() = 0\nui_frame() = 0\nui_touch(x:I, y:I) = 0\n"
MASK = (1 << 64) - 1
FAULT_CONTEXT = re.compile(r"^AXIOM native fault \d+ \(direct\.py line \d+(.*)\)$")

# Small programs aimed at what the optimizer changes: literal-constant inlining, inlined
# native_load/native_store (argument order, unsigned bound), compact frames (LR across calls,
# seven parameters, many temporaries) and checked arithmetic faults inside optimized frames.
PROGRAMS = {
    "until": ("""
probe(n:I,m:N) = until(x -> x>=n, x -> x+1, 0, m)
effectful() =
  a=native_set(0,0);
  until(x -> (checked=native_set(0,native_get(0)*10+1); x==2),
        x -> (updated=native_set(0,native_get(0)*10+2); x+1),0,2)
nested() = until(x -> x==6, x -> until(y -> y==x+2, y -> y+1, x,2),0,3)
""", [("probe",0,0),("probe",5,5),("probe",6,5),("effectful",),("nested",)]),
    "constants": ("""
k() = 7
yes() = true
no() = false
big() = 9223372036854775807
neg() = -5
use(a:I) = k()*a + (yes() ? true -> 1 | false -> 2) + (no() ? true -> 100 | false -> 0)
edge(a:I) = big() - a
twice(a:I) = use(use(a)) + neg()
""", [("use", a) for a in (0, 1, -3, 1000)] + [("edge", a) for a in (0, 1, -1)] +
        [("twice", a) for a in (0, 9, -9)] + [("k",), ("big",), ("neg",), ("yes",)]),

    "buffer": ("""
side(i:I, v:I) = (s=native_set(1, native_get(1)*10 + v); i)
put(i:I, v:I) = native_store(i, v)
get(i:I) = native_load(i)
order(i:I, v:I) = native_store(side(i, 1), side(v, 2))
swap(i:I, j:I) = (a=native_load(i); b=native_load(j); x=native_store(i, b); native_store(j, a))
buffer_sum() = fold(0, 0..15, (s, i) -> s + native_load(i))
fill(v:I) = fold(0, 0..15, (s, i) -> native_store(i, v + i))
""", [("fill", 100), ("buffer_sum",), ("put", 0, 5), ("put", 15, -7), ("get", 15), ("get", 0),
      ("swap", 0, 15), ("buffer_sum",), ("order", 3, 44), ("get", 3), ("order", 16, 1), ("order", -1, 1),
      ("put", 16, 1), ("put", -1, 1), ("get", 16), ("get", -1), ("get", 9223372036854775807),
      ("put", -9223372036854775808, 0), ("buffer_sum",)]),

    "frames": ("""
seven(a:I, b:I, c:I, d:I, e:I, f:I, g:I) = a - b*2 + c*3 - d*4 + e*5 - f*6 + g*7
temps(n:I) = (a=n+1; b=a*2; c=b-3; d=c*c; e=d+a; f=e//7; g=f%5; h=g+b; seven(a, b, c, d, e, f, h))
chain1(n:I) = temps(n) + 1
chain2(n:I) = chain1(n) + chain1(n+1)
chain3(n:I) = chain2(n) - chain2(n-1)
loop(n:I) = fold(0, 0..n, (s, i) -> s + chain3(i))
""", [("seven", 1, 2, 3, 4, 5, 6, 7), ("seven", -1, -2, -3, -4, -5, -6, -7), ("temps", 0), ("temps", 99),
      ("chain3", 5), ("chain3", -5), ("loop", 20), ("loop", 0)]),

    "conditions": ("""
lim() = 9223372036854775807
three() = 3
inc(a:I) = a + 1
decrement(a:I) = a - 1
add4095(a:I) = a + 4095
sub4096(a:I) = a - 4096
left(a:I) = 5 - a
as_int(v:B) = v ? true -> 1 | false -> 0
cmpk(a:I) = as_int(a < three()) + as_int(3 >= a)*2 + as_int(a == 0)*4 + as_int(a != 4095)*8 + as_int(lim() > a)*16 + as_int(a <= -1)*32
tick(v:I) = (s=native_set(2, native_get(2) + 1); v)
pick(a:I, b:I) = a < b and tick(b) > 0 ? true -> 1 | false -> 2
anyof(a:I, b:I) = a == 0 or 10 // b > 2 ? true -> a | false -> b
nots(a:I) = not (a > 5 or a < 0) ? false -> 7 | true -> 8
wild(a:I) = a > 2 ? true -> 1 | _ -> 0
order(a:I) = (a > 1 and a < 9) or not (a != 20) ? true -> tick(a) | false -> tick(0 - a)
""", [("inc", a) for a in (0, -1, 9223372036854775806, 9223372036854775807)] +
        [("decrement", a) for a in (0, -9223372036854775807, -9223372036854775808)] +
        [("add4095", a) for a in (0, 9223372036854771712, 9223372036854771713)] +
        [("sub4096", a) for a in (4096, -9223372036854771712, -9223372036854771713)] +
        [("left", a) for a in (0, -9223372036854775803, -9223372036854775804)] +
        [("cmpk", a) for a in (-5, -1, 0, 2, 3, 4, 4095, 9223372036854775807)] +
        [("pick", 1, 2), ("pick", 2, 1), ("pick", 1, -3), ("anyof", 0, 0), ("anyof", 1, 0), ("anyof", 1, 3),
         ("anyof", 1, 5), ("nots", 3), ("nots", 6), ("nots", -1), ("wild", 2), ("wild", 3)] +
        [("order", a) for a in (0, 1, 2, 8, 9, 20, 21)]),

    "bits": ("""
sh(a:I, k:N) = shr(a, k)
bd(a:I, b:I) = band(a, b)
""", [("sh", a, k) for a in (-9, -1, 0, 9, -9223372036854775808, 9223372036854775807)
      for k in (0, 1, 3, 62, 63, 64, 1000, -1)] + [("bd", a, b) for a in (-1, -6, 7) for b in (3, -4)]),

    "faults": ("""
lim() = 9223372036854775807
over(a:I) = lim() + a
mulover(a:I) = lim() * a
div(a:I, b:I) = a // b
deep(a:I) = over(a) + 1
""", [("over", 0), ("over", 1), ("over", -1), ("mulover", 1), ("mulover", 2), ("div", 7, 2),
      ("div", 7, 0), ("div", -1, 2), ("deep", 0), ("deep", 1)]),
}


def build(src, optimize, words):
    backend.OPTIMIZE = optimize
    backend.BUFFER_WORDS = words
    m = Machine(src + UI)
    # Machine writes the whole file image, whose trailing section table lands on the buffer
    # (DATA+8192 onward). The Android loader maps only the segment's filesz and zero-fills the
    # rest, so a device starts with a zero buffer; do the same, or the initial contents would
    # depend on the code size (which is exactly what the optimizer changes).
    if words:
        m.uc.mem_write(BASE + m.c.labels["buffer"], bytes(8 * words))
    m.uc.hook_del(m.code_hook)   # only the return sentinel and platform stubs need Python
    m.uc.hook_add(UC_HOOK_CODE, m.step, begin=0x4000000, end=0x4000000)
    m.uc.hook_add(UC_HOOK_CODE, m.step, begin=0x5000000, end=0x5000fff)
    return m


def observe(m, name, args, words, limit):
    """Call one function; everything a caller could see afterwards."""
    before = len(m.logs)
    x0 = m.call("axiom:" + name, *args, limit=limit)
    fault = m.fault
    context = None
    if fault:
        msgs = [msg for _, _, msg in m.logs[before:]]
        assert len(msgs) == 1, msgs
        hit = FAULT_CONTEXT.match(msgs[0])
        assert hit, msgs[0]
        context = hit.group(1)
    slots = tuple(m.get(i) for i in range(32))
    buf = bytes(m.uc.mem_read(BASE + m.c.labels["buffer"], 8 * words)) if words else b""
    return {"x0": None if fault else x0 & MASK, "fault": fault, "context": context, "slots": slots, "buf": buf}


def differ(a, b):
    out = []
    for k in ("x0", "fault", "slots"):
        if a[k] != b[k]:
            out.append(f"{k}: reference {a[k]!r} optimized {b[k]!r}")
    # The reference faults inside the native_load/native_store capability, whose message names no
    # AXIOM function; the inlined check faults in the caller and names it. Same fault, more detail.
    if a["context"] != b["context"] and not (a["context"] == "" and b["context"]):
        out.append(f"fault context: reference {a['context']!r} optimized {b['context']!r}")
    if a["buf"] != b["buf"]:
        first = next(i for i in range(0, len(a["buf"]), 8) if a["buf"][i:i + 8] != b["buf"][i:i + 8]) // 8
        ra, rb = (struct.unpack_from("<q", x["buf"], 8 * first)[0] for x in (a, b))
        out.append(f"buffer word {first}: reference {ra} optimized {rb}")
    return out


def programs():
    failures, calls = [], 0
    for prog, (src, steps) in PROGRAMS.items():
        words = 16 if prog == "buffer" else 0
        ref, opt = build(src, False, words), build(src, True, words)
        for step in steps:
            name, args = step[0], step[1:]
            a = observe(ref, name, args, words, 10 ** 7)
            b = observe(opt, name, args, words, 10 ** 7)
            calls += 1
            for d in differ(a, b):
                failures.append(f"{prog}: {name}{args}: {d}")
    return calls, failures


def water(ticks):
    """native.axc scenes from test_native.py, every word of the buffer compared after every call."""
    path = ROOT / "core/physics/water/native.axc"
    if not path.exists():
        print("  water: core/physics/water/native.axc not on this branch, skipped")
        return 0, []
    sys.path.insert(0, str(path.parent))
    from test_native import SCENES
    src = path.read_text(encoding="utf-8")
    ref, opt = build(src, False, 400000), build(src, True, 400000)
    words = ref.call("axiom:wnWords")
    assert not ref.fault and words <= 400000, words
    failures, calls = [], 0
    for name, s in SCENES.items():
        steps = [("wnReset",), ("wnWalls", s["cols"], s["rows"])] + [("wnBlock", *b) for b in s["blocks"]]
        steps.append(("wnFinish", s["zz"], s["ca"], s["g"], s["mw"]))
        kt, hit, vy = s.get("kick", (0, [], 0))
        n = min(ticks, s["ticks"])
        for t in range(n):
            if t + 1 == kt:
                steps += [("wnKick", i, vy) for i in hit]
            steps.append(("wnTick", s["k"]))
        t0, bad = time.perf_counter(), []
        for step in steps:
            a = observe(ref, step[0], step[1:], words, 4 * 10 ** 9)
            b = observe(opt, step[0], step[1:], words, 4 * 10 ** 9)
            calls += 1
            d = differ(a, b)
            if d:
                bad = [f"water {name}: {step}: {x}" for x in d]
                break
            if a["fault"]:
                bad = [f"water {name}: {step}: both faulted ({a['context']}), scene is not a valid fixture"]
                break
        print(f"  water {name}: {n} ticks, {len(steps)} calls compared, {time.perf_counter() - t0:.1f} s, "
              f"{'DIFFER' if bad else 'identical'}")
        failures += bad
    return calls, failures


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--quick", action="store_true", help="short water runs (40 ticks per scene)")
    p.add_argument("--ticks", type=int, default=None, help="water ticks per scene (default: full scenes)")
    o = p.parse_args()
    keep = (backend.OPTIMIZE, backend.BUFFER_WORDS)
    try:
        t0 = time.perf_counter()
        c1, f1 = programs()
        print(f"  programs: {c1} calls compared, {'DIFFER' if f1 else 'identical'}")
        c2, f2 = water(o.ticks or (40 if o.quick else 10 ** 9))
    finally:
        backend.OPTIMIZE, backend.BUFFER_WORDS = keep
    failures = f1 + f2
    for f in failures:
        print("FAIL", f)
    verdict = "FAIL" if failures else "PASS"
    print(f"{verdict} optimizer parity: {c1 + c2} calls, OPTIMIZE=False vs True, "
          f"x0/fault/context/slots/buffer compared, {time.perf_counter() - t0:.0f} s")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
