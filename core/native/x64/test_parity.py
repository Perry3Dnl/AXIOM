"""ARM64 against x86-64: the same AXIOM source through ScalarCompiler on both emitters, call by call.

python3 core/native/x64/test_parity.py            # small programs + full water scenes, both lowerings
python3 core/native/x64/test_parity.py --quick    # small programs + 40 water ticks per scene

Both images run in Unicorn: ARM64 through core/native/android/test_direct.Machine, x86-64 through the
small machine below (code, state, buffer and stack mapped; native_fault is a hook that records the
message in rdx). After every call both must agree on: the result (x0 / rax), whether it faulted, the
AXIOM function named by the fault, the 32 native_get/set slots and every buffer word. Neither side's
result is predicted by Python; the ARM64 backend (itself checked against the C engine by
core/physics/water/test_native.py) is the reference. Needs unicorn. No CI, no device, no Windows.
"""
import argparse
import re
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core/native/android"))
sys.path.insert(0, str(HERE))
import direct  # noqa: E402
import test_optimize_parity as P  # noqa: E402
from emit import X64, memory_capabilities  # noqa: E402
from unicorn import Uc, UC_ARCH_X86, UC_MODE_64, UC_HOOK_CODE  # noqa: E402
from unicorn.x86_const import (UC_X86_REG_RAX, UC_X86_REG_RCX, UC_X86_REG_RDX, UC_X86_REG_R8,  # noqa: E402
                               UC_X86_REG_R9, UC_X86_REG_R10, UC_X86_REG_R11, UC_X86_REG_RSP, UC_X86_REG_RIP)

ARGS = [UC_X86_REG_RAX, UC_X86_REG_RCX, UC_X86_REG_RDX, UC_X86_REG_R8, UC_X86_REG_R9, UC_X86_REG_R10,
        UC_X86_REG_R11]
CODE, STATE, BUFFER, STACK, TRAP = 0x10000000, 0x20000000, 0x30000000, 0x50000000, 0x40000000
FAULT, RETURN = TRAP, TRAP + 0x100
MASK = (1 << 64) - 1
CONTEXT = re.compile(r"^AXIOM native fault \d+ \((?:x64 emit|direct)\.py line \d+(.*)\)$")


class X64Machine:
    def __init__(self, src, optimize, words):
        direct.OPTIMIZE, direct.BUFFER_WORDS = optimize, words
        c = X64()
        memory_capabilities(c, words)
        direct.ScalarCompiler(c, src + P.UI).compile()
        labels = {"state": STATE, "buffer": BUFFER, "native_fault": FAULT}
        code = c.finish(CODE, labels)
        self.c, self.labels, self.words = c, {n: CODE + v for n, v in c.labels.items()}, words
        uc = self.uc = Uc(UC_ARCH_X86, UC_MODE_64)
        uc.mem_map(CODE, (len(code) + 0xFFF) & ~0xFFF)
        uc.mem_write(CODE, code)
        uc.mem_map(STATE, 0x1000)
        uc.mem_map(BUFFER, max(0x1000, (8 * words + 0xFFF) & ~0xFFF))
        uc.mem_map(STACK, 0x100000)
        uc.mem_map(TRAP, 0x1000)
        uc.mem_write(TRAP, b"\xF4" * 0x1000)      # hlt: never executed, the hook stops first
        uc.hook_add(UC_HOOK_CODE, self.trap, begin=TRAP, end=TRAP + 0xFFF)
        self.logs = []
        self.fault = False

    def trap(self, uc, at, size, user):
        if at == FAULT:
            msg = bytes(uc.mem_read(uc.reg_read(UC_X86_REG_RDX), 200)).split(b"\0")[0].decode()
            self.logs.append(msg)
            self.fault = True
        uc.emu_stop()

    def call(self, name, *args, limit=10 ** 7):
        uc = self.uc
        sp = STACK + 0x100000 - 64 - 8                     # rsp = 8 mod 16 at entry, as after a call
        uc.mem_write(sp, struct.pack("<Q", RETURN))
        uc.reg_write(UC_X86_REG_RSP, sp)
        for i, v in enumerate(args):
            uc.reg_write(ARGS[i], v & MASK)
        self.fault = False
        uc.emu_start(self.labels[name], RETURN, count=limit)
        if not self.fault:
            assert uc.reg_read(UC_X86_REG_RIP) == RETURN, f"{name}: instruction budget exhausted"
        return uc.reg_read(UC_X86_REG_RAX)

    def observe(self, name, args, words, limit):
        before = len(self.logs)
        x0 = self.call(name, *args, limit=limit)
        context = None
        if self.fault:
            msgs = self.logs[before:]
            assert len(msgs) == 1, msgs
            context = CONTEXT.match(msgs[0]).group(1)
        slots = tuple(struct.unpack("<32Q", self.uc.mem_read(STATE + 256, 256)))
        buf = bytes(self.uc.mem_read(BUFFER, 8 * words)) if words else b""
        return {"x0": None if self.fault else x0 & MASK, "fault": self.fault, "context": context,
                "slots": slots, "buf": buf}


def differ(a, b):
    out = [f"{k}: arm64 {a[k]!r} x64 {b[k]!r}" for k in ("x0", "fault", "context", "slots") if a[k] != b[k]]
    if a["buf"] != b["buf"]:
        first = next(i for i in range(0, len(a["buf"]), 8) if a["buf"][i:i + 8] != b["buf"][i:i + 8]) // 8
        ra, rb = (struct.unpack_from("<q", x["buf"], 8 * first)[0] for x in (a, b))
        out.append(f"buffer word {first}: arm64 {ra} x64 {rb}")
    return out


def pair(src, optimize, words):
    arm = P.build(src, optimize, words)
    x64 = X64Machine(src, optimize, words)
    return arm, x64


def run(steps, arm, x64, words, limit, tag):
    fails = []
    for step in steps:
        a = P.observe(arm, step[0], step[1:], words, limit)
        b = x64.observe("axiom:" + step[0], step[1:], words, limit)
        for d in differ(a, b):
            fails.append(f"{tag}: {step}: {d}")
        if fails:
            break
    return len(steps), fails


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--quick", action="store_true")
    p.add_argument("--ticks", type=int, default=None)
    o = p.parse_args()
    ticks = o.ticks or (40 if o.quick else 10 ** 9)
    keep = (direct.OPTIMIZE, direct.BUFFER_WORDS)
    calls, fails, t0 = 0, [], time.perf_counter()
    try:
        for optimize in (True, False):
            mode = "optimized" if optimize else "reference"
            for prog, (src, steps) in P.PROGRAMS.items():
                words = 16 if prog == "buffer" else 0
                arm, x64 = pair(src, optimize, words)
                n, f = run(steps, arm, x64, words, 10 ** 7, f"{mode} {prog}")
                calls += n
                fails += f
            print(f"  {mode} programs: {'DIFFER' if fails else 'identical'}", flush=True)
            path = ROOT / "core/physics/water/native.axc"
            if not path.exists():
                print("FAIL water: core/physics/water/native.axc missing")
                return 2
            sys.path.insert(0, str(path.parent))
            from test_native import SCENES
            src = path.read_text(encoding="utf-8")
            arm, x64 = pair(src, optimize, 400000)
            words = arm.call("axiom:wnWords")
            for name, s in SCENES.items():
                steps = [("wnReset",), ("wnWalls", s["cols"], s["rows"])] + [("wnBlock", *b) for b in s["blocks"]]
                steps.append(("wnFinish", s["zz"], s["ca"], s["g"], s["mw"]))
                kt, hit, vy = s.get("kick", (0, [], 0))
                n = min(ticks, s["ticks"])
                for t in range(n):
                    if t + 1 == kt:
                        steps += [("wnKick", i, vy) for i in hit]
                    steps.append(("wnTick", s["k"]))
                t1 = time.perf_counter()
                c, f = run(steps, arm, x64, words, 4 * 10 ** 9, f"{mode} water {name}")
                calls += c
                fails += f
                print(f"  {mode} water {name}: {n} ticks, {c} calls, {time.perf_counter() - t1:.1f} s, "
                      f"{'DIFFER' if f else 'identical'}", flush=True)
    finally:
        direct.OPTIMIZE, direct.BUFFER_WORDS = keep
    for f in fails:
        print("FAIL", f)
    print(f"{'FAIL' if fails else 'PASS'} arm64 vs x86-64 parity: {calls} calls, "
          f"result/fault/context/slots/buffer compared, {time.perf_counter() - t0:.0f} s")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
