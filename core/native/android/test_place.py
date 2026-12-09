"""Location (@Place) runs as emitted ARM64 in Unicorn against a model of Android's framework.

The model is a JNI function table whose entries are Python handlers, so the test sees exactly
which framework classes and methods the machine code reaches, with which arguments, and in which
order; Java exceptions are injected to check that every failure path clears them.
"""
import struct,sys,tempfile,os,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from unicorn.arm64_const import UC_ARM64_REG_D0,UC_ARM64_REG_S0
from test_device import DeviceMachine,ACTIVITY
from direct import ScalarCompiler,A64,manifest
import place as pl

ENV,TABLE,STUBS=0x2b10000,0x2b11000,0x5000800
ACTIVITY_OBJ=0x7001
class Framework:
    """Objects are small integers; strings, classes and methods are tracked by value."""
    def __init__(self,m):
        self.m=m; self.objects={}; self.next=0x8000; self.calls=[]; self.granted=set(); self.throw=set()
        self.pending=False; self.location=None; self.frames=0; self.globals=set()
        self.objects[ACTIVITY_OBJ]=("activity",)
        names={v:k for k,v in vars(pl).items() if isinstance(v,int) and k[0].isupper() and 0<v<240 and not k.startswith(("P_","FLAG","STAGE"))}
        m.uc.mem_write(ENV,struct.pack("<Q",TABLE))
        for i in range(240):
            m.uc.mem_write(TABLE+i*8,struct.pack("<Q",STUBS+i*4))
            m.fake[STUBS+i*4]=getattr(self,names[i]) if i in names else self.missing(i)
        m.uc.mem_write(ACTIVITY+16,struct.pack("<Q",ENV)); m.uc.mem_write(ACTIVITY+24,struct.pack("<Q",ACTIVITY_OBJ))
    def missing(self,i):
        def f(*a): raise AssertionError("JNI function %d is not expected"%i)
        return f
    def new(self,*what): self.next+=1; self.objects[self.next]=what; return self.next
    def text(self,p): return self.m.text(p)
    def string(self,o): kind,s=self.objects[o]; assert kind=="string"; return s
    def args(self,ptr,n): return struct.unpack("<%dq"%n,self.m.uc.mem_read(ptr,8*n))
    def method(self,mid): return self.objects[mid][1:]
    def thrown(self,name):
        if name in self.throw: self.pending=True
    # JNI entries (env is always x0)
    def FindClass(self,env,name,*_): assert env==ENV; return self.new("class",self.text(name))
    def GetObjectClass(self,env,obj,*_):
        kind=self.objects[obj][0]
        return self.new("class",{"activity":"android/app/NativeActivity","lm":"android/location/LocationManager",
                                 "intent":"android/content/Intent","location":"android/location/Location"}[kind])
    def GetMethodID(self,env,cls,name,sig): return self.new("method",self.objects[cls][1],self.text(name),self.text(sig))
    GetStaticMethodID=GetMethodID
    def NewStringUTF(self,env,p,*_): return self.new("string",self.text(p))
    def NewGlobalRef(self,env,o,*_): self.globals.add(o); return o
    def DeleteGlobalRef(self,env,o,*_): self.globals.remove(o); self.calls.append(("DeleteGlobalRef",self.objects[o][0]))
    def PushLocalFrame(self,env,n,*_): self.frames+=1; return 0
    def PopLocalFrame(self,env,o,*_): self.frames-=1; return 0
    def ExceptionCheck(self,env,*_): return 0xab00 | int(self.pending)       # jboolean: only the low byte counts
    def ExceptionClear(self,env,*_): self.pending=False; self.calls.append(("ExceptionClear",))
    def NewObjectArray(self,env,n,cls,first): return self.new("array",[self.string(first)]+[None]*(n-1))
    def SetObjectArrayElement(self,env,arr,i,v): self.objects[arr][1][i]=self.string(v)
    def NewObjectA(self,env,cls,mid,args):
        c,name,sig=self.method(mid); assert (c,name,sig)==("android/content/Intent","<init>","(Ljava/lang/String;)V")
        return self.new("intent",self.string(self.args(args,1)[0]),None)
    def CallIntMethodA(self,env,obj,mid,args):
        c,name,sig=self.method(mid); assert name=="checkSelfPermission" and obj==ACTIVITY_OBJ
        p=self.string(self.args(args,1)[0]); self.calls.append((name,p)); return 0 if p in self.granted else 0xffffffff
    def CallVoidMethodA(self,env,obj,mid,args):
        c,name,sig=self.method(mid)
        if name=="requestPermissions":
            arr,code=self.args(args,2); self.calls.append((name,tuple(self.objects[arr][1]),code))
        elif name=="requestLocationUpdates":
            assert sig=="(Ljava/lang/String;JFLandroid/app/PendingIntent;)V"
            p,ms,dist,pi=self.args(args,4); self.calls.append((name,self.string(p),ms,dist&0xffffffff,self.objects[pi]))
        elif name=="removeUpdates": self.calls.append((name,self.objects[self.args(args,1)[0]]))
        else: raise AssertionError(name)
        self.thrown(name)
    def CallObjectMethodA(self,env,obj,mid,args):
        c,name,sig=self.method(mid); self.calls.append((name,))
        self.thrown(name)
        if name=="getSystemService": assert self.string(self.args(args,1)[0])=="location"; return self.new("lm")
        if name=="getPackageName": return self.new("string","nl.perry3d.axiom.device")
        if name=="setPackage": self.objects[obj]=("intent",self.objects[obj][1],self.string(self.args(args,1)[0])); return obj
        if name=="getLastKnownLocation":
            self.calls[-1]=(name,self.string(self.args(args,1)[0]))
            return self.new("location") if self.location else 0
        raise AssertionError(name)
    def CallStaticObjectMethodA(self,env,cls,mid,args):
        c,name,sig=self.method(mid); assert (c,name)==("android/app/PendingIntent","getBroadcast")
        ctx,code,intent,flags=self.args(args,4); assert ctx==ACTIVITY_OBJ and code==0
        self.calls.append((name,self.objects[intent],hex(flags))); return self.new("pending",self.objects[intent])
    def CallLongMethodA(self,env,obj,mid,args): assert self.method(mid)[1]=="getTime"; return self.location[3]
    def CallDoubleMethodA(self,env,obj,mid,args):
        v=self.location[{"getLatitude":0,"getLongitude":1}[self.method(mid)[1]]]
        self.m.uc.reg_write(UC_ARM64_REG_D0,struct.unpack("<Q",struct.pack("<d",v))[0]); return 0
    def CallFloatMethodA(self,env,obj,mid,args):
        assert self.method(mid)[1]=="getAccuracy"
        self.m.uc.reg_write(UC_ARM64_REG_S0,struct.unpack("<I",struct.pack("<f",self.location[2]))[0]); return 0

APP='''
ui_init() @Place = device_place_on(1)
ui_touch(x:I,y:I) @Place = device_place_on(0)
ui_frame() @Place >AppState =
  a = fold(0,0..5,(_,i) -> native_set(i,device_place(i)));
  fold(0,0..2,(_,i) -> native_set(6+i,device_place_state(i)))
'''
class PlaceTests(unittest.TestCase):
    def setUp(self): self.tmp=tempfile.TemporaryDirectory()
    def tearDown(self): self.tmp.cleanup()
    def machine(self):
        m=DeviceMachine(APP,os.path.join(self.tmp.name,"files")); f=Framework(m)
        m.create(); self.assertFalse(m.fault); m.uc.mem_write(m.state+24,struct.pack("<Q",1)); return m,f
    def tick(self,m,f,seconds=1.1):
        m.clock+=int(seconds*1e9); m.call("frame_callback",m.clock); self.assertFalse(m.fault); self.assertEqual(f.frames,0)

    def test_effect_and_manifest(self):
        p=ScalarCompiler(A64(),APP); p.compile(); self.assertEqual(p.uses,frozenset({"@Place",">AppState"}))
        text=manifest(p.uses,"a.b","T")
        for perm in pl.PERMISSIONS: self.assertIn('<uses-permission android:name="%s"/>'%perm,text)
        self.assertNotIn("uses-permission",manifest(frozenset({"@Sensor"}),"a.b","T"))
        with self.assertRaisesRegex(ValueError, r"has effect\(s\) @Place"):
            ScalarCompiler(A64(),APP.replace("ui_init() @Place","ui_init() !Range @Clock")).compile()

    def test_permission_prompt_then_fixes_then_stop(self):
        m,f=self.machine()
        self.tick(m,f)
        self.assertEqual(f.calls,[("checkSelfPermission",pl.FINE),("checkSelfPermission",pl.COARSE),
                                  ("requestPermissions",(pl.FINE,pl.COARSE),7)])
        f.calls.clear(); self.tick(m,f,0.2); self.assertEqual(f.calls,[])          # at most once a second
        self.tick(m,f); self.assertEqual(f.calls,[("checkSelfPermission",pl.FINE),("checkSelfPermission",pl.COARSE)])  # asked once only
        m.call("axiom:ui_frame"); self.assertEqual([m.get(i) for i in range(9)],[0,0,0,0,0,0, 1,0,4])   # asked, not granted
        # The person allows precise location: the provider starts.
        f.granted.add(pl.FINE); f.calls.clear(); self.tick(m,f)
        self.assertEqual(f.calls,[("checkSelfPermission",pl.FINE),("getSystemService",),("getPackageName",),("setPackage",),
            ("getBroadcast",("intent","nl.perry3d.axiom.PLACE","nl.perry3d.axiom.device"),hex(pl.FLAG_UPDATE_CURRENT|pl.FLAG_MUTABLE)),
            ("requestLocationUpdates","gps",1000,0,("pending",("intent","nl.perry3d.axiom.PLACE","nl.perry3d.axiom.device")))])
        m.call("axiom:ui_frame"); self.assertEqual(m.get(5),1)
        f.calls.clear(); self.tick(m,f); self.assertEqual(f.calls[-1],("getLastKnownLocation","gps"))
        m.call("axiom:ui_frame"); self.assertEqual(m.get(4),0)                      # no fix yet
        f.location=(52.370216,-4.895168,3.5,1733300000123); self.tick(m,f)
        m.call("axiom:ui_frame")
        self.assertEqual([m.signed(m.get(i)) for i in range(9)],[52370216,-4895168,3500,1733300000123,1,1, 1,1,2])
        self.tick(m,f); m.call("axiom:ui_frame"); self.assertEqual(m.get(4),1)     # same fix: not counted again
        f.location=(52.5,-4.75,12.25,1733300001123); self.tick(m,f); m.call("axiom:ui_frame")
        self.assertEqual([m.signed(m.get(i)) for i in range(5)],[52500000,-4750000,12250,1733300001123,2])
        # Pause stops the provider at once and drops the global references.
        f.calls.clear(); m.run_at(m.callback(3))
        self.assertEqual(f.calls,[("removeUpdates",("pending",("intent","nl.perry3d.axiom.PLACE","nl.perry3d.axiom.device"))),
                                  ("DeleteGlobalRef","lm"),("DeleteGlobalRef","pending")])
        self.assertEqual(f.globals,set()); self.assertEqual(f.frames,0)
        # Resume: the request is still wanted, so it starts again; AXIOM can stop it too.
        m.run_at(m.callback(1)); f.calls.clear(); self.tick(m,f); self.assertEqual(f.calls[-1][0],"requestLocationUpdates")
        m.call("axiom:ui_touch",0,0); f.calls.clear(); self.tick(m,f,0.01); self.assertEqual(f.calls[0][0],"removeUpdates")
        f.calls.clear(); self.tick(m,f); self.assertEqual(f.calls,[])                 # idle: no framework calls at all

    def test_approximate_location_uses_network(self):
        m,f=self.machine(); f.granted.add(pl.COARSE); self.tick(m,f)
        self.assertEqual(f.calls[-1][:2],("requestLocationUpdates","network"))
        m.call("axiom:ui_frame"); self.assertEqual(m.get(5),2)

    def test_java_exceptions_are_cleared(self):
        m,f=self.machine(); f.granted.add(pl.FINE); f.throw.add("requestLocationUpdates"); self.tick(m,f)
        self.assertIn(("ExceptionClear",),f.calls); self.assertFalse(f.pending)
        f.calls.clear(); self.tick(m,f); self.assertEqual(f.calls,[("checkSelfPermission",pl.FINE)])   # failed: no retry loop
        m.call("axiom:ui_frame"); self.assertEqual([m.get(6+i) for i in range(3)],[1,2,2])        # temporarily unavailable
        m.call("axiom:ui_touch",0,0); self.tick(m,f); self.assertEqual(f.globals,set())

    def test_bad_arguments_fault(self):
        m,f=self.machine()
        for name,arg in (("device_place_on",2),("device_place_on",-1),("device_place",6)):
            m.call(name,arg); self.assertTrue(m.fault)
if __name__=="__main__": unittest.main()
