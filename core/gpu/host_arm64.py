"""The GPU host in ARM64 machine code: AXIOM's own executable calls Vulkan, with no C in between.

core/native/arm64/bytecode_native.py builds a native executable. When AXIOM finds GPU sites
(core/gpu/kernel.py), that executable also carries:
- the SPIR-V of every site's kernel, written by kernel.py;
- two imports, dlopen and dlsym from the system's libc (the dynamic loader fills two slots). On first
  use the host opens libvulkan.so.1 with them and takes vkGetInstanceProcAddr; every other Vulkan
  entry is asked from that. A system without Vulkan still runs the program, on the CPU;
- a data segment that holds every Vulkan setup record, already laid out. The program image sits at a
  fixed address, so pointers between records are known when the program is compiled. The machine
  code only stores the few handles the driver gives back, then makes the calls;
- the routines below, emitted as ARM64 words.

    gpu:site<k>   the GPU path of site k. In: the site's block (lo, step, n, captured values).
                  Out: ok (0: the CPU runs the site) and val (map: the address of the results;
                  fold: the combined value). Every register except x16, x17 and x30 is kept.
    gpu:init      once per process: instance, device (shaderInt64 when the device has it), queue,
                  memory types, command pool and buffer. A failure anywhere means CPU from then on.
    gpu:buffer    a host-visible, coherent storage buffer, mapped.

The order of the calls is vkrun.py's (the ctypes checker), so both hosts do the same thing. Any
Vulkan error, a device without the integers a kernel needs, a value that doesn't fit the kernel's
width, or a failed check on the GPU leaves ok = 0, and the program runs the site's loop on the CPU.
"""
import ctypes as C
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kernel  # noqa: E402
import vkrun as V  # noqa: E402

RW_BASE = 0x20000000               # a program's data segment (dynamic loader slots), fixed address
TBASE = 0x30000000                 # the host's records as laid out; at run time they live anywhere
SHIFT = 0x01000000                 # a second layout, to find which words are addresses
INTERP = b'/lib/ld-linux-aarch64.so.1'
LIBRARY = b'libc.so.6'                # dlopen, dlsym: Vulkan itself is optional
VULKAN = 'libvulkan.so.1'
CTL_BYTES = 4 * kernel.CTL_WORDS
WHOLE = (1 << 64) - 1

INSTANCE_FNS = [
    'vkEnumeratePhysicalDevices', 'vkGetPhysicalDeviceFeatures', 'vkGetPhysicalDeviceQueueFamilyProperties',
    'vkGetPhysicalDeviceMemoryProperties', 'vkCreateDevice', 'vkGetDeviceQueue', 'vkCreateCommandPool',
    'vkAllocateCommandBuffers', 'vkCreateBuffer', 'vkGetBufferMemoryRequirements', 'vkAllocateMemory',
    'vkBindBufferMemory', 'vkMapMemory', 'vkDestroyBuffer', 'vkFreeMemory', 'vkCreateShaderModule',
    'vkCreateDescriptorSetLayout', 'vkCreatePipelineLayout', 'vkCreateComputePipelines',
    'vkCreateDescriptorPool', 'vkAllocateDescriptorSets', 'vkUpdateDescriptorSets', 'vkBeginCommandBuffer',
    'vkCmdBindPipeline', 'vkCmdBindDescriptorSets', 'vkCmdDispatch', 'vkCmdPipelineBarrier',
    'vkEndCommandBuffer', 'vkQueueSubmit', 'vkQueueWaitIdle', 'vkGetPhysicalDeviceProperties']
VK_1_1 = (1 << 22) | (1 << 12)          # the kernels are SPIR-V 1.3 (StorageBuffer): Vulkan 1.1 devices only
FN = {name: k for k, name in enumerate(INSTANCE_FNS)}

# A site's block: what the AXIOM code hands over and gets back (byte offsets).
B_LO, B_STEP, B_N, B_CAPS = 0, 8, 16, 24
B_TAB = B_CAPS + 8 * kernel.MAX_CAPS          # captured lists: the address of their int64 cells
B_TLEN = B_TAB + 8 * kernel.MAX_TABLES         # and their lengths
B_OK, B_VAL, B_LR = B_TLEN + 8 * kernel.MAX_TABLES, B_TLEN + 8 * kernel.MAX_TABLES + 8, B_TLEN + 8 * kernel.MAX_TABLES + 16
# then the site's own Vulkan objects
S_PIPE, S_PLAYOUT, S_SETLAYOUT, S_MODULE, S_POOL, S_DSET = (B_LR + 8 + 8 * q for q in range(6))
S_BUFS = S_DSET + 8                 # (buffer, memory, mapped pointer): control, input, output, lists
NBUF = 3 + kernel.MAX_TABLES
S_DSET2 = S_BUFS + 24 * NBUF          # a repeated step's second descriptor set (list and output swapped)
BLOCK = S_DSET2 + 8
MAX_REPEAT = 1 << 16                   # more steps than this in one call: the CPU

# condition codes
EQ, NE, HS, LO, VS, GE, LT, GT, LE, HI, LS = 0, 1, 2, 3, 6, 10, 11, 12, 13, 8, 9


def raw(s):
    return bytes(memoryview(s).cast('B'))


class Data:
    """Records laid out from a base address."""
    def __init__(self, base=RW_BASE):
        self.b, self.base = bytearray(), base

    def put(self, data, align=8):
        while len(self.b) % align:
            self.b.append(0)
        at = self.base + len(self.b)
        self.b += data
        return at

    def zero(self, n, align=8):
        return self.put(bytes(n), align)

    def text(self, s):
        return self.put(s.encode() + b'\0', 1)

    def patch(self, at, data):
        o = at - self.base
        self.b[o:o + len(data)] = data


class Host:
    def __init__(self, sites, breakeven, trace=False, library=False):
        """sites: [(Site, spirv bytes)] in site-number order; breakeven: the item count from which
        each one goes to the GPU (at least 1). library: the code goes into another image (an Android
        app), which provides gpu_slot, gpu_dlopen, gpu_dlsym, gpu_status (x0: 1 ready, 2 no GPU; x1:
        shaderInt64) and gpu_answered (after each GPU answer), all called with BL ext:<name>.

        The host's records (Vulkan setup records, kernels, the sites' blocks) travel inside the code as
        a template. The first GPU call copies it into fresh memory (mmap) and adds the memory's address
        to every word that holds an address (found by laying the records out twice), then keeps that
        address in a slot: a word at a fixed place in a program, an app's state word in an app. Inside
        the host x27 holds it, so the code runs wherever it is loaded."""
        self.sites, self.trace, self.library = sites, trace, library
        self.breakeven = [max(1, b) for b in breakeven]
        self.vulkan = 'libvulkan.so' if library else VULKAN
        d = self.d = Data(RW_BASE)          # a program's own data segment: the loader's slots, the slot
        self.got = d.zero(16)              # dlopen, dlsym (filled by the dynamic loader)
        self.dynamic = d.zero(16 * 16)
        self.slot = d.zero(8)
        alt = Data(TBASE + SHIFT)
        self.layout(alt)
        t = self.t = Data(TBASE)
        self.layout(t)
        assert len(alt.b) == len(t.b)
        while len(t.b) % 8:
            t.b.append(0)
        a = struct.unpack('<%dQ' % (len(t.b) // 8), bytes(alt.b.ljust(len(t.b), b'\0')))
        b = struct.unpack('<%dQ' % (len(t.b) // 8), bytes(t.b))
        self.relocs = [8 * q for q in range(len(b)) if a[q] != b[q]]
        assert all(a[q] - b[q] == SHIFT and TBASE <= b[q] < TBASE + len(t.b) for q in range(len(b)) if a[q] != b[q])

    def layout(self, d):
        """Every record, at d's base."""
        P = lambda addr, t: C.cast(C.c_void_p(addr), C.POINTER(t))
        T = lambda addr: C.cast(C.c_void_p(addr), C.c_char_p)
        sites = self.sites
        s = self.state = {k: d.zero(8) for k in ('init', 'gipa', 'inst', 'pd', 'dev', 'queue', 'family', 'int64', 'pool',
                                              'cmdbuf', 'count', 'qcount')}
        self.fns = d.zero(8 * len(INSTANCE_FNS))
        self.create_name = d.text('vkCreateInstance')
        self.vulkan_name = d.text(self.vulkan)
        self.gipa_name = d.text('vkGetInstanceProcAddr')
        self.fn_names = [d.text(n) for n in INSTANCE_FNS]
        app_name, engine = d.text('axiom'), d.text('AXIOM')
        app = d.put(raw(V.AppInfo(0, None, T(app_name), 1, T(engine), 1, (1 << 22) | (1 << 12))))
        self.ici = d.put(raw(V.InstanceCI(1, None, 0, P(app, V.AppInfo), 0, None, 0, None)))
        self.props = d.zero(1024)                                      # VkPhysicalDeviceProperties (824)
        self.feats_query = d.zero(55 * 4)
        self.feats_on = d.zero(55 * 4)
        prio = d.put(struct.pack('<f', 1.0), 4)
        self.qci = d.put(raw(V.QueueCI(2, None, 0, 0, 1, P(prio, C.c_float))))
        self.dci = d.put(raw(V.DeviceCI(3, None, 0, 1, P(self.qci, V.QueueCI), 0, None, 0, None, self.feats_on)))
        self.qprops = d.zero(24 * 16)
        self.memprops = d.zero(C.sizeof(V.MemProps))
        self.cpci = d.put(raw(V.CmdPoolCI(39, None, 2, 0)))           # resettable command buffers
        self.cbai = d.put(raw(V.CmdAlloc(40, None, 0, 0, 1)))
        self.bci = d.put(raw(V.BufferCI(12, None, 0, 0, 0x20, 0, 0, None)))
        self.memreq = d.zero(C.sizeof(V.MemReq))
        self.alloc = d.put(raw(V.AllocInfo(5, None, 0, 0)))
        binds = d.put(raw((V.Binding * NBUF)(*[V.Binding(i, V.STORAGE_BUFFER, 1, V.COMPUTE_STAGE, None)
                                               for i in range(NBUF)])))
        self.begin = d.put(raw(V.Begin(42, None, 1, None)))
        self.barrier = d.put(raw(V.Barrier(46, None, 0x40, 0x2000)))       # shader write -> host read
        self.step_barrier = d.put(raw(V.Barrier(46, None, 0x40, 0x20)))    # shader write -> next run's read
        self.submit = d.put(raw(V.Submit(4, None, 0, None, None, 1, P(s['cmdbuf'], C.c_void_p), 0, None)))
        main = d.text('main')
        self.mark = d.text('G')
        self.blocks, self.k = [], []
        for n, (site, spv) in enumerate(sites):
            b = d.zero(BLOCK, 16)
            code = d.put(spv, 4)
            k = dict(block=b, nb=3 + len(site.tables))
            nb = k['nb']
            k['slci'] = d.put(raw(V.SetLayoutCI(32, None, 0, nb, P(binds, V.Binding))))
            psize = d.put(raw(V.PoolSize(V.STORAGE_BUFFER, 2 * nb)))
            k['poolci'] = d.put(raw(V.PoolCI(33, None, 0, 2, 1, P(psize, V.PoolSize))))
            k['shader'] = d.put(raw(V.ShaderCI(16, None, 0, len(spv), code)))
            k['plci'] = d.put(raw(V.PipeLayoutCI(30, None, 0, 1, P(b + S_SETLAYOUT, C.c_uint64), 0, None)))
            stage = V.StageCI(18, None, 0, V.COMPUTE_STAGE, 0, T(main), None)
            k['cci'] = d.put(raw(V.ComputeCI(29, None, 0, stage, 0, 0, -1)))
            k['sai'] = d.put(raw(V.SetAlloc(34, None, 0, 1, P(b + S_SETLAYOUT, C.c_uint64))))
            k['info'] = d.put(raw((V.BufInfo * nb)(*[V.BufInfo(0, 0, WHOLE) for _ in range(nb)])))
            k['writes'] = d.put(raw((V.Write * nb)(*[V.Write(35, None, 0, i, 0, 1, V.STORAGE_BUFFER, None,
                                                             P(k['info'] + 24 * i, V.BufInfo), None)
                                                     for i in range(nb)])))
            # set 2 (a repeated step): bindings 2 and 3 swapped, so each run reads the last one's output
            k['info2'] = d.put(raw((V.BufInfo * nb)(*[V.BufInfo(0, 0, WHOLE) for _ in range(nb)])))
            k['writes2'] = d.put(raw((V.Write * nb)(*[V.Write(35, None, 0, i, 0, 1, V.STORAGE_BUFFER, None,
                                                              P(k['info2'] + 24 * i, V.BufInfo), None)
                                                      for i in range(nb)])))
            self.k.append(k)
            self.blocks.append(b)
        self.cci_module = V.ComputeCI.stage.offset + V.StageCI.module.offset
        self.cci_layout = V.ComputeCI.layout.offset

    # ---- the dynamic part of the ELF (read-only tables go in the code segment's tail)
    def dynamic_tables(self, at):
        """(bytes, offsets) of interp, dynstr, dynsym, hash and rela, placed from address `at`."""
        out = bytearray()

        def put(b, align=8):
            while (at + len(out)) % align:
                out.append(0)
            o = at + len(out)
            out.extend(b)
            return o
        interp = put(INTERP + b'\0', 1)
        strings = b'\0' + LIBRARY + b'\0dlopen\0dlsym\0'
        dynstr = put(strings, 1)
        lib_name = 1
        names = [1 + len(LIBRARY) + 1, 1 + len(LIBRARY) + 1 + 7]
        dynsym = put(bytes(24) + b''.join(struct.pack('<IBBHQQ', n, 0x12, 0, 0, 0, 0) for n in names))
        hsh = put(struct.pack('<IIIIII', 1, 3, 1, 0, 2, 0))                # one bucket: 1 -> 2 -> end
        rela = put(b''.join(struct.pack('<QQq', self.got + 8 * q, ((q + 1) << 32) | 1025, 0)   # GLOB_DAT
                            for q in range(2)))
        dyn = [(1, lib_name), (4, hsh), (5, dynstr), (10, len(strings)), (6, dynsym), (11, 24),
               (7, rela), (8, 48), (9, 24), (30, 8), (0, 0)]                # DF_BIND_NOW
        self.d.patch(self.dynamic, b''.join(struct.pack('<QQ', *p) for p in dyn))
        return bytes(out), interp, len(INTERP) + 1

    # ---- machine code
    def emit(self, c):
        self.c = c
        self.init()
        self.buffer()
        self.setup()
        for n in range(len(self.sites)):
            self.block(n)
            self.site(n)
        if not self.library:
            self.stubs()
        self.template()

    def ext(self, name):
        """A routine of the image around the host: an app's own (BL ext:gpu_<name>), or the program's
        stubs below."""
        self.c.bl(('ext:gpu_' if self.library else 'gpu:') + name)

    def li(self, r, v):
        """r = v; an address in the records is the live copy's: its offset plus x27."""
        if TBASE <= v < TBASE + len(self.t.b):
            self.c.mov(r, v - TBASE)
            self.c.rrr(0x8B000000, r, r, 27)                 # add r, r, x27
        else:
            self.c.mov(r, v)

    def adr(self, r, label):
        self.c.fixups.append((len(self.c.words), label, 'adr', r))
        self.c.emit(0)

    def stubs(self):
        """A program's slot, dlopen and dlsym (its dynamic loader fills the two import slots)."""
        c = self.c
        c.mark('gpu:slot')
        c.mov(0, self.slot)
        c.emit(0xD65F03C0)                                 # ret
        for name, at in (('dlopen', self.got), ('dlsym', self.got + 8)):
            c.mark('gpu:' + name)
            c.mov(16, at)
            c.emit(0xF9400210)                             # ldr x16, [x16]
            c.emit(0xD61F0200)                             # br x16

    def template(self):
        """The records as laid out at TBASE, then the offsets of the words that hold addresses."""
        c = self.c
        c.mark('gpu:template')
        c.words.extend(struct.unpack('<%dI' % (len(self.t.b) // 4), bytes(self.t.b)))
        c.mark('gpu:relocs')
        c.words.extend(self.relocs)

    def setup(self):
        """In: x0 the slot. Out: x27 the records' live copy, made on first use (0: no memory). Keeps
        x19-x26, x28."""
        c = self.c
        size = (len(self.t.b) + 4095) // 4096 * 4096
        c.mark('gpu:setup')
        regs = self.save([19, 20, 29, 30])
        c.mov_r(19, 0)
        c.mov(0, 0); c.mov(1, size); c.mov(2, 3); c.mov(3, 0x22); c.mov(4, (1 << 64) - 1); c.mov(5, 0)
        c.mov(8, 222)
        c.svc()                                            # mmap: fresh zero pages, anywhere
        c.mov(9, (1 << 64) - 4096)
        c.cmp(0, 9)
        c.branch('gpu:setup-fail', 'cond', HS)
        c.mov_r(27, 0)
        self.adr(9, 'gpu:template')
        c.mov(10, 0); c.mov(11, len(self.t.b))
        c.mark('gpu:setup-copy')
        c.cmp(10, 11)
        c.branch('gpu:setup-copied', 'cond', HS)
        c.emit(0xF8606800 | (10 << 16) | (9 << 5) | 12)    # ldr x12, [x9, x10]
        c.emit(0xF8206800 | (10 << 16) | (27 << 5) | 12)   # str x12, [x27, x10]
        c.immediate(10, 10, 8)
        c.branch('gpu:setup-copy')
        c.mark('gpu:setup-copied')
        self.adr(9, 'gpu:relocs')
        c.mov(14, TBASE)
        c.rrr(0xCB000000, 14, 27, 14)                      # x14 = where the copy is - TBASE
        c.mov(10, 0); c.mov(11, len(self.relocs))
        c.mark('gpu:setup-reloc')
        c.cmp(10, 11)
        c.branch('gpu:setup-done', 'cond', HS)
        c.emit(0xB8607800 | (10 << 16) | (9 << 5) | 12)    # ldr w12, [x9, x10, lsl #2]
        c.emit(0xF8606800 | (12 << 16) | (27 << 5) | 13)   # ldr x13, [x27, x12]
        c.rrr(0x8B000000, 13, 13, 14)
        c.emit(0xF8206800 | (12 << 16) | (27 << 5) | 13)   # str x13, [x27, x12]
        c.immediate(10, 10, 1)
        c.branch('gpu:setup-reloc')
        c.mark('gpu:setup-done')
        c.emit(0xF9000000 | (19 << 5) | 27)                # str x27, [x19]
        c.branch('gpu:setup-out')
        c.mark('gpu:setup-fail')
        c.mov(27, 0)
        c.mark('gpu:setup-out')
        self.restore(regs)
        c.emit(0xD65F03C0)

    def block(self, n):
        """gpu:block<k>: x17 = site k's block (0 when the host has no memory). Keeps every register
        but x16, x17 and x30."""
        c = self.c
        c.mark('gpu:block%d' % n)
        regs = self.save([q for q in range(31) if q != 17])
        self.ext('slot')
        c.emit(0xF940001B)                                 # ldr x27, [x0]
        have, none = 'gpu:block%d-have' % n, 'gpu:block%d-none' % n
        c.branch(have, 'nonzero', 27)
        c.bl('gpu:setup')
        c.mov(17, 0)
        c.branch(none, 'zero', 27)
        c.mark(have)
        self.li(17, self.k[n]['block'])
        c.mark(none)
        self.restore(regs)
        c.emit(0xD65F03C0)

    def ld(self, r, addr, w=8):
        self.li(17, addr)
        self.c.emit((0xF9400000 if w == 8 else 0xB9400000) | (17 << 5) | r)

    def st(self, r, addr, w=8):
        self.li(17, addr)
        self.c.emit((0xF9000000 if w == 8 else 0xB9000000) | (17 << 5) | r)

    def ldo(self, r, base, off, w=8):
        op = (0xF9400000 | ((off // 8) << 10)) if w == 8 else (0xB9400000 | ((off // 4) << 10))
        self.c.emit(op | (base << 5) | r)

    def sto(self, r, base, off, w=8):
        op = (0xF9000000 | ((off // 8) << 10)) if w == 8 else (0xB9000000 | ((off // 4) << 10))
        self.c.emit(op | (base << 5) | r)

    def step(self, n):
        """An app (library mode) hears of each step before it is taken (ext:gpu_step, x0 = n), so
        that a driver that crashes the app leaves word of where: 1 dlopen, 2 dlsym, 3 instance
        functions, 4 vkCreateInstance, 10 + k the k-th entry of INSTANCE_FNS. Keeps x19..x28."""
        if self.library:
            self.li(0, n)
            self.ext('step')

    def call(self, fn, *args):
        """Call a Vulkan entry with arguments: an int (constant or address), ('m', addr) a word in
        memory, ('m4', addr) a 32-bit word, ('r', reg) a callee-saved register, ('rm', reg, off)
        the word at reg+off."""
        self.step(3 if fn == 'create' else 10 + FN[fn])
        need = len(args) > 8
        if need:
            self.c.sp_sub(16)
            for q, a in enumerate(args[8:]):
                assert a == 0
                self.c.str_(31, 8 * q)                     # xzr
        for q, a in enumerate(args[:8]):
            if isinstance(a, int):
                self.li(q, a)
            elif a[0] == 'm':
                self.ld(q, a[1])
            elif a[0] == 'm4':
                self.ld(q, a[1], 4)
            elif a[0] == 'r':
                self.c.mov_r(q, a[1])
            elif a[0] == 'rm':
                self.ldo(q, a[1], a[2])
        self.ld(16, self.fns + 8 * FN[fn]) if fn != 'create' else self.ld(16, self.state['gipa'])
        self.c.emit(0xD63F0200)                            # blr x16
        if need:
            self.c.sp_add(16)

    def vk_ok(self, fail):
        self.c.emit(0x2A0003E0)                            # mov w0, w0 (VkResult is 32 bits)
        self.c.branch(fail, 'nonzero', 0)

    def save(self, regs):
        regs = list(regs) + ([31] if len(regs) % 2 else [])
        for a, b in zip(regs[0::2], regs[1::2]):
            self.c.emit(0xA9BF0000 | (b << 10) | (31 << 5) | a)          # stp a, b, [sp, #-16]!
        return regs

    def restore(self, regs):
        for a, b in reversed(list(zip(regs[0::2], regs[1::2]))):
            self.c.emit(0xA8C10000 | (b << 10) | (31 << 5) | a)          # ldp a, b, [sp], #16

    def init(self):
        c, s = self.c, self.state
        c.mark('gpu:init')
        regs = self.save([19, 20, 29, 30])
        self.ld(9, s['init'])
        c.branch('gpu:init-out', 'nonzero', 9)
        self.li(9, 2)
        self.st(9, s['init'])                              # failed, until every step worked
        self.step(1)
        self.li(0, self.vulkan_name)                       # no Vulkan on this system: the CPU
        self.li(1, 2)                                      # RTLD_NOW
        self.ext('dlopen')
        c.branch('gpu:init-out', 'zero', 0)
        self.st(0, s['gipa'])                              # (the library, for a moment)
        self.step(2)
        self.ld(0, s['gipa'])
        self.li(1, self.gipa_name)
        self.ext('dlsym')
        c.branch('gpu:init-out', 'zero', 0)
        self.st(0, s['gipa'])
        self.li(0, 0)
        self.li(1, self.create_name)
        self.call('create', 0, self.create_name)
        c.branch('gpu:init-out', 'zero', 0)
        c.mov_r(19, 0)
        self.step(4)
        c.mov_r(16, 19)                                    # vkCreateInstance
        self.li(0, self.ici); self.li(1, 0); self.li(2, s['inst'])
        c.emit(0xD63F0200)
        self.vk_ok('gpu:init-out')
        for name, at in zip(INSTANCE_FNS, self.fn_names):
            self.call('create', ('m', s['inst']), at)
            c.branch('gpu:init-out', 'zero', 0)
            self.st(0, self.fns + 8 * FN[name])
        self.li(9, 1)
        self.st(9, s['count'], 4)
        self.call('vkEnumeratePhysicalDevices', ('m', s['inst']), s['count'], s['pd'])
        c.emit(0x2A0003E0)
        c.branch('gpu:init-pd', 'zero', 0)
        c.cmp_i(0, 5)                                      # VK_INCOMPLETE: more devices than asked
        c.branch('gpu:init-out', 'cond', NE)
        c.mark('gpu:init-pd')
        self.ld(9, s['count'], 4)
        c.branch('gpu:init-out', 'zero', 9)
        self.call('vkGetPhysicalDeviceProperties', ('m', s['pd']), self.props)
        self.ld(9, self.props, 4)                          # apiVersion: 1.1 or later
        self.li(10, VK_1_1)
        c.cmp(9, 10)
        c.branch('gpu:init-out', 'cond', LO)
        self.call('vkGetPhysicalDeviceFeatures', ('m', s['pd']), self.feats_query)
        self.ld(9, self.feats_query + 40 * 4, 4)          # shaderInt64
        self.st(9, self.feats_on + 40 * 4, 4)
        self.st(9, s['int64'])
        self.li(9, 16)
        self.st(9, s['qcount'], 4)
        self.call('vkGetPhysicalDeviceQueueFamilyProperties', ('m', s['pd']), s['qcount'], self.qprops)
        self.li(19, 0)
        c.mark('gpu:init-q')
        self.ld(9, s['qcount'], 4)
        c.cmp(19, 9)
        c.branch('gpu:init-out', 'cond', HS)
        self.li(10, self.qprops)
        self.li(11, 24)
        c.emit(0x9B007C00 | (11 << 16) | (19 << 5) | 12)   # mul x12, x19, x11
        c.emit(0xB8606800 | (12 << 16) | (10 << 5) | 9)    # ldr w9, [x10, x12]
        c.emit(0x927F0000 | (9 << 5) | 9)                  # and x9, x9, #2 (a compute queue)
        c.branch('gpu:init-qfound', 'nonzero', 9)
        c.immediate(19, 19, 1)
        c.branch('gpu:init-q')
        c.mark('gpu:init-qfound')
        self.st(19, s['family'])
        self.st(19, self.qci + V.QueueCI.family.offset, 4)
        self.st(19, self.cpci + V.CmdPoolCI.family.offset, 4)
        self.call('vkCreateDevice', ('m', s['pd']), self.dci, 0, s['dev'])
        self.vk_ok('gpu:init-out')
        self.call('vkGetDeviceQueue', ('m', s['dev']), ('m', s['family']), 0, s['queue'])
        self.call('vkGetPhysicalDeviceMemoryProperties', ('m', s['pd']), self.memprops)
        self.call('vkCreateCommandPool', ('m', s['dev']), self.cpci, 0, s['pool'])
        self.vk_ok('gpu:init-out')
        self.ld(9, s['pool'])
        self.st(9, self.cbai + V.CmdAlloc.pool.offset)
        self.call('vkAllocateCommandBuffers', ('m', s['dev']), self.cbai, s['cmdbuf'])
        self.vk_ok('gpu:init-out')
        self.li(9, 1)
        self.st(9, s['init'])
        c.mark('gpu:init-out')
        if self.library:                                   # the app learns how the start went:
            self.ld(0, s['init'])                          # x0 = 1 ready, 2 no GPU; x1 = shaderInt64
            self.ld(1, s['int64'])
            self.ext('status')
        self.restore(regs)
        c.emit(0xD65F03C0)                                 # ret

    def buffer(self):
        """x0: size in bytes, x1: the slot (buffer, memory, pointer). Returns x0 = 0 when made."""
        c, s = self.c, self.state
        c.mark('gpu:buffer')
        regs = self.save([19, 20, 21, 22, 29, 30])
        c.mov_r(19, 0)
        c.mov_r(20, 1)
        self.st(19, self.bci + V.BufferCI.size.offset)
        self.call('vkCreateBuffer', ('m', s['dev']), self.bci, 0, ('r', 20))
        self.vk_ok('gpu:buffer-fail')
        self.call('vkGetBufferMemoryRequirements', ('m', s['dev']), ('rm', 20, 0), self.memreq)
        self.ld(22, self.memreq + V.MemReq.bits.offset, 4)
        self.li(21, 0)
        c.mark('gpu:buffer-type')
        self.ld(9, self.memprops, 4)                       # memoryTypeCount
        c.cmp(21, 9)
        c.branch('gpu:buffer-fail', 'cond', HS)
        c.emit(0x9AC02400 | (21 << 16) | (22 << 5) | 9)    # lsr x9, x22, x21
        c.emit(0x92400000 | (9 << 5) | 9)                  # and x9, x9, #1: a type this buffer allows?
        c.branch('gpu:buffer-next', 'zero', 9)
        self.li(10, self.memprops + 4)
        c.emit(0xD37DF000 | (21 << 5) | 12)                # lsl x12, x21, #3
        c.emit(0xB8606800 | (12 << 16) | (10 << 5) | 9)    # ldr w9, [x10, x12]: its property flags
        c.emit(0x121F0529)                                 # and w9, w9, #6: host visible + coherent
        c.cmp_i(9, 6)
        c.branch('gpu:buffer-found', 'cond', EQ)
        c.mark('gpu:buffer-next')
        c.immediate(21, 21, 1)
        c.branch('gpu:buffer-type')
        c.mark('gpu:buffer-found')
        self.st(21, self.alloc + V.AllocInfo.type.offset, 4)
        self.ld(9, self.memreq + V.MemReq.size.offset)
        self.st(9, self.alloc + V.AllocInfo.size.offset)
        c.immediate(21, 20, 8)
        self.call('vkAllocateMemory', ('m', s['dev']), self.alloc, 0, ('r', 21))
        self.vk_ok('gpu:buffer-fail')
        self.call('vkBindBufferMemory', ('m', s['dev']), ('rm', 20, 0), ('rm', 20, 8), 0)
        self.vk_ok('gpu:buffer-fail')
        c.immediate(21, 20, 16)
        self.call('vkMapMemory', ('m', s['dev']), ('rm', 20, 8), 0, WHOLE, 0, ('r', 21))
        self.vk_ok('gpu:buffer-fail')
        self.li(0, 0)
        c.branch('gpu:buffer-out')
        c.mark('gpu:buffer-fail')
        self.li(0, 1)
        c.mark('gpu:buffer-out')
        self.restore(regs)
        c.emit(0xD65F03C0)

    def copy(self, n, tag, src, count, slot, width, out):
        """int64 cells (their address at block offset src, `count` of them in that register) into the
        mapped buffer of slot, at the kernel's width; an item past 32 bits in a 32-bit kernel: the CPU."""
        c = self.c
        self.ldo(9, 19, src)
        self.ldo(10, 19, slot + 16)
        self.li(11, 0)
        loop, done = 'gpu:%d-%s-copy' % (n, tag), 'gpu:%d-%s-copied' % (n, tag)
        c.mark(loop)
        c.cmp(11, count)
        c.branch(done, 'cond', HS)
        c.emit(0xF8607800 | (11 << 16) | (9 << 5) | 12)        # ldr x12, [x9, x11, lsl #3]
        if width == 32:
            c.emit(0x93407C00 | (12 << 5) | 13)                # sxtw x13, w12
            c.cmp(13, 12)
            c.branch(out, 'cond', NE)
            c.emit(0xB8207800 | (11 << 16) | (10 << 5) | 12)   # str w12, [x10, x11, lsl #2]
        else:
            c.emit(0xF8207800 | (11 << 16) | (10 << 5) | 12)   # str x12, [x10, x11, lsl #3]
        c.immediate(11, 11, 1)
        c.branch(loop)
        c.mark(done)

    def site(self, n):
        c, s = self.c, self.state
        site, k = self.sites[n][0], self.k[n]
        b = k['block']
        out = 'gpu:%d-out' % n
        c.mark('gpu:site%d' % n)
        regs = self.save([r for r in range(31) if r not in (16, 17)])
        c.mov_r(19, 17)                                    # x19: the block (from gpu:block<k>), all through
        c.mov(27, b - TBASE)
        c.rrr(0xCB000000, 27, 19, 27)                      # x27: the records' live copy
        self.sto(31, 19, B_OK)                             # str xzr: CPU, unless everything below works
        rep = site.kind == 'repeat'
        if rep:                                            # x20: the list's items; x25: the steps
            self.ldo(20, 19, B_TLEN)
            self.ldo(25, 19, B_N)
            c.branch(out, 'zero', 25)
            self.li(9, MAX_REPEAT)
            c.cmp(25, 9)
            c.branch(out, 'cond', HI)
            c.branch(out, 'zero', 20)
        else:
            self.ldo(20, 19, B_N)                          # x20: n
        self.li(9, self.breakeven[n])                      # fewer items: the CPU is faster
        c.cmp(20, 9)
        c.branch(out, 'cond', LO)
        c.bl('gpu:init')                                   # (a run the CPU keeps never starts the GPU)
        self.ld(9, s['init'])
        c.cmp_i(9, 1)
        c.branch(out, 'cond', NE)
        if site.width == 64 or site.acc_width == 64:
            self.ld(9, s['int64'])
            c.branch(out, 'zero', 9)
        fits = lambda r: (c.emit(0x93407C00 | (r << 5) | 10), c.cmp(10, r), c.branch(out, 'cond', NE))
        listed = site.source[0] == 'list'
        if site.width == 32:                               # every value handed over must fit 32 bits
            if not listed and not rep:                     # (a list's items: checked while copied)
                self.ldo(9, 19, B_LO); fits(9)
                self.ldo(11, 19, B_STEP); fits(11)
                c.immediate(12, 20, 1, subtract=True)
                c.emit(0x9B007C00 | (11 << 16) | (12 << 5) | 12)   # mul x12, x12, x11 (|step*(n-1)| < 2^60)
                c.rrr(0x8B000000, 9, 9, 12)                        # last = lo + (n-1)*step
                fits(9)
            for q in range(len(site.caps)):
                self.ldo(9, 19, B_CAPS + 8 * q); fits(9)
        # the pipeline, made on first use
        self.ldo(9, 19, S_PIPE)
        ready = 'gpu:%d-ready' % n
        c.branch(ready, 'nonzero', 9)
        dev = ('m', s['dev'])
        self.call('vkCreateShaderModule', dev, k['shader'], 0, b + S_MODULE)
        self.vk_ok(out)
        self.call('vkCreateDescriptorSetLayout', dev, k['slci'], 0, b + S_SETLAYOUT)
        self.vk_ok(out)
        self.call('vkCreatePipelineLayout', dev, k['plci'], 0, b + S_PLAYOUT)
        self.vk_ok(out)
        self.ldo(9, 19, S_MODULE); self.st(9, k['cci'] + self.cci_module)
        self.ldo(9, 19, S_PLAYOUT); self.st(9, k['cci'] + self.cci_layout)
        self.call('vkCreateDescriptorPool', dev, k['poolci'], 0, b + S_POOL)
        self.vk_ok(out)
        self.ldo(9, 19, S_POOL); self.st(9, k['sai'] + V.SetAlloc.pool.offset)
        self.call('vkAllocateDescriptorSets', dev, k['sai'], b + S_DSET)
        self.vk_ok(out)
        if rep:
            self.call('vkAllocateDescriptorSets', dev, k['sai'], b + S_DSET2)
            self.vk_ok(out)
        self.call('vkCreateComputePipelines', dev, 0, 1, k['cci'], 0, b + S_PIPE)
        self.vk_ok(out)
        c.mark(ready)
        # the last run's buffers go now (a map's results were read by the loop after the last run)
        for q in range(k['nb']):
            skip = 'gpu:%d-free%d' % (n, q)
            self.ldo(9, 19, S_BUFS + 24 * q)
            c.branch(skip, 'zero', 9)
            self.call('vkDestroyBuffer', dev, ('rm', 19, S_BUFS + 24 * q), 0)
            self.call('vkFreeMemory', dev, ('rm', 19, S_BUFS + 24 * q + 8), 0)
            self.sto(31, 19, S_BUFS + 24 * q)
            c.mark(skip)
        # groups: one item per invocation for a map, about 32 per invocation for a fold
        per, cap = (6, 4096) if site.kind != 'fold' else (11, 1024)
        c.immediate(21, 20, (1 << per) - 1)
        c.emit(0xD340FC00 | (per << 16) | (21 << 5) | 21)  # lsr x21, x21, #per
        self.li(9, cap)
        c.cmp(21, 9)
        c.csel(21, 9, 21, HI)                              # x21: groups
        c.emit(0xD37AE400 | (21 << 5) | 22)                # lsl x22, x21, #6: invocations
        AW = (site.acc_width if site.kind == 'fold' else site.width) // 8
        if site.kind == 'map' and site.keep is not None:
            AW *= 2                                        # a filter: (value, kept) per item
        self.li(0, CTL_BYTES); self.li(1, b + S_BUFS)
        c.bl('gpu:buffer'); c.branch(out, 'nonzero', 0)
        if listed:                                         # the items, at the kernel's width
            self.li(9, site.width // 8)
            c.emit(0x9B007C00 | (9 << 16) | (20 << 5) | 0)     # x0 = n * width
        else:
            self.li(0, 16)
        self.li(1, b + S_BUFS + 24)
        c.bl('gpu:buffer'); c.branch(out, 'nonzero', 0)
        if listed:
            self.copy(n, 'in', B_LO, 20, S_BUFS + 24, site.width, out)
        self.li(9, AW)
        c.emit(0x9B007C00 | (9 << 16) | ((22 if site.kind == 'fold' else 20) << 5) | 0)   # x0 = items * AW
        self.li(1, b + S_BUFS + 48)
        c.bl('gpu:buffer'); c.branch(out, 'nonzero', 0)
        for t in range(len(site.tables)):                  # captured lists, at least one item long
            self.ldo(23, 19, B_TLEN + 8 * t)
            c.cmp_i(23, 1)
            self.li(9, 1)
            c.csel(9, 9, 23, LO)                           # max(1, length)
            self.li(10, site.width // 8)
            c.emit(0x9B007C00 | (10 << 16) | (9 << 5) | 0)  # x0 = items * width
            self.li(1, b + S_BUFS + 24 * (3 + t))
            c.bl('gpu:buffer'); c.branch(out, 'nonzero', 0)
            self.copy(n, 't%d' % t, B_TAB + 8 * t, 23, S_BUFS + 24 * (3 + t), site.width, out)
        # control words
        self.ldo(9, 19, S_BUFS + 16)                       # mapped control buffer
        if rep:                                            # the step's items: 0..len-1
            self.sto(31, 9, 0)
            self.li(10, 1); self.sto(10, 9, 8)
        else:
            self.ldo(10, 19, B_LO); self.sto(10, 9, 0)
            self.ldo(10, 19, B_STEP); self.sto(10, 9, 8)
        self.sto(20, 9, 16, 4)
        self.sto(31, 9, 20, 4)                             # fail = 0
        self.sto(22, 9, 24, 4)
        for q in range(len(site.caps)):
            self.ldo(10, 19, B_CAPS + 8 * q); self.sto(10, 9, 32 + 8 * q)
        for t in range(len(site.tables)):
            self.ldo(10, 19, B_TLEN + 8 * t); self.sto(10, 9, 32 + 8 * kernel.MAX_CAPS + 8 * t)
        for q in range(k['nb']):
            self.ldo(10, 19, S_BUFS + 24 * q); self.st(10, k['info'] + 24 * q)
            self.ldo(10, 19, S_DSET); self.st(10, k['writes'] + 64 * q + V.Write.set.offset)
        self.call('vkUpdateDescriptorSets', dev, k['nb'], k['writes'], 0, 0)
        if rep:
            for q in range(k['nb']):
                src = {2: 3, 3: 2}.get(q, q)
                self.ldo(10, 19, S_BUFS + 24 * src); self.st(10, k['info2'] + 24 * q)
                self.ldo(10, 19, S_DSET2); self.st(10, k['writes2'] + 64 * q + V.Write.set.offset)
            self.call('vkUpdateDescriptorSets', dev, k['nb'], k['writes2'], 0, 0)
        cb = ('m', s['cmdbuf'])
        self.call('vkBeginCommandBuffer', cb, self.begin)
        self.vk_ok(out)
        self.call('vkCmdBindPipeline', cb, 1, ('rm', 19, S_PIPE))
        if rep:                                            # x24 runs, the sets alternating
            loop, odd, go, done = ('gpu:%d-%s' % (n, w) for w in ('run', 'odd', 'go', 'ran'))
            self.li(24, 0)
            c.mark(loop)
            c.cmp(24, 25)
            c.branch(done, 'cond', HS)
            skip = 'gpu:%d-first' % n
            c.branch(skip, 'zero', 24)
            self.call('vkCmdPipelineBarrier', cb, 0x800, 0x800, 0, 1, self.step_barrier, 0, 0, 0, 0)
            c.mark(skip)
            c.emit(0x92400000 | (24 << 5) | 9)             # and x9, x24, #1
            self.li(26, b + S_DSET)
            c.branch(go, 'zero', 9)
            self.li(26, b + S_DSET2)
            c.mark(go)
            self.call('vkCmdBindDescriptorSets', cb, 1, ('rm', 19, S_PLAYOUT), 0, 1, ('r', 26), 0, 0)
            self.call('vkCmdDispatch', cb, ('r', 21), 1, 1)
            c.immediate(24, 24, 1)
            c.branch(loop)
            c.mark(done)
        else:
            self.call('vkCmdBindDescriptorSets', cb, 1, ('rm', 19, S_PLAYOUT), 0, 1, b + S_DSET, 0, 0)
            self.call('vkCmdDispatch', cb, ('r', 21), 1, 1)
        self.call('vkCmdPipelineBarrier', cb, 0x800, 0x4000, 0, 1, self.barrier, 0, 0, 0, 0)
        self.call('vkEndCommandBuffer', cb)
        self.vk_ok(out)
        self.call('vkQueueSubmit', ('m', s['queue']), 1, self.submit, 0)
        self.vk_ok(out)
        self.call('vkQueueWaitIdle', ('m', s['queue']))
        self.vk_ok(out)
        self.ldo(9, 19, S_BUFS + 16)
        self.ldo(10, 9, 20, 4)                             # the fail word, before any result
        c.branch(out, 'nonzero', 10)
        self.ldo(9, 19, S_BUFS + 64)                       # mapped results
        if rep:                                            # an even number of runs ends in the list's buffer
            c.emit(0x92400000 | (25 << 5) | 10)            # and x10, x25, #1
            last = 'gpu:%d-last' % n
            c.branch(last, 'nonzero', 10)
            self.ldo(9, 19, S_BUFS + 72 + 16)
            c.mark(last)
            self.sto(9, 19, B_VAL)
        elif site.kind == 'map':
            self.sto(9, 19, B_VAL)
        else:
            op = site.fold_op
            self.li(10, kernel.identity(op, 8 * AW) & ((1 << 64) - 1))
            self.li(11, 0)
            loop, done = 'gpu:%d-sum' % n, 'gpu:%d-summed' % n
            c.mark(loop)
            c.cmp(11, 22)
            c.branch(done, 'cond', HS)
            if AW == 8:
                c.emit(0xF8607800 | (11 << 16) | (9 << 5) | 12)    # ldr x12, [x9, x11, lsl #3]
            else:
                c.emit(0xB8A07800 | (11 << 16) | (9 << 5) | 12)    # ldrsw x12, [x9, x11, lsl #2]
            if op == 'ADD':
                c.rrr(0xAB000000, 10, 10, 12)              # adds: beyond int64 -> the CPU decides
                c.branch(out, 'cond', VS)
            elif op in ('MAX', 'MIN'):
                c.cmp(10, 12)
                c.csel(10, 12, 10, LT if op == 'MAX' else GT)   # the larger (smaller) so far
            else:
                c.rrr({'BXOR': 0xCA000000, 'BOR': 0xAA000000, 'BAND': 0x8A000000}[op], 10, 10, 12)
            c.immediate(11, 11, 1)
            c.branch(loop)
            c.mark(done)
            self.sto(10, 19, B_VAL)
        self.li(9, 1)
        self.sto(9, 19, B_OK)
        if self.library:                                   # an app counts the GPU's answers
            self.ext('answered')
        if self.trace:                                     # tests: say that the GPU answered
            self.li(0, 2); self.li(1, self.mark); self.li(2, 1); self.li(8, 64); c.svc()
        c.mark(out)
        self.restore(regs)
        c.emit(0xD65F03C0)
