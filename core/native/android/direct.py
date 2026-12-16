"""Direct Android ARM64 backend. Python bootstrap emits ELF/instructions, never C or Java.
With --engine, the app is compiled by AXIOM's own compiler (axc --app) and native engine
(core/native/arm64/bytecode_native.py, library mode): the same bytecode, facts, memory and failures as
every AXIOM target; the app calls (native_*, device_*) are the registry's APP opcode, linked to the
platform code here. Without it, the older scalar profile (ScalarCompiler: a restricted scalar AXIOM AST).
Unsupported syntax/types fail; no fallback to the interpreter.
"""
from pathlib import Path
import struct,sys,argparse
import device
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"compiler"))
from axc_parse import Parser
from axc_registry import APP_CALLS

PAGE=16384
TEXT=PAGE
DATA=PAGE*8
STATE=DATA+4096
FRAME=DATA+8192          # three of AXIOM's own W x H RGBA frames (zero-initialised, not in the file)
W,H=160,128              # logical frame size; --frame WxH changes it (W a multiple of 4)
FRAME_BYTES=W*H*4
def set_frame(w,h):
    global W,H,FRAME_BYTES
    require(w%4==0 and 4<=w<=1024 and 4<=h<=1024,"frame: width a multiple of 4, both 4..1024")
    W,H,FRAME_BYTES=w,h,w*h*4
FRAMES=3
TOUCH_EVENTS=False
FPS_CAP=0
BUFFER_WORDS=0
MAX_BUFFER_WORDS=196608
OPTIMIZE=True  # generic scalar codegen; False retains the reference lowering
# Shared between the render thread and the main thread (offsets from "state"):
READY=512                # frame index | 4 when it is new; swapped atomically by both threads
WRITE=520                # frame the render thread draws into (render thread only)
SHOWN=528                # frame the main thread shows (main thread only)
HEAD,TAIL,RING=536,544,552   # main publishes HEAD, worker publishes TAIL
# Ordered platform events: 32 entries {kind,a,b}, ending before this metadata.
CAP=32
NORMAL_LIMIT=CAP-8        # room for cancel, background teardown and foreground restoration
POSTS,SECOND=1320,1328
POINTER,GESTURES,MOVED,SEEN=1336,1344,1352,1360
ACTIVE,LOST=1368,1376
GEN=1384                 # retained across activity creation
ENGINE,LOCK=1392,1400
GPU_SLOT=1408
EVENT_WAKE=1416          # futex sequence prevents lost wakeups while paused
KEYS={4:1,66:2,111:3,21:4,22:5,19:6,20:7,61:8,67:9,112:10,62:11}
OPTIONAL_ARITY=device.ax.UI_OPTIONAL_ARITY
STACK=1024*1024; GUARD=65536
def ldaxr(c,t,n): c.emit(0xc85ffc00|(n<<5)|t)
def stlxr(c,s,t,n): c.emit(0xc800fc00|(s<<16)|(n<<5)|t)
def ldar(c,t,n): c.emit(0xc8dffc00|(n<<5)|t)
def stlr(c,t,n): c.emit(0xc89ffc00|(n<<5)|t)
def swap(c,addr,new,old):
    """old = *addr; *addr = new, atomically (acquire/release exclusive pair). Uses x15."""
    again=c.unique(); c.mark(again); ldaxr(c,old,addr); stlxr(c,15,new,addr); c.branch(again,"nonzero",15)
IMPORTS=["ALooper_forThread","AChoreographer_getInstance","AChoreographer_postFrameCallback",
 "ANativeWindow_getWidth","ANativeWindow_getHeight",
 "ANativeActivity_finish","ANativeActivity_setWindowFlags",
 "ANativeWindow_acquire","ANativeWindow_release","ANativeWindow_setBuffersGeometry",
 "ANativeWindow_lock","ANativeWindow_unlockAndPost",
 "AInputQueue_attachLooper","AInputQueue_detachLooper","AInputQueue_getEvent",
 "AInputQueue_preDispatchEvent","AInputQueue_finishEvent","AInputEvent_getType",
 "AMotionEvent_getAction","AMotionEvent_getX","AMotionEvent_getY",
 "AKeyEvent_getAction","AKeyEvent_getKeyCode","AKeyEvent_getRepeatCount","AKeyEvent_getMetaState","AKeyEvent_getFlags","__android_log_write"]+device.IMPORTS+["dlopen","dlsym"]
def require(ok,msg):
    if not ok: raise ValueError(msg)
def align(v,n=16): return (v+n-1)//n*n
def check_event_contracts(checked):
    """The shared checker admits platform-supplied arguments, not a second type system."""
    # Keep main in the compiler's first function slot before checking host-called entries.
    # Android library discovery reserves that slot for main.
    checked.spec("main",[],0)
    for name in ("ui_lifecycle","ui_key"):
        d=checked.defs.get(name)
        if d is not None:
            checked.spec(name,("I",)*OPTIONAL_ARITY[name],d.pos)
class A64:
    def __init__(self): self.words=[]; self.labels={}; self.fix=[]; self.serial=0; self.faults=[]; self.context=""
    def emit(self,w): self.words.append(w)
    def mark(self,n): require(n not in self.labels,"duplicate label "+n); self.labels[n]=TEXT+4*len(self.words)
    def unique(self): self.serial+=1; return "L"+str(self.serial)
    def mov(self,d,v):
        v &= (1<<64)-1
        self.emit(0xd2800000|((v&65535)<<5)|d)
        for k in range(1,4):
            q=(v>>(16*k))&65535
            if q: self.emit(0xf2800000|(k<<21)|(q<<5)|d)
    def reg(self,d,s): self.emit(0xaa0003e0|(s<<16)|d)
    def imm(self,d,s,v,sub=False): require(0<=v<4096,"immediate"); self.emit((0xd1000000 if sub else 0x91000000)|(v<<10)|(s<<5)|d)
    def ld(self,d,b,o=0,w=False): self.emit((0xb9400000 if w else 0xf9400000)|((o//(4 if w else 8))<<10)|(b<<5)|d)
    def st(self,d,b,o=0,w=False): self.emit((0xb9000000 if w else 0xf9000000)|((o//(4 if w else 8))<<10)|(b<<5)|d)
    def adr(self,d,n):
        self.fix.append((len(self.words),n,"adrp",d)); self.emit(0); self.emit(0)
    def branch(self,n,kind="b",arg=0):
        if n=="native_fault" and self.context!="fault":
            # Every fault site gets its own stub and message, written to logcat before the exit.
            import inspect
            site=inspect.stack()[1]; n="fault:%d"%len(self.faults)
            self.faults.append((n,"AXIOM native fault %d (%s line %d%s)"%(len(self.faults),Path(site.filename).name,site.lineno,
                               ", in "+self.context if self.context else "")))
        self.fix.append((len(self.words),n,kind,arg)); self.emit(0)
    def cmp(self,a,b): self.emit(0xeb00001f|(b<<16)|(a<<5))
    def cmpi(self,a,v): self.emit(0xf100001f|(v<<10)|(a<<5))
    def op(self,op,d,a,b): self.emit({"add":0x8b000000,"sub":0xcb000000,"mul":0x9b007c00,"sdiv":0x9ac00c00,"udiv":0x9ac00800,"and":0x8a000000,"lsr":0x9ac02400,"asr":0x9ac02800}[op]|(b<<16)|(a<<5)|d)
    def call(self,n):
        if n in IMPORTS: self.adr(16,"got:"+n); self.ld(16,16); self.emit(0xd63f0200)
        else: self.branch(n,"bl")
    def callint(self,n):
        # An Android C int result defines only w0; sign-extend before any 64-bit test of x0.
        self.call(n); self.emit(0x93407c00)                                 # sxtw x0,w0
    # Target-neutral operations used by ScalarCompiler (an x86-64 emitter implements the same set).
    # Virtual registers: 0 result, 1 second value, 0..6 call arguments, 9/10 left/right operand,
    # 11/12 scratch, 31 the frame (stack) base. Conditions use the ARM64 numbering:
    # 0 eq, 1 ne, 2 hs, 3 lo, 6 vs, 7 vc, 8 hi, 9 ls, 10 ge, 11 lt, 12 gt, 13 le.
    def cset(self,cond): self.emit(0x9a9f07e0|((cond^1)<<12))                    # cset x0,cond
    def addsub_flags(self,plus,imm=None):
        """x0 = x9 + or - (x10 or imm 0..4095), setting the overflow condition (6) for branch()."""
        if imm is None: self.emit((0xab000000 if plus else 0xeb000000)|(10<<16)|(9<<5))
        else: self.emit((0xb1000000 if plus else 0xf1000000)|(imm<<10)|(9<<5))
    def neg_flags(self): self.emit(0xeb0003e0)                                     # negs x0,x0
    def mul_checked(self):
        """x0 = x9*x10, or a fault when the product does not fit int64."""
        self.op("mul",0,9,10); self.emit(0x9b407c0b|(10<<16)|(9<<5))             # smulh x11,x9,x10
        self.emit(0x937ffc0c)                                                     # asr x12,x0,#63
        self.cmp(11,12); self.branch("native_fault","cond",1)
    def index_addr(self): self.emit(0x8b000000|(0<<16)|(3<<10)|(9<<5)|9)          # add x9,x9,x0,lsl #3
    def frame_open(self):
        """Function entry: reserve a frame (size patched by frame_close) and keep the return address."""
        start=len(self.words); self.emit(0); self.st(30,31,0); return start
    def frame_close(self,start,frame):
        self.words[start]=0xd1000000|(frame<<10)|(31<<5)|31
        self.ld(30,31,0); self.imm(31,31,frame); self.emit(0xd65f03c0)
    def enter(self,size=256):
        self.imm(31,31,size,True); self.st(30,31,0)
        for r in range(19,29): self.st(r,31,8*(r-18))
    def ret(self): self.emit(0xd65f03c0)
    def leave(self,size=256):
        for r in range(19,29): self.ld(r,31,8*(r-18))
        self.ld(30,31,0); self.imm(31,31,size); self.emit(0xd65f03c0)
    def finish(self):
        self.context="fault"
        for label,message in self.faults:
            self.mark(label); self.adr(2,label+":text"); self.branch("native_fault")
        for label,message in self.faults:
            self.mark(label+":text"); data=message.encode()+b"\0"
            data+=bytes(-len(data)%4); self.words.extend(struct.unpack("<%dI"%(len(data)//4),data))
        self.mark("fault_tag"); self.words.extend(struct.unpack("<2I",b"AXIOM\0\0\0"))
        for at,n,k,r in self.fix:
            target=self.labels[n]; pc=TEXT+at*4; delta=target-pc
            if k=="adrp":
                pages=(target>>12)-(pc>>12)
                require(-(1<<20)<=pages<(1<<20),"ADRP reach")
                v=pages&((1<<21)-1); word=0x90000000|((v&3)<<29)|((v>>2)<<5)|r
                self.words[at+1]=0x91000000|((target&4095)<<10)|(r<<5)|r
            elif k in ("b","bl"):
                require(delta%4==0 and -(1<<27)<=delta<(1<<27),"branch reach")
                word=(0x94000000 if k=="bl" else 0x14000000)|((delta//4)&0x3ffffff)
            else:
                require(delta%4==0 and -(1<<20)<=delta<(1<<20),"conditional reach")
                imm=((delta//4)&0x7ffff)<<5
                word=(0x54000000|imm|r) if k=="cond" else ((0xb4000000 if k=="zero" else 0xb5000000)|imm|r)
            self.words[at]=word
        return b"".join(struct.pack("<I",w) for w in self.words)
def fault(c): c.branch("native_fault")
def syscall(c,n): c.mov(8,n); c.emit(0xd4000001)
def global_(c,r=19): c.adr(r,"state")
# State layout (offsets from "state"): 0 window, 8 input queue, 24 running (futex word), 32 bits, 40 width,
# 48 height, 56 stride, 64 scale, 72 ox, 80 oy, 96 ANativeWindow_Buffer (bits at 112),
# 160 event, 168 activity, 176 draw start us, 184 ARect (4 x int32), 200 margin colour,
# 208 frame callback pending, 216 last frame time ns, 512.. see READY..GEN below, 256.. native_get/native_set slots 0..31
# (platform-written: 5 AXIOM draw us, 8 lock wait us, 9 post us, 10 shortest display interval us,
# 13 frames shown per second, 14 display refresh Hz).
def platform(c,uses=frozenset()):
    """uses: the device effects the program uses (device.KNOWN_EFFECTS); only their code is emitted."""
    entries=getattr(c,"app_entries",frozenset())
    # Android callbacks publish events; the worker invokes application code.
    # x2 = message of the failing site. Log it (priority 6 = error, tag AXIOM), then exit_group(70).
    c.context="fault"; c.mark("native_fault"); c.mov(0,6); c.adr(1,"fault_tag"); c.call("__android_log_write")
    c.mov(0,70); syscall(c,94); c.branch("native_fault"); c.context=""
    for name,div in (("native_ms",1000000),("native_us",1000)):
        c.mark(name); c.enter(); c.mov(0,1); c.imm(1,31,112); syscall(c,113)
        c.branch("native_fault","nonzero",0); c.ld(9,31,112); c.mov(10,1000000000//div); c.op("mul",9,9,10)
        c.ld(11,31,120); c.mov(10,div); c.op("udiv",11,11,10); c.op("add",0,9,11); c.leave()
    # native_frame: which of the 3 frames this ui_frame call draws into (0..2), so a program can
    # tell whether that frame already holds what it would draw.
    c.mark("native_frame"); global_(c,9); c.ld(0,9,WRITE); c.emit(0xd65f03c0)
    c.mark("native_get"); c.cmpi(0,32); c.branch("native_fault","cond",2)
    global_(c,9); c.imm(9,9,256); c.mov(10,8); c.op("mul",10,0,10); c.op("add",9,9,10); c.ld(0,9); c.emit(0xd65f03c0)
    c.mark("native_set"); c.cmpi(0,32); c.branch("native_fault","cond",2)
    global_(c,9); c.imm(9,9,256); c.mov(10,8); c.op("mul",10,0,10); c.op("add",9,9,10); c.st(1,9); c.mov(0,0); c.emit(0xd65f03c0)
    # Optional persistent signed-int64 scratch buffer, indexed by AXIOM source.
    # No physics, layout, or particle semantics in the platform adapter.
    if BUFFER_WORDS:
        for name in ("native_load","native_store"):
            c.mark(name); c.mov(10,BUFFER_WORDS); c.cmp(0,10); c.branch("native_fault","cond",2)
            c.adr(9,"buffer"); c.mov(10,8); c.op("mul",10,0,10); c.op("add",9,9,10)
            if name=="native_load": c.ld(0,9)
            else: c.st(1,9); c.mov(0,0)
            c.emit(0xd65f03c0)
    # native_clear fills the AXIOM area only; Android's dirty-rectangle lock keeps the margins.
    c.mark("native_clear"); global_(c,9); c.st(0,9,200); c.reg(4,0); c.mov(0,0); c.mov(1,0); c.mov(2,W); c.mov(3,H); c.branch("native_fill")
    # Fills write AXIOM's own W x H frame at logical resolution; presenting scales it.
    c.mark("native_fill")
    for r in range(4):
        c.cmpi(r,0); c.branch("native_fault","cond",11)
        c.cmpi(r,W if r in (0,2) else H); c.branch("native_fault","cond",12)
    c.op("add",9,0,2); c.cmpi(9,W); c.branch("native_fault","cond",8)
    c.op("add",9,1,3); c.cmpi(9,H); c.branch("native_fault","cond",8)
    done=c.unique()
    c.mov(10,W*4); c.op("mul",1,1,10); c.mov(11,4); c.op("mul",0,0,11); c.op("add",0,0,1)
    global_(c,9); c.ld(12,9,WRITE); c.mov(11,FRAME_BYTES); c.op("mul",12,12,11)
    c.adr(9,"frame"); c.op("add",9,9,12); c.op("add",9,9,0)
    span(c,9,10,2,3,4)
    c.mark(done); c.mov(0,0); c.emit(0xd65f03c0)
    # Draw once. AXIOM source owns the pixels of its area; the platform owns lock/post and timing.
    c.mark("draw"); c.enter(); global_(c); c.ld(20,19,0); end=c.unique(); c.branch(end,"zero",20)
    # Geometry from the window before locking, so the dirty rectangle can be requested.
    c.reg(0,20); c.call("ANativeWindow_getWidth"); c.emit(0x93407c15)   # sxtw x21,w0
    c.reg(0,20); c.call("ANativeWindow_getHeight"); c.emit(0x93407c16)  # sxtw x22,w0
    for r in (21,22):
        c.cmpi(r,0); c.branch(end,"cond",13); c.mov(10,8192); c.cmp(r,10); c.branch("native_fault","cond",8)
    c.mov(10,W); c.op("udiv",9,21,10); c.mov(10,H); c.op("udiv",10,22,10)
    small=c.unique(); c.cmp(9,10); c.branch(small,"cond",13); c.reg(9,10); c.mark(small)
    c.branch(end,"zero",9); c.st(9,19,64)
    for dim,logical,out,lo,hi in ((21,W,72,184,192),(22,H,80,188,196)):
        c.mov(11,logical); c.op("mul",11,9,11); c.op("sub",10,dim,11)
        c.mov(12,2); c.op("udiv",10,10,12); c.st(10,19,out)
        c.st(10,19,lo,w=True); c.op("add",10,10,11); c.st(10,19,hi,w=True)
    c.ld(23,19,184); c.ld(24,19,192)          # requested rectangle, two words each
    c.call("native_us"); c.reg(25,0)          # slot 8: time spent waiting in lock for a free buffer
    c.reg(0,20); c.imm(1,19,96); c.imm(2,19,184); c.callint("ANativeWindow_lock"); c.branch(end,"nonzero",0)
    c.call("native_us"); c.op("sub",1,0,25); c.mov(0,8); c.call("native_set")
    for dest,off in ((40,96),(48,100),(56,104)):
        c.ld(9,19,off,w=True); c.cmpi(9,0); c.branch("native_fault","cond",13)
        c.mov(10,8192); c.cmp(9,10); c.branch("native_fault","cond",8); c.st(9,19,dest)
    c.ld(9,19,56); c.ld(10,19,40); c.cmp(9,10); c.branch("native_fault","cond",11)
    c.ld(9,19,112); c.branch("native_fault","zero",9); c.st(9,19,32)
    # The buffer must match the geometry the area was laid out for. While the screen turns, a
    # buffer of the old size can still come back: paint it plain and post it; the next frame fits.
    mismatch=c.unique()
    c.ld(9,19,40); c.cmp(9,21); c.branch(mismatch,"cond",1)
    c.ld(9,19,48); c.cmp(9,22); c.branch(mismatch,"cond",1)
    # Android returns a larger rectangle when it cannot keep the rest of the buffer: repaint it all.
    keep=c.unique(); c.ld(9,19,184); c.cmp(9,23); full=c.unique(); c.branch(full,"cond",1)
    c.ld(9,19,192); c.cmp(9,24); c.branch(keep,"cond",0)
    c.mark(full); c.ld(9,19,32); c.ld(10,19,56); c.mov(11,4); c.op("mul",10,10,11)
    c.ld(2,19,40); c.ld(3,19,48); c.ld(4,19,200); span(c,9,10,2,3,4)
    c.mark(keep)
    # Scale AXIOM's newest frame into the area: build each scaled row once, copy it scale-1 times.
    c.call("take_frame"); c.mov(11,FRAME_BYTES); c.op("mul",27,0,11)       # x27 = offset of SHOWN frame
    c.ld(9,19,32); c.ld(10,19,56); c.mov(11,4); c.op("mul",10,10,11)     # x9 bits, x10 pitch bytes
    c.ld(11,19,80); c.op("mul",11,11,10); c.op("add",9,9,11)
    c.ld(11,19,72); c.mov(12,4); c.op("mul",11,11,12); c.op("add",9,9,11)   # x9 = area origin
    c.ld(21,19,64); c.adr(22,"frame"); c.op("add",22,22,27); c.mov(23,H)    # x21 scale, x22 source
    row,px,pair,one,copy,cl,nextp=[c.unique() for _ in range(7)]
    c.mark(row); c.reg(12,9); c.mov(24,W)
    c.mark(px); c.emit(0xb8404400|(22<<5))                                 # ldr w0,[x22],#4
    c.emit(0xaa000000|(0<<16)|(32<<10)|(0<<5)|13)                       # orr x13,x0,x0,lsl #32
    c.reg(11,21)
    c.mark(pair); c.cmpi(11,2); c.branch(one,"cond",11)
    c.emit(0xf8008400|(12<<5)|13)                                       # str x13,[x12],#8
    c.imm(11,11,2,True); c.branch(pair)
    c.mark(one); c.branch(nextp,"zero",11); c.emit(0xb8004400|(12<<5)|0)  # str w0,[x12],#4
    c.mark(nextp); c.imm(24,24,1,True); c.branch(px,"nonzero",24)
    # x9 = built row; copy W*4*scale bytes (a multiple of 16) to the next scale-1 rows.
    c.mov(11,W*4); c.op("mul",25,21,11); c.imm(26,21,1,True); c.reg(12,9)
    done=c.unique(); c.branch(done,"zero",26)
    c.mark(copy); c.reg(13,9); c.op("add",12,12,10); c.reg(14,12); c.reg(11,25)
    c.mark(cl); c.emit(0xa8c10000|(16<<10)|(13<<5)|15)                   # ldp x15,x16,[x13],#16
    c.emit(0xa8810000|(16<<10)|(14<<5)|15)                              # stp x15,x16,[x14],#16
    c.imm(11,11,16,True); c.branch(cl,"nonzero",11)
    c.imm(26,26,1,True); c.branch(copy,"nonzero",26)
    c.mark(done); c.op("mul",11,10,21); c.op("add",9,9,11)
    c.imm(23,23,1,True); c.branch(row,"nonzero",23)
    c.call("native_us"); c.reg(25,0)          # slot 9: time to hand the buffer to the compositor
    c.reg(0,20); c.call("ANativeWindow_unlockAndPost")
    c.call("native_us"); c.op("sub",1,0,25); c.mov(0,9); c.call("native_set")
    c.mov(0,1); c.leave()
    c.mark(mismatch); c.ld(9,19,32); c.ld(10,19,56); c.mov(11,4); c.op("mul",10,10,11)
    c.ld(2,19,40); c.ld(3,19,48); c.ld(4,19,200); span(c,9,10,2,3,4)
    c.reg(0,20); c.call("ANativeWindow_unlockAndPost"); c.mov(0,1); c.leave()
    c.mark(end); c.mov(0,0); c.leave()
    # One AXIOM frame into its own buffer. Slot 5: microseconds it took.
    c.mark("render"); c.enter(); global_(c); c.call("native_us"); c.st(0,19,176)
    c.call("axiom:ui_frame")
    c.call("native_us"); c.ld(9,19,176); c.op("sub",1,0,9); c.mov(0,5); c.call("native_set"); c.leave()
    # Frame hand-off: three frames, so the render thread never waits and the screen never
    # shows a frame that is still being drawn. publish: WRITE becomes READY (marked new) and the
    # old READY frame becomes WRITE. take_frame: a new READY frame becomes SHOWN. Returns SHOWN.
    c.mark("publish"); global_(c,9); c.ld(12,9,WRITE); c.imm(12,12,4); c.imm(10,9,READY)
    swap(c,10,12,11); c.mov(12,3); c.op("and",11,11,12); c.st(11,9,WRITE); c.emit(0xd65f03c0)
    c.mark("take_frame"); global_(c,9); c.imm(10,9,READY); ldar(c,11,10); old=c.unique()
    c.mov(12,4); c.op("and",12,11,12); c.branch(old,"zero",12)
    c.ld(12,9,SHOWN); swap(c,10,12,11); c.mov(12,3); c.op("and",11,11,12); c.st(11,9,SHOWN)
    c.mark(old); c.ld(0,9,SHOWN); c.emit(0xd65f03c0)
    # One producer/consumer queue preserves touch, key and lifecycle ordering.
    # kind 0..3 = touch action; 4 = lifecycle; 5 = key (packed action/repeat/modifiers).
    c.mark("queue_touch"); c.reg(3,0); c.reg(0,2); c.reg(2,1); c.reg(1,3)
    if not TOUCH_EVENTS:
        c.op("add",0,0,0); c.imm(0,0,1)    # legacy 0 up / 1 cancel -> canonical 1 / 3
    c.branch("queue_event")
    c.mark("queue_event"); c.enter(); global_(c); c.ld(11,19,HEAD); c.imm(10,19,TAIL); ldar(c,12,10)
    c.op("sub",13,11,12); c.cmpi(13,NORMAL_LIMIT)
    push,over,done=c.unique(),c.unique(),c.unique()
    c.branch(push,"cond",3)
    # Lifecycle has reserved capacity. Exhaustion is an explicit platform resource fault.
    c.cmpi(0,4); lifecycle=c.unique(); c.branch(lifecycle,"cond",0)
    c.cmpi(0,5); c.branch(over,"cond",1)
    c.mov(14,1); c.imm(10,19,LOST); stlr(c,14,10); c.call("wake_render")
    c.mov(0,0); c.leave()                  # key not accepted: Android retains default handling
    c.mark(lifecycle); c.cmpi(13,CAP); c.branch("native_fault","cond",2); c.branch(push)
    c.mark(over); c.mov(14,1); c.imm(10,19,LOST); stlr(c,14,10)
    c.ld(14,19,ACTIVE); c.branch(done,"zero",14); c.cmpi(13,CAP); c.branch(done,"cond",2)
    c.st(31,19,ACTIVE); c.mov(0,3)          # close the active gesture exactly once
    c.mark(push); c.mov(12,CAP-1); c.op("and",13,11,12)
    c.mov(12,24); c.op("mul",13,13,12); c.op("add",13,13,19)
    c.st(0,13,RING); c.st(1,13,RING+8); c.st(2,13,RING+16)
    c.imm(11,11,1); c.imm(10,19,HEAD); stlr(c,11,10)
    c.call("wake_render"); c.mov(0,1); c.leave()
    c.mark(done); c.call("wake_render"); c.mov(0,0); c.leave()
    c.mark("cancel_pointer"); c.enter(); global_(c); c.ld(9,19,ACTIVE); idle=c.unique()
    c.branch(idle,"zero",9); c.mov(0,0); c.mov(1,0); c.mov(2,3 if TOUCH_EVENTS else 1); c.call("queue_touch")
    c.st(31,19,ACTIVE); c.mark(idle); c.leave()
    # Drain while paused too. No Android callback runs AXIOM on the main looper.
    c.mark("drain_events"); c.enter(); global_(c); tl=c.unique(); td=c.unique()
    nomove=c.unique(); c.imm(10,19,MOVED); ldar(c,11,10); c.ld(12,19,SEEN); c.cmp(11,12); c.branch(nomove,"cond",0)
    c.st(11,19,SEEN); c.ld(9,19,POINTER); c.emit(0x93407c00|(9<<5)|0)
    c.emit(0x9340fc00|(32<<16)|(9<<5)|1)
    c.ld(2,19,GESTURES); c.call("axiom:ui_move"); c.mark(nomove)
    c.mark(tl); c.imm(10,19,HEAD); ldar(c,11,10); c.ld(21,19,TAIL); c.cmp(21,11); c.branch(td,"cond",0)
    c.mov(12,CAP-1); c.op("and",13,21,12); c.mov(12,24); c.op("mul",13,13,12); c.op("add",13,13,19)
    c.ld(22,13,RING); c.ld(0,13,RING+8); c.ld(1,13,RING+16)
    life,key,next_=c.unique(),c.unique(),c.unique()
    c.cmpi(22,4); c.branch(life,"cond",0); c.cmpi(22,5); c.branch(key,"cond",0)
    if TOUCH_EVENTS:
        c.reg(2,22); c.call("axiom:ui_touch"); c.branch(next_)
    else:
        up=c.unique(); c.cmpi(22,1); c.branch(up,"cond",0)
        c.call("axiom:ui_cancel"); c.branch(next_)
        c.mark(up); c.call("axiom:ui_touch"); c.branch(next_)
    c.mark(life); c.call("axiom:ui_lifecycle"); c.branch(next_)
    c.mark(key)
    # b: action bits 0..1; repeat bits 2..33; normalized modifiers bits 34..37.
    c.mov(9,34); c.op("lsr",3,1,9); c.mov(9,3); c.op("and",10,1,9); c.mov(9,2); c.op("lsr",2,1,9)
    c.mov(9,0xffffffff); c.op("and",2,2,9); c.reg(1,10); c.call("axiom:ui_key")
    c.mark(next_); c.imm(21,21,1); c.imm(10,19,TAIL); stlr(c,21,10); c.branch(tl)
    c.mark(td); c.imm(10,19,LOST); c.mov(9,0); swap(c,10,9,11); nolost=c.unique(); c.branch(nolost,"zero",11)
    c.call("axiom:ui_lost"); c.mark(nolost); c.leave()
    c.mark("render_step"); c.enter(); c.call("drain_events"); c.call("render"); c.call("publish"); c.leave()
    # The render thread: a raw thread (no C library) that runs only AXIOM code and syscalls.
    # x28 = its generation; it exits when onCreate or destroy moves the generation on.
    # While paused it sleeps on the running word with futex.
    c.mark("render_main"); loop=c.unique(); work=c.unique(); quit=c.unique()
    c.mark(loop); global_(c); c.ld(9,19,GEN); c.cmp(9,28); c.branch(quit,"cond",1)
    c.imm(10,19,EVENT_WAKE); ldar(c,27,10); c.call("drain_events")
    c.imm(10,19,24); ldar(c,9,10); c.branch(work,"nonzero",9)
    c.imm(0,19,EVENT_WAKE); c.mov(1,128); c.reg(2,27); c.mov(3,0); syscall(c,98); c.branch(loop)   # FUTEX_WAIT_PRIVATE
    c.mark(work)
    if FPS_CAP:
        # monotonic absolute deadline, render thread only. No spin or catch-up burst.
        c.call("native_us"); c.reg(24,0)
    c.call("render"); c.call("publish")
    if FPS_CAP:
        c.call("native_us"); c.op("sub",9,0,24); c.mov(10,(1000000+FPS_CAP-1)//FPS_CAP)
        c.cmp(9,10); c.branch(loop,"cond",10)
        c.op("sub",9,10,9); c.mov(10,1000); c.op("mul",9,9,10)
        c.imm(31,31,16,True); c.st(31,31,0); c.st(9,31,8)
        c.emit(0x910003e0); c.mov(1,0); syscall(c,101)
        c.imm(31,31,16)
    c.branch(loop)
    c.mark(quit); c.mov(0,0); syscall(c,93)
    c.mark("wake_render"); global_(c,9); c.imm(10,9,EVENT_WAKE)
    c.ld(11,10,w=True); c.imm(11,11,1); c.mov(12,0xffffffff); c.op("and",11,11,12); stlr(c,11,10)
    c.reg(0,10); c.mov(1,129); c.mov(2,1); syscall(c,98); c.ret()
    # Frames follow the display: Choreographer calls back once per refresh while running.
    # x0 = frame time in ns. Slot 10 keeps the shortest frame interval in microseconds since
    # the AXIOM program last cleared it, i.e. the display refresh period.
    c.mark("frame_callback"); c.enter(); global_(c); c.st(31,19,208)
    nov=c.unique(); setv=c.unique(); c.ld(9,19,216); c.st(0,19,216); c.branch(nov,"zero",9)
    c.op("sub",10,0,9); c.mov(11,1000); c.op("udiv",10,10,11); c.branch(nov,"zero",10)
    c.ld(11,19,256+10*8); c.branch(setv,"zero",11); c.cmp(10,11); c.branch(nov,"cond",10)
    c.mark(setv); c.st(10,19,256+10*8); c.mark(nov)
    # Show a frame only when the render thread has made a new one.
    off=c.unique(); nodraw=c.unique(); c.ld(9,19,24); c.branch(off,"zero",9)
    c.imm(10,19,READY); ldar(c,9,10); c.mov(10,4); c.op("and",9,9,10); c.branch(nodraw,"zero",9)
    c.call("draw"); c.ld(9,19,POSTS); c.op("add",9,9,0); c.st(9,19,POSTS)
    c.mark(nodraw); device.on_frame(c,uses,sys.modules[__name__])
    # Once a second: slot 13 = frames shown per second, slot 14 = display refresh in Hz.
    c.call("native_ms"); c.ld(9,19,SECOND); first=c.unique(); later=c.unique(); c.branch(first,"zero",9)
    c.op("sub",10,0,9); c.mov(11,1000); c.cmp(10,11); c.branch(later,"cond",3)
    c.ld(9,19,POSTS); c.op("mul",9,9,11); c.op("udiv",9,9,10); c.st(9,19,256+13*8)
    c.ld(9,19,256+10*8); c.mov(12,0); hz=c.unique(); c.branch(hz,"zero",9)
    c.mov(12,1000000); c.mov(13,2); c.op("udiv",13,9,13); c.op("add",12,12,13); c.op("udiv",12,12,9)
    c.mark(hz); c.st(12,19,256+14*8); c.st(31,19,256+10*8); c.st(31,19,POSTS)
    c.mark(first); c.st(0,19,SECOND)
    c.mark(later); c.ld(9,19,24); c.branch(off,"zero",9); c.call("post_frame"); c.mark(off); c.leave()
    c.mark("post_frame"); c.enter(); global_(c); c.ld(9,19,208); skip=c.unique(); c.branch(skip,"nonzero",9)
    c.mov(9,1); c.st(9,19,208); c.call("AChoreographer_getInstance"); c.branch("native_fault","zero",0)
    c.adr(1,"frame_callback"); c.mov(2,0); c.call("AChoreographer_postFrameCallback"); c.mark(skip); c.leave()
    def lifecycle(event):
        if "ui_lifecycle" in entries:
            c.mov(0,4); c.mov(1,event); c.mov(2,0); c.call("queue_event")
    c.mark("resume"); c.enter(); global_(c); lifecycle(1)
    c.mov(9,1); c.imm(10,19,24); stlr(c,9,10); c.call("wake_render"); c.call("post_frame"); c.leave()
    c.mark("pause"); c.enter(); global_(c); c.call("cancel_pointer"); lifecycle(2)
    c.imm(10,19,24); stlr(c,31,10); c.st(31,19,216)
    device.on_pause(c,uses,sys.modules[__name__]); c.call("wake_render"); c.leave()
    c.mark("stop"); c.enter(); c.call("cancel_pointer"); lifecycle(7); c.leave()
    c.mark("focus_changed"); c.enter(); c.emit(0x93407c34)  # sxtw x20,w1: C int argument
    focused=c.unique(); c.branch(focused,"nonzero",20)
    c.call("cancel_pointer"); lifecycle(4); c.leave()
    c.mark(focused); lifecycle(3); c.leave()
    c.mark("window_created"); c.enter(); global_(c); c.reg(20,1); c.reg(0,20); c.call("ANativeWindow_acquire"); c.st(20,19)
    c.reg(0,20); c.mov(1,0); c.mov(2,0); c.mov(3,1); c.callint("ANativeWindow_setBuffersGeometry")
    c.branch("native_fault","nonzero",0); c.call("draw"); lifecycle(5); c.leave()
    c.mark("window_destroyed"); c.enter(); global_(c); c.call("cancel_pointer"); c.st(31,19,64)
    c.ld(0,19); c.st(31,19); z=c.unique(); c.branch(z,"zero",0)
    c.call("ANativeWindow_release"); lifecycle(6); c.mark(z); c.leave()
    c.mark("redraw"); c.branch("draw")
    c.mark("input_destroyed"); c.enter(); global_(c); c.call("cancel_pointer"); c.ld(0,19,8); c.st(31,19,8); z=c.unique(); c.branch(z,"zero",0)
    c.call("AInputQueue_detachLooper"); c.mark(z); c.leave()
    c.mark("input_created"); c.enter(); c.reg(20,1); c.call("input_destroyed"); global_(c); c.st(20,19,8)
    c.call("ALooper_forThread"); c.reg(1,0); c.reg(0,20); c.mov(2,-1); c.adr(3,"input_callback"); c.mov(4,0); c.call("AInputQueue_attachLooper"); c.leave()
    c.mark("input_callback"); c.enter(); global_(c); loop=c.unique(); end=c.unique(); finish=c.unique(); c.mark(loop)
    c.ld(0,19,8); c.branch(end,"zero",0); c.imm(1,19,160); c.callint("AInputQueue_getEvent")
    c.cmpi(0,0); c.branch(end,"cond",11)
    c.ld(0,19,8); c.ld(1,19,160); c.callint("AInputQueue_preDispatchEvent"); c.branch(loop,"nonzero",0)
    c.mov(20,0); c.ld(0,19,160); c.callint("AInputEvent_getType")
    if "ui_key" in entries:
        motion=c.unique(); c.cmpi(0,1); c.branch(motion,"cond",1)
        c.ld(0,19,160); c.callint("AKeyEvent_getAction"); c.reg(23,0)
        c.cmpi(23,1); c.branch(finish,"cond",8)
        c.ld(0,19,160); c.callint("AKeyEvent_getKeyCode"); mapped=c.unique()
        for android,key_id in KEYS.items():
            skip=c.unique(); c.cmpi(0,android); c.branch(skip,"cond",1)
            c.mov(21,key_id); c.branch(mapped); c.mark(skip)
        c.branch(finish)
        c.mark(mapped); c.ld(0,19,160); c.callint("AKeyEvent_getFlags")
        c.mov(9,32); c.op("and",9,0,9); uncancelled=c.unique(); c.branch(uncancelled,"zero",9)
        c.mov(23,2); c.mark(uncancelled)
        c.ld(0,19,160); c.callint("AKeyEvent_getRepeatCount"); c.reg(22,0)
        c.ld(0,19,160); c.callint("AKeyEvent_getMetaState")
        c.mov(24,0)
        for mask,bit in ((1,1),(4096,2),(2,4),(65536,8)):
            skip=c.unique(); c.mov(9,mask); c.op("and",9,0,9); c.branch(skip,"zero",9)
            c.imm(24,24,bit); c.mark(skip)
        c.mov(9,2); c.emit(0x9ac02000|(9<<16)|(22<<5)|22)   # lsl x22,x22,x9
        c.op("add",22,22,23); c.mov(9,34); c.emit(0x9ac02000|(9<<16)|(24<<5)|24)
        c.op("add",2,22,24); c.reg(1,21); c.mov(0,5); c.call("queue_event")
        c.reg(20,0); c.branch(finish)
        c.mark(motion); c.cmpi(0,2); c.branch(finish,"cond",1)
    else:
        c.cmpi(0,2); c.branch(finish,"cond",1)
    # Action: 0 down, 1 up, 2 move, 3 cancel. A gesture is ACTIVE from down to up/cancel; while LOST
    # (an overflow the app has not drained) no new gesture starts, and up/move/cancel of no gesture
    # are ignored. With --touch-events every action is queued for ui_touch(x, y, action); without,
    # up is queued for ui_touch, cancel for ui_cancel, and down/move update the pointer for ui_move.
    c.ld(0,19,160); c.callint("AMotionEvent_getAction"); c.mov(9,255); c.op("and",23,0,9); c.cmpi(23,3); c.branch(finish,"cond",8)
    c.mov(20,1); c.cmpi(23,0); notdown=c.unique(); c.branch(notdown,"cond",1)
    c.imm(10,19,LOST); ldar(c,9,10); c.branch(finish,"nonzero",9); c.mov(9,1); c.st(9,19,ACTIVE); c.mark(notdown)
    c.ld(9,19,ACTIVE); c.branch(finish,"zero",9)
    if not TOUCH_EVENTS:
        notcancel=c.unique(); c.cmpi(23,3); c.branch(notcancel,"cond",1)
        c.mov(0,0); c.mov(1,0); c.mov(2,1); c.call("queue_touch"); global_(c); c.st(31,19,ACTIVE); c.branch(finish)
        c.mark(notcancel)
    c.ld(0,19,160); c.mov(1,0); c.call("AMotionEvent_getX"); c.emit(0x9e380015) # fcvtzs x21,s0
    c.ld(0,19,160); c.mov(1,0); c.call("AMotionEvent_getY"); c.emit(0x9e380016) # fcvtzs x22,s0
    c.ld(9,19,64); c.branch(finish,"zero",9); c.ld(10,19,72); c.op("sub",21,21,10); c.op("sdiv",0,21,9)
    c.ld(10,19,80); c.op("sub",22,22,10); c.op("sdiv",1,22,9)
    if TOUCH_EVENTS:
        c.reg(2,23); c.call("queue_touch"); global_(c); keep=c.unique()
        c.mov(9,1); c.op("and",9,23,9); c.branch(keep,"zero",9); c.st(31,19,ACTIVE); c.mark(keep)   # up (1) or cancel (3) ends it
        c.mov(20,1)
    else:
        tap=c.unique(); c.cmpi(23,1); c.branch(tap,"cond",0)
        nodown=c.unique(); c.branch(nodown,"nonzero",23); c.ld(9,19,GESTURES); c.imm(9,9,1); c.st(9,19,GESTURES); c.mark(nodown)
        c.emit(0xd3407c09)                                                    # ubfx x9,x0,#0,#32
        c.emit(0xd3607c2a)                                                    # lsl x10,x1,#32
        c.emit(0xaa0a0129); c.st(9,19,POINTER)                                # orr x9,x9,x10
        c.ld(10,19,MOVED); c.imm(10,10,1); c.imm(11,19,MOVED); stlr(c,10,11); c.mov(20,1); c.branch(finish)
        c.mark(tap); c.mov(2,0); c.call("queue_touch"); global_(c); c.st(31,19,ACTIVE); c.mov(20,1)
    c.mark(finish); c.ld(0,19,8); c.ld(1,19,160); c.reg(2,20); c.call("AInputQueue_finishEvent"); c.branch(loop)
    c.mark(end); c.mov(0,1); c.leave()
    # Destroy: move the generation on and wake the render thread so that it exits.
    c.mark("destroy"); c.enter(); global_(c); c.ld(9,19,GEN); c.imm(9,9,1); c.imm(10,19,GEN); stlr(c,9,10)
    c.mov(9,1); c.imm(10,19,24); stlr(c,9,10); c.call("wake_render")
    c.call("input_destroyed"); c.call("window_destroyed"); device.on_destroy(c,uses,sys.modules[__name__]); c.leave()
    c.mark("ANativeActivity_onCreate"); c.enter(); c.reg(20,0); global_(c); c.mov(9,0); c.reg(10,19); c.mov(11,GEN//8)
    zero=c.unique(); c.mark(zero); c.st(9,10); c.imm(10,10,8); c.imm(11,11,1,True); c.branch(zero,"nonzero",11)
    c.mov(9,0xff000000); c.st(9,19,200)
    c.mov(9,1); c.st(9,19,SHOWN); c.mov(9,2); c.st(9,19,READY)              # WRITE 0, SHOWN 1, READY 2
    c.ld(9,19,GEN); c.imm(9,9,1); c.st(9,19,GEN)                            # an older render thread exits
    c.st(20,19,168); device.on_create(c,uses,sys.modules[__name__]); c.call("axiom:ui_init")
    # Start the render thread: mmap a stack with a guard page below it, then clone.
    c.mov(0,0); c.mov(1,STACK+GUARD); c.mov(2,3); c.mov(3,0x22); c.mov(4,-1); c.mov(5,0); syscall(c,222)
    c.cmpi(0,0); c.branch("native_fault","cond",11); c.reg(21,0)
    c.reg(0,21); c.mov(1,GUARD); c.mov(2,0); syscall(c,226); c.branch("native_fault","nonzero",0)
    c.mov(9,STACK+GUARD); c.op("add",1,21,9); c.ld(28,19,GEN)
    c.mov(0,0x50f00); c.mov(2,0); c.mov(3,0); c.mov(4,0); syscall(c,220)   # CLONE_VM|FS|FILES|SIGHAND|THREAD|SYSVSEM
    c.branch("render_main","zero",0); c.cmpi(0,0); c.branch("native_fault","cond",11)
    c.ld(21,20)
    entries={1:"resume",3:"pause",4:"stop",5:"destroy",6:"focus_changed",7:"window_created",8:"redraw",9:"redraw",10:"window_destroyed",11:"input_created",12:"input_destroyed"}
    entries.update(device.callbacks(uses))
    for index,name in sorted(entries.items()):
        c.adr(9,name); c.st(9,21,index*8)
    c.reg(0,20); c.mov(1,1024|128); c.mov(2,0); c.call("ANativeActivity_setWindowFlags"); c.leave()
    device.emit(c,uses,sys.modules[__name__])
def span(c,ptr,pitch,w,h,colour):
    """Fill h rows of w RGBA pixels from ptr (row pitch in bytes): 4 pixels per 16-byte STP store."""
    c.emit(0x2a0003e0|(colour<<16)|colour)                      # mov w(colour),w(colour)
    c.emit(0xaa000000|(colour<<16)|(32<<10)|(colour<<5)|13)    # orr x13,x(colour),x(colour),lsl #32
    end=c.unique(); c.branch(end,"zero",w); c.branch(end,"zero",h)
    row,quad,single,tail=c.unique(),c.unique(),c.unique(),c.unique()
    c.mark(row); c.reg(11,w); c.reg(12,ptr)
    c.mark(quad); c.cmpi(11,4); c.branch(single,"cond",11)
    c.emit(0xa8800000|(2<<15)|(13<<10)|(12<<5)|13)             # stp x13,x13,[x12],#16
    c.imm(11,11,4,True); c.branch(quad)
    c.mark(single); c.branch(tail,"zero",11)
    c.emit(0xb8000400|(4<<12)|(12<<5)|colour)                  # str w(colour),[x12],#4
    c.imm(11,11,1,True); c.branch(single)
    c.mark(tail); c.op("add",ptr,ptr,pitch); c.imm(h,h,1,True); c.branch(row,"nonzero",h)
    c.mark(end)

CAPS={name:arity for name,(_,arity,_,_) in APP_CALLS.items()}
class ScalarCompiler:
    def __init__(self,c,source,name="scalar.axc",roots=None):
        p=Parser(source); pdefs,types=p.program()
        # One semantic gate for every source backend, including unused typed
        # definitions. The generated bytecode is a compile-time artifact only.
        import axc
        checked_source=source
        if not any(d.name=='main' for d in pdefs): checked_source+='\nmain = 0\n'
        try:
            self.checked=axc.Compiler(checked_source,name,roots=roots)
            check_event_contracts(self.checked)
            self.checked.compile()
        except axc.CompileError as e:
            raise ValueError('axc: %s'%e)
        # Use the shared loader's resolved AST, not the raw parser's unresolved
        # names. Root definitions remain entry candidates; imported definitions
        # are emitted only when referenced transitively from a root definition.
        # The shared checker above has already checked the used contracts.
        from axc_parse import Node
        imported=self.checked.imported
        reachable=set()
        todo=list(self.checked.root.defs)
        def references(n):
            if isinstance(n,Node):
                if n.kind=="call" and n.fn in imported: yield n.fn
                if n.kind=="name" and n.name in imported: yield n.name
                for v in n.f.values(): yield from references(v)
            elif isinstance(n,(list,tuple)):
                for v in n: yield from references(v)
        while todo:
            d=todo.pop()
            for name in references(d.body):
                if name not in reachable:
                    reachable.add(name); todo.append(self.checked.defs[name])
        defs=[self.checked.defs[n] for n in self.checked.defs if n in reachable]
        defs+=self.checked.root.defs
        # Preserve the old scalar image for sources without main: the synthetic
        # main exists only to admit an application through the shared checker.
        if not any(d.name=="main" for d in pdefs):
            defs=[d for d in defs if d.name!="main"]
        self.c=c; self.defs={}
        for d in defs:
            require(d.name not in self.defs and d.name not in CAPS,"duplicate/reserved definition")
            scalar_types={'I','N','U8','B'}
            require(len(d.params)<=7 and all(t and t[0]=='NameT' and t[1] in scalar_types for _,t,_ in d.params),"native scalar parameters require I, N, U8 or B")
            require(d.ann is None or d.ann[0]=='NameT' and d.ann[1] in scalar_types,"unsupported native scalar result domain")
            self.defs[d.name]=d
        require(all(n in self.defs for n in ("ui_init","ui_frame","ui_touch")),"missing UI entries")
        require([len(self.defs[n].params) for n in ("ui_init","ui_frame","ui_touch")]==[0,0,3 if TOUCH_EVENTS else 2],"UI entry arity")
        require("ui_move" not in self.defs or len(self.defs["ui_move"].params)==3,"ui_move(x,y,gesture) takes 3 values")
        for name,arity in OPTIONAL_ARITY.items():
            require(name not in self.defs or len(self.defs[name].params)==arity,name+" entry arity")
        self.graph={n:set() for n in self.defs}
        self.uses=frozenset()
        # Only literal zero-argument bodies are substituted. All definitions
        # still compile and validate, including unused ones.
        self.constants={}
        if OPTIMIZE:
            for name,d in self.defs.items():
                if not d.params and len(d.body)==1 and d.body[0].kind=="stmt" and d.body[0].expr.kind in ("int","bool","char"):
                    self.constants[name]=d.body[0].expr
    def temp(self): v=self.slot; self.slot+=8; require(self.slot<4000,"native frame limit"); return v
    def save(self,r=0): v=self.temp(); self.c.st(r,31,v); return v
    # Operand-aware lowering (OPTIMIZE only). A leaf is a value that loads into any register
    # without running code: a named slot, a literal or an inlined literal constant. Leaves
    # cannot fault or have effects, so loading them out of source order is unobservable.
    def leaf(self,n,env):
        if not OPTIMIZE: return None
        if n.kind=="call" and n.fn in self.constants and not n.args: n=self.constants[n.fn]
        if n.kind=="name" and n.name in env: return ("slot",env[n.name])
        if n.kind in ("int","bool","char"):
            v=ord(n.value) if n.kind=="char" else int(n.value); require(-(1<<63)<=v<(1<<63),"int64 literal"); return ("imm",v)
        return None
    def load(self,r,lf):
        if lf[0]=="slot": self.c.ld(r,31,lf[1])
        else: self.c.mov(r,lf[1])
    def operands(self,a,b,env):
        """a in x9, b in x10 (b may stay an immediate 0..4095: returned instead of loaded)."""
        c=self.c; la,lb=self.leaf(a,env),self.leaf(b,env)
        if lb is not None:
            if la is not None: self.load(9,la)
            else: self.expr(a,env); c.reg(9,0)
            if lb[0]=="imm" and 0<=lb[1]<4096: return lb[1]
            self.load(10,lb)
        elif la is not None: self.expr(b,env); c.reg(10,0); self.load(9,la)
        else: self.expr(a,env); t=self.save(); self.expr(b,env); c.reg(10,0); c.ld(9,31,t)
        return None
    def boolarms(self,n):
        """(body if true, body if false) for a match on a boolean condition with true/false/_ arms
        (first match wins, as in the general lowering); None when the shape differs."""
        if n.subject.kind not in ("cmp","and","or","not"): return None
        arms={}
        for pat,body,_ in n.arms:
            if pat[0]=="any": arms.setdefault(True,body); arms.setdefault(False,body); break
            if pat[0]!="lit" or not isinstance(pat[1],bool): return None
            arms.setdefault(pat[1],body)
        return (arms[True],arms[False]) if len(arms)==2 else None
    def jump(self,n,env,label,when):
        """Branch to label when the boolean n equals when; fall through otherwise. Evaluates
        exactly what the value lowering evaluates (and/or short-circuit the same way)."""
        c=self.c; k=n.kind
        if k=="cmp":
            imm=self.operands(n.a,n.b,env)
            if imm is None: c.cmp(9,10)
            else: c.cmpi(9,imm)
            cond={"==":0,"!=":1,"<":11,">=":10,">":12,"<=":13}[n.op]
            c.branch(label,"cond",cond if when else cond^1)
        elif k=="not": self.jump(n.a,env,label,not when)
        elif k in ("and","or"):
            if (k=="and")!=when: self.jump(n.a,env,label,when); self.jump(n.b,env,label,when)
            else: skip=c.unique(); self.jump(n.a,env,skip,not when); self.jump(n.b,env,label,when); c.mark(skip)
        elif k=="bool":
            if (n.value in (True,"true"))==when: c.branch(label)
        else: self.expr(n,env); c.branch(label,"nonzero" if when else "zero",0)
    def body(self,items,env):
        env=env.copy(); result=None
        for it in items:
            require(it.kind in ("bind","stmt"),"unsupported native statement "+it.kind)
            self.expr(it.expr,env)
            if it.kind=="bind":
                require(it.name not in env and it.name not in self.defs and it.name not in CAPS,"duplicate/reserved binding")
                env[it.name]=self.save()
            result=it
        require(result is not None,"empty native body")
    def expr(self,n,env):
        c=self.c; k=n.kind
        if k in ("int","bool","char"):
            v=ord(n.value) if k=="char" else int(n.value); require(-(1<<63)<=v<(1<<63),"int64 literal"); c.mov(0,v)
        elif k=="name":
            require(n.name in env,"unknown value "+n.name); c.ld(0,31,env[n.name])
        elif k=="block": self.body(n.items,env)
        elif OPTIMIZE and k=="cmp":
            imm=self.operands(n.a,n.b,env)
            if imm is None: c.cmp(9,10)
            else: c.cmpi(9,imm)
            cond={"==":0,"!=":1,"<":11,">=":10,">":12,"<=":13}[n.op]
            c.cset(cond)
        elif k in ("bin","cmp"):
            if OPTIMIZE:
                imm=self.operands(n.a,n.b,env)
                if imm is not None:
                    if n.op in ("+","-"):   # adds/subs x0,x9,#imm then the same overflow check
                        c.addsub_flags(n.op=="+",imm); c.branch("native_fault","cond",6)
                        return
                    c.mov(10,imm)
            else:
                self.expr(n.a,env); a=self.save(); self.expr(n.b,env); c.reg(10,0); c.ld(9,31,a)
            op=n.op
            if op in ("+","-"):
                c.addsub_flags(op=="+"); c.branch("native_fault","cond",6)
            elif op=="*":
                c.mul_checked()
            elif op in ("//","%"):
                c.branch("native_fault","zero",10)
                # Euclidean division: a=b*q+r, 0<=r<abs(b). Hardware
                # division truncates toward zero. Correct a negative remainder
                # without abs(a), abs(b), or a possibly overflowing checked
                # product. Handle MIN/-1 before x64 idiv can trap.
                signed,normal,negative,output,end=c.unique(),c.unique(),c.unique(),c.unique(),c.unique()
                # Preserve the short common path for nonnegative operands.
                c.cmpi(9,0); c.branch(signed,"cond",11)
                c.cmpi(10,0); c.branch(signed,"cond",11)
                c.op("sdiv",0,9,10)
                if op=="%": c.op("mul",11,0,10); c.op("sub",0,9,11)
                c.branch(end); c.mark(signed)
                c.mov(12,-1); c.cmp(10,12); c.branch(normal,"cond",1)
                c.mov(12,-(1<<63)); c.cmp(9,12); c.branch(normal,"cond",1)
                if op=="//": c.branch("native_fault")
                else: c.mov(0,0); c.branch(end)
                c.mark(normal)
                c.op("sdiv",0,9,10)
                c.op("mul",11,0,10); c.op("sub",12,9,11)
                c.cmpi(12,0); c.branch(output,"cond",10)
                c.cmpi(10,0); c.branch(negative,"cond",11)
                if op=="//": c.imm(0,0,1,True)
                else: c.op("add",12,12,10)
                c.branch(output); c.mark(negative)
                if op=="//": c.imm(0,0,1)
                else: c.op("sub",12,12,10)
                c.mark(output)
                if op=="%": c.reg(0,12)
                c.mark(end)
            elif k=="cmp":
                c.cmp(9,10); cond={"==":0,"!=":1,"<":11,">=":10,">":12,"<=":13}[op]
                yes,end=c.unique(),c.unique(); c.branch(yes,"cond",cond); c.mov(0,0); c.branch(end); c.mark(yes); c.mov(0,1); c.mark(end)
            else: raise ValueError("unsupported operator "+op)
        elif k=="neg":
            self.expr(n.a,env); c.neg_flags(); c.branch("native_fault","cond",6)
        elif k in ("and","or"):
            end=c.unique(); self.expr(n.a,env); c.branch(end,"zero" if k=="and" else "nonzero",0); self.expr(n.b,env); c.mark(end)
        elif k=="not":
            self.expr(n.a,env); yes,end=c.unique(),c.unique(); c.branch(yes,"zero",0); c.mov(0,0); c.branch(end); c.mark(yes); c.mov(0,1); c.mark(end)
        elif k=="match" and OPTIMIZE and self.boolarms(n):
            yes,no=self.boolarms(n); other,end=c.unique(),c.unique()
            self.jump(n.subject,env,other,False); self.expr(yes,env); c.branch(end)
            c.mark(other); self.expr(no,env); c.mark(end)
        elif k=="match":
            self.expr(n.subject,env); subject=self.save(); end=c.unique(); exhaustive=False
            for pat,body,_ in n.arms:
                require(pat[0] in ("lit","litch","any"),"unsupported native pattern")
                nxt=c.unique()
                if pat[0]!="any":
                    require(isinstance(pat[1],(int,bool)) or pat[0]=="litch","native pattern type")
                    c.ld(9,31,subject); c.mov(10,ord(pat[1]) if pat[0]=="litch" else int(pat[1])); c.cmp(9,10); c.branch(nxt,"cond",1)
                else: exhaustive=True
                self.expr(body,env); c.branch(end); c.mark(nxt)
            if not exhaustive: c.branch("native_fault")
            c.mark(end)
        elif k=="call" and n.fn=="until":
            require(len(n.args)==4,"native until arity")
            pred,step,initial,bound=n.args
            require(pred.kind=="lam" and step.kind=="lam" and len(pred.params)==1 and len(step.params)==1,"native until form")
            # Preserve source argument order; lambda captures are immutable slots.
            self.expr(initial,env); state=self.save()
            self.expr(bound,env); maximum=self.save()
            c.cmpi(0,0); c.branch("native_fault","cond",11)
            c.mov(0,0); count=self.save()
            loop,end=c.unique(),c.unique(); c.mark(loop)
            scope=env.copy(); scope[pred.params[0]]=state
            self.body(pred.body,scope); c.branch(end,"nonzero",0)
            c.ld(9,31,count); c.ld(10,31,maximum); c.cmp(9,10); c.branch("native_fault","cond",10)
            scope=env.copy(); scope[step.params[0]]=state
            self.body(step.body,scope); c.st(0,31,state)
            c.ld(9,31,count); c.imm(9,9,1); c.st(9,31,count); c.branch(loop)
            c.mark(end); c.ld(0,31,state)
        elif k=="call" and n.fn=="fold":
            require(len(n.args)==3 and n.args[1].kind=="range" and n.args[2].kind=="lam","native fold shape")
            initial,rng,lam=n.args; require(rng.step is None and len(lam.params)==2,"native fold form")
            self.expr(initial,env); acc=self.save(); self.expr(rng.lo,env); index=self.save(); self.expr(rng.hi,env); hi=self.save()
            loop,end=c.unique(),c.unique(); c.mark(loop); c.ld(9,31,index); c.ld(10,31,hi); c.cmp(9,10); c.branch(end,"cond",12)
            c.ld(11,31,index); c.cmpi(11,0); c.branch("native_fault","cond",11)
            c.mov(12,1000000); c.cmp(11,12); c.branch("native_fault","cond",8)
            scope=env.copy(); scope[lam.params[0]]=acc; scope[lam.params[1]]=index
            self.body(lam.body,scope); c.st(0,31,acc); c.ld(9,31,index); c.imm(9,9,1); c.st(9,31,index); c.branch(loop); c.mark(end); c.ld(0,31,acc)
        elif k=="call":
            if n.fn in ("band","shr"):
                require(len(n.args)==2,"bit arity"); self.expr(n.args[0],env); a=self.save(); self.expr(n.args[1],env); c.reg(10,0); c.ld(9,31,a)
                if n.fn=="shr":
                    # AXIOM: shr(a, k) = floor(a / 2^k) for every k in N (manual 11b): an arithmetic
                    # shift, and any count past 63 gives the same as 63 (0 or -1). k < 0 fails.
                    big=c.unique(); c.cmpi(10,0); c.branch("native_fault","cond",11)
                    c.cmpi(10,63); c.branch(big,"cond",9); c.mov(10,63); c.mark(big)
                c.op("and" if n.fn=="band" else "asr",0,9,10)
            else:
                arity=CAPS.get(n.fn)
                if n.fn in ("native_load","native_store"): require(BUFFER_WORDS>0,"native buffer not enabled")
                if arity is None:
                    require(n.fn in self.defs,"unsupported native capability "+n.fn); arity=len(self.defs[n.fn].params); self.graph[self.current].add(n.fn)
                require(len(n.args)==arity,"native call arity")
                if OPTIMIZE and n.fn in self.constants:
                    self.expr(self.constants[n.fn],env)
                elif OPTIMIZE and n.fn in ("native_load","native_store"):
                    # Evaluate arguments once and in source order. The unsigned
                    # comparison rejects negative indices as well as >= size.
                    self.expr(n.args[0],env)
                    if n.fn=="native_store":
                        index=self.save(); self.expr(n.args[1],env); c.reg(1,0); c.ld(0,31,index)
                    c.mov(10,BUFFER_WORDS); c.cmp(0,10); c.branch("native_fault","cond",2)
                    c.adr(9,"buffer")
                    c.index_addr()
                    if n.fn=="native_load": c.ld(0,9)
                    else: c.st(1,9); c.mov(0,0)
                else:
                    slots=[]
                    for arg in n.args: self.expr(arg,env); slots.append(self.save())
                    for i,s in enumerate(slots): c.ld(i,31,s)
                    c.call(n.fn if n.fn in CAPS else "axiom:"+n.fn)
        else: raise ValueError("unsupported native expression "+k)
    def compile(self):
        self.c.app_entries=frozenset(self.defs)
        c=self.c
        for name,d in self.defs.items():
            self.current=name; c.context="AXIOM function "+name; self.slot=8 if OPTIMIZE else 96; c.mark("axiom:"+name)
            if OPTIMIZE:
                # Scalar codegen uses only caller-saved x0..x12. Preserve LR
                # for calls, not the platform adapter's x19..x28 registers.
                start=c.frame_open()
            else: c.enter(4080)
            env={}
            for i,(p,_,_) in enumerate(d.params): env[p]=self.save(i)
            # Platform/test entry calls must satisfy the same scalar domains as
            # AXIOM callers. Save all arguments before using operand scratch.
            for p,t,_ in d.params:
                if t[1]!='I':
                    c.ld(9,31,env[p])
                    if t[1]=='N': c.cmpi(9,0); c.branch('native_fault','cond',11)
                    else: c.cmpi(9,1 if t[1]=='B' else 255); c.branch('native_fault','cond',8)
            self.body(d.body,env)
            if OPTIMIZE:
                frame=align(self.slot,16); require(frame<4096,"native frame limit")
                c.frame_close(start,frame)
            else: c.leave(4080)
        for name in OPTIONAL_ARITY:                        # optional entries
            if name not in self.defs: c.mark("axiom:"+name); c.mov(0,0); c.ret()
        def walk(n,seen):
            require(n not in seen,"recursive native calls unsupported")
            for child in self.graph[n]: walk(child,seen|{n})
        for n in self.defs: walk(n,set())
        self.check_effects()
    def check_effects(self):
        """Consume shared inferred contracts; never maintain a second effect checker."""
        self.uses=frozenset(effect for key,sp in self.checked.specs.items()
                            if key[0] in self.defs for effect in sp.E)

def elf(c):
    # Android-compatible ET_DYN; 16 KiB aligned R/RX/RW, no executable writable segment.
    # The data segment starts after the code, at PAGE*8 or later for a large program; ADR reach
    # (ADRP page-relative reach) is checked when labels resolve.
    global DATA,STATE,FRAME
    grow=4*(len(c.words)+3*len(c.faults))+sum(len(m)+8 for _,m in c.faults)+64
    DATA=max(PAGE*8,align(TEXT+grow,PAGE)); STATE=DATA+4096; FRAME=DATA+8192+align(BUFFER_WORDS*8,PAGE)
    strings=bytearray(b"\0")
    def string(s): at=len(strings); strings.extend(s.encode()+b"\0"); return at
    lib=string("libandroid.so"); log=string("liblog.so"); dl=string("libdl.so"); soname=string("libaxiom_native.so")
    names=[string("ANativeActivity_onCreate")]+[string(s) for s in IMPORTS]
    syms=bytearray(bytes(24))
    syms.extend(struct.pack("<IBBHQQ",names[0],0x12,0,1,c.labels["ANativeActivity_onCreate"],0))
    for n in names[1:]: syms.extend(struct.pack("<IBBHQQ",n,0x12,0,0,0,0))
    ro=bytearray(bytes(1024))
    def append(b,alignment=8):
        while len(ro)%alignment: ro.append(0)
        off=len(ro); ro.extend(b); return off
    str_off=append(strings); sym_off=append(syms)
    count=2+len(IMPORTS); has=struct.pack("<II",1,count)+struct.pack("<I",1)+b"".join(struct.pack("<I",i+1 if 0<i<count-1 else 0) for i in range(count))
    hash_off=append(has)
    rel=bytearray()
    for i,name in enumerate(IMPORTS):
        off=DATA+i*8; c.labels["got:"+name]=off; rel.extend(struct.pack("<QQq",off,((i+2)<<32)|1025,0))
    rel_off=append(rel); c.labels["state"]=STATE; c.labels["frame"]=FRAME; c.labels["buffer"]=DATA+8192
    dynamic=[(1,lib),(1,log),(1,dl),(14,soname),(5,str_off),(10,len(strings)),(6,sym_off),(11,24),(4,hash_off),(7,rel_off),(8,len(rel)),(9,24),(30,8),(0x6ffffffb,1),(0,0)]
    dyn= b"".join(struct.pack("<QQ",*p) for p in dynamic)
    dyn_off=DATA+1024
    code=c.finish(); require(TEXT+len(code)<DATA,"native text exceeds reserved segment")
    rw=bytearray(8192); rw[1024:1024+len(dyn)]=dyn
    ident=b"\x7fELF"+bytes((2,1,1,0))+bytes(8)
    ph=[(1,4,0,0,0,len(ro),len(ro),PAGE),
        (1,5,TEXT,TEXT,TEXT,len(code),len(code),PAGE),
        (1,6,DATA,DATA,DATA,len(rw),FRAME-DATA+FRAMES*FRAME_BYTES,PAGE),
        (2,6,dyn_off,dyn_off,dyn_off,len(dyn),len(dyn),8),
        (0x6474e551,6,0,0,0,0,0,16)]
    image=ro.ljust(TEXT,b"\0")+code
    image=image.ljust(DATA,b"\0")+rw
    # Section table for standard independent readelf/nm audits.
    sections=[("",0,0,0,0,0,0,0,0,0),
      (".text",1,6,TEXT,TEXT,len(code),0,0,4,0),
      (".dynstr",3,2,str_off,str_off,len(strings),0,0,1,0),
      (".dynsym",11,2,sym_off,sym_off,len(syms),2,1,8,24),
      (".hash",5,2,hash_off,hash_off,len(has),3,0,8,4),
      (".rela.dyn",4,2,rel_off,rel_off,len(rel),3,0,8,24),
      (".dynamic",6,3,dyn_off,dyn_off,len(dyn),2,0,8,16),
      (".data",1,3,DATA,DATA,len(rw),0,0,8,0)]
    shstrings=bytearray(b"\0"); snames={}
    for s in sections[1:]+[(".shstrtab",)]: snames[s[0]]=len(shstrings); shstrings.extend(s[0].encode()+b"\0")
    shstr_off=len(image); image.extend(shstrings); sections.append((".shstrtab",3,0,0,shstr_off,len(shstrings),0,0,1,0))
    shoff=align(len(image),8); image=image.ljust(shoff,b"\0")
    for name,*fields in sections: image.extend(struct.pack("<IIQQQQIIQQ",snames.get(name,0),*fields))
    header=struct.pack("<16sHHIQQQIHHHHHH",ident,3,183,1,0,64,shoff,0,64,56,len(ph),64,len(sections),8)
    image[:64]=header
    for i,p in enumerate(ph): image[64+i*56:64+(i+1)*56]=struct.pack("<IIQQQQQQ",*p)
    return bytes(image)
def engine_modules():
    """axc and the bytecode backend (core/native/arm64). That backend has a module named direct as well;
    it is imported under that name only while the backend loads, then this module is direct again."""
    import importlib
    mine=sys.modules.get("direct"); arm=str(ROOT/"core"/"native"/"arm64")
    try:
        sys.modules.pop("direct",None); sys.path.insert(0,arm)
        bn=importlib.import_module("bytecode_native")
    finally:
        sys.path.remove(arm)
        if mine is not None: sys.modules["direct"]=mine
        else: sys.modules.pop("direct",None)
    import axc
    return axc,bn
ENTRIES=("ui_init","ui_frame","ui_touch",*OPTIONAL_ARITY)
class EngineProgram:
    """An app compiled by AXIOM's own compiler (axc) and native engine (bytecode_native, library mode):
    the same bytecode, facts, memory (reference-counted objects in chunks anywhere) and failures as
    every other AXIOM target. The platform calls the ui_* entries through wrappers that run them on
    the engine's own stack with x28 = the engine's floor, one thread at a time."""
    def __init__(self,source,name="app.axc",expose=()):
        """expose: more functions the platform side may call as axiom:<name> (tests; "all": every one)."""
        axc,bn=engine_modules()
        if not __import__("re").search(r"^main\s*=",source,__import__("re").M): source+="\nmain = 0\n"
        try:
            checked=axc.Compiler(source,name)
            check_event_contracts(checked)
            data=checked.compile(annex=True)
        except axc.CompileError as e: raise ValueError("axc: %s"%e)
        funcs,consts,annex=bn.F.decode(data); names=annex.get("names") or []
        arity={names[f.index]:f.nparams for f in funcs if 0<f.index<len(names)}
        if expose=="all": expose=sorted(arity)
        self.arity=arity; self.names=list(ENTRIES)+[n for n in expose if n not in ENTRIES]
        require(all(n in arity and arity[n]<=8 for n in self.names[len(ENTRIES):]),"exposed functions: defined, at most 8 values")
        require(all(n in arity for n in ("ui_init","ui_frame","ui_touch")),"missing UI entries")
        require([arity[n] for n in ("ui_init","ui_frame","ui_touch")]==[0,0,3 if TOUCH_EVENTS else 2],"UI entry arity")
        require(arity.get("ui_move",3)==3,"ui_move(x,y,gesture) takes 3 values")
        for n,count in OPTIONAL_ARITY.items(): require(arity.get(n,count)==count,n+" entry arity")
        calls={code:name for name,(code,_,_,_) in bn.APP_CALLS.items()}
        used={calls[a[1]] for f in funcs for at,e,a in f.ins if e["name"]=="APP"}
        require(BUFFER_WORDS>0 or not used&{"native_load","native_store"},"native buffer not enabled")
        self.uses=frozenset(e for n in used for e in bn.APP_CALLS[n][2])
        try:
            self.code,self.entries,self.externs=bn.Compiler(data,library=self.names).compile_library()
        except bn.CompileError as e: raise ValueError("native engine: %s"%e)
        self.bn=bn
    def emit(self,c):
        c.app_entries=frozenset(self.arity)
        bn=self.bn; base=len(c.words)
        c.words.extend(struct.unpack("<%dI"%(len(self.code)//4),self.code))
        for name,off in self.entries.items(): c.labels["engine:"+name]=TEXT+4*base+off
        for off,label in self.externs: c.fix.append((base+off//4,label,"bl",0))
        # The GPU host (library mode) asks the app for its slot and for dlopen/dlsym (libdl.so), with
        # which it opens libvulkan.so on first use; no Vulkan: every site runs on the CPU.
        c.mark("gpu_slot"); global_(c,0); c.mov(9,GPU_SLOT); c.op("add",0,0,9); c.ret()
        for name in ("dlopen","dlsym"):
            c.mark("gpu_"+name); c.adr(16,"got:"+name); c.ld(16,16); c.emit(0xd61f0200)   # br x16
        # What the app can see (native_get): slot 30 counts the GPU's answers, slot 31 says how the
        # GPU started: 0 not tried yet, 1 ready, 2 no usable GPU (+4 when it has 64-bit integers).
        c.mark("gpu_status"); global_(c,9)
        c.emit(0xd37ef421)                                  # lsl x1, x1, #2
        c.op("add",0,0,1); c.st(0,9,256+8*31); c.ret()
        c.mark("gpu_answered"); global_(c,9); c.ld(10,9,256+8*30); c.emit(0x9100054a)   # add x10, x10, #1
        c.st(10,9,256+8*30); c.ret()
        # Slot 29: the GPU host's latest step (core/gpu/host_arm64.py Host.step). Until the GPU's first
        # answer an app with files also gets it in word 0 of file 9: a driver that crashes the app
        # leaves word of where for the next start.
        c.mark("gpu_step"); global_(c,9); c.st(0,9,256+8*29)
        if device.files(self.uses):
            done=c.unique(); c.ld(10,9,256+8*30); c.branch(done,"nonzero",10)
            c.emit(0xa9bf7bfd)                                  # stp x29, x30, [sp, #-16]!
            c.reg(2,0); c.mov(0,9); c.mov(1,0); c.call("device_file_write")
            c.emit(0xa8c17bfd)                                  # ldp x29, x30, [sp], #16
            c.mark(done)
        c.ret()
        c.faults.append(("engine_fail","AXIOM failure (a need, FAIL, division by zero or a negative N)"))
        c.faults.append(("engine_beyond","exact result beyond this native realization (int64, native stack or memory)"))
        span=bn.ARENA_BYTES+bn.GUARD+bn.STACK_BYTES
        for name in self.names:
            c.mark("axiom:"+name)
            if name not in self.entries: c.mov(0,0); c.ret(); continue
            n=self.arity[name]
            c.enter()
            for i in range(n): c.reg(19+i,i)                      # the arguments, kept in x19..x26
            c.call("engine_lock")
            global_(c,9); c.ld(28,9,ENGINE); ready=c.unique(); c.branch(ready,"nonzero",28)
            c.call("engine_start"); c.mark(ready)
            c.emit(0x910003fb)                                    # mov x27,sp: the caller's stack
            c.mov(9,bn.STACK_BYTES); c.op("add",9,28,9); c.emit(0x9100013f)   # mov sp,x9: the engine's own
            for i in range(n): c.reg(i,19+i)
            c.call("engine:"+name)
            c.emit(0x9100037f)                                    # mov sp,x27
            c.reg(19,0); c.call("engine_unlock"); c.reg(0,19); c.leave()
        # The engine's memory, made by the first entry (as bytecode_native's start): reserved, pages made on
        # first touch. [x0, +ARENA) the first chunk | [+ARENA, +GUARD) TOP, LIMIT, free lists, never stack
        # | x28 = floor | the engine's stack.
        c.mark("engine_start"); c.mov(0,0); c.mov(1,span); c.mov(2,3); c.mov(3,0x22|0x4000); c.mov(4,-1); c.mov(5,0); syscall(c,222)
        c.mov(9,-4096); c.cmp(0,9); c.branch("engine_beyond","cond",2)
        c.mov(9,bn.ARENA_BYTES+bn.GUARD); c.op("add",28,0,9)
        c.emit(0xf8000000|((bn.TOP&0x1ff)<<12)|(28<<5)|0)       # stur x0,[x28,#TOP]
        c.mov(9,bn.ARENA_BYTES); c.op("add",9,0,9); c.emit(0xf8000000|((bn.LIMIT&0x1ff)<<12)|(28<<5)|9)
        global_(c,9); c.st(28,9,ENGINE); c.ret()
        # One thread at a time in AXIOM code (onCreate's ui_init can meet an older render thread's frame).
        c.mark("engine_lock"); again,free=c.unique(),c.unique(); global_(c,9); c.imm(10,9,LOCK)
        c.mark(again); ldaxr(c,11,10); c.branch(free,"zero",11)
        c.emit(0xd503305f); c.mov(8,124); c.emit(0xd4000001); c.branch(again)      # clrex; sched_yield
        c.mark(free); c.mov(11,1); stlxr(c,12,11,10); c.branch(again,"nonzero",12); c.ret()
        c.mark("engine_unlock"); global_(c,9); c.imm(10,9,LOCK); stlr(c,31,10); c.ret()
def compile_source(source,engine=False):
    c=A64()
    if engine: program=EngineProgram(source); program.emit(c)
    else: program=ScalarCompiler(c,source); program.compile()
    platform(c,program.uses); return elf(c)
def manifest(uses,package,label,debuggable=False):
    """AndroidManifest.xml for a native AXIOM app. An app that reads the screen (@Screen) turns with
    the device; otherwise it stays portrait, as it cannot adapt."""
    from html import escape
    package,label=escape(package,quote=True),escape(label,quote=True)
    turn="fullSensor" if "@Screen" in uses else "portrait"
    debug=' android:debuggable="true"' if debuggable else ""
    # Location (@Place): Android shows its permission prompt when the app first asks.
    perms="".join(' <uses-permission android:name="%s"/>\n'%p for p in device.place.PERMISSIONS) if "@Place" in uses else ""
    return ('<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="%s" android:versionCode="1" android:versionName="0.3-native-preview">\n'
      ' <uses-sdk android:minSdkVersion="28" android:targetSdkVersion="35"/>\n'+perms+
      ' <application android:hasCode="false" android:extractNativeLibs="false" android:label="%s" android:allowBackup="false"%s android:theme="@android:style/Theme.Material.NoActionBar.Fullscreen">\n'
      '  <activity android:name="android.app.NativeActivity" android:exported="true" android:enableOnBackInvokedCallback="false" android:screenOrientation="%s" android:configChanges="orientation|keyboardHidden|screenSize|screenLayout|density|uiMode">\n'
      '   <meta-data android:name="android.app.lib_name" android:value="axiom_native"/>\n'
      '   <intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter>\n'
      '  </activity>\n </application>\n</manifest>\n')%(package,label,debug,turn)
def main():
    global TOUCH_EVENTS,FPS_CAP,BUFFER_WORDS
    p=argparse.ArgumentParser(); p.add_argument("source",type=Path); p.add_argument("-o",required=True,type=Path)
    p.add_argument("--frame",default="160x128",help="logical frame WxH (W a multiple of 4)"); p.add_argument("--touch-events",action="store_true"); p.add_argument("--fps-cap",type=int,default=0); p.add_argument("--source-prefix",type=Path,action="append",default=[]); p.add_argument("--buffer-words",type=int,default=0)
    p.add_argument("--engine",action="store_true",help="compile with AXIOM's own compiler and native engine (axc, bytecode_native) instead of the scalar profile")
    p.add_argument("--manifest",type=Path,help="also write the app's AndroidManifest.xml here")
    p.add_argument("--package",default="nl.perry3d.axiom.ui.nativeapp"); p.add_argument("--label",default="AXIOM Native")
    p.add_argument("--debuggable",action="store_true",help="manifest: debuggable (emulator checks read app files with run-as)")
    a=p.parse_args()
    require(0<=a.buffer_words<=MAX_BUFFER_WORDS,"native buffer words"); BUFFER_WORDS=a.buffer_words
    require(0<=a.fps_cap<=240,"fps cap"); TOUCH_EVENTS=a.touch_events; FPS_CAP=a.fps_cap
    fw,fh=(int(v) for v in a.frame.split("x")); set_frame(fw,fh)
    source='\n'.join(p.read_text() for p in [*a.source_prefix,a.source]); image=compile_source(source,a.engine); a.o.parent.mkdir(parents=True,exist_ok=True); a.o.write_bytes(image)
    if a.manifest:
        if a.engine: program=EngineProgram(source)
        else: program=ScalarCompiler(A64(),source); program.compile()
        a.manifest.parent.mkdir(parents=True,exist_ok=True); a.manifest.write_text(manifest(program.uses,a.package,a.label,a.debuggable))
if __name__=="__main__": main()
