"""Device effects (sensors, screen, app files) run as emitted ARM64 in Unicorn.

Android calls are Python models; file system calls go to the real host file system in a temporary
folder, so the emitted openat/pread/pwrite/fstat/unlinkat/getdents64 code meets real kernel answers.
"""
import os,struct,sys,tempfile,unittest,errno
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from test_direct import Machine,BASE,UC_ARM64_REG_X0,UC_ARM64_REG_X1,UC_ARM64_REG_X2,UC_ARM64_REG_X3,UC_ARM64_REG_X8
from direct import *
import device as dv
import test_direct

ACTIVITY,CALLBACKS,PATHTEXT=0x2b00000,0x2b01000,0x2b02000
def millionths(v): return round(struct.unpack("<f",struct.pack("<f",v))[0]*1e6)

class DeviceMachine(Machine):
    """Machine with onCreate's system calls and a real folder for app files."""
    def __init__(self,src,folder):
        super().__init__(src); self.folder=folder; self.fds={}; self.listing={}
        self.stamp=123; self.events=[]; self.registered=[]; self.disabled=[]; self.orient=1; self.queue_cb=None
        self.worker_start=None; self.joined=[]
        self.uc.mem_write(ACTIVITY,struct.pack("<QQQQQQ",CALLBACKS,0,0,0,PATHTEXT,0))
        self.uc.mem_write(ACTIVITY+64,struct.pack("<Q",0xa55e7))
        self.uc.mem_write(PATHTEXT,folder.encode()+b"\0")
        def create_queue(mgr,looper,ident,cb): self.queue_cb=cb; return 0x888
        def get_events(q,buf,n,*_):
            if not self.events: return 0
            kind,values=self.events.pop(0)
            data=struct.pack("<16f",*(list(values)+[0]*(16-len(values)))) if kind!=19 else struct.pack("<Q",values[0])+bytes(56)
            self.uc.mem_write(buf,struct.pack("<iiiiq",104,kind,kind,0,self.stamp)+data+bytes(16)); return 1
        self.base={}
        self.platform_stubs({
            "ASensorManager_getInstanceForPackage":lambda p,*_: 0x777 if self.text(p)=="" else 0,
            "ASensorManager_getDefaultSensor":lambda m,k,*_: 0x1000+k if k in (1,4,5,19) else 0,
            "ALooper_forThread":lambda *_:0x55,"ASensorManager_createEventQueue":create_queue,
            "ASensorManager_destroyEventQueue":lambda *_:0,
            "ASensorEventQueue_registerSensor":lambda q,s,p,l:self.registered.append((s-0x1000,p)),
            "ASensorEventQueue_disableSensor":lambda q,s,*_:self.disabled.append(s-0x1000),
            "ASensorEventQueue_getEvents":get_events,
            "AConfiguration_new":lambda *_:0x999,"AConfiguration_delete":lambda *_:0,
            "AConfiguration_fromAssetManager":lambda cfg,am,*_: self.assertions.append(am==0xa55e7),
            "AConfiguration_getOrientation":lambda *_:self.orient,"AConfiguration_getDensity":lambda *_:420,
            "ANativeActivity_setWindowFlags":lambda *_:0,
            "pthread_create":self.start_worker,
            "pthread_join":self.join_worker,
            "AChoreographer_getInstance":lambda *_:0x99,"AChoreographer_postFrameCallback":lambda *_:0})
        self.assertions=[]
    def start_worker(self, result, attributes, entry, arg):
        assert attributes == 0
        self.worker_start = (entry, arg)
        self.uc.mem_write(result,struct.pack("<Q",4321))
        return 0
    def join_worker(self, worker, result, *_):
        assert worker == 4321 and result == 0
        self.joined.append(self.worker_start)
        return 0
    def display_frame(self, timestamp):
        return self.call("frame_callback",timestamp,self.word(GEN))
    def platform_stubs(self,handlers):
        """Later stubs add to (and replace) earlier ones instead of dropping them."""
        self.base={**getattr(self,"base",{}),**handlers}; super().platform_stubs(self.base)
    def interrupt(self,uc,no,user):
        call=uc.reg_read(UC_ARM64_REG_X8); a=[uc.reg_read(r) for r in (UC_ARM64_REG_X0,UC_ARM64_REG_X1,UC_ARM64_REG_X2,UC_ARM64_REG_X3)]
        s=lambda v: v-(1<<64) if v>>63 else v
        def ret(v): uc.reg_write(UC_ARM64_REG_X0,v&((1<<64)-1))
        try:
            if call==98: ret(0)                                # futex
            elif call==34:
                assert s(a[0])==-100; path=self.text(a[1]); os.makedirs(path,exist_ok=True) if path.startswith(self.folder) else None; ret(0)
            elif call==56:
                assert s(a[0])==-100; path=self.text(a[1]); f=a[2]
                assert f&0o2000000, "O_CLOEXEC"
                flags=(os.O_RDWR if f&3==2 else os.O_RDONLY)|(os.O_CREAT if f&0o100 else 0)|(os.O_DIRECTORY if f&0o40000 else 0)
                # Translate fixed ARM64 ABI flags independently of emitter
                # constants; a wrong target flag must not pass on this host.
                assert not f&0o200000, "ARM64 O_DIRECT must not be used for word files"
                if f&0o100000: flags|=os.O_NOFOLLOW
                if f&dv.O_NONBLOCK: flags|=os.O_NONBLOCK
                assert path.startswith(self.folder),path
                fd=os.open(path,flags,a[3]&0o777); self.fds[fd]=path; ret(fd)
            elif call==57: os.close(a[0]); self.fds.pop(a[0]); self.listing.pop(a[0],None); ret(0)
            elif call==67: data=os.pread(a[0],a[2],a[3]); uc.mem_write(a[1],data); ret(len(data))
            elif call==68: ret(os.pwrite(a[0],bytes(uc.mem_read(a[1],a[2])),a[3]))
            elif call==80:
                st=os.fstat(a[0]); data=bytearray(128)
                struct.pack_into("<I",data,16,st.st_mode); struct.pack_into("<q",data,48,st.st_size)
                uc.mem_write(a[1],bytes(data)); ret(0)
            elif call==35: assert s(a[0])==-100; os.unlink(self.text(a[1])); ret(0)
            elif call==61:
                if a[0] not in self.listing:
                    names=[".",".."]+sorted(os.listdir(self.fds[a[0]])); recs=[]
                    for i,n in enumerate(names):
                        b=n.encode()+b"\0"; size=(19+len(b)+7)//8*8
                        recs.append(struct.pack("<QqHB",i+1,i+1,size,8)+b+bytes(size-19-len(b)))
                    self.listing[a[0]]=recs
                recs=self.listing[a[0]]; out=b""
                while recs and len(out)+len(recs[0])<=a[2]: out+=recs.pop(0)
                uc.mem_write(a[1],out); ret(len(out))
            else: super().interrupt(uc,no,user)
        except OSError as e: ret(-e.errno)
    def create(self): return self.call("ANativeActivity_onCreate",ACTIVITY)
    def callback(self,index): return struct.unpack("<Q",self.uc.mem_read(CALLBACKS+index*8,8))[0]
    def run_at(self,address,*args):
        """Call a routine by absolute address (as Android calls a callback)."""
        name=[n for n,v in self.c.labels.items() if BASE+v==address and not n.startswith("L")][0]
        return self.call(name,*args)
    def signed(self,v): return v-(1<<64) if v>>63 else v

SENSORS='''
ui_init() @Sensor >AppState =
  a = native_set(0,device_sensor_on(1,50));
  b = native_set(1,device_sensor_on(3,50));
  c = native_set(2,device_sensor_on(2,200));
  0
ui_touch(x:I,y:I) @Sensor = device_sensor_on(2,0)
read(axis:I) @Sensor = device_sensor(1,axis)
ui_frame() @Sensor >AppState =
  a = native_set(3,read(0));
  b = native_set(4,read(1));
  c = native_set(5,read(2));
  d = native_set(6,device_sensor(1,4));
  e = native_set(7,device_sensor(2,0));
  f = native_set(8,device_sensor(10,0));
  0
'''
SCREEN='''
ui_init() = 0
ui_touch(x:I,y:I) = 0
ui_frame() @Screen >AppState = fold(0,0..4,(_,i) -> native_set(i,device_screen(i)))
'''
FILES='''
ui_init() @File >File =
  launches = device_file_size(1) > 0 ? true -> device_file_read(1,0) | false -> 0;
  saved = device_file_write(1,0,launches+1);
  0
ui_touch(x:I,y:I) @File >File >AppState =
  x == 0 ? true -> native_set(0,device_file_write(y,3,-7)) |
  false -> (x == 1 ? true -> native_set(0,device_file_delete(y)) |
  false -> (x == 2 ? true -> native_set(0,device_file_next(y)) |
  false -> native_set(0,device_file_size(y))))
ui_frame() @File >AppState = native_set(1,device_file_read(1,0))
'''
class DeviceTests(unittest.TestCase):
    def test_activity_recreation_joins_worker_and_ignores_stale_display_callback(self):
        source = "ui_init()=native_set(0,42)\nui_frame()=0\nui_touch(x:I,y:I)=0\n"
        with tempfile.TemporaryDirectory() as folder:
            m = DeviceMachine(source,folder)
            posted = []
            m.platform_stubs({
                "AChoreographer_postFrameCallback":lambda _,entry,token,*a: posted.append((entry,token))
            })
            m.create()
            first = (BASE+m.c.labels["render_main"],m.word(GEN))
            self.assertEqual(m.worker_start,first)
            self.assertEqual(m.get(0),42)
            m.run_at(m.callback(1))
            self.assertEqual(posted[-1],(BASE+m.c.labels["frame_callback"],first[1]))
            m.run_at(m.callback(5))
            self.assertEqual(m.joined,[first])
            self.assertEqual(m.word(WORKER),0)
            self.assertEqual(m.call("render_main",first[1]),0)
            m.create()
            m.run_at(m.callback(1))
            self.assertNotEqual(first,m.worker_start)
            self.assertEqual(len(posted),2)
            m.call("frame_callback",1000,first[1])
            self.assertEqual((m.word(208),m.word(216),len(posted)),(1,0,2))
            m.display_frame(2000)
            self.assertEqual((m.word(216),len(posted)),(2000,3))
            m.run_at(m.callback(5))
            self.assertEqual(m.joined,[first,m.worker_start])
            self.assertFalse(m.fault,m.logs)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.folder=os.path.join(self.tmp.name,"files")
    def tearDown(self): self.tmp.cleanup()
    def machine(self,src):
        m=DeviceMachine(src,self.folder); m.create(); self.assertFalse(m.fault); return m

    def test_effects_must_be_declared_through_every_caller(self):
        for text,needle in (
            ('export ui_init(): I !Range = native_set(0,device_sensor_on(1,10))\nui_touch(x:I,y:I)=0\nui_frame()=0',"effect(s) >AppState @Sensor"),
            ('helper() @Screen=device_screen(2)\nui_init()=0\nui_touch(x:I,y:I)=0\nexport ui_frame(): I !Range=helper()',"effect(s) @Screen"),
            ('ui_init() @File=device_file_write(1,0,1)\nui_touch(x:I,y:I)=0\nui_frame()=0',"effect(s) >File"),
            ('ui_init() @Gps=0\nui_touch(x:I,y:I)=0\nui_frame()=0',"unknown effect @Gps")):
            with self.assertRaises(ValueError) as e: compile_source(text)
            self.assertIn(needle,str(e.exception))
        # Private callers infer transitive effects, exactly as the main checker does.
        text='helper() @Screen=device_screen(2)\nui_init()=0\nui_touch(x:I,y:I)=0\nui_frame()=helper()'
        p=ScalarCompiler(A64(),text); p.compile()
        self.assertIn('@Screen',p.uses)

    def test_only_used_effects_emit_code_and_manifest_follows(self):
        plain=ScalarCompiler(A64(),SCREEN.replace("@Screen","").replace("device_screen(i)","i")); plain.compile()
        self.assertEqual(plain.uses,frozenset({">AppState"}))
        c=A64(); p=ScalarCompiler(c,SCREEN); p.compile(); platform(c,p.uses)
        self.assertIn("device_screen",c.labels); self.assertNotIn("sensor_callback",c.labels); self.assertNotIn("file_path",c.labels)
        self.assertIn('screenOrientation="fullSensor"',manifest(p.uses,"a.b","T"))
        self.assertIn('screenOrientation="portrait"',manifest(frozenset(),"a.b","T"))

    def test_sensors_flow_from_android_to_axiom(self):
        m=self.machine(SENSORS)
        self.assertEqual([m.get(i) for i in range(3)],[1,0,1])        # accelerometer, no magnetometer, gyroscope
        self.assertTrue(m.queue_cb)
        # Requests become registrations on the next display frame, on the main thread.
        m.uc.mem_write(m.state+24,struct.pack("<Q",1)); m.display_frame(1000)
        self.assertEqual(sorted(m.registered),[(1,20000),(4,5000)])
        m.display_frame(2000); self.assertEqual(len(m.registered),2)     # nothing new
        m.events=[(1,(0.25,-9.80665,1.5)),(4,(0.001,0,0)),(1,(0.5,-9.5,-3.25)),(19,(4242,))]
        self.assertEqual(m.run_at(m.queue_cb,0,1,0),1)
        m.call("axiom:ui_frame")
        self.assertEqual([m.signed(m.get(i)) for i in (3,4,5,6,7)],
                         [millionths(0.5),millionths(-9.5),millionths(-3.25),2,millionths(0.001)])
        self.assertEqual(m.get(8),4242*1000000)                         # steps: a 64-bit count
        # Off from AXIOM, then pause turns every sensor off; resume brings back what is wanted.
        m.call("axiom:ui_touch",0,0); m.display_frame(3000); self.assertEqual(m.disabled,[4])
        m.registered.clear(); m.run_at(m.callback(3)); self.assertEqual(m.disabled,[4,1])
        m.run_at(m.callback(1)); m.display_frame(4000); self.assertEqual(m.registered,[(1,20000)])
        m.run_at(m.callback(5)); self.assertFalse(m.fault)
        for bad in ((13,1),(1,201),(-1,1)):
            m.call("device_sensor_on",*bad); self.assertTrue(m.fault)

    def test_screen_follows_configuration_and_window(self):
        m=self.machine(SCREEN); self.assertTrue(all(m.assertions))
        rects,posted=[],[]; test_direct.NativeTests.window(None,m,1080,2400,1088,False,rects,posted)
        m.call("axiom:ui_frame"); m.call("publish"); m.call("draw"); self.assertFalse(m.fault)
        m.call("axiom:ui_frame"); self.assertEqual([m.get(i) for i in range(5)],[1080,2400,1,420,6])
        # The screen turns: configuration callback, then a buffer of the old size comes back once.
        m.orient=2; m.run_at(m.callback(14),ACTIVITY)
        def lock(win,buf,rect,*_):
            m.uc.mem_write(buf,struct.pack("<iiiiQ",1080,2400,1088,1,0x2000000)); return 0
        m.platform_stubs({**{},"ANativeWindow_getWidth":lambda *a:2400,"ANativeWindow_getHeight":lambda *a:1080,
                          "ANativeWindow_lock":lock,"ANativeWindow_unlockAndPost":lambda *a:posted.append(2)})
        m.call("axiom:ui_frame"); m.call("publish"); self.assertEqual(m.call("draw"),1); self.assertFalse(m.fault)
        self.assertEqual(posted[-1],2)
        test_direct.NativeTests.window(None,m,2400,1080,2400,True,rects,posted)
        m.call("axiom:ui_frame"); m.call("publish"); m.call("draw"); self.assertFalse(m.fault)
        m.call("axiom:ui_frame"); self.assertEqual([m.get(i) for i in range(5)],[2400,1080,2,420,8])

    def test_orientation_follows_surface_with_stale_asset_configuration(self):
        m=self.machine(SCREEN)
        rects,posted=[],[]
        # The hosted run resized the surface to landscape while the asset
        # manager still reported portrait. Orientation must match the surface.
        for width,height,stale,want in ((1920,1080,1,2),(1080,1920,2,1)):
            m.uc.mem_write(m.state+dv.ORIENT,struct.pack("<Q",stale))
            test_direct.NativeTests.window(None,m,width,height,width,True,rects,posted)
            m.call("axiom:ui_frame"); m.call("publish"); m.call("draw"); m.call("axiom:ui_frame")
            self.assertFalse(m.fault)
            self.assertEqual([m.get(i) for i in range(3)],[width,height,want])

    def test_files_are_real_and_numbered(self):
        m=self.machine(FILES)
        self.assertTrue(os.path.isdir(self.folder))
        with open(os.path.join(self.folder,"1.axw"),"rb") as f: self.assertEqual(struct.unpack("<q",f.read()),(1,))
        m.create(); m.call("axiom:ui_frame"); self.assertEqual(m.get(1),2)           # second launch
        m.call("axiom:ui_touch",0,123456789); self.assertEqual(m.get(0),1)
        with open(os.path.join(self.folder,"123456789.axw"),"rb") as f: self.assertEqual(f.read(),bytes(24)+struct.pack("<q",-7))
        m.call("axiom:ui_touch",3,123456789); self.assertEqual(m.get(0),4)
        m.call("axiom:ui_touch",3,5); self.assertEqual(m.signed(m.get(0)),-1)
        for junk in ("07.axw","8.txt","9.axwx","x.axw","1234567890.axw"): open(os.path.join(self.folder,junk),"w").close()
        os.mkdir(os.path.join(self.folder,"40.axw.d"))
        seen=[]; f=-1
        while True:
            m.call("axiom:ui_touch",2,f); f=m.signed(m.get(0))
            if f<0: break
            seen.append(f)
        self.assertEqual(seen,[1,123456789])
        m.call("axiom:ui_touch",1,123456789); self.assertEqual(m.get(0),1)
        m.call("axiom:ui_touch",1,123456789); self.assertEqual(m.get(0),0)
        self.assertFalse(os.path.exists(os.path.join(self.folder,"123456789.axw")))
        m.call("device_file_read",1,1); self.assertTrue(m.fault)                   # past the end
        m.call("device_file_read",77,0); self.assertTrue(m.fault)                  # missing
        m.call("device_file_write",1,1<<20,0); self.assertTrue(m.fault)            # index limit
        m.call("device_file_size",-1); self.assertTrue(m.fault)

    def test_sensor_zero_is_not_a_known_kind(self):
        m=self.machine(SENSORS)
        for name,args in (("device_sensor_on",(0,20)),("device_sensor",(0,0))):
            m.call(name,*args); self.assertTrue(m.fault,(name,args))

    def test_numbered_files_ignore_directories_and_symlinks(self):
        m=self.machine(FILES)
        outside=os.path.join(self.tmp.name,"outside.axw")
        Path(outside).write_bytes(struct.pack("<q",123))
        os.symlink(outside,os.path.join(self.folder,"2.axw"))
        os.mkdir(os.path.join(self.folder,"3.axw"))
        os.mkfifo(os.path.join(self.folder,"4.axw"))
        self.assertEqual(m.signed(m.call("device_file_next",1)),-1)
        for f in (2,3,4):
            self.assertEqual(m.signed(m.call("device_file_size",f)),-1)
            self.assertEqual(m.call("device_file_write",f,0,456),0)
            m.call("device_file_read",f,0); self.assertTrue(m.fault)
        self.assertEqual(Path(outside).read_bytes(),struct.pack("<q",123))
        self.assertEqual(m.fds,{})

    def test_manifest_escapes_app_label(self):
        import xml.etree.ElementTree as ET
        label='AXIOM "device" & screen <test>'
        doc=ET.fromstring(manifest(frozenset(),"a.b",label))
        self.assertEqual(doc.find("application").get("{http://schemas.android.com/apk/res/android}label"),label)

    def test_emulator_checks_allow_quantization_but_reject_wrong_units(self):
        import subprocess
        script=test_direct.ROOT/"ui/apps/device/check_emulator.sh"
        # Exercise the actual shell predicates with the failed run's sensor
        # snapshot, and with a wrong-unit mutation. No Android emulator here.
        near=next(line for line in script.read_text().splitlines() if line.startswith("near()"))
        predicates=[line.strip().strip("' ") for line in script.read_text().splitlines()
                    if line.strip().startswith("'near")]
        self.assertEqual(len(predicates),1)
        predicate=predicates[0]
        for values,want in (("500000 9600013 1199994 1 1080 1920 1 5352",0),
                            ("500 9600 1200 1 1080 1920 1 5352",1),
                            ("500000 -9600013 1199994 1 1080 1920 1 5352",1),
                            ("500000 9600013 1199994 1 1080 1920 1 0",1)):
            r=subprocess.run(["sh","-c",near+"\nset -- "+values+"\n"+predicate])
            self.assertEqual(r.returncode,want,values)

    def test_device_demo_app(self):
        src=(test_direct.ROOT/"ui/apps/device/device.axc").read_text()
        import test_place
        m=DeviceMachine(src,self.folder); fw=test_place.Framework(m); m.create(); self.assertFalse(m.fault)
        self.assertEqual(m.get(0),1)                                          # first launch
        self.assertEqual(sorted(m.registered),[])
        m.uc.mem_write(m.state+24,struct.pack("<Q",1)); m.display_frame(1000)
        self.assertEqual(sorted(m.registered),[(1,16666),(4,16666),(5,100000)])  # no magnetometer here
        m.events=[(1,(-4.9,4.9,7.0))]; m.run_at(m.queue_cb,0,1,0)
        rects,posted=[],[]; test_direct.NativeTests.window(None,m,1080,2400,1088,False,rects,posted)
        m.call("axiom:ui_frame"); m.call("publish"); m.call("draw"); self.assertFalse(m.fault)
        m.clock+=1500000000; m.call("axiom:ui_frame"); self.assertFalse(m.fault)
        with open(os.path.join(self.folder,"2.axw"),"rb") as f: snap=struct.unpack("<13q",f.read())
        self.assertEqual(snap,(millionths(-4.9),millionths(4.9),millionths(7.0),1,1080,2400,1,1,0,0,0,0,0))
        self.assertEqual(fw.calls[-1][0],"requestPermissions")               # location asked for once
        # The ball sits right of centre (tilted right edge down) and low (top up).
        x=76+4900*70//9807; y=94+4900*26//9807
        self.assertEqual(m.pixel(x+3,y+3),(80,223,192,255))
        m.create(); self.assertEqual(m.get(0),2)                              # launches kept in file 1

    def test_state_codes_and_sensor_time(self):
        src='''
ui_init() = 0
ui_touch(x:I,y:I) @Sensor @Screen @File >AppState =
  a = fold(0,0..2,(_,f) -> native_set(f,device_sensor_state(x,f)));
  b = fold(0,0..2,(_,f) -> native_set(3+f,device_screen_state(f)));
  c = fold(0,0..2,(_,f) -> native_set(6+f,device_file_state(f)));
  native_set(9,device_sensor(x,5))
ui_frame() = 0
'''
        m=self.machine(src)
        m.call("axiom:ui_touch",1,0); self.assertEqual([m.get(i) for i in range(10)],[1,1,1, 1,2,1, 1,1,1, 0])
        m.call("axiom:ui_touch",3,0); self.assertEqual([m.get(i) for i in range(3)],[2,0,1])   # no magnetometer
        m.stamp=123456789000; m.events=[(1,(1.0,2.0,3.0))]; m.run_at(m.queue_cb,0,1,0)
        m.call("axiom:ui_touch",1,0); self.assertEqual(m.get(9),123456789)                    # microseconds
        m.uc.mem_write(m.state+64,struct.pack("<Q",3)); m.call("axiom:ui_touch",1,0); self.assertEqual(m.get(4),1)
        m.call("device_sensor",1,6); self.assertTrue(m.fault)
        m.call("device_screen_state",3); self.assertTrue(m.fault)
        # No sensor manager at all: support is unknown, not "unsupported".
        m.uc.mem_write(m.state+dv.SMANAGER,bytes(8)); m.call("axiom:ui_touch",3,0); self.assertEqual(m.get(0),0)

if __name__=="__main__": unittest.main()
