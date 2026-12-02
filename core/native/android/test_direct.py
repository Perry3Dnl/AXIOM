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
        self.c=A64(); platform(self.c); ScalarCompiler(self.c,src).compile()
        image=elf(self.c); self.uc=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
        self.uc.mem_map(BASE,0x40000); self.uc.mem_write(BASE,image)
        self.uc.mem_map(0x2000000,0x400000); self.uc.mem_map(0x3000000,0x20000); self.uc.mem_map(0x4000000,4096)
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
    def pixel(self,x,y): return tuple(self.uc.mem_read(0x2000000+(y*160+x)*4,4))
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
        m.call("axiom:ui_frame"); self.assertEqual(m.get(0),1)
        self.assertEqual(m.pixel(8,36),(226,235,246,255))
        m.call("axiom:ui_frame"); self.assertEqual(m.get(0),2)
        self.assertEqual(m.pixel(8,36),(22,36,58,255))
        m.call("axiom:ui_touch",10,84); m.call("axiom:ui_frame"); self.assertEqual(m.get(0),2)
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
    def test_fill_exact_with_scale_offset_and_stride(self):
        # Every width 0..9 hits the 4-pixel STP path and the single-pixel tail.
        src="ui_init() = 0\nui_touch(x:I,y:I) = 0\nui_frame() = fold(0,0..9,(a,w) -> native_fill(w*15,w*3,w,3,4278190080+w))\n"
        m=Machine(src); W,H,P,S,OX,OY=490,400,503,3,5,7
        for off,val in ((40,W),(48,H),(56,P),(64,S),(72,OX),(80,OY)):
            m.uc.mem_write(m.state+off,struct.pack("<Q",val))
        m.uc.mem_write(0x2000000,bytes(P*H*4)); m.call("axiom:ui_frame"); self.assertFalse(m.fault)
        got=m.uc.mem_read(0x2000000,P*H*4); want=bytearray(P*H*4)
        for w in range(10):
            for y in range(OY+w*3*S,OY+(w*3+3)*S):
                for x in range(OX+w*15*S,OX+(w*15+w)*S): want[(y*P+x)*4:(y*P+x)*4+4]=struct.pack("<I",4278190080+w)
        self.assertEqual(bytes(got),bytes(want))
    def test_draw_dirty_rectangle_and_full_repaint(self):
        src="ui_init() = 0\nui_touch(x:I,y:I) = 0\nui_frame() = native_clear(4278255360)\n"
        W,H=500,420
        for full in (False,True):
            m=Machine(src); posted=[]; rects=[]
            def lock(win,buf,rect,*_):
                r=struct.unpack("<iiii",m.uc.mem_read(rect,16)); rects.append(r)
                if full: m.uc.mem_write(rect,struct.pack("<iiii",0,0,W,H))
                m.uc.mem_write(buf,struct.pack("<iiiiQ",W,H,W,1,0x2000000)); return 0
            m.platform_stubs({"ANativeWindow_getWidth":lambda *a:W,"ANativeWindow_getHeight":lambda *a:H,
                "ANativeWindow_lock":lock,"ANativeWindow_unlockAndPost":lambda *a:posted.append(1)})
            m.dirty_int=True
            m.uc.mem_write(m.state,struct.pack("<Q",0x1234)); m.uc.mem_write(m.state+200,struct.pack("<Q",0xff000000))
            m.uc.mem_write(0x2000000,b"\x07"*(W*H*4)); m.call("draw"); self.assertFalse(m.fault)
            S=min(W//160,H//128); OX,OY=(W-160*S)//2,(H-128*S)//2
            self.assertEqual(rects,[(OX,OY,OX+160*S,OY+128*S)]); self.assertEqual(posted,[1])
            self.assertEqual(tuple(m.uc.mem_read(0x2000000+((OY+1)*W+OX+1)*4,4)),(0,255,0,255))
            margin=tuple(m.uc.mem_read(0x2000000,4))
            self.assertEqual(margin,(0,0,0,255) if full else (7,7,7,7))
            self.assertLess(m.get(5),1000000)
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
