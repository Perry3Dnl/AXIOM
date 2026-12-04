"""Execute emitted machine instructions in Unicorn on hosted CI; no app VM or C harness."""
import sys,struct,unittest,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from direct import *
from axc_parse import CompileError
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM,UC_HOOK_CODE,UC_HOOK_INTR
from unicorn.arm64_const import *
REG=[UC_ARM64_REG_X0+i for i in range(29)] # x29/x30 use separate constants below
BASE=0x1000000
class Machine:
    def __init__(self,src):
        self.c=A64(); program=ScalarCompiler(self.c,src); program.compile(); platform(self.c,program.uses)
        image=elf(self.c); self.uc=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
        self.uc.mem_map(BASE,0x80000); self.uc.mem_write(BASE,image)
        self.uc.mem_write(BASE+FRAME,bytes(FRAMES*FRAME_BYTES))
        for off,val in ((SHOWN,1),(READY,2)): self.uc.mem_write(BASE+STATE+off,struct.pack("<Q",val))   # the loader zero-fills memsz beyond filesz
        self.uc.mem_map(0x2000000,0xc00000); self.uc.mem_map(0x3000000,0x20000); self.uc.mem_map(0x4000000,4096)
        self.clock=1000000000; self.fault=False
        self.uc.hook_add(UC_HOOK_INTR,self.interrupt)
        self.uc.hook_add(UC_HOOK_CODE,self.step)
        self.state=BASE+STATE
        for off,val in ((32,0x2000000),(40,160),(48,128),(56,160),(64,1)):
            self.uc.mem_write(self.state+off,struct.pack("<Q",val))
        self.fake={}; self.logs=[]; self.dirty_int=False; self.uc.mem_map(0x5000000,0x1000)
        self.platform_stubs({})
    def text(self,at): return bytes(self.uc.mem_read(at,200)).split(b"\0")[0].decode()
    def platform_stubs(self,handlers):
        """Point the GOT at stub addresses; each stub runs a Python model of the Android call."""
        handlers={"__android_log_write":lambda prio,tag,msg,*_:self.logs.append((prio,self.text(tag),self.text(msg))),**handlers}
        for i,name in enumerate(IMPORTS):
            at=0x5000000+i*4; self.uc.mem_write(BASE+self.c.labels["got:"+name],struct.pack("<Q",at))
            self.fake[at]=handlers.get(name)
    def step(self,uc,at,size,user):
        if at==0x4000000: uc.emu_stop()
        elif at in self.fake:
            h=self.fake[at]; assert h is not None,"unexpected platform call"
            args=[uc.reg_read(REG[i]) for i in range(4)]
            r=(h(*args) or 0)&((1<<64)-1)
            if r<(1<<32) and self.dirty_int: r|=0xdead000000000000   # only w0 is defined for C int results
            uc.reg_write(UC_ARM64_REG_X0,r)
            uc.reg_write(UC_ARM64_REG_PC,uc.reg_read(UC_ARM64_REG_X30))
    def interrupt(self,uc,no,user):
        call=uc.reg_read(UC_ARM64_REG_X8)
        if call==113:
            ptr=uc.reg_read(UC_ARM64_REG_X1)
            uc.mem_write(ptr,struct.pack("<qq",self.clock//1000000000,self.clock%1000000000))
            uc.reg_write(UC_ARM64_REG_X0,0); self.clock+=1000000
        elif call==94 or call==93: self.fault=True; uc.emu_stop()
        else: raise AssertionError("unexpected syscall "+str(call))
    def call(self,name,*args):
        self.uc.reg_write(UC_ARM64_REG_SP,0x301f000); self.uc.reg_write(UC_ARM64_REG_X30,0x4000000)
        for i,v in enumerate(args): self.uc.reg_write(REG[i],v&((1<<64)-1))
        self.fault=False
        self.uc.emu_start(BASE+self.c.labels[name],0x4000000,count=10000000)
        return self.uc.reg_read(UC_ARM64_REG_X0)
    def get(self,i): return struct.unpack("<Q",self.uc.mem_read(self.state+256+i*8,8))[0]
    def word(self,off): return struct.unpack("<Q",self.uc.mem_read(self.state+off,8))[0]
    def frame_at(self,i): return BASE+self.c.labels["frame"]+i*FRAME_BYTES
    def pixel(self,x,y): return tuple(self.uc.mem_read(self.frame_at(self.word(WRITE))+(y*160+x)*4,4))
    def frame(self): return bytes(self.uc.mem_read(self.frame_at(self.word(WRITE)),FRAME_BYTES))
APP=(ROOT/"ui/platforms/android-native/lab.axc").read_text()
class NativeTests(unittest.TestCase):
    def test_real_axiom_ui_and_touches(self):
        m=Machine(APP); m.call("axiom:ui_init"); self.assertEqual(m.get(2),1)
        m.call("axiom:ui_frame"); self.assertFalse(m.fault)
        self.assertEqual(m.pixel(8,36),(80,223,192,255))
        self.assertEqual(m.pixel(16,36),(22,36,58,255))
        for expected in (2,4,8,16,16):
            m.call("axiom:ui_touch",110,84); self.assertEqual(m.get(2),expected)
        m.call("axiom:ui_touch",14,108); self.assertEqual(m.get(3),1)
        m.call("axiom:ui_touch",10,84); self.assertEqual(m.get(1),1)
        m.clock+=10000000; m.call("axiom:ui_frame"); self.assertEqual(m.get(0),1)
        self.assertEqual(m.pixel(8,36),(226,235,246,255))
        m.call("axiom:ui_frame"); self.assertEqual(m.get(0),1)        # under 8 ms later: same step
        m.clock+=10000000; m.call("axiom:ui_frame"); self.assertEqual(m.get(0),2)
        self.assertEqual(m.pixel(8,36),(22,36,58,255))
        m.call("axiom:ui_touch",10,84); m.clock+=10000000; m.call("axiom:ui_frame"); self.assertEqual(m.get(0),2)
        m.call("axiom:ui_touch",60,84); self.assertEqual(m.get(2),8)
        m.call("axiom:ui_touch",76,97); self.assertEqual(m.get(2),8)
    def test_checked_arithmetic_failures_and_exact_results(self):
        template="ui_init() = 0\nui_touch(x:I,y:I) = 0\nui_frame() = %s\n"
        for expr,expected in (("9*7+3",66),("fold(0,0..9,(a,i) -> a+i)",45),("23//5",4),("23%5",3),("shr(64,3)",8),("-7",-7)):
            m=Machine(template%expr); result=m.call("axiom:ui_frame"); self.assertFalse(m.fault,expr)
            self.assertEqual(result,expected&((1<<64)-1),expr)
        for expr in ("9223372036854775807+1","-9223372036854775808-1","9223372036854775807*2","-(-9223372036854775808)","1//0","(-1)//2","shr(1,64)","native_set(32,0)","native_fill(159,0,2,1,0)"):
            m=Machine(template%expr); m.call("axiom:ui_frame"); self.assertTrue(m.fault,expr)
            self.assertEqual(len(m.logs),1,expr); prio,tag,msg=m.logs[0]
            self.assertEqual((prio,tag),(6,"AXIOM")); self.assertRegex(msg,r"^AXIOM native fault \d+ \(direct.py line \d+",expr)
    def window(self,m,W,H,stride,full,rects,posted):
        def lock(win,buf,rect,*_):
            r=struct.unpack("<iiii",m.uc.mem_read(rect,16)); rects.append(r)
            if full: m.uc.mem_write(rect,struct.pack("<iiii",0,0,W,H))
            m.uc.mem_write(buf,struct.pack("<iiiiQ",W,H,stride,1,0x2000000)); return 0
        m.platform_stubs({"ANativeWindow_getWidth":lambda *a:W,"ANativeWindow_getHeight":lambda *a:H,
            "ANativeWindow_lock":lock,"ANativeWindow_unlockAndPost":lambda *a:posted.append(1)})
        m.dirty_int=True; m.uc.mem_write(m.state,struct.pack("<Q",0x1234))
    def test_fill_frame_then_scaled_present_exact(self):
        # Every width 0..9 hits the 4-pixel STP path and the single-pixel tail of the frame fill.
        src="ui_init() = 0\nui_touch(x:I,y:I) = 0\nui_frame() = fold(0,0..9,(a,w) -> native_fill(w*15,w*3,w,3,4278190080+w))\n"
        frame=bytearray(160*128*4)
        for w in range(10):
            for y in range(w*3,w*3+3):
                for x in range(w*15,w*15+w): frame[(y*160+x)*4:(y*160+x)*4+4]=struct.pack("<I",4278190080+w)
        for W,H,P in ((490,400,503),(160,128,160),(1116,2484,1120),(700,620,704)):
            m=Machine(src); m.call("axiom:ui_frame"); self.assertFalse(m.fault)
            self.assertEqual(m.frame(),bytes(frame)); m.call("publish")
            rects=[];posted=[]; self.window(m,W,H,P,False,rects,posted)
            m.uc.mem_write(0x2000000,b"\x07"*(P*H*4)); m.call("draw"); self.assertFalse(m.fault)
            S=min(W//160,H//128); OX,OY=(W-160*S)//2,(H-128*S)//2
            self.assertEqual(rects,[(OX,OY,OX+160*S,OY+128*S)]); self.assertEqual(posted,[1])
            got=bytes(m.uc.mem_read(0x2000000,P*H*4)); want=bytearray(b"\x07"*(P*H*4))
            for y in range(128*S):
                src_row=frame[(y//S)*640:(y//S+1)*640]
                row=b"".join(src_row[i*4:i*4+4]*S for i in range(160))
                at=((OY+y)*P+OX)*4; want[at:at+len(row)]=row
            self.assertEqual(got,bytes(want),(W,H,S))
    def test_draw_full_repaint_paints_margins(self):
        src="ui_init() = 0\nui_touch(x:I,y:I) = 0\nui_frame() = native_clear(4278255360)\n"
        W,H=500,420
        for full in (False,True):
            m=Machine(src); m.call("axiom:ui_frame"); m.call("publish"); posted=[]; rects=[]; self.window(m,W,H,W,full,rects,posted)
            m.uc.mem_write(0x2000000,b"\x07"*(W*H*4)); m.call("draw"); self.assertFalse(m.fault)
            S=min(W//160,H//128); OX,OY=(W-160*S)//2,(H-128*S)//2
            self.assertEqual(tuple(m.uc.mem_read(0x2000000+((OY+1)*W+OX+1)*4,4)),(0,255,0,255))
            self.assertEqual(tuple(m.uc.mem_read(0x2000000,4)),(4278255360).to_bytes(4,"little") and ((0,255,0,255) if full else (7,7,7,7)))
    def test_frame_handoff_touch_queue_and_display_rates(self):
        m=Machine(APP); m.call("axiom:ui_init")
        m.platform_stubs({"AChoreographer_getInstance":lambda *a:0x99,"AChoreographer_postFrameCallback":lambda *a:0})
        def indices():
            r=m.word(READY); i=(m.word(WRITE),m.word(SHOWN),r&3)
            self.assertEqual(sorted(i),[0,1,2],i); return r&4
        import random; rnd=random.Random(5)
        for _ in range(40):            # any interleaving keeps three distinct frames
            if rnd.random()<.5: m.call("render_step"); self.assertTrue(indices())
            else: shown=m.call("take_frame"); self.assertEqual(shown,m.word(SHOWN)); self.assertFalse(indices())
        # Touches go through the queue and are applied by the render step, in order.
        for _ in range(3): m.call("queue_touch",10,84,0)
        self.assertEqual(m.get(1),0); m.call("render_step"); self.assertEqual(m.get(1),1)
        for _ in range(17): m.call("queue_touch",10,84,0)        # more than the queue holds
        self.assertEqual(m.word(LOST),1)
        m.call("render_step"); self.assertEqual(m.get(1),0)    # CAP-1 = 15 toggles applied, the rest lost
        self.assertEqual(m.word(LOST),0)                       # drained: loss reported and cleared
        m.call("queue_touch",110,84,0); m.call("render_step"); self.assertEqual(m.get(2),2)
        # Display: shortest frame interval -> Hz once a second; frames shown counted.
        m.uc.mem_write(m.state+24,struct.pack("<Q",1)); m.call("render_step")
        t=1000000000
        for k in range(6):
            m.call("frame_callback",t); t+=8333333
        m.clock+=2000000000; m.call("frame_callback",t)
        self.assertEqual(m.get(14),120); self.assertEqual(m.get(10),0)
    def test_pointer_moves_reach_ui_move(self):
        src=("ui_init() = 0\nui_frame() = 0\nui_touch(x:I,y:I) = native_set(20,x)\n"
             "ui_move(x:I,y:I,g:I) =\n  a = native_set(21,x);\n  b = native_set(22,y);\n  c = native_set(23,g);\n  native_set(24,native_get(24)+1)\n")
        m=Machine(src)
        def pointer(x,y,g,seq):
            m.uc.mem_write(m.state+POINTER,struct.pack("<Q",((y&0xffffffff)<<32)|(x&0xffffffff)))
            m.uc.mem_write(m.state+GESTURES,struct.pack("<Q",g)); m.uc.mem_write(m.state+MOVED,struct.pack("<Q",seq))
        pointer(37,-5,2,1); m.call("render_step")
        self.assertEqual([m.get(i) for i in (21,23,24)],[37,2,1]); self.assertEqual(m.get(22),(-5)&((1<<64)-1))
        m.call("render_step"); self.assertEqual(m.get(24),1)            # no new position: not called again
        pointer(150,90,2,2); m.call("queue_touch",11,12,0); m.call("render_step")
        self.assertEqual([m.get(i) for i in (21,22,24,20)],[150,90,2,11])
        m=Machine(APP); m.call("axiom:ui_init"); pointer(1,1,1,1); m.call("render_step"); self.assertFalse(m.fault)   # no ui_move: ignored
    def test_pointer_queue_shared_overflow_rule(self):
        """INTERFACE.md "Pointer input": CAP-1 normal entries, a reserved cancel, sticky loss."""
        from unicorn.arm64_const import UC_ARM64_REG_S0
        src=("ui_init() = 0\nui_frame() = 0\nui_touch(x:I,y:I) = native_set(1,native_get(1)+1)\n"
             "ui_cancel() = native_set(2,native_get(2)+1)\nui_lost() = native_set(3,native_get(3)+1)\n"
             "ui_move(x:I,y:I,g:I) = native_set(4,x)\n")
        m=Machine(src); events=[]; finished=[]
        def get_event(q,out,*_):
            if not events: return 0xffffffff
            m.uc.mem_write(out,struct.pack("<Q",0x77)); return 0
        def coordinate(i):
            def f(*_):
                m.uc.reg_write(UC_ARM64_REG_S0,struct.unpack("<I",struct.pack("<f",float(events[0][i])))[0]); return 0
            return f
        def action(*_): return events[0][0]
        def finish(q,e,handled,*_): finished.append((events.pop(0)[0],handled))
        m.platform_stubs({"AInputQueue_getEvent":get_event,"AInputQueue_preDispatchEvent":lambda *a:0,
            "AInputEvent_getType":lambda *a:2,"AMotionEvent_getAction":action,
            "AMotionEvent_getX":coordinate(1),"AMotionEvent_getY":coordinate(2),"AInputQueue_finishEvent":finish})
        m.uc.mem_write(m.state+8,struct.pack("<Q",0x55)); m.uc.mem_write(m.state+64,struct.pack("<QQQ",1,0,0))
        def feed(*acts):
            for a in acts: events.append((a,30,40))
            m.call("input_callback"); self.assertFalse(m.fault)
        counts=lambda: [m.get(i) for i in (1,2,3)]
        feed(0,2,1); m.call("render_step"); self.assertEqual(counts(),[1,0,0]); self.assertEqual(m.get(4),30)
        feed(1,2); m.call("render_step"); self.assertEqual(counts(),[1,0,0])          # up/move of no gesture
        feed(0,3,1); m.call("render_step"); self.assertEqual(counts(),[1,1,0])        # system cancel, its up dropped
        # 15 finished taps fill the normal entries; the next gesture overflows: kept, lost, one cancel.
        feed(*[0,1]*15); feed(0,2,1); self.assertEqual(m.word(LOST),1)
        feed(0,1)                                                                      # no new gesture while lost
        m.call("render_step"); self.assertEqual(counts(),[16,2,1]); self.assertEqual(m.word(LOST),0)
        feed(0,1); m.call("render_step"); self.assertEqual(counts(),[17,2,1])          # drained: accepted again
        # Overflow with no gesture down: loss only, no cancel.
        m.uc.mem_write(m.state+ACTIVE,bytes(8))
        for _ in range(16): m.call("queue_touch",1,1,0)
        m.call("render_step"); self.assertEqual(counts(),[32,2,2])
        # No drawable surface (scale 0): no pointer events at all, but a cancel still closes a gesture.
        feed(0); m.uc.mem_write(m.state+64,bytes(8)); feed(2,1); feed(3)
        m.call("render_step"); self.assertEqual(counts(),[32,3,2])
    def test_unsupported_features_reject(self):
        for text in ('ui_init() = "hello"\nui_frame() = 0\nui_touch(x:I,y:I) = 0',
                     'ui_init() = 0\nui_frame() = ui_frame()\nui_touch(x:I,y:I) = 0',
                     'ui_init() = missing(1)\nui_frame() = 0\nui_touch(x:I,y:I) = 0'):
            with self.assertRaises((ValueError,CompileError)): compile_source(text)
    def test_elf_wx_alignment_imports(self):
        image=compile_source(APP); hdr=struct.unpack_from("<16sHHIQQQIHHHHHH",image)
        self.assertEqual((hdr[1],hdr[2]),(3,183))
        for i in range(hdr[10]):
            ph=struct.unpack_from("<IIQQQQQQ",image,hdr[5]+i*56)
            if ph[0]==1:
                self.assertEqual(ph[2]%16384,ph[3]%16384); self.assertEqual(ph[7],16384)
                self.assertNotEqual(ph[1]&3,3)
        self.assertNotIn(b"axiom_runtime",image); self.assertNotIn(b"libc.so",image)
if __name__=="__main__": unittest.main()
