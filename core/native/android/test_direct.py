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
        self.uc.mem_map(0x2000000,0x20000); self.uc.mem_map(0x3000000,0x20000); self.uc.mem_map(0x4000000,4096)
        self.clock=1000000000; self.fault=False
        self.uc.hook_add(UC_HOOK_INTR,self.interrupt)
        self.uc.hook_add(UC_HOOK_CODE,self.step)
        self.state=BASE+STATE
        for off,val in ((32,0x2000000),(40,160),(48,128),(56,160),(64,1)):
            self.uc.mem_write(self.state+off,struct.pack("<Q",val))
    def step(self,uc,at,size,user):
        if at==0x4000000: uc.emu_stop()
    def interrupt(self,uc,no,user):
        call=uc.reg_read(UC_ARM64_REG_X8)
        if call==113:
            ptr=uc.reg_read(UC_ARM64_REG_X1)
            uc.mem_write(ptr,struct.pack("<qq",self.clock//1000000000,self.clock%1000000000))
            uc.reg_write(UC_ARM64_REG_X0,0); self.clock+=1000000
        elif call==94: self.fault=True; uc.emu_stop()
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
