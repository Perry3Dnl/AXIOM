"""Execute emitted machine instructions in Unicorn on hosted CI; no app VM or C harness."""
import sys,struct,unittest,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from direct import *
import direct as backend
from axc_parse import CompileError
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM,UC_HOOK_CODE,UC_HOOK_INTR
from unicorn.arm64_const import *
REG=[UC_ARM64_REG_X0+i for i in range(29)] # x29/x30 use separate constants below
BASE=0x1000000
class Machine:
    def __init__(self,src,engine=False):
        self.c=A64()
        if engine: program=backend.EngineProgram(src); program.emit(self.c)
        else: program=ScalarCompiler(self.c,src); program.compile()
        platform(self.c,program.uses); self.mapped=0x100000000
        image=elf(self.c); self.uc=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
        self.uc.mem_map(BASE,align(max(len(image),self.c.labels['frame']+FRAMES*backend.FRAME_BYTES),4096)); self.uc.mem_write(BASE,image)
        self.uc.mem_write(BASE+self.c.labels['frame'],bytes(FRAMES*backend.FRAME_BYTES))
        for off,val in ((SHOWN,1),(READY,2)): self.uc.mem_write(BASE+self.c.labels['state']+off,struct.pack("<Q",val))   # the loader zero-fills memsz beyond filesz
        self.uc.mem_map(0x2000000,0xc00000); self.uc.mem_map(0x3000000,0x20000); self.uc.mem_map(0x4000000,4096)
        self.clock=1000000000; self.fault=False
        self.uc.hook_add(UC_HOOK_INTR,self.interrupt)
        self.code_hook=self.uc.hook_add(UC_HOOK_CODE,self.step)
        self.state=BASE+self.c.labels['state']
        for off,val in ((32,0x2000000),(40,160),(48,128),(56,160),(64,1)):
            self.uc.mem_write(self.state+off,struct.pack("<Q",val))
        self.fake={}; self.logs=[]; self.dirty_int=False; self.uc.mem_map(0x5000000,0x1000)
        self.platform_stubs({})
    def text(self,at): return bytes(self.uc.mem_read(at,200)).split(b"\0")[0].decode()
    def platform_stubs(self,handlers):
        """Point the GOT at stub addresses; each stub runs a Python model of the Android call."""
        handlers={"__android_log_write":lambda prio,tag,msg,*_:self.logs.append((prio,self.text(tag),self.text(msg))),
                  "dlopen":lambda *_:0,**handlers}                        # no Vulkan here: GPU sites run on the CPU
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
        elif call==222:                    # mmap (the engine's memory): fresh zero pages, anywhere
            size=(uc.reg_read(UC_ARM64_REG_X1)+0xffff)&~0xffff; at=self.mapped; self.mapped+=size+0x10000
            uc.mem_map(at,size); uc.reg_write(UC_ARM64_REG_X0,at)
        elif call==98:                     # FUTEX_WAKE_PRIVATE, no host thread in this machine model
            if uc.reg_read(UC_ARM64_REG_X1)==128 and hasattr(self,"futex_wait"):
                self.futex_wait()
            else:
                assert uc.reg_read(UC_ARM64_REG_X1)==129
                uc.reg_write(UC_ARM64_REG_X0,0)
        elif call==124: uc.reg_write(UC_ARM64_REG_X0,0)      # sched_yield
        else: raise AssertionError("unexpected syscall "+str(call))
    def call(self,name,*args,limit=10000000):
        self.uc.reg_write(UC_ARM64_REG_SP,0x301f000); self.uc.reg_write(UC_ARM64_REG_X30,0x4000000)
        for i,v in enumerate(args): self.uc.reg_write(REG[i],v&((1<<64)-1))
        self.fault=False
        self.uc.emu_start(BASE+self.c.labels[name],0x4000000,count=limit)
        if not self.fault:
            assert self.uc.reg_read(UC_ARM64_REG_PC)==0x4000000, f"{name}: instruction budget exhausted"
        return self.uc.reg_read(UC_ARM64_REG_X0)
    def get(self,i): return struct.unpack("<Q",self.uc.mem_read(self.state+256+i*8,8))[0]
    def word(self,off): return struct.unpack("<Q",self.uc.mem_read(self.state+off,8))[0]
    def frame_at(self,i): return BASE+self.c.labels["frame"]+i*backend.FRAME_BYTES
    def pixel(self,x,y): return tuple(self.uc.mem_read(self.frame_at(self.word(WRITE))+(y*backend.W+x)*4,4))
    def frame(self): return bytes(self.uc.mem_read(self.frame_at(self.word(WRITE)),backend.FRAME_BYTES))
APP=(ROOT/"ui/platforms/android-native/lab.axc").read_text()
class NativeTests(unittest.TestCase):
    def test_pinned_public_module_native(self):
        import axc
        from axc_modules import module_roots
        from pathlib import Path
        root=Path(__file__).resolve().parents[3]/"compiler"/"modules"
        path=root/"axiom"/"app_state.axc"
        checked=axc.Compiler(path.read_text(encoding="utf-8"),str(path))
        pin=checked.root.ident[:16]
        src=f"""state => axiom.app_state#{pin} @AppState >AppState
ui_init()=state.write_slot(3,41)
ui_frame()=state.write_slot(3,state.read_slot(3)+1)
ui_touch(x:I,y:I)=0
"""
        old=backend.BUFFER_WORDS
        backend.BUFFER_WORDS=0
        try:
            machine=Machine(src)
            machine.call("axiom:ui_init")
            self.assertFalse(machine.fault)
            machine.call("axiom:ui_frame")
            self.assertFalse(machine.fault)
            self.assertEqual(machine.get(3),42)
            # Unused word access must not be emitted or require a buffer.
            self.assertNotIn("axiom:axiom.app_state.read_word",machine.c.labels)
            self.assertNotIn("axiom:axiom.app_state.write_word",machine.c.labels)
            self.assertIn("axiom:axiom.app_state.read_slot",machine.c.labels)
            for broken in (src.replace(pin,"0"*16),src.replace(" @AppState","")):
                with self.assertRaises(ValueError):
                    ScalarCompiler(A64(),broken)
        finally:
            backend.BUFFER_WORDS=old

    def test_native_transitive_module_and_private_helper(self):
        import axc,tempfile
        from axc_modules import module_roots
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            ns=root/"acme"; ns.mkdir()
            base=ns/"base.axc"
            base.write_text("hidden(x:I):I=x+1\nexport bump(x:I):I=hidden(x)\nexport unused(x:Text):Text=x\n",encoding="utf-8")
            roots=module_roots([folder])
            pin=axc.Compiler(base.read_text(),str(base),roots=roots).root.ident[:16]
            top=ns/"top.axc"
            top.write_text(f"b => acme.base#{pin}\nexport twice(x:I):I=b.bump(b.bump(x))\n",encoding="utf-8")
            top_pin=axc.Compiler(top.read_text(),str(top),roots=roots).root.ident[:16]
            src=f"t => acme.top#{top_pin}\nui_init()=t.twice(40)\nui_frame()=0\nui_touch(x:I,y:I)=0\n"
            c=A64(); compiler=ScalarCompiler(c,src,roots=roots); compiler.compile()
            self.assertIn("axiom:acme.base.hidden",c.labels)
            self.assertIn("axiom:acme.top.twice",c.labels)
            self.assertNotIn("axiom:acme.base.unused",c.labels)
            # Private helper cannot be reached by an independent consumer.
            invalid=f"b => acme.base#{pin}\nui_init()=b.hidden(1)\nui_frame()=0\nui_touch(x:I,y:I)=0\n"
            with self.assertRaisesRegex(ValueError,"private"):
                ScalarCompiler(A64(),invalid,roots=roots)

    def test_scalar_until_bound_and_effect_order(self):
        src="""
probe(n:I,m:N) = until(x -> x>=n, x -> x+1, 0, m)
effectful() =
  a=native_store(0,0);
  until(x -> (checked=native_store(0,native_load(0)*10+1); x==2),
        x -> (updated=native_store(0,native_load(0)*10+2); x+1),0,2)
observed() = native_load(0)
ui_init()=0
ui_frame()=0
ui_touch(x:I,y:I)=0
"""
        old=backend.BUFFER_WORDS
        backend.BUFFER_WORDS=1
        try:
            machine=Machine(src)
            self.assertEqual(machine.call("axiom:probe",0,0),0)
            self.assertFalse(machine.fault)
            self.assertEqual(machine.call("axiom:probe",5,5),5)
            self.assertFalse(machine.fault)
            machine.call("axiom:probe",6,5)
            self.assertTrue(machine.fault)
            self.assertEqual(machine.call("axiom:effectful"),2)
            self.assertFalse(machine.fault)
            self.assertEqual(machine.call("axiom:observed"),12121)
        finally: backend.BUFFER_WORDS=old

    def test_selfhost_entry_uses_shared_semantic_gate(self):
        import tempfile,subprocess,os
        if not os.access(ROOT/'tools/test/build/axcheck',os.X_OK): self.skipTest('axcheck is not built (sh tools/test/build.sh)')
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)
            source=path/'program.axc'; output=path/'program'; calls=path/'calls'
            generator=path/'generator'
            generator.write_text('#!/bin/sh\ncat > "$AXIOM_TEST_CALLS"\n')
            generator.chmod(0o700)
            output.write_text('existing executable')
            args=['sh',str(ROOT/'core/native/self/compile-checked.sh'),str(generator),str(source),str(output)]
            env={**os.environ,'AXIOM_TEST_CALLS':str(calls)}
            for body in ('main=1+true','f(x:I,x:I)=x\nmain=f(1,2)'):
                source.write_text(body)
                r=subprocess.run(args,env=env,capture_output=True,text=True)
                self.assertNotEqual(r.returncode,0)
                self.assertFalse(calls.exists())
                self.assertEqual(output.read_text(),'existing executable')
            source.write_text('main=1+2')
            r=subprocess.run(args,env=env,capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(calls.read_text(),str(source)+'\n'+str(output)+'\n')

    def test_uniform_function_contracts_before_native_generation(self):
        cases=(
            'probe()=1+true',
            'f(x:I)=x+1\nprobe()=f(true)',
            'probe()=1 and 2',
            'export f(x:I)=x\nprobe()=f(1)',
            'f(x:I,x:I)=x\nprobe()=f(1,2)',
            'probe()=fold(0,0..1,(x,x)->x)',
            'f(x:I):B=x\nprobe()=f(1)',
            'export probe(): I !Range=native_ms()',
            'export probe(): I !Range=native_store(0,1)',
            'probe() @AppState=native_store(0,1)',
            'probe() !Range=1//0',
            'probe()=shr(1,-1)',
            # Unused typed definitions are still checked.
            'bad(x:I)=x+true\nprobe()=0',
        )
        keep=backend.BUFFER_WORDS
        backend.BUFFER_WORDS=64
        try:
            for body in cases:
                emitter=A64()
                with self.assertRaises((ValueError,CompileError),msg=body):
                    ScalarCompiler(emitter,body+'\nui_init()=0\nui_touch(x:I,y:I)=0\nui_frame()=probe()\n').compile()
                self.assertEqual(emitter.words,[],body)
            body=(ROOT/'core/native/device/function_contracts.axc').read_text()
            m=Machine(body)
            self.assertEqual(m.call('axiom:native_test'),0)
            self.assertEqual(m.call('axiom:byte',255),255)
            self.assertFalse(m.fault)
            for name,args in (('natural',(-1,)),('byte',(256,)),('flag',(2,)),('flag',(-1,))):
                m.call('axiom:'+name,*args)
                self.assertTrue(m.fault,(name,args))
            sys.path.insert(0,str(ROOT/'core/native/x64'))
            from test_parity import X64Machine
            # The minimal x64 test platform has no clock/device backend. Its
            # typed entry assertions use the same three pure fixture definitions.
            pure=body.split('export clock()')[0]
            keep_opt=backend.OPTIMIZE
            try:
                for optimize in (False,True):
                    x64=X64Machine(pure,optimize,0)
                    for name,value in (('natural',4),('byte',255),('flag',1),('flag',0)):
                        self.assertEqual(x64.call('axiom:'+name,value),value)
                        self.assertFalse(x64.fault)
                    for name,value in (('natural',-1),('byte',256),('flag',2),('flag',-1)):
                        x64.call('axiom:'+name,value)
                        self.assertTrue(x64.fault)
            finally:
                backend.OPTIMIZE=keep_opt
        finally:
            backend.BUFFER_WORDS=keep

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
        for expr,expected in (("9*7+3",66),("fold(0,0..9,(a,i) -> a+i)",45),("23//5",4),("23%5",3),("(-1)//2",-1),("(-1)%2",1),("7//(-3)",-2),("7%(-3)",1),("shr(64,3)",8),("shr(1,64)",0),("shr(0-8,70)",-1),("-7",-7)):
            m=Machine(template%expr); result=m.call("axiom:ui_frame"); self.assertFalse(m.fault,expr)
            self.assertEqual(result,expected&((1<<64)-1),expr)
        for expr in ("9223372036854775807+1","-9223372036854775808-1","9223372036854775807*2","-(-9223372036854775808)","1//0","(-9223372036854775808)//(-1)","native_set(32,0)","native_fill(159,0,2,1,0)"):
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
        for _ in range(NORMAL_LIMIT+2): m.call("queue_touch",10,84,0)        # more than the queue holds
        self.assertEqual(m.word(LOST),1)
        m.call("render_step"); self.assertEqual(m.get(1),(1+NORMAL_LIMIT)%2)    # accepted toggles only
        self.assertEqual(m.word(LOST),0)                       # drained: loss reported and cleared
        m.call("queue_touch",110,84,0); m.call("render_step"); self.assertEqual(m.get(2),2)
        # Display: shortest frame interval -> Hz once a second; frames shown counted.
        m.uc.mem_write(m.state+24,struct.pack("<Q",1)); m.call("render_step")
        t=1000000000
        for k in range(6):
            m.call("frame_callback",t); t+=8333333
        m.clock+=2000000000; m.call("frame_callback",t)
        self.assertEqual(m.get(14),120); self.assertEqual(m.get(10),0)
    def test_buoyancy_touch_and_displacement(self):
        backend.set_frame(512,896); backend.TOUCH_EVENTS=True
        try:
            m=Machine((ROOT/"ui/apps/buoyancy/boat.axc").read_text())
            m.call("axiom:ui_init"); self.assertFalse(m.fault)
            self.assertEqual(m.call("axiom:displacement",100),0)
            self.assertGreater(m.call("axiom:displacement",600),4200)
            m.call("queue_touch",250,420,0)
            m.call("queue_touch",300,650,2)
            m.call("render_step"); self.assertFalse(m.fault)
            self.assertEqual(m.get(3),1); self.assertEqual(m.get(0),226)
            self.assertEqual(m.get(1),650*256)
            m.call("queue_touch",300,650,1)
            m.call("render_step"); self.assertFalse(m.fault)
            self.assertEqual(m.get(3),0); self.assertLess(m.get(1),650*256)
            m.call("axiom:ui_frame"); self.assertFalse(m.fault)
            # Verify all 256 rotated log samples, dry and fully submerged.
            for angle in range(8):
                self.assertEqual(m.call("axiom:log_wet",170,angle),0)
                self.assertFalse(m.fault)
                self.assertEqual(m.call("axiom:log_wet",650,angle),256)
                self.assertFalse(m.fault)
            # Button activates a separately integrated log; release does not spawn twice.
            m.call("axiom:ui_touch",410,20,0)
            self.assertFalse(m.fault)
            self.assertEqual(m.get(16),1)
            self.assertTrue(0<=m.get(20)<8)
            self.assertTrue(100<=m.get(17)<=411)
            seed=m.get(23)
            m.call("axiom:ui_touch",410,20,1)
            self.assertEqual(m.get(23),seed)
            m.call("axiom:log_step")
            self.assertFalse(m.fault)
            self.assertGreater(m.get(18),170*256)
            m.call("axiom:draw_log")
            self.assertFalse(m.fault)
            m.call("axiom:ui_frame")
            self.assertFalse(m.fault)
        finally:
            backend.set_frame(160,128); backend.TOUCH_EVENTS=False
    def test_real_particle_state(self):
        backend.set_frame(512,896); backend.TOUCH_EVENTS=True; backend.BUFFER_WORDS=147456
        try:
            m=Machine((ROOT/"core/physics/dddb/dynamic.axc").read_text()+"\n"+(ROOT/"ui/apps/buoyancy/particles.axc").read_text())
            m.call("axiom:init_scene",16,32,80)
            self.assertFalse(m.fault)
            self.assertEqual(m.call("axiom:total_n"),128)
            self.assertEqual(m.call("axiom:px",0),8*16)
            # Isolate a water particle so its first step has zero pressure gradient.
            m.call("axiom:put",16,300*16,500*16,0,0)
            m.call("axiom:physics"); self.assertFalse(m.fault)
            self.assertEqual(m.call("axiom:py",16),500*16+3)
            m.call("axiom:ui_frame",limit=50000000); self.assertFalse(m.fault)
            x=m.call("axiom:px",16)//16; y=m.call("axiom:py",16)//16
            self.assertEqual(m.pixel(x,y),(60,196,240,255))
            # The grid is a linked-list index now, not a density constraint.
            self.assertEqual(m.call("axiom:contact_units",128,0),0)
            self.assertEqual(m.call("axiom:contact_units",64,0),12288)
            # Drag an actual rigid sample; not an overlay.
            m.call("axiom:ui_touch",256,360,0)
            old=m.call("axiom:px",48)
            m.call("axiom:ui_touch",286,390,2)
            self.assertEqual(m.call("axiom:px",48),old+30*16)
            m.call("axiom:ui_touch",286,390,1)
            self.assertEqual(m.get(3),0)
            self.assertGreater(m.get(28),0)
            self.assertGreater(m.get(2),0)
            # Unrelated touches must not erase the thrown body velocity.
            momentum=m.get(28)
            m.call("axiom:ui_touch",10,10,0)
            self.assertEqual(m.get(28),momentum)
            m.call("axiom:ui_touch",410,20,0); self.assertFalse(m.fault)
            self.assertEqual(m.call("axiom:total_n"),384)
            self.assertTrue(0<=m.get(20)<4096)
            m.call("axiom:ui_frame",limit=50000000); self.assertFalse(m.fault)
            m.call("native_load",147456); self.assertTrue(m.fault)
        finally:
            backend.set_frame(160,128); backend.TOUCH_EVENTS=False; backend.BUFFER_WORDS=0
    def test_dddb_contact_index(self):
        backend.set_frame(512,896); backend.TOUCH_EVENTS=True; backend.BUFFER_WORDS=147456
        try:
            m=Machine((ROOT/"core/physics/dddb/dynamic.axc").read_text()+"\n"+(ROOT/"ui/apps/buoyancy/particles.axc").read_text())
            m.call("axiom:init_scene",1,1,1)
            self.assertFalse(m.fault)
            # Air/water contact across an actual cell boundary.
            m.call("axiom:put",0,1279,3200,0,0)
            m.call("axiom:put",1,1343,3200,0,0)
            m.call("axiom:put",2,6000,7000,0,0)
            m.call("axiom:rebuild_grid")
            for i in range(3): m.call("axiom:scan_particle",i)
            self.assertFalse(m.fault)
            def signed(v): return v if v < 1<<63 else v-(1<<64)
            def force(i): return tuple(signed(m.call("native_load",base+i)) for base in (73728,87040))
            self.assertEqual(m.call("axiom:particle_mass",0),1225)
            self.assertEqual(m.call("axiom:particle_mass",1),1025000)
            self.assertEqual(m.call("axiom:particle_mass",2),400000)
            self.assertEqual(m.call("axiom:body_mass",640),256000000)
            self.assertEqual(m.call("axiom:body_mass",256),102400000)
            self.assertEqual(m.call("axiom:contact_gain",0,2),1)
            self.assertEqual(m.call("axiom:contact_gain",2,0),1)
            self.assertEqual(m.call("axiom:contact_gain",1,2),256)
            expected=12288*64
            self.assertGreater(m.call("axiom:accel",expected,1225),m.call("axiom:accel",expected*256,1025000))
            lift=12288*50271495//16384
            self.assertEqual(force(0),(-expected,-lift))
            self.assertEqual(force(1),(expected,lift))
            self.assertEqual(force(2),(0,0))
            m.call("axiom:fluid_step",0)
            self.assertLess(m.call("axiom:py",0),3200)
            m.call("axiom:put",0,1279,3200,0,0)
            m.call("native_store",73728,0)
            m.call("native_store",87040,0)
            for k in range(114688,115584): m.call("native_store",k,0)
            for _ in range(12): m.call("axiom:fluid_step",0)
            self.assertEqual(m.call("native_load",101376),12)
            self.assertEqual(m.call("axiom:py",0),3200)
            self.assertEqual(m.call("axiom:particle_idle",0),1)
            m.call("native_clear",4281343506)
            m.call("axiom:draw_particle",0)
            self.assertEqual(m.pixel(1279//16,3200//16),(18,30,48,255))
            m.call("native_store",73728,1000000)
            m.call("axiom:fluid_step",0)
            self.assertEqual(m.call("native_load",101376),0)
            self.assertGreater(m.call("axiom:px",0),1279)
            self.assertEqual(m.call("axiom:particle_idle",0),0)
            m.call("axiom:draw_particle",0)
            self.assertEqual(m.pixel(m.call("axiom:px",0)//16,m.call("axiom:py",0)//16),(170,202,225,255))
            m.call("axiom:put",0,1279,3200,0,0)
            # Reverse spatial order must not lose a cross-cell pair.
            m.call("axiom:put",0,1343,3200,0,0)
            m.call("axiom:put",1,1279,3200,0,0)
            m.call("axiom:rebuild_grid")
            for i in range(3): m.call("axiom:scan_particle",i)
            self.assertEqual(force(0),(expected,-lift))
            self.assertEqual(force(1),(-expected,lift))
            m.call("axiom:put",0,1279,3200,0,0)
            # Strict contact threshold, no force at radius sum.
            m.call("axiom:put",1,1407,3200,0,0)
            m.call("axiom:rebuild_grid")
            for i in range(3): m.call("axiom:scan_particle",i)
            self.assertEqual(force(0),(0,0))
            self.assertEqual(force(1),(0,0))
            # Water-solid displacement weight and reciprocal contact.
            m.call("axiom:put",2,1407,3264,0,0)
            m.call("axiom:rebuild_grid")
            for i in range(3): m.call("axiom:scan_particle",i)
            self.assertEqual(force(1),(0,-expected*256+12288*50331648//16384))
            self.assertEqual(force(2),(0,expected*256))
            self.assertEqual(m.call("native_load",100352),12288)
            # Original DDDB: coincident samples have weight but no direction.
            m.call("axiom:put",2,1407,3200,0,0)
            m.call("axiom:rebuild_grid")
            for i in range(3): m.call("axiom:scan_particle",i)
            self.assertEqual(force(1),(0,50331648))
            self.assertEqual(force(2),(0,0))
            self.assertEqual(m.call("native_load",100352),16384)
        finally:
            backend.set_frame(160,128); backend.TOUCH_EVENTS=False; backend.BUFFER_WORDS=0
    def test_idle_region_and_scene_sleep(self):
        backend.set_frame(512,896); backend.TOUCH_EVENTS=True; backend.BUFFER_WORDS=147456
        try:
            m=Machine((ROOT/"core/physics/dddb/dynamic.axc").read_text()+"\n"+(ROOT/"ui/apps/buoyancy/particles.axc").read_text())
            m.call("axiom:init_scene",1,1,1)
            m.call("axiom:put",0,300*16,200*16,0,0)
            m.call("axiom:put",1,450*16,805*16,0,0)
            m.call("native_set",1,730*16)
            m.call("axiom:sync_solids")
            # Boundary reaction balances gravity; both isolated fluids settle
            # while the test body rests on its lower travel boundary.
            for _ in range(12):
                m.call("axiom:physics",limit=20000000)
                self.assertFalse(m.fault)
            self.assertEqual(m.call("axiom:active_count"),0)
            self.assertEqual(m.call("native_load",130240),1)
            tick=m.get(27)
            m.call("axiom:physics",limit=1000)
            self.assertEqual(m.get(27),tick)
            self.assertEqual(m.call("axiom:py",1),805*16)
            # Sleeping particles remain in the index but distant work is skipped.
            m.call("axiom:rebuild_grid")
            m.call("axiom:prepare_work")
            self.assertEqual(m.call("native_load",116928),0)
            self.assertEqual(m.call("native_load",116929),0)
            self.assertEqual(m.call("native_load",116930),2)
            m.call("axiom:ui_touch",256,740,0)
            self.assertEqual(m.call("native_load",130240),0)
            m.call("axiom:physics",limit=20000000)
            self.assertFalse(m.fault)
            self.assertEqual(m.get(27),tick+1)
        finally:
            backend.set_frame(160,128); backend.TOUCH_EVENTS=False; backend.BUFFER_WORDS=0
    def test_liquid_compression_penalty(self):
        backend.set_frame(512,896); backend.TOUCH_EVENTS=True; backend.BUFFER_WORDS=147456
        try:
            m=Machine((ROOT/"core/physics/dddb/dynamic.axc").read_text()+"\n"+(ROOT/"ui/apps/buoyancy/particles.axc").read_text())
            m.call("axiom:init_scene",1,2,1)
            m.call("axiom:put",0,6000,2000,0,0)
            m.call("axiom:put",1,4000,8000,0,0)
            m.call("axiom:put",2,4032,8000,0,0)
            m.call("axiom:put",3,6000,10000,0,0)
            m.call("axiom:rebuild_grid")
            for i in range(4): m.call("axiom:scan_particle",i)
            a=m.call("native_load",73729); b=m.call("native_load",73730)
            self.assertEqual((a+b)%(1<<64),0)
            self.assertGreater(b,(16384-32*32)*32*256)
            self.assertFalse(m.fault)
        finally:
            backend.set_frame(160,128); backend.TOUCH_EVENTS=False; backend.BUFFER_WORDS=0
    def test_supported_residual_settles(self):
        backend.set_frame(512,896); backend.TOUCH_EVENTS=True; backend.BUFFER_WORDS=147456
        try:
            m=Machine((ROOT/"core/physics/dddb/dynamic.axc").read_text()+"\n"+(ROOT/"ui/apps/buoyancy/particles.axc").read_text())
            m.call("axiom:init_scene",1,1,1)
            m.call("axiom:put",1,450*16,805*16,1,0)
            m.call("native_store",73729,16777216)
            for _ in range(12): m.call("axiom:fluid_step",1)
            self.assertEqual(m.call("axiom:particle_idle",1),1)
            self.assertEqual(m.call("axiom:px",1),450*16)
            m.call("native_store",73729,167772160)
            m.call("axiom:fluid_step",1)
            self.assertEqual(m.call("axiom:particle_idle",1),0)
            self.assertGreater(m.call("axiom:px",1),450*16)
            self.assertFalse(m.fault)
        finally:
            backend.set_frame(160,128); backend.TOUCH_EVENTS=False; backend.BUFFER_WORDS=0
    def test_reciprocal_viscosity(self):
        backend.set_frame(512,896); backend.TOUCH_EVENTS=True; backend.BUFFER_WORDS=147456
        try:
            m=Machine((ROOT/"core/physics/dddb/dynamic.axc").read_text()+"\n"+(ROOT/"ui/apps/buoyancy/particles.axc").read_text())
            m.call("axiom:init_scene",1,2,1)
            m.call("axiom:put",0,6000,2000,0,0)
            m.call("axiom:put",1,4000,8000,0,16)
            m.call("axiom:put",2,4080,8000,0,-16)
            m.call("axiom:put",3,6000,10000,0,0)
            m.call("axiom:rebuild_grid")
            for i in range(4): m.call("axiom:scan_particle",i)
            a=m.call("native_load",87041); b=m.call("native_load",87042)
            self.assertEqual((a+b)%(1<<64),0)
            self.assertGreater(b,0)
            self.assertLess(b,1<<63)
            self.assertGreater(m.call("axiom:accel",b,1025000),0)
            self.assertLess(m.call("axiom:accel",b,1025000),16)
            self.assertFalse(m.fault)
            # Equal velocities produce no tangential viscous force.
            m.call("axiom:put",2,4080,8000,0,16)
            m.call("axiom:rebuild_grid")
            for i in range(4): m.call("axiom:scan_particle",i)
            self.assertEqual(m.call("native_load",87041),0)
            self.assertEqual(m.call("native_load",87042),0)
        finally:
            backend.set_frame(160,128); backend.TOUCH_EVENTS=False; backend.BUFFER_WORDS=0
    def test_expanded_particle_capacity(self):
        backend.set_frame(512,896); backend.TOUCH_EVENTS=True; backend.BUFFER_WORDS=147456
        try:
            m=Machine((ROOT/"core/physics/dddb/dynamic.axc").read_text()+"\n"+(ROOT/"ui/apps/buoyancy/particles.axc").read_text())
            m.call("axiom:ui_init",limit=50000000)
            self.assertFalse(m.fault)
            self.assertEqual(m.call("axiom:water_n"),9600)
            self.assertEqual(m.call("axiom:total_n"),12640)
            self.assertEqual(m.call("axiom:py",11999),800*16)
            m.call("axiom:spawn_log")
            self.assertFalse(m.fault)
            self.assertEqual(m.call("axiom:total_n"),12896)
            m.call("axiom:rebuild_grid",limit=50000000)
            self.assertFalse(m.fault)
            self.assertEqual(m.call("native_load",101376+11999),0)
            m.call("axiom:draw_particle",12895)
            self.assertFalse(m.fault)
        finally:
            backend.set_frame(160,128); backend.TOUCH_EVENTS=False; backend.BUFFER_WORDS=0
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
        feed(*[0,1]*NORMAL_LIMIT); feed(0,2,1); self.assertEqual(m.word(LOST),1)
        feed(0,1)                                                                      # no new gesture while lost
        m.call("render_step"); self.assertEqual(counts(),[NORMAL_LIMIT+1,2,1]); self.assertEqual(m.word(LOST),0)
        feed(0,1); m.call("render_step"); self.assertEqual(counts(),[NORMAL_LIMIT+2,2,1])          # drained: accepted again
        # Overflow with no gesture down: loss only, no cancel.
        m.uc.mem_write(m.state+ACTIVE,bytes(8))
        for _ in range(NORMAL_LIMIT+1): m.call("queue_touch",1,1,0)
        m.call("render_step"); self.assertEqual(counts(),[2*NORMAL_LIMIT+2,2,2])
        # No drawable surface (scale 0): no pointer events at all, but a cancel still closes a gesture.
        feed(0); m.uc.mem_write(m.state+64,bytes(8)); feed(2,1); feed(3)
        m.call("render_step"); self.assertEqual(counts(),[2*NORMAL_LIMIT+2,3,2])
    def test_pointer_queue_overflow_rule_with_touch_events(self):
        """The same rule with --touch-events: every action queued, the reserved cancel is action 3."""
        from unicorn.arm64_const import UC_ARM64_REG_S0
        src=("ui_init() = 0\nui_frame() = 0\nui_touch(x:I,y:I,a:I) = native_set(10+a,native_get(10+a)+1)\n"
             "ui_lost() = native_set(3,native_get(3)+1)\n")
        backend.TOUCH_EVENTS=True
        try: m=Machine(src)
        finally: backend.TOUCH_EVENTS=False
        events=[]
        def get_event(q,out,*_):
            if not events: return 0xffffffff
            m.uc.mem_write(out,struct.pack("<Q",0x77)); return 0
        def coordinate(*_): m.uc.reg_write(UC_ARM64_REG_S0,struct.unpack("<I",struct.pack("<f",5.0))[0]); return 0
        m.platform_stubs({"AInputQueue_getEvent":get_event,"AInputQueue_preDispatchEvent":lambda *a:0,
            "AInputEvent_getType":lambda *a:2,"AMotionEvent_getAction":lambda *a:events[0],
            "AMotionEvent_getX":coordinate,"AMotionEvent_getY":coordinate,
            "AInputQueue_finishEvent":lambda *a:events.pop(0)})
        m.uc.mem_write(m.state+8,struct.pack("<Q",0x55)); m.uc.mem_write(m.state+64,struct.pack("<QQQ",1,0,0))
        def feed(*acts): events.extend(acts); m.call("input_callback"); self.assertFalse(m.fault)
        counts=lambda: [m.get(i) for i in (10,11,12,13,3)]
        feed(0,*[2]*(NORMAL_LIMIT+5)); self.assertEqual(m.word(LOST),1)      # down + 14 moves fit, then loss and one cancel
        m.call("render_step"); self.assertEqual(counts(),[1,0,NORMAL_LIMIT-1,1,1]); self.assertEqual(m.word(LOST),0)
        feed(1,0,1); m.call("render_step"); self.assertEqual(counts(),[2,1,NORMAL_LIMIT-1,1,1])   # stray up ignored
    def test_lifecycle_and_touch_order_on_worker(self):
        src=("ui_init()=0\nui_frame()=native_set(9,native_get(9)+1)\n"
             "ui_touch(x:I,y:I)=native_set(0,native_get(0)*10+1)\n"
             "ui_cancel()=native_set(0,native_get(0)*10+3)\n"
             "ui_lifecycle(e:I)=native_set(0,native_get(0)*10+e)\n")
        for engine in (False,True):
            with self.subTest(engine=engine):
                m=Machine(src,engine=engine)
                m.platform_stubs({"AChoreographer_getInstance":lambda *_:0x99,
                    "AChoreographer_postFrameCallback":lambda *_:0})
                m.call("queue_touch",10,20,0)
                m.uc.mem_write(m.state+ACTIVE,struct.pack("<Q",1))
                m.call("pause")
                self.assertEqual(m.get(0),0)         # Android main never invokes the app
                self.assertEqual(m.word(ACTIVE),0)
                self.assertEqual(m.word(24),0)
                m.call("drain_events")
                self.assertEqual(m.get(0),132)       # tap, cancel, pause, in publication order
                self.assertEqual(m.get(9),0)         # no frame needed while paused
                m.call("resume"); m.call("drain_events")
                self.assertEqual(m.get(0),1321)
                self.assertEqual(m.word(24),1)
                m.call("focus_changed",0,0); m.call("stop"); m.call("drain_events")
                self.assertEqual(m.get(0),132147)

    def test_pause_queue_input_and_surface_loss_cancel_once(self):
        src=("ui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n"
             "ui_cancel()=native_set(0,native_get(0)+1)\n"
             "ui_lifecycle(e:I)=native_set(1,native_get(1)*10+e)\n")
        for engine in (False,True):
            for callback,args in (("pause",()),("focus_changed",(0,0xdead000000000000)),
                                  ("input_destroyed",()),("window_destroyed",())):
                with self.subTest(engine=engine,callback=callback):
                    m=Machine(src,engine=engine)
                    m.platform_stubs({"AInputQueue_detachLooper":lambda *_:0,
                                      "ANativeWindow_release":lambda *_:0})
                    m.uc.mem_write(m.state+ACTIVE,struct.pack("<Q",1))
                    if callback=="input_destroyed": m.uc.mem_write(m.state+8,struct.pack("<Q",0x55))
                    if callback=="window_destroyed": m.uc.mem_write(m.state,struct.pack("<Q",0x66))
                    m.call(callback,*args); self.assertFalse(m.fault)
                    m.call(callback,*args); m.call("drain_events")
                    self.assertEqual(m.get(0),1)
                    self.assertEqual(m.word(ACTIVE),0)
                    if callback=="window_destroyed": self.assertEqual(m.word(64),0)

    def test_reserved_lifecycle_capacity_and_explicit_exhaustion(self):
        src=("ui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=native_set(0,native_get(0)+1)\n"
             "ui_cancel()=native_set(1,native_get(1)+1)\n"
             "ui_lifecycle(e:I)=native_set(2,e)\nui_lost()=native_set(3,native_get(3)+1)\n")
        m=Machine(src)
        for _ in range(NORMAL_LIMIT): m.call("queue_touch",1,2,0)
        m.uc.mem_write(m.state+ACTIVE,struct.pack("<Q",1))
        m.call("pause"); self.assertFalse(m.fault)
        m.call("drain_events")
        self.assertEqual([m.get(i) for i in range(4)],[NORMAL_LIMIT,1,2,1])
        self.assertEqual(m.word(HEAD),m.word(TAIL))
        # Control-only exhaustion fails explicitly rather than overwriting queued events.
        for _ in range(CAP): m.call("queue_event",4,1,0); self.assertFalse(m.fault)
        before=m.word(HEAD); m.call("queue_event",4,2,0)
        self.assertTrue(m.fault); self.assertEqual(m.word(HEAD),before)

    def test_navigation_keys_normalization_opt_in_and_pressure(self):
        src=("ui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n"
             "ui_key(k:I,a:I,r:I,m:I)=(v=native_set(0,native_get(0)+1); "
             "w=native_set(1,k); x=native_set(2,a); y=native_set(3,r); native_set(4,m))\n"
             "ui_lost()=native_set(5,native_get(5)+1)\n")
        for engine in (False,True):
            with self.subTest(engine=engine):
                m=Machine(src,engine=engine); events=[]; handled=[]
                def get_event(q,out,*_):
                    if not events: return 0xffffffff
                    m.uc.mem_write(out,struct.pack("<Q",0x77)); return 0
                m.platform_stubs({"AInputQueue_getEvent":get_event,"AInputQueue_preDispatchEvent":lambda *_:0,
                    "AInputEvent_getType":lambda *_:1,"AKeyEvent_getAction":lambda *_:events[0][1],
                    "AKeyEvent_getKeyCode":lambda *_:events[0][0],
                    "AKeyEvent_getRepeatCount":lambda *_:events[0][2],
                    "AKeyEvent_getMetaState":lambda *_:events[0][3],
                    "AKeyEvent_getFlags":lambda *_:events[0][4],
                    "AInputQueue_finishEvent":lambda q,e,h,*_: (handled.append(h),events.pop(0),0)[2]})
                m.dirty_int=True
                m.uc.mem_write(m.state+8,struct.pack("<Q",0x55))
                def feed(key,action=0,repeat=0,meta=0,flags=0):
                    events.append((key,action,repeat,meta,flags)); m.call("input_callback")
                    self.assertFalse(m.fault)
                for android,portable in KEYS.items():
                    feed(android,1,7,1|2|4096|65536)
                    self.assertEqual(handled[-1],1)
                    m.call("drain_events")
                    self.assertEqual([m.get(i) for i in (1,2,3,4)],[portable,1,7,15])
                feed(66,1,flags=32); m.call("drain_events")
                self.assertEqual(m.get(2),2)         # cancelled key never masquerades as activation
                before=m.get(0); feed(24); feed(66,2)   # volume and ACTION_MULTIPLE remain with Android
                m.call("drain_events")
                self.assertEqual(handled[-2:],[0,0]); self.assertEqual(m.get(0),before)
                for _ in range(NORMAL_LIMIT): feed(66)
                feed(66); self.assertEqual(handled[-1],0)   # no silent successful admission
                m.call("drain_events"); self.assertEqual(m.get(5),1)
                self.assertEqual(m.get(0),before+NORMAL_LIMIT)
                # Without an optional handler Back remains Android's default; no key getters called.
                plain=Machine("ui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n",engine=engine)
                pending=[1]; defaults=[]
                def take(q,out,*_):
                    if not pending: return 0xffffffff
                    plain.uc.mem_write(out,struct.pack("<Q",0x77)); return 0
                plain.platform_stubs({"AInputQueue_getEvent":take,"AInputQueue_preDispatchEvent":lambda *_:0,
                    "AInputEvent_getType":lambda *_:1,
                    "AInputQueue_finishEvent":lambda q,e,h,*_: (defaults.append(h),pending.pop(),0)[2]})
                plain.uc.mem_write(plain.state+8,struct.pack("<Q",0x55)); plain.call("input_callback")
                self.assertEqual(defaults,[0])

    def test_paused_worker_drains_and_wait_sequence_closes_wakeup_race(self):
        src=("ui_init()=0\nui_frame()=native_set(9,99)\nui_touch(x:I,y:I)=0\n"
             "ui_lifecycle(e:I)=native_set(0,e)\n")
        for engine in (False,True):
            with self.subTest(engine=engine):
                m=Machine(src,engine=engine); waits=[]
                def wait():
                    expected=m.uc.reg_read(UC_ARM64_REG_X2); waits.append(expected)
                    if len(waits)==1:
                        # Independent producer: publication just before FUTEX_WAIT.
                        # The kernel sees a changed sequence and returns EAGAIN instead of sleeping.
                        self.assertEqual(expected,0)
                        m.uc.mem_write(m.state+RING,struct.pack("<QQQ",4,2,0))
                        m.uc.mem_write(m.state+HEAD,struct.pack("<Q",1))
                        m.uc.mem_write(m.state+EVENT_WAKE,struct.pack("<Q",1))
                        m.uc.reg_write(UC_ARM64_REG_X0,(1<<64)-11)
                    else:
                        self.assertEqual(expected,1)
                        self.assertEqual(m.get(0),2)
                        self.assertEqual(m.get(9),0)
                        m.uc.emu_stop()
                m.futex_wait=wait
                m.uc.reg_write(UC_ARM64_REG_X28,m.word(GEN))
                m.uc.reg_write(UC_ARM64_REG_SP,0x301f000)
                m.uc.emu_start(BASE+m.c.labels["render_main"],0x4000000,count=1000000)
                self.assertEqual(waits,[0,1])
                self.assertEqual(m.word(HEAD),m.word(TAIL))

    def test_lifecycle_acceptance_app_builds_natively(self):
        src=(ROOT/"ui/apps/lifecycle/lifecycle.axc").read_text()
        image=compile_source(src,engine=True)
        self.assertTrue(image[:4]==bytes((127,69,76,70)))
        import xml.etree.ElementTree as ET
        doc=ET.fromstring(manifest(frozenset({">File"}),"nl.perry3d.axiom.lifecycle","Lifecycle",True))
        activity=doc.find("application/activity")
        self.assertEqual(activity.get("{http://schemas.android.com/apk/res/android}enableOnBackInvokedCallback"),"false")

    def test_new_entry_arities_rejected(self):
        base="ui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n"
        for extra in ("ui_lifecycle()=0\n","ui_key(k:I)=0\n",
                      "ui_lifecycle(e:B)=0\n","ui_key(k:Text,a:I,r:I,m:I)=0\n"):
            for engine in (False,True):
                with self.subTest(extra=extra,engine=engine):
                    with self.assertRaises((ValueError,CompileError)): compile_source(base+extra,engine=engine)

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
class EngineTests(unittest.TestCase):
    """--engine: the app compiled by axc and the native engine (bytecode_native, library mode). Same
    slots, buffer and pixels as the scalar profile, call for call; AXIOM failures stop the app."""
    def both(self,src,calls,frame=(160,128),words=0,touch=False):
        out=[]
        for engine in (False,True):
            set_frame(*frame); backend.BUFFER_WORDS=words; backend.TOUCH_EVENTS=touch
            try:
                m=Machine(src,engine=engine)
                if words: m.uc.mem_write(BASE+m.c.labels['buffer'],bytes(8*words))
                for c in calls: m.call('axiom:'+c[0],*c[1:],limit=200000000); self.assertFalse(m.fault,(engine,c,m.logs))
                out.append(([m.get(i) for i in range(32)],bytes(m.uc.mem_read(BASE+m.c.labels['buffer'],8*words)) if words else b'',m.frame()))
            finally: set_frame(160,128); backend.BUFFER_WORDS=0; backend.TOUCH_EVENTS=False
        self.assertEqual(out[0][0],out[1][0]); self.assertEqual(out[0][1],out[1][1]); self.assertTrue(out[0][2]==out[1][2],"frames differ")
    def test_lab_same_as_scalar(self):
        self.both(APP,[('ui_init',)]+[('ui_frame',)]*2+[('ui_touch',100,200),('ui_frame',)])
    def test_boat_same_as_scalar(self):
        self.both((ROOT/"ui/apps/buoyancy/boat.axc").read_text(),[('ui_init',),('ui_frame',),('ui_touch',100,200,0),('ui_frame',)],(512,896),touch=True)
    def test_device_same_as_scalar(self):
        self.both((ROOT/"ui/apps/device/device.axc").read_text(),[('ui_init',),('ui_frame',),('ui_touch',30,40),('ui_frame',)],(180,320))
    def test_failure_stops_the_app(self):
        src="ui_init() = 0\nui_frame() = (a=native_set(1,7); 10//(native_get(2)))\nui_touch(x:I,y:I) = 0\n"
        m=Machine(src,engine=True); m.call('axiom:ui_init'); m.call('axiom:ui_frame')
        self.assertTrue(m.fault); self.assertIn("AXIOM failure",m.logs[-1][2]); self.assertEqual(m.get(1),7)
    def test_engine_memory_kept_between_calls(self):
        # lists are made and freed inside each call; the second call reuses the engine's memory
        src="sq(n:I) = [i*i | i <- 0..n-1]\nui_init() = 0\nui_frame() = (xs=sq(50); native_set(3,native_get(3)+xs[49]))\nui_touch(x:I,y:I) = 0\n"
        m=Machine(src,engine=True)
        for _ in range(3): m.call('axiom:ui_frame'); self.assertFalse(m.fault,m.logs)
        self.assertEqual(m.get(3),3*49*49); self.assertNotEqual(m.word(backend.ENGINE),0); self.assertEqual(m.word(backend.LOCK),0)
    def test_gpu_site_without_vulkan(self):
        # A GPU site in an app: the host copies its records into fresh memory on first use, asks for
        # libvulkan.so through dlopen and, without it, the loop runs on the CPU with the same answer.
        _,bn=backend.engine_modules(); saved=bn.GPU_MIN; bn.GPU_MIN=1
        try:
            src="sq(n:I) = [i*i - 3*i | i <- 0..n-1]\nui_init() = 0\nui_frame() = (xs=sq(300); native_set(3,native_get(3)+xs[299]+len(xs)))\nui_touch(x:I,y:I) = 0\n"
            m=Machine(src,engine=True); opened=[]
            m.platform_stubs({"dlopen":lambda name,*_:opened.append(m.text(name)) or 0})
            for _ in range(2): m.call('axiom:ui_frame'); self.assertFalse(m.fault,m.logs)
        finally: bn.GPU_MIN=saved
        self.assertEqual(m.get(3),2*(299*299-3*299+300))
        self.assertEqual(opened,["libvulkan.so"])                 # asked once: a failed start is remembered
        self.assertNotEqual(m.word(backend.GPU_SLOT),0)
        self.assertEqual((m.get(30),m.get(31)),(0,2))              # no GPU answers; the GPU did not start
if __name__=="__main__": unittest.main()
