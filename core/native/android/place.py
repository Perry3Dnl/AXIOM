"""Android backend of the AXIOM device interface: location (@Place).

Android offers location only through its Java framework, so this backend calls Android's own
framework classes from ARM64 through the JNI function table (Perry approved framework calls on
2026-12-04). There is no app Java code and no classes.dex: the calls go to classes Android
already has (Activity, LocationManager, Intent, PendingIntent, Location).

All of it runs on the main thread, at most once a second, inside a JNI local frame:
 1. Permission: Context.checkSelfPermission for precise, then approximate location. If neither
    is granted, Activity.requestPermissions shows Android's prompt, once per run.
 2. Start: LocationManager.requestLocationUpdates(provider, 1000 ms, 0 m, PendingIntent) keeps
    the provider running ("gps" with precise permission, "network" with approximate). The
    PendingIntent is an explicit broadcast to this package that nobody receives.
 3. Poll: LocationManager.getLastKnownLocation(provider) returns the newest fix; latitude,
    longitude, accuracy and time are stored for AXIOM.
 4. Stop (AXIOM asks, pause, destroy): removeUpdates and drop the global references.
AXIOM (render thread) only writes the request word and reads the stored values.
"""
import struct
# State offsets (inside device.py's region, which onCreate zeroes)
P_WANTED,P_STAGE,P_PERM,P_ASKED,P_LM,P_PI,P_NEXT=2600,2608,2616,2624,2632,2640,2648
P_LAT,P_LON,P_ACC,P_TIME,P_COUNT=2656,2664,2672,2680,2688
JENV,JARGS=2696,2704                       # main thread JNIEnv*, 5 jvalue arguments
STAGE_IDLE,STAGE_RUNNING,STAGE_FAILED=0,2,3
# JNINativeInterface indexes (checked against jni.h)
FindClass,ExceptionClear,PushLocalFrame,PopLocalFrame,NewGlobalRef,DeleteGlobalRef=6,17,19,20,21,22
NewObjectA,GetObjectClass,GetMethodID,CallObjectMethodA,CallIntMethodA,CallLongMethodA=30,31,33,36,51,54
CallFloatMethodA,CallDoubleMethodA,CallVoidMethodA,GetStaticMethodID,CallStaticObjectMethodA=57,60,63,113,116
NewStringUTF,NewObjectArray,SetObjectArrayElement,ExceptionCheck=167,172,174,228
FLAG_UPDATE_CURRENT,FLAG_MUTABLE=0x08000000,0x02000000
FINE="android.permission.ACCESS_FINE_LOCATION"; COARSE="android.permission.ACCESS_COARSE_LOCATION"
PERMISSIONS=(FINE,COARSE)
MILLIONTHS=struct.unpack("<Q",struct.pack("<d",1e6))[0]
THOUSANDS=struct.unpack("<Q",struct.pack("<d",1e3))[0]

class Jni:
    """Emits JNI calls. x19 = state throughout; x0 is always the env."""
    def __init__(self,c): self.c=c; self.texts={}
    def text(self,s):
        if s not in self.texts: self.texts[s]="jtext:%d"%len(self.texts)
        return self.texts[s]
    def call(self,index):
        c=self.c; c.ld(0,19,JENV); c.ld(16,0); c.ld(16,16,index*8); c.emit(0xd63f0200)     # blr x16
    def fail(self,label):
        """On a pending Java exception: clear it and go to label. Keeps x19..x28."""
        c=self.c; self.call(ExceptionCheck); c.mov(9,255); c.op("and",0,0,9); ok=c.unique(); c.branch(ok,"zero",0)
        self.call(ExceptionClear); c.branch(label); c.mark(ok)
    def string(self,s,dest):
        c=self.c; c.adr(1,self.text(s)); self.call(NewStringUTF); c.reg(dest,0)
    def method(self,obj,name,sig,fail,dest=25):
        """x(dest) = method id of name/sig on the class of x(obj)."""
        c=self.c; c.reg(1,obj); self.call(GetObjectClass); c.reg(24,0)
        c.reg(1,24); c.adr(2,self.text(name)); c.adr(3,self.text(sig)); self.call(GetMethodID); c.reg(dest,0)
        self.fail(fail); c.branch(fail,"zero",dest)
    def invoke(self,index,obj,mid=25):
        c=self.c; c.reg(1,obj); c.reg(2,mid); c.imm(3,19,JARGS); self.call(index)
    def arg(self,i,reg): self.c.st(reg,19,JARGS+8*i)
    def finish(self):
        c=self.c
        for s,label in self.texts.items():
            c.mark(label); data=s.encode()+b"\0"; data+=bytes(-len(data)%4)
            c.words.extend(struct.unpack("<%dI"%(len(data)//4),data))

def on_create(c,d):
    c.ld(9,20,16); c.st(9,19,JENV)              # activity->env: the main thread's JNIEnv

def emit(c,d,ldar,stlr,global_):
    j=Jni(c)
    # device_place_on(on 0/1): AXIOM asks for fixes or stops them. 1 = this device has location.
    c.mark("device_place_on"); c.mov(10,1); c.cmp(0,10); c.branch("native_fault","cond",8)
    global_(c,9); c.imm(9,9,P_WANTED); stlr(c,0,9); c.mov(0,1); c.emit(0xd65f03c0)
    # device_place(what): 0 latitude, 1 longitude (millionths of a degree), 2 accuracy (mm),
    # 3 time of the fix (ms since 1970), 4 fixes so far, 5 permission (0 none, 1 precise, 2 approximate)
    c.mark("device_place"); c.mov(10,5); c.cmp(0,10); c.branch("native_fault","cond",8); global_(c,9)
    for what,off in enumerate((P_LAT,P_LON,P_ACC,P_TIME)):
        n=c.unique(); c.cmpi(0,what); c.branch(n,"cond",1); c.ld(0,9,off); c.emit(0xd65f03c0); c.mark(n)
    n=c.unique(); c.cmpi(0,4); c.branch(n,"cond",1); c.imm(9,9,P_COUNT); ldar(c,0,9); c.emit(0xd65f03c0); c.mark(n)
    c.ld(0,9,P_PERM); c.emit(0xd65f03c0)
    # device_place_state(field): 0 support (1: Android has a location service), 1 availability
    # (1 fixes arriving, 2 the location service refused to start, 0 not known yet), 2 permission
    # (2 granted, 4 asked and not granted, 0 not asked yet). Never prompts.
    c.mark("device_place_state"); c.mov(10,2); c.cmp(0,10); c.branch("native_fault","cond",8); global_(c,9)
    f1,f2,ret=c.unique(),c.unique(),c.unique()
    c.cmpi(0,1); c.branch(f1,"cond",0); c.cmpi(0,2); c.branch(f2,"cond",0); c.mov(0,1); c.emit(0xd65f03c0)
    c.mark(f1); c.ld(10,9,P_STAGE); c.mov(0,2); c.cmpi(10,STAGE_FAILED); c.branch(ret,"cond",0)
    c.imm(10,9,P_COUNT); ldar(c,10,10); c.mov(0,0); c.branch(ret,"zero",10); c.mov(0,1); c.branch(ret)
    c.mark(f2); c.ld(10,9,P_PERM); c.mov(0,2); c.branch(ret,"nonzero",10)
    c.ld(10,9,P_ASKED); c.mov(0,4); c.branch(ret,"nonzero",10); c.mov(0,0)
    c.mark(ret); c.emit(0xd65f03c0)

    # place_sync(x0 = 1: stop now, as on pause). Main thread.
    out,pop,stop,failed,poll,start,granted,ask_done,stopped=[c.unique() for _ in range(9)]
    c.mark("place_sync"); c.enter(); global_(c); c.reg(28,0)
    c.imm(9,19,P_WANTED); ldar(c,22,9); keep=c.unique(); c.branch(keep,"zero",28); c.mov(22,0); c.mark(keep)
    busy=c.unique(); c.branch(busy,"nonzero",22); c.ld(9,19,P_STAGE); c.branch(out,"zero",9); c.mark(busy)
    now=c.unique(); c.branch(now,"nonzero",28); c.branch(now,"zero",22)   # once a second; stopping is at once
    c.call("native_ms"); c.ld(9,19,P_NEXT); c.cmp(0,9); c.branch(out,"cond",3)
    c.mov(9,1000); c.op("add",9,0,9); c.st(9,19,P_NEXT); c.mark(now)
    c.mov(1,64); j.call(PushLocalFrame)
    c.ld(20,19,168); c.ld(20,20,24)                                  # x20 = the activity (jobject)
    c.branch(stop,"zero",22)
    # 1. Permission: precise, else approximate.
    c.mov(26,1)
    for k,perm in enumerate(PERMISSIONS):
        nxt=c.unique()
        j.method(20,"checkSelfPermission","(Ljava/lang/String;)I",failed)
        j.string(perm,23); j.arg(0,23); j.invoke(CallIntMethodA,20); c.emit(0x93407c17)   # sxtw x23,w0
        j.fail(failed); c.branch(granted,"zero",23)
        c.mov(26,2 if k==0 else 0)
    c.st(26,19,P_PERM)
    c.ld(9,19,P_ASKED); c.branch(pop,"nonzero",9); c.mov(9,1); c.st(9,19,P_ASKED)
    # Ask once per run: Activity.requestPermissions(new String[]{FINE, COARSE}, 7)
    c.adr(1,j.text("java/lang/String")); j.call(FindClass); c.reg(24,0); j.fail(pop)
    j.string(FINE,23); c.mov(1,2); c.reg(2,24); c.reg(3,23); j.call(NewObjectArray); c.reg(27,0); j.fail(pop)
    j.string(COARSE,23); c.reg(1,27); c.mov(2,1); c.reg(3,23); j.call(SetObjectArrayElement); j.fail(pop)
    j.method(20,"requestPermissions","([Ljava/lang/String;I)V",pop)
    j.arg(0,27); c.mov(9,7); j.arg(1,9); j.invoke(CallVoidMethodA,20); j.fail(pop); c.branch(pop)
    c.mark(granted); c.st(26,19,P_PERM)
    c.ld(9,19,P_STAGE); c.cmpi(9,STAGE_RUNNING); c.branch(poll,"cond",0); c.branch(pop,"nonzero",9)
    # 2. Start: LocationManager, an explicit PendingIntent, requestLocationUpdates.
    c.mark(start)
    j.method(20,"getSystemService","(Ljava/lang/String;)Ljava/lang/Object;",failed)
    j.string("location",23); j.arg(0,23); j.invoke(CallObjectMethodA,20); c.reg(22,0); j.fail(failed); c.branch(failed,"zero",22)
    c.reg(1,22); j.call(NewGlobalRef); c.st(0,19,P_LM)
    j.method(20,"getPackageName","()Ljava/lang/String;",failed); j.invoke(CallObjectMethodA,20); c.reg(23,0); j.fail(failed)
    c.adr(1,j.text("android/content/Intent")); j.call(FindClass); c.reg(24,0); j.fail(failed)
    c.reg(1,24); c.adr(2,j.text("<init>")); c.adr(3,j.text("(Ljava/lang/String;)V")); j.call(GetMethodID); c.reg(25,0); j.fail(failed)
    j.string("nl.perry3d.axiom.PLACE",27); j.arg(0,27); c.reg(1,24); c.reg(2,25); c.imm(3,19,JARGS); j.call(NewObjectA); c.reg(27,0); j.fail(failed)
    j.method(27,"setPackage","(Ljava/lang/String;)Landroid/content/Intent;",failed); j.arg(0,23); j.invoke(CallObjectMethodA,27); j.fail(failed)
    c.adr(1,j.text("android/app/PendingIntent")); j.call(FindClass); c.reg(24,0); j.fail(failed)
    c.reg(1,24); c.adr(2,j.text("getBroadcast")); c.adr(3,j.text("(Landroid/content/Context;ILandroid/content/Intent;I)Landroid/app/PendingIntent;"))
    j.call(GetStaticMethodID); c.reg(25,0); j.fail(failed)
    j.arg(0,20); j.arg(1,31); j.arg(2,27); c.mov(9,FLAG_UPDATE_CURRENT|FLAG_MUTABLE); j.arg(3,9)
    c.reg(1,24); c.reg(2,25); c.imm(3,19,JARGS); j.call(CallStaticObjectMethodA); c.reg(27,0); j.fail(failed); c.branch(failed,"zero",27)
    c.reg(1,27); j.call(NewGlobalRef); c.st(0,19,P_PI)
    j.method(22,"requestLocationUpdates","(Ljava/lang/String;JFLandroid/app/PendingIntent;)V",failed)
    c.call("place_provider"); j.arg(0,0); c.mov(9,1000); j.arg(1,9); j.arg(2,31); c.ld(9,19,P_PI); j.arg(3,9)
    j.invoke(CallVoidMethodA,22); j.fail(failed)
    c.mov(9,STAGE_RUNNING); c.st(9,19,P_STAGE); c.branch(pop)
    c.mark(failed); c.mov(9,STAGE_FAILED); c.st(9,19,P_STAGE); c.branch(pop)
    # 3. Poll the newest fix.
    c.mark(poll); c.ld(22,19,P_LM)
    j.method(22,"getLastKnownLocation","(Ljava/lang/String;)Landroid/location/Location;",pop)
    c.call("place_provider"); j.arg(0,0); j.invoke(CallObjectMethodA,22); c.reg(23,0); j.fail(pop); c.branch(pop,"zero",23)
    j.method(23,"getTime","()J",pop); j.invoke(CallLongMethodA,23); c.reg(26,0); j.fail(pop)
    c.ld(9,19,P_TIME); c.cmp(26,9); c.branch(pop,"cond",0)
    for name,sig,index,scale,off in (("getLatitude","()D",CallDoubleMethodA,MILLIONTHS,P_LAT),
                                     ("getLongitude","()D",CallDoubleMethodA,MILLIONTHS,P_LON),
                                     ("getAccuracy","()F",CallFloatMethodA,THOUSANDS,P_ACC)):
        j.method(23,name,sig,pop); j.invoke(index,23)
        if sig=="()F": c.emit(0x1e22c000)                               # fcvt d0,s0
        c.mov(9,scale); c.emit(0x9e670121); c.emit(0x1e610800); c.emit(0x9e60001b)  # fmov d1,x9; fmul d0,d0,d1; fcvtns x27,d0
        j.fail(pop); c.st(27,19,off)
    c.st(26,19,P_TIME); c.ld(9,19,P_COUNT); c.imm(9,9,1); c.imm(10,19,P_COUNT); stlr(c,9,10); c.branch(pop)
    # 4. Stop.
    c.mark(stop); c.ld(9,19,P_STAGE); c.cmpi(9,STAGE_RUNNING); c.branch(stopped,"cond",1)
    c.ld(22,19,P_LM); j.method(22,"removeUpdates","(Landroid/app/PendingIntent;)V",stopped)
    c.ld(9,19,P_PI); j.arg(0,9); j.invoke(CallVoidMethodA,22); j.fail(stopped)
    c.mark(stopped)
    for off in (P_LM,P_PI):
        z=c.unique(); c.ld(1,19,off); c.branch(z,"zero",1); j.call(DeleteGlobalRef); c.st(31,19,off); c.mark(z)
    c.st(31,19,P_STAGE)
    c.mark(pop); c.mov(1,0); j.call(PopLocalFrame)
    c.mark(out); c.leave()
    # place_provider: a new local String, "gps" with precise permission, else "network".
    c.mark("place_provider"); c.enter(); global_(c); c.ld(9,19,P_PERM); c.cmpi(9,1)
    net=c.unique(); c.branch(net,"cond",1); c.adr(1,j.text("gps")); j.call(NewStringUTF); c.leave()
    c.mark(net); c.adr(1,j.text("network")); j.call(NewStringUTF); c.leave()
    j.finish()
