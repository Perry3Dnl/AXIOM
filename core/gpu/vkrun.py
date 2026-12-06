"""Test host: runs AXIOM's GPU kernels on a real Vulkan driver, for evidence only.

This file is NOT part of AXIOM's runtime and no AXIOM program uses it. It's a checker. It drives
libvulkan through Python's ctypes so the SPIR-V that core/gpu/kernel.py writes can be run on any
Vulkan driver, including Mesa's software one (lavapipe), which needs no GPU and no phone.
Every result is compared with exact arithmetic (test_gpu.py) and with the C engine.

The calls and the order of the calls are the ones the direct machine-code host makes (README.md,
"Host contract"): one instance, device and queue; per kernel a shader module, a layout of three
storage buffers (control, input, output) and a pipeline; per run, fill the control words, dispatch,
then read the fail word before anything else.
"""
import ctypes as C
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kernel  # noqa: E402

P, U32, U64, I32 = C.c_void_p, C.c_uint32, C.c_uint64, C.c_int32
H = U64                                       # non-dispatchable handle


def S(name, fields):
    return type(name, (C.Structure,), {'_fields_': fields})


AppInfo = S('AppInfo', [('sType', U32), ('pNext', P), ('name', C.c_char_p), ('ver', U32), ('engine', C.c_char_p),
                        ('ever', U32), ('api', U32)])
InstanceCI = S('InstanceCI', [('sType', U32), ('pNext', P), ('flags', U32), ('app', C.POINTER(AppInfo)),
                              ('nl', U32), ('l', P), ('ne', U32), ('e', P)])
QueueCI = S('QueueCI', [('sType', U32), ('pNext', P), ('flags', U32), ('family', U32), ('count', U32),
                        ('prio', C.POINTER(C.c_float))])
DeviceCI = S('DeviceCI', [('sType', U32), ('pNext', P), ('flags', U32), ('nq', U32), ('q', C.POINTER(QueueCI)),
                          ('nl', U32), ('l', P), ('ne', U32), ('e', P), ('features', P)])
QueueProps = S('QueueProps', [('flags', U32), ('count', U32), ('ts', U32), ('g', U32 * 3)])
MemType = S('MemType', [('flags', U32), ('heap', U32)])
MemHeap = S('MemHeap', [('size', U64), ('flags', U32)])
MemProps = S('MemProps', [('nt', U32), ('t', MemType * 32), ('nh', U32), ('h', MemHeap * 16)])
BufferCI = S('BufferCI', [('sType', U32), ('pNext', P), ('flags', U32), ('size', U64), ('usage', U32),
                          ('share', U32), ('nf', U32), ('f', P)])
MemReq = S('MemReq', [('size', U64), ('align', U64), ('bits', U32)])
AllocInfo = S('AllocInfo', [('sType', U32), ('pNext', P), ('size', U64), ('type', U32)])
ShaderCI = S('ShaderCI', [('sType', U32), ('pNext', P), ('flags', U32), ('size', C.c_size_t), ('code', P)])
Binding = S('Binding', [('binding', U32), ('type', U32), ('count', U32), ('stages', U32), ('samplers', P)])
SetLayoutCI = S('SetLayoutCI', [('sType', U32), ('pNext', P), ('flags', U32), ('n', U32), ('b', C.POINTER(Binding))])
PipeLayoutCI = S('PipeLayoutCI', [('sType', U32), ('pNext', P), ('flags', U32), ('ns', U32), ('s', C.POINTER(H)),
                                  ('np', U32), ('p', P)])
StageCI = S('StageCI', [('sType', U32), ('pNext', P), ('flags', U32), ('stage', U32), ('module', H),
                        ('name', C.c_char_p), ('spec', P)])
ComputeCI = S('ComputeCI', [('sType', U32), ('pNext', P), ('flags', U32), ('stage', StageCI), ('layout', H),
                            ('base', H), ('bi', I32)])
PoolSize = S('PoolSize', [('type', U32), ('count', U32)])
PoolCI = S('PoolCI', [('sType', U32), ('pNext', P), ('flags', U32), ('max', U32), ('n', U32), ('s', C.POINTER(PoolSize))])
SetAlloc = S('SetAlloc', [('sType', U32), ('pNext', P), ('pool', H), ('n', U32), ('layouts', C.POINTER(H))])
BufInfo = S('BufInfo', [('buf', H), ('off', U64), ('range', U64)])
Write = S('Write', [('sType', U32), ('pNext', P), ('set', H), ('binding', U32), ('elem', U32), ('count', U32),
                    ('type', U32), ('img', P), ('buf', C.POINTER(BufInfo)), ('view', P)])
CmdPoolCI = S('CmdPoolCI', [('sType', U32), ('pNext', P), ('flags', U32), ('family', U32)])
CmdAlloc = S('CmdAlloc', [('sType', U32), ('pNext', P), ('pool', H), ('level', U32), ('n', U32)])
Begin = S('Begin', [('sType', U32), ('pNext', P), ('flags', U32), ('inh', P)])
Barrier = S('Barrier', [('sType', U32), ('pNext', P), ('src', U32), ('dst', U32)])
Submit = S('Submit', [('sType', U32), ('pNext', P), ('nw', U32), ('w', P), ('ws', P), ('nc', U32), ('c', C.POINTER(P)),
                      ('ns', U32), ('s', P)])

STORAGE_BUFFER, COMPUTE_STAGE = 7, 0x20
HOST_VISIBLE, HOST_COHERENT = 2, 4


class VkError(Exception):
    pass


class GPU:
    """One Vulkan device, kept for every kernel run."""
    def __init__(self, want_int64=True):
        vk = self.vk = C.CDLL('libvulkan.so.1')
        self.check = lambda r, what: None if r == 0 else (_ for _ in ()).throw(VkError('%s: VkResult %d' % (what, r)))
        app = AppInfo(0, None, b'axiom-gpu-check', 1, b'AXIOM', 1, (1 << 22) | (1 << 12))   # Vulkan 1.1
        inst = P()
        self.check(vk.vkCreateInstance(C.byref(InstanceCI(1, None, 0, C.pointer(app), 0, None, 0, None)), None,
                                       C.byref(inst)), 'vkCreateInstance')
        self.inst = inst
        n = U32()
        vk.vkEnumeratePhysicalDevices(inst, C.byref(n), None)
        if not n.value:
            raise VkError('no Vulkan device')
        devs = (P * n.value)()
        vk.vkEnumeratePhysicalDevices(inst, C.byref(n), devs)
        pd = self.pd = P(devs[0])
        feats = (U32 * 55)()
        vk.vkGetPhysicalDeviceFeatures(pd, feats)
        self.int64 = bool(feats[40]) and want_int64
        props = (C.c_ubyte * 1024)()
        vk.vkGetPhysicalDeviceProperties(pd, props)
        self.name = bytes(props[20:276]).split(b'\0')[0].decode()
        vk.vkGetPhysicalDeviceQueueFamilyProperties(pd, C.byref(n), None)
        qp = (QueueProps * n.value)()
        vk.vkGetPhysicalDeviceQueueFamilyProperties(pd, C.byref(n), qp)
        self.family = next(i for i in range(n.value) if qp[i].flags & 2)
        prio = C.c_float(1.0)
        qci = QueueCI(2, None, 0, self.family, 1, C.pointer(prio))
        on = (U32 * 55)()
        on[40] = 1 if self.int64 else 0
        dev = P()
        self.check(vk.vkCreateDevice(pd, C.byref(DeviceCI(3, None, 0, 1, C.pointer(qci), 0, None, 0, None,
                                                          C.cast(on, P))), None, C.byref(dev)), 'vkCreateDevice')
        self.dev = dev
        q = P()
        vk.vkGetDeviceQueue(dev, self.family, 0, C.byref(q))
        self.queue = q
        self.mem = MemProps()
        vk.vkGetPhysicalDeviceMemoryProperties(pd, C.byref(self.mem))
        cp = H()
        self.check(vk.vkCreateCommandPool(dev, C.byref(CmdPoolCI(39, None, 2, self.family)), None, C.byref(cp)), 'pool')
        self.cmdpool = cp
        self.pipes = {}

    # ---- buffers ----
    def buffer(self, size):
        vk, dev = self.vk, self.dev
        size = max(16, (size + 15) // 16 * 16)
        b = H()
        self.check(vk.vkCreateBuffer(dev, C.byref(BufferCI(12, None, 0, size, 0x20, 0, 0, None)), None, C.byref(b)), 'buffer')
        req = MemReq()
        vk.vkGetBufferMemoryRequirements(dev, b, C.byref(req))
        want = HOST_VISIBLE | HOST_COHERENT
        t = next(i for i in range(self.mem.nt) if req.bits >> i & 1 and self.mem.t[i].flags & want == want)
        m = H()
        self.check(vk.vkAllocateMemory(dev, C.byref(AllocInfo(5, None, req.size, t)), None, C.byref(m)), 'alloc')
        vk.vkBindBufferMemory(dev, b, m, U64(0))
        ptr = P()
        vk.vkMapMemory(dev, m, U64(0), U64(size), 0, C.byref(ptr))
        return b, m, ptr, size

    def free(self, buf):
        b, m, _, _ = buf
        self.vk.vkUnmapMemory(self.dev, m)
        self.vk.vkDestroyBuffer(self.dev, b, None)
        self.vk.vkFreeMemory(self.dev, m, None)

    # ---- pipelines ----
    def pipeline(self, spv, nb=3):
        if spv in self.pipes:
            return self.pipes[spv]
        vk, dev = self.vk, self.dev
        code = C.create_string_buffer(spv, len(spv))
        mod = H()
        self.check(vk.vkCreateShaderModule(dev, C.byref(ShaderCI(16, None, 0, len(spv), C.cast(code, P))), None,
                                           C.byref(mod)), 'shader module')
        binds = (Binding * nb)(*[Binding(i, STORAGE_BUFFER, 1, COMPUTE_STAGE, None) for i in range(nb)])
        sl = H()
        self.check(vk.vkCreateDescriptorSetLayout(dev, C.byref(SetLayoutCI(32, None, 0, nb, binds)), None, C.byref(sl)), 'set layout')
        pl = H()
        self.check(vk.vkCreatePipelineLayout(dev, C.byref(PipeLayoutCI(30, None, 0, 1, C.pointer(sl), 0, None)), None,
                                             C.byref(pl)), 'pipeline layout')
        stage = StageCI(18, None, 0, COMPUTE_STAGE, mod, b'main', None)
        pipe = H()
        self.check(vk.vkCreateComputePipelines(dev, H(0), 1, C.byref(ComputeCI(29, None, 0, stage, pl, 0, -1)), None,
                                               C.byref(pipe)), 'compute pipeline')
        ps = PoolSize(STORAGE_BUFFER, 2 * nb)
        pool = H()
        self.check(vk.vkCreateDescriptorPool(dev, C.byref(PoolCI(33, None, 1, 2, 1, C.pointer(ps))), None, C.byref(pool)), 'descriptor pool')
        sets = []
        for _ in range(2):              # two: a repeated step swaps its list and its output each time
            ds = H()
            self.check(vk.vkAllocateDescriptorSets(dev, C.byref(SetAlloc(34, None, pool, 1, C.pointer(sl))), C.byref(ds)), 'descriptor set')
            sets.append(ds)
        self.pipes[spv] = (pipe, pl, sets)
        return self.pipes[spv]

    def dispatch(self, spv, ctl, inp, out, groups, tabs=(), repeat=0):
        """One run of the kernel; with repeat = k: k runs, each reading (table 0) what the last one
        wrote, the two buffers swapping roles through two descriptor sets."""
        vk, dev = self.vk, self.dev
        bufs = (ctl, inp, out) + tuple(tabs)
        nb = len(bufs)
        pipe, pl, sets = self.pipeline(spv, nb)
        keep = []
        orders = [bufs] + ([(ctl, inp, tabs[0], out) + tuple(tabs[1:])] if repeat else [])   # set 1: swapped
        for q, order in enumerate(orders):
            infos = [BufInfo(b[0], 0, b[3]) for b in order]
            writes = (Write * nb)(*[Write(35, None, sets[q], i, 0, 1, STORAGE_BUFFER, None, C.pointer(infos[i]), None)
                                    for i in range(nb)])
            vk.vkUpdateDescriptorSets(dev, nb, writes, 0, None)
            keep.append((infos, writes))
        cb = P()
        self.check(vk.vkAllocateCommandBuffers(dev, C.byref(CmdAlloc(40, None, self.cmdpool, 0, 1)), C.byref(cb)), 'cmdbuf')
        vk.vkBeginCommandBuffer(cb, C.byref(Begin(42, None, 1, None)))
        vk.vkCmdBindPipeline(cb, 1, pipe)
        step = Barrier(46, None, 0x40, 0x20)           # shader write -> the next run's shader read
        for q in range(max(1, repeat)):
            if q:
                vk.vkCmdPipelineBarrier(cb, 0x800, 0x800, 0, 1, C.byref(step), 0, None, 0, None)
            dsv = H(sets[q % 2].value)
            vk.vkCmdBindDescriptorSets(cb, 1, pl, 0, 1, C.byref(dsv), 0, None)
            vk.vkCmdDispatch(cb, groups, 1, 1)
        bar = Barrier(46, None, 0x40, 0x2000)          # shader write -> host read
        vk.vkCmdPipelineBarrier(cb, 0x800, 0x4000, 0, 1, C.byref(bar), 0, None, 0, None)
        vk.vkEndCommandBuffer(cb)
        cbs = (P * 1)(cb)
        self.check(vk.vkQueueSubmit(self.queue, 1, C.byref(Submit(4, None, 0, None, None, 1, cbs, 0, None)), H(0)), 'submit')
        self.check(vk.vkQueueWaitIdle(self.queue), 'wait')
        vk.vkFreeCommandBuffers(dev, self.cmdpool, 1, cbs)

    # ---- a repeated step ----
    def repeat(self, site, caps, ps, k):
        """site.step run k times on ps on the GPU. ('gpu', list) or ('cpu', why)."""
        W = site.width
        lo_w, hi_w = kernel.lim(W)
        ok = lambda v: lo_w <= v <= hi_w
        n = len(ps)
        if k < 1 or n == 0:
            return 'cpu', 'nothing to repeat'
        if not all(ok(c) for c in caps) or not all(ok(v) for v in ps):
            return 'cpu', 'a value does not fit %d bits' % W
        L = kernel.LOCAL
        groups = min((n + L - 1) // L, 4096)
        words = [0] * kernel.CTL_WORDS
        words[2], words[4], words[6] = 1, n, groups * L
        for q, v in enumerate(caps):
            words[8 + 2 * q], words[9 + 2 * q] = v & 0xffffffff, (v >> 32) & 0xffffffff
        words[8 + 2 * kernel.MAX_CAPS] = n
        fmt = {32: 'i', 64: 'q'}[W]
        ctl = self.buffer(4 * len(words))
        C.memmove(ctl[2], struct.pack('<%dI' % len(words), *words), 4 * len(words))
        inp, a, b = self.buffer(16), self.buffer(W // 8 * n), self.buffer(W // 8 * n)
        C.memmove(a[2], struct.pack('<%d%s' % (n, fmt), *ps), W // 8 * n)
        try:
            self.dispatch(site.spirv_cache, ctl, inp, b, groups, [a], repeat=k)
            if struct.unpack('<I', C.string_at(ctl[2].value + 20, 4))[0]:
                return 'cpu', 'an item failed a check on the GPU'
            last = b if k % 2 else a
            return 'gpu', list(struct.unpack('<%d%s' % (n, fmt), C.string_at(last[2], W // 8 * n)))
        finally:
            for x in (ctl, inp, a, b):
                self.free(x)

    # ---- one site ----
    def run(self, site, spv, caps, lo=None, step=None, count=None, items=None, tables=()):
        """Run a site. Returns ('gpu', values) or ('cpu', why): the caller then computes it exactly on
        the CPU. values: the list (map) or the combined fold of the items, without s0."""
        W = site.width
        lo_w, hi_w = kernel.lim(W)
        ok = lambda v: isinstance(v, int) and lo_w <= v <= hi_w
        if not all(ok(c) for c in caps):
            return 'cpu', 'a captured value does not fit %d bits' % W
        if not all(ok(v) for t in tables for v in t):
            return 'cpu', 'an item of a captured list does not fit %d bits' % W
        if items is not None:
            count = len(items)
            if not all(ok(v) for v in items):
                return 'cpu', 'an item does not fit %d bits' % W
        elif count and not (ok(lo) and ok(lo + (count - 1) * step) and ok(step)):
            return 'cpu', 'the range does not fit %d bits' % W
        if count == 0:
            return 'gpu', ([] if site.kind == 'map' else kernel.FOLD_OPS[site.fold_op])   # MAX/MIN: None
        L = kernel.LOCAL
        if site.kind == 'map':
            groups = min((count + L - 1) // L, 4096)
        else:
            groups = min((count + L * 32 - 1) // (L * 32), 1024)
        inv = groups * L
        words = [0] * kernel.CTL_WORDS
        for k, v in ((0, lo or 0), (2, step or 0)):
            words[k], words[k + 1] = v & 0xffffffff, (v >> 32) & 0xffffffff
        words[4], words[5], words[6] = count, 0, inv
        for k, v in enumerate(caps):
            words[8 + 2 * k], words[9 + 2 * k] = v & 0xffffffff, (v >> 32) & 0xffffffff
        for t, tab in enumerate(tables):
            words[8 + 2 * kernel.MAX_CAPS + 2 * t] = len(tab)
        ctl = self.buffer(4 * len(words))
        C.memmove(ctl[2], struct.pack('<%dI' % len(words), *words), 4 * len(words))
        fmt = {32: 'i', 64: 'q'}
        inp = self.buffer((W // 8) * count if items is not None else 16)
        if items is not None:
            C.memmove(inp[2], struct.pack('<%d%s' % (count, fmt[W]), *items), (W // 8) * count)
        AW = site.acc_width if site.kind == 'fold' else W
        nout = (count * (2 if site.keep is not None else 1)) if site.kind == 'map' else inv
        out = self.buffer((AW // 8) * nout)
        tabs = []
        for tab in tables:                              # at least one item: index 0 is always readable
            tb = self.buffer((W // 8) * max(1, len(tab)))
            C.memmove(tb[2], struct.pack('<%d%s' % (len(tab), fmt[W]), *tab), (W // 8) * len(tab))
            tabs.append(tb)
        try:
            self.dispatch(site.spirv_cache, ctl, inp, out, groups, tabs)
            fail = struct.unpack("<I", C.string_at(ctl[2].value + 20, 4))[0]
            if fail:
                return 'cpu', 'an item failed a check on the GPU'
            vals = list(struct.unpack('<%d%s' % (nout, fmt[AW]), C.string_at(out[2], (AW // 8) * nout)))
        finally:
            for b in [ctl, inp, out] + tabs:
                self.free(b)
        if site.kind == 'map' and site.keep is not None:      # the kept values, in order
            return 'gpu', [vals[2 * q] for q in range(count) if vals[2 * q + 1]]
        if site.kind == 'map':
            return 'gpu', vals
        return 'gpu', combine(site.fold_op, vals)


def combine(op, vals):
    """Partial results combined exactly (Python integers have no width). An invocation with no items
    holds the identity, which MAX/MIN never pick over a real item."""
    acc = kernel.FOLD_OPS[op]
    for v in vals:
        acc = v if acc is None else kernel.combine_exact(op, acc, v)
    return acc
