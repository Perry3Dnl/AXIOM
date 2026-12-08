"""Run native-profile AXIOM (direct.py output) as real ARM64 machine code in Unicorn and call any
function in it; buffer words are read and written directly. Used by core/exact and the quantum demo."""
import struct, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'core/native/android'))
import direct
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR
from unicorn.arm64_const import *

REG = [UC_ARM64_REG_X0 + i for i in range(29)]
BASE = 0x1000000
ROOT2 = (ROOT / 'core/exact/root2.axc').read_text()
QSIM = ROOT2 + '\n' + (ROOT / 'ui/apps/quantum/qsim.axc').read_text()
STUB = "ui_init() = 0\nui_frame() = 0\nui_touch(x:I,y:I) = 0\n"

class Machine:
    def __init__(self, src=None, fw=160, fh=128, words=40000, extra_syscalls=None, engine=True):
        """engine: compiled by axc and the native engine (direct.py --engine), every function callable;
        False: the scalar profile."""
        direct.set_frame(fw, fh); direct.BUFFER_WORDS = words
        self.fw, self.fh = fw, fh
        self.c = direct.A64(); src = src if src is not None else QSIM + '\n' + STUB
        if engine:
            program = direct.EngineProgram(src, expose='all'); program.emit(self.c)
        else:
            program = direct.ScalarCompiler(self.c, src); program.compile()
        direct.platform(self.c, program.uses); self.mapped = 0x100000000
        image = direct.elf(self.c)
        self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        size = (len(image) + 0x400000 + 0xfffff) & ~0xfffff
        self.uc.mem_map(BASE, size); self.uc.mem_write(BASE, image)
        self.state = BASE + direct.STATE; self.buffer = BASE + self.c.labels['buffer']
        self.uc.mem_write(self.buffer, bytes(8 * words))   # zero, as the loader leaves it (the file's section table lies there)
        for off, val in ((direct.SHOWN, 1), (direct.READY, 2)): self.uc.mem_write(self.state + off, struct.pack('<Q', val))
        self.uc.mem_map(0x6000000, 0x100000); self.uc.mem_map(0x4000000, 4096); self.uc.mem_map(0x5000000, 0x1000)
        self.clock = 1_000_000_000; self.fault = False; self.logs = []; self.steps = 0; self.extra = extra_syscalls or {}
        self.uc.hook_add(UC_HOOK_INTR, self.interrupt)
        self.uc.hook_add(UC_HOOK_CODE, self.step, begin=0x4000000, end=0x4000004)
        self.uc.hook_add(UC_HOOK_CODE, self.step, begin=0x5000000, end=0x5001000)
        self.fake = {}
        for i, name in enumerate(direct.IMPORTS):
            at = 0x5000000 + i * 4; self.uc.mem_write(BASE + self.c.labels['got:' + name], struct.pack('<Q', at))
            self.fake[at] = (lambda prio, tag, msg, *_: self.logs.append(self.text(msg))) if name == '__android_log_write' else None
    def text(self, at): return bytes(self.uc.mem_read(at, 200)).split(b'\0')[0].decode()
    def step(self, uc, at, size, user):
        self.steps += 1
        if at == 0x4000000: uc.emu_stop()
        elif at in self.fake:
            h = self.fake[at]; assert h is not None, 'unexpected platform call'
            h(*[uc.reg_read(REG[i]) for i in range(4)])
            uc.reg_write(UC_ARM64_REG_X0, 0); uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
    def interrupt(self, uc, no, user):
        call = uc.reg_read(UC_ARM64_REG_X8)
        if call == 113:
            ptr = uc.reg_read(UC_ARM64_REG_X1)
            uc.mem_write(ptr, struct.pack('<qq', self.clock // 1_000_000_000, self.clock % 1_000_000_000))
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif call in (93, 94): self.fault = True; uc.emu_stop()
        elif call == 222:                  # mmap (the engine's memory): fresh zero pages, anywhere
            size = (uc.reg_read(UC_ARM64_REG_X1) + 0xffff) & ~0xffff; at = self.mapped; self.mapped += size + 0x10000
            uc.mem_map(at, size); uc.reg_write(UC_ARM64_REG_X0, at)
        elif call == 124: uc.reg_write(UC_ARM64_REG_X0, 0)   # sched_yield
        elif call in self.extra: uc.reg_write(UC_ARM64_REG_X0, self.extra[call] & ((1 << 64) - 1))
        else: raise AssertionError('unexpected syscall %d' % call)
    def call(self, name, *args, limit=2_000_000_000):
        self.uc.reg_write(UC_ARM64_REG_SP, 0x60ff000); self.uc.reg_write(UC_ARM64_REG_X30, 0x4000000)
        for i, v in enumerate(args): self.uc.reg_write(REG[i], v & ((1 << 64) - 1))
        self.steps = 0; self.fault = False
        self.uc.emu_start(BASE + self.c.labels['axiom:' + name], 0x4000000, count=limit)
        assert not self.fault, ('native fault', name, args, self.logs)
        assert self.uc.reg_read(UC_ARM64_REG_PC) == 0x4000000, ('instruction budget exhausted', name, args, limit)
        v = self.uc.reg_read(UC_ARM64_REG_X0)
        return v - (1 << 64) if v >> 63 else v
    def load(self, i): return struct.unpack('<q', self.uc.mem_read(self.buffer + 8 * i, 8))[0]
    def store(self, i, v): self.uc.mem_write(self.buffer + 8 * i, struct.pack('<q', v))
    def get(self, i): return struct.unpack('<q', self.uc.mem_read(self.state + 256 + i * 8, 8))[0]
    def frame(self):
        w = struct.unpack('<Q', self.uc.mem_read(self.state + direct.WRITE, 8))[0]
        return bytes(self.uc.mem_read(BASE + self.c.labels['frame'] + w * direct.FRAME_BYTES, direct.FRAME_BYTES))
    def png(self, path, scale=3):
        from PIL import Image
        img = Image.frombytes('RGBA', (self.fw, self.fh), self.frame()).convert('RGB')
        img.resize((self.fw * scale, self.fh * scale), Image.NEAREST).save(path)
