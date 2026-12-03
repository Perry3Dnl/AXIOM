"""Run a compiled UI app's real ARM64 code in Unicorn: ui_init, ui_frame, ui_touch, and read the frame.
Used by the tests and to save screenshots (python3 native_run.py APP.axu OUT_DIR)."""
import sys, struct, os
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'core/native/android')); sys.path.insert(0, str(HERE.parent))
import direct
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR
from unicorn.arm64_const import *

REG = [UC_ARM64_REG_X0 + i for i in range(29)]
BASE = 0x1000000

class Native:
    def __init__(self, src, fw, fh):
        direct.set_frame(fw, fh)
        self.fw, self.fh = fw, fh
        self.c = direct.A64(); direct.platform(self.c); direct.ScalarCompiler(self.c, src).compile()
        image = direct.elf(self.c)
        self.code_bytes = direct.DATA - direct.TEXT
        self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self.uc.mem_map(BASE, 0x400000); self.uc.mem_write(BASE, image)
        self.state = BASE + direct.STATE
        for off, val in ((direct.SHOWN, 1), (direct.READY, 2)): self.uc.mem_write(self.state + off, struct.pack('<Q', val))
        self.uc.mem_map(0x6000000, 0x100000); self.uc.mem_map(0x4000000, 4096); self.uc.mem_map(0x5000000, 0x1000)
        self.clock = 1_000_000_000; self.fault = False; self.logs = []; self.steps = 0
        self.uc.hook_add(UC_HOOK_INTR, self.interrupt); self.uc.hook_add(UC_HOOK_CODE, self.step)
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
            args = [uc.reg_read(REG[i]) for i in range(4)]; h(*args)
            uc.reg_write(UC_ARM64_REG_X0, 0); uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
    def interrupt(self, uc, no, user):
        call = uc.reg_read(UC_ARM64_REG_X8)
        if call == 113:
            ptr = uc.reg_read(UC_ARM64_REG_X1)
            uc.mem_write(ptr, struct.pack('<qq', self.clock // 1_000_000_000, self.clock % 1_000_000_000))
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif call in (93, 94): self.fault = True; uc.emu_stop()
        else: raise AssertionError('unexpected syscall %d' % call)
    def call(self, name, *args):
        self.uc.reg_write(UC_ARM64_REG_SP, 0x60ff000); self.uc.reg_write(UC_ARM64_REG_X30, 0x4000000)
        for i, v in enumerate(args): self.uc.reg_write(REG[i], v & ((1 << 64) - 1))
        self.steps = 0
        self.uc.emu_start(BASE + self.c.labels['axiom:' + name], 0x4000000, count=200_000_000)
        assert not self.fault, self.logs
        return self.uc.reg_read(UC_ARM64_REG_X0)
    def get(self, i): return struct.unpack('<q', self.uc.mem_read(self.state + 256 + i * 8, 8))[0]
    def set_write(self, i): self.uc.mem_write(self.state + direct.WRITE, struct.pack('<Q', i))
    def frame(self):
        w = struct.unpack('<Q', self.uc.mem_read(self.state + direct.WRITE, 8))[0]
        return bytes(self.uc.mem_read(BASE + self.c.labels['frame'] + w * direct.FRAME_BYTES, direct.FRAME_BYTES))
    def pixel(self, x, y):
        f = self.frame(); i = (y * self.fw + x) * 4; return tuple(f[i:i + 3])
    def png(self, path, scale=3):
        from PIL import Image
        img = Image.frombytes('RGBA', (self.fw, self.fh), self.frame()).convert('RGB')
        img.resize((self.fw * scale, self.fh * scale), Image.NEAREST).save(path)

def build(app_path):
    import screen, check, emit
    app = screen.App(str(app_path)); rep = check.compile_app(app)
    assert not rep.errors, rep.errors
    em = emit.Emitter(app); src = em.emit()
    return app, em, src

if __name__ == '__main__':
    app, em, src = build(sys.argv[1]); out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
    m = Native(src, em.FW, em.FH); m.call('ui_init'); m.call('ui_frame'); m.png(out / 'start.png')
    print('first frame steps', m.steps)
