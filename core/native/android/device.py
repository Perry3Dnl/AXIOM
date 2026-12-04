"""Android backend of the AXIOM device interface (core/native/device/interface.py, INTERFACE.md).

AXIOM programs call the interface (device_sensor, device_screen, device_file_...); this file is the
Android implementation, emitted as ARM64 by the direct backend. Another platform gets its own
backend for the same calls, kinds and units, so programs do not change per phone.

Only the code for the effects a program uses is emitted. Android is reached through its C ABI
(libandroid) and Linux system calls; there is no app Java, C or interpreter.

Threads. AXIOM code runs on the render thread (ui_init on the main thread, before that thread
starts). Android sensor and configuration calls stay on the main thread: AXIOM only writes a
request word (release store) and reads values the main thread wrote. Files are plain system calls
made by the thread that runs the AXIOM code; nothing else touches them.
"""
import struct,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"device"))
import interface as ax
import place

# Device region of the state (offsets from "state"), after GEN; onCreate zeroes it.
DEVICE=1536
SENSOR_KINDS=ax.SENSOR_KINDS+1   # AXIOM sensor kinds 1..12 (entry 0 is never present)
SENSOR=1536; SENSOR_SIZE=80
# AXIOM sensor kind -> Android sensor type (ASENSOR_TYPE_*). Values, units and axes already match.
ANDROID_TYPE={1:1,2:4,3:2,4:5,5:6,6:8,7:9,8:10,9:11,10:19,11:12,12:13}
ANDROID_TYPES=21         # Android types 0..20 map back to AXIOM kinds (0 = not one of ours)
assert set(ANDROID_TYPE)==set(ax.SENSORS) and max(ANDROID_TYPE.values())<ANDROID_TYPES
# per kind: +0 ASensor* (main, set once in onCreate), +8 wanted period in us (render writes),
# +16 period last applied (main), +24 events received (main, release store), +32.. 4 values
S_SENSOR,S_WANTED,S_ACTIVE,S_COUNT,S_VALUES,S_TIME=0,8,16,24,32,72   # S_TIME = axis 5
EVENT=2880               # one ASensorEvent (104 bytes), main thread only
SQUEUE,SMANAGER=2992,3000
ORIENT,DENSITY=3016,3024 # AConfiguration orientation (1 portrait, 2 landscape) and density dpi
PATHLEN,DIGITS=3040,3048 # length of the files folder path; 16 bytes of scratch for file numbers
PATH=3072                # files folder path, then "/<n>.axw" when a file is named
PATH_MAX=900
DEVICE_END=4096
FILE_LIMIT=ax.FILE_LIMIT; WORD_LIMIT=ax.WORD_LIMIT
MILLIONTHS=struct.unpack("<Q",struct.pack("<d",1e6))[0]

IMPORTS=["ASensorManager_getInstanceForPackage","ASensorManager_getDefaultSensor",
 "ASensorManager_createEventQueue","ASensorManager_destroyEventQueue",
 "ASensorEventQueue_registerSensor","ASensorEventQueue_disableSensor","ASensorEventQueue_getEvents",
 "AConfiguration_new","AConfiguration_delete","AConfiguration_fromAssetManager",
 "AConfiguration_getOrientation","AConfiguration_getDensity"]
CAPS={n:a for n,(a,_) in ax.CALLS.items()}
EFFECTS={n:e for n,(_,e) in ax.CALLS.items()}
KNOWN_EFFECTS=ax.EFFECTS
def files(uses): return bool(uses&{"@File",">File"})

# Linux arm64 system calls and flags
OPENAT,CLOSE,PREAD,PWRITE,FSTAT,UNLINKAT,GETDENTS,MKDIRAT=56,57,67,68,80,35,61,34
AT_FDCWD=-100
O_RDONLY,O_RDWR,O_CREAT,O_DIRECTORY,O_CLOEXEC=0,2,0o100,0o40000,0o2000000
# ARM64 UAPI differs from x86/asm-generic: 0400000 is O_LARGEFILE here.
O_NOFOLLOW,O_NONBLOCK=0o100000,0o4000

def strb_post(c,t,n,step=1): c.emit(0x38000400|((step&511)<<12)|(n<<5)|t)
def ldrb_post(c,t,n,step=1): c.emit(0x38400400|((step&511)<<12)|(n<<5)|t)
def strb_pre(c,t,n,step): c.emit(0x38000c00|((step&511)<<12)|(n<<5)|t)
def ldrh(c,t,n,off): c.emit(0x79400000|((off//2)<<10)|(n<<5)|t)
def ldr_s(c,t,n,off): c.emit(0xbd400000|((off//4)<<10)|(n<<5)|t)
def ldrb_index(c,t,n,m): c.emit(0x38606800|(m<<16)|(n<<5)|t)       # ldrb wt,[xn,xm]
def table(c,label,data):
    c.mark(label); data=bytes(data)+bytes(-len(data)%4); c.words.extend(struct.unpack("<%dI"%(len(data)//4),data))
def check_index(c,r,limit):
    """Fault unless 0 <= x(r) <= limit (one unsigned compare also rejects negatives)."""
    c.mov(10,limit); c.cmp(r,10); c.branch("native_fault","cond",8)
def check_kind(c):
    # Kind 0 is not a sensor. The unsigned check rejects it and negatives.
    c.imm(9,0,1,True); check_index(c,9,SENSOR_KINDS-2)

def on_create(c,uses,d):
    """Main thread, before ui_init and before the render thread starts. x19 = state, x20 = activity."""
    # Zero the device region (it lies after GEN, which onCreate keeps).
    c.mov(9,0); c.imm(10,19,DEVICE); c.mov(11,(DEVICE_END-DEVICE)//8)
    z=c.unique(); c.mark(z); c.st(9,10); c.imm(10,10,8); c.imm(11,11,1,True); c.branch(z,"nonzero",11)
    if "@Sensor" in uses:
        none=c.unique()
        c.adr(0,"empty_text"); c.call("ASensorManager_getInstanceForPackage"); c.st(0,19,SMANAGER); c.branch(none,"zero",0)
        c.mov(21,1); kinds=c.unique(); c.mark(kinds)                       # ASensor* of each kind, or 0
        c.adr(9,"android_types"); ldrb_index(c,1,9,21); c.ld(0,19,SMANAGER); c.call("ASensorManager_getDefaultSensor")
        c.mov(9,SENSOR_SIZE); c.op("mul",9,21,9); c.op("add",9,9,19); c.imm(9,9,SENSOR); c.st(0,9,S_SENSOR)
        c.imm(21,21,1); c.cmpi(21,SENSOR_KINDS); c.branch(kinds,"cond",11)
        c.call("ALooper_forThread"); c.reg(1,0); c.ld(0,19,SMANAGER); c.mov(2,-1)
        c.adr(3,"sensor_callback"); c.mov(4,0); c.call("ASensorManager_createEventQueue"); c.st(0,19,SQUEUE)
        c.mark(none)
    if "@Screen" in uses: c.call("read_configuration")
    if files(uses):
        # The files folder: copy activity->internalDataPath and make sure the folder exists.
        none=c.unique(); c.ld(9,20,32); c.branch(none,"zero",9); c.imm(10,19,PATH); c.mov(11,0)
        cp=c.unique(); done=c.unique(); c.mark(cp); ldrb_post(c,12,9); c.branch(done,"zero",12)
        strb_post(c,12,10); c.imm(11,11,1); c.cmpi(11,PATH_MAX); c.branch(none,"cond",10); c.branch(cp)
        c.mark(done); c.st(11,19,PATHLEN); strb_post(c,31,10)
        c.mov(0,AT_FDCWD); c.imm(1,19,PATH); c.mov(2,0o700); d.syscall(c,MKDIRAT)   # EEXIST is fine
        c.mark(none)
    if "@Place" in uses: place.on_create(c,d)

def on_frame(c,uses,d):
    """Main thread, each display frame while running (x19 = state)."""
    if "@Sensor" in uses: c.mov(0,0); c.call("sensor_sync")
    if "@Place" in uses: c.mov(0,0); c.call("place_sync")
def on_pause(c,uses,d):
    if "@Sensor" in uses: c.mov(0,1); c.call("sensor_sync")              # sensors off while paused
    if "@Place" in uses: c.mov(0,1); c.call("place_sync")                # location too
def on_destroy(c,uses,d):
    if "@Place" in uses: c.mov(0,1); c.call("place_sync")
    if "@Sensor" in uses:
        c.mov(0,1); c.call("sensor_sync"); d.global_(c)
        z=c.unique(); c.ld(1,19,SQUEUE); c.branch(z,"zero",1); c.ld(0,19,SMANAGER)
        c.call("ASensorManager_destroyEventQueue"); d.global_(c); c.st(31,19,SQUEUE); c.mark(z)
def callbacks(uses):
    """Extra ANativeActivityCallbacks entries: index -> label."""
    return {14:"configuration_changed"} if "@Screen" in uses else {}

def emit(c,uses,d):
    """Platform routines and AXIOM capabilities for the device effects in use."""
    global_,syscall,ldar,stlr=d.global_,d.syscall,d.ldar,d.stlr
    c.mark("empty_text"); c.emit(0)
    if "@Place" in uses: place.emit(c,d,ldar,stlr,global_)
    if "@Sensor" in uses:
        table(c,"android_types",[ANDROID_TYPE.get(k,0) for k in range(SENSOR_KINDS)])
        back=[0]*ANDROID_TYPES
        for k,t in ANDROID_TYPE.items(): back[t]=k
        table(c,"axiom_kinds",back)
    if "@Sensor" in uses:
        # Looper callback (main thread): drain the queue, keep the newest values of each kind.
        # Values are stored in millionths (rounded), so 9.81 m/s^2 reads as 9810000.
        c.mark("sensor_callback"); c.enter(); global_(c); c.mov(9,MILLIONTHS); c.emit(0x9e670121)  # fmov d1,x9
        loop,done,skip=c.unique(),c.unique(),c.unique()
        c.mark(loop); c.ld(0,19,SQUEUE); c.branch(done,"zero",0); c.imm(1,19,EVENT); c.mov(2,1)
        c.call("ASensorEventQueue_getEvents"); c.cmpi(0,0); c.branch(done,"cond",13)
        c.mov(9,MILLIONTHS); c.emit(0x9e670121)                             # d1 again (callee may clobber)
        c.ld(9,19,EVENT+8,w=True); c.cmpi(9,ANDROID_TYPES-1); c.branch(loop,"cond",8)
        c.adr(10,"axiom_kinds"); ldrb_index(c,9,10,9); c.branch(loop,"zero",9)
        c.mov(10,SENSOR_SIZE); c.op("mul",10,9,10); c.op("add",10,10,19); c.imm(10,10,SENSOR)
        c.ld(11,10,S_SENSOR); c.branch(loop,"zero",11)
        steps,stored=c.unique(),c.unique(); c.cmpi(9,10); c.branch(steps,"cond",0)
        for a in range(4):
            ldr_s(c,0,19,EVENT+24+4*a); c.emit(0x1e22c000)                 # fcvt d0,s0
            c.emit(0x1e610800); c.emit(0x9e60000b)                         # fmul d0,d0,d1; fcvtns x11,d0
            c.st(11,10,S_VALUES+8*a)
        c.branch(stored)
        c.mark(steps); c.ld(11,19,EVENT+24); c.mov(12,1000000); c.op("mul",11,11,12); c.st(11,10,S_VALUES)  # step counter: u64
        c.mark(stored); c.ld(11,19,EVENT+16); c.mov(12,1000); c.op("udiv",11,11,12); c.st(11,10,S_TIME)   # ns -> us
        c.ld(11,10,S_COUNT); c.imm(11,11,1); c.imm(12,10,S_COUNT); stlr(c,11,12); c.branch(loop)
        c.mark(done); c.mov(0,1); c.leave()
        # sensor_sync(x0 = 1: all off): apply what AXIOM asked for. Main thread only.
        c.mark("sensor_sync"); c.enter(); global_(c); c.reg(22,0); c.ld(23,19,SQUEUE)
        out=c.unique(); c.branch(out,"zero",23); c.mov(21,1); kinds=c.unique(); nxt=c.unique()
        c.mark(kinds); c.mov(9,SENSOR_SIZE); c.op("mul",24,21,9); c.op("add",24,24,19); c.imm(24,24,SENSOR)
        c.ld(25,24,S_SENSOR); c.branch(nxt,"zero",25)
        c.imm(9,24,S_WANTED); ldar(c,26,9); keep=c.unique(); c.branch(keep,"zero",22); c.mov(26,0); c.mark(keep)
        c.ld(27,24,S_ACTIVE); c.cmp(26,27); c.branch(nxt,"cond",0)
        off=c.unique(); c.branch(off,"zero",27); c.reg(0,23); c.reg(1,25); c.callint("ASensorEventQueue_disableSensor")
        c.mark(off); c.st(26,24,S_ACTIVE); c.branch(nxt,"zero",26)
        # A failed registration is not retried until AXIOM asks for another rate.
        c.reg(0,23); c.reg(1,25); c.reg(2,26); c.mov(3,0); c.callint("ASensorEventQueue_registerSensor")
        c.mark(nxt); c.imm(21,21,1); c.cmpi(21,SENSOR_KINDS); c.branch(kinds,"cond",11)
        c.mark(out); c.leave()
        # device_sensor_on(kind, hz): ask for kind at hz (1..200) or off (0). 1 = the device has it.
        c.mark("device_sensor_on"); check_kind(c); check_index(c,1,200)
        global_(c,9); c.mov(10,SENSOR_SIZE); c.op("mul",10,0,10); c.op("add",9,9,10); c.imm(9,9,SENSOR)
        absent=c.unique(); c.ld(10,9,S_SENSOR); c.branch(absent,"zero",10)
        c.mov(11,0); z=c.unique(); c.branch(z,"zero",1); c.mov(11,1000000); c.op("udiv",11,11,1); c.mark(z)
        c.imm(10,9,S_WANTED); stlr(c,11,10); c.mov(0,1); c.emit(0xd65f03c0)
        c.mark(absent); c.mov(0,0); c.emit(0xd65f03c0)
        # device_sensor(kind, axis): axis 0..3 = newest value in millionths, 4 = events received,
        # 5 = time of the newest event in microseconds (monotonic, the device's sensor clock).
        c.mark("device_sensor"); check_kind(c); check_index(c,1,5)
        global_(c,9); c.mov(10,SENSOR_SIZE); c.op("mul",10,0,10); c.op("add",9,9,10); c.imm(9,9,SENSOR)
        count=c.unique(); c.cmpi(1,4); c.branch(count,"cond",0)
        # Acquire the writer's publication before reading a value on the render
        # thread. Different calls may still see different sensor events.
        c.imm(11,9,S_COUNT); ldar(c,12,11)
        c.mov(10,8); c.op("mul",10,1,10); c.op("add",9,9,10); c.ld(0,9,S_VALUES); c.emit(0xd65f03c0)
        c.mark(count); c.imm(9,9,S_COUNT); ldar(c,0,9); c.emit(0xd65f03c0)
        # device_sensor_state(kind, field): support 1/2 (0 when Android gave no sensor manager),
        # availability 1 for a sensor the device has, permission 1 (not required).
        c.mark("device_sensor_state"); check_kind(c); check_index(c,1,2)
        global_(c,9); c.mov(10,SENSOR_SIZE); c.op("mul",10,0,10); c.op("add",10,9,10); c.imm(10,10,SENSOR)
        c.ld(10,10,S_SENSOR); f1,f2,ret=c.unique(),c.unique(),c.unique()
        c.cmpi(1,1); c.branch(f1,"cond",0); c.cmpi(1,2); c.branch(f2,"cond",0)
        c.mov(0,1); c.branch(ret,"nonzero",10); c.ld(10,9,SMANAGER); c.mov(0,0); c.branch(ret,"zero",10); c.mov(0,2); c.branch(ret)
        c.mark(f1); c.mov(0,0); c.branch(ret,"zero",10); c.mov(0,1); c.branch(ret)
        c.mark(f2); c.mov(0,1); c.mark(ret); c.emit(0xd65f03c0)
    if "@Screen" in uses:
        c.mark("configuration_changed"); c.enter(); c.call("read_configuration"); c.leave()
        # Orientation and density from the activity's configuration (main thread).
        c.mark("read_configuration"); c.enter(); global_(c); c.call("AConfiguration_new")
        z=c.unique(); c.branch(z,"zero",0); c.reg(21,0); global_(c); c.ld(1,19,168); c.ld(1,1,64)
        c.call("AConfiguration_fromAssetManager"); c.reg(0,21); c.callint("AConfiguration_getOrientation")
        global_(c); c.st(0,19,ORIENT); c.reg(0,21); c.callint("AConfiguration_getDensity"); global_(c); c.st(0,19,DENSITY)
        c.reg(0,21); c.call("AConfiguration_delete"); c.mark(z); c.leave()
        # device_screen(what): 0 width px, 1 height px, 2 orientation (1 portrait, 2 landscape,
        # 0 unknown), 3 density dpi, 4 pixels per logical pixel. 0 until known.
        c.mark("device_screen"); check_index(c,0,4); global_(c,9)
        other,cached,portrait=c.unique(),c.unique(),c.unique()
        c.cmpi(0,2); c.branch(other,"cond",1)
        # A NativeActivity asset manager can retain the startup orientation
        # after its window rotates. The actual surface dimensions are current;
        # use configuration only before a surface exists or for a square one.
        c.ld(10,9,40); c.ld(11,9,48); c.branch(cached,"zero",10); c.branch(cached,"zero",11)
        c.cmp(10,11); c.branch(cached,"cond",0); c.branch(portrait,"cond",11)
        c.mov(0,2); c.emit(0xd65f03c0)
        c.mark(portrait); c.mov(0,1); c.emit(0xd65f03c0)
        c.mark(cached); c.ld(0,9,ORIENT); c.emit(0xd65f03c0); c.mark(other)
        for what,off in enumerate((40,48,ORIENT,DENSITY,64)):
            n=c.unique(); c.cmpi(0,what); c.branch(n,"cond",1); c.ld(0,9,off); c.emit(0xd65f03c0); c.mark(n)
        c.branch("native_fault")
        # device_screen_state(field): supported; ready while there is a drawable surface (scale > 0),
        # temporarily unavailable without one (minimised, too small, no window yet); no permission.
        c.mark("device_screen_state"); check_index(c,0,2); global_(c,9); ret=c.unique()
        c.mov(10,1); c.cmp(0,10); c.mov(0,1); c.branch(ret,"cond",1)
        c.ld(10,9,64); c.branch(ret,"nonzero",10); c.mov(0,2); c.mark(ret); c.emit(0xd65f03c0)
    if files(uses):
        # file_path(x0 = n): "<files folder>/<n>.axw" in the state; returns its address.
        c.mark("file_path"); global_(c,9); c.ld(10,9,PATHLEN); c.imm(11,9,PATH); c.op("add",11,11,10)
        c.mov(12,ord("/")); strb_post(c,12,11); c.imm(13,9,DIGITS+16); c.reg(14,13); c.mov(15,10)
        dl=c.unique(); c.mark(dl); c.op("udiv",16,0,15); c.emit(0x9b008000|(15<<16)|(0<<10)|(16<<5)|17)  # msub x17,x16,x15,x0
        c.imm(17,17,ord("0")); strb_pre(c,17,14,-1); c.reg(0,16); c.branch(dl,"nonzero",0)
        cp=c.unique(); end=c.unique(); c.mark(cp); c.cmp(14,13); c.branch(end,"cond",0)
        ldrb_post(c,17,14); strb_post(c,17,11); c.branch(cp); c.mark(end)
        for ch in b".axw": c.mov(12,ch); strb_post(c,12,11)
        strb_post(c,31,11); c.imm(0,9,PATH); c.emit(0xd65f03c0)
        def opened(flags,missing):
            """x0 = file number (checked). Opens it; x20 = fd. Branches to missing on failure."""
            c.reg(21,0); global_(c); c.ld(9,19,PATHLEN); c.branch(missing,"zero",9)
            c.reg(0,21); c.call("file_path"); c.reg(1,0); c.mov(0,AT_FDCWD); c.mov(2,flags|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK); c.mov(3,0o600)
            syscall(c,OPENAT); c.cmpi(0,0); c.branch(missing,"cond",11); c.reg(20,0)
            # A numbered entry must be a regular file. O_NOFOLLOW prevents a
            # symlink from escaping app storage; O_NONBLOCK prevents FIFO opens
            # from hanging before fstat can reject them. Keep caller data at
            # SP+96 intact (device_file_write stores its value there).
            bad,ok=c.unique(),c.unique()
            c.reg(0,20); c.imm(1,31,112); syscall(c,FSTAT); c.branch(bad,"nonzero",0)
            c.ld(9,31,128,w=True); c.mov(10,0o170000); c.op("and",9,9,10)
            c.mov(10,0o100000); c.cmp(9,10); c.branch(ok,"cond",0)
            c.mark(bad); c.reg(0,20); syscall(c,CLOSE); c.branch(missing); c.mark(ok)
        def close(): c.reg(0,20); syscall(c,CLOSE)
        # device_file_size(f): number of 64-bit words in file f, -1 when it does not exist.
        c.mark("device_file_size"); check_index(c,0,FILE_LIMIT); c.enter(); missing=c.unique()
        opened(O_RDONLY,missing); close()
        c.ld(0,31,112+48); c.mov(9,3); c.op("lsr",0,0,9); c.leave()
        c.mark(missing); c.mov(0,-1); c.leave()
        # device_file_read(f, i): word i of file f. A missing file or word is a fault, like an index
        # out of range: check device_file_size first.
        c.mark("device_file_read"); check_index(c,0,FILE_LIMIT); check_index(c,1,WORD_LIMIT-1)
        c.enter(); c.reg(22,1); missing=c.unique(); opened(O_RDONLY,missing)
        c.reg(0,20); c.imm(1,31,96); c.mov(2,8); c.mov(9,8); c.op("mul",3,22,9); syscall(c,PREAD); c.reg(22,0); close()
        c.cmpi(22,8); c.branch("native_fault","cond",1); c.ld(0,31,96); c.leave()
        c.mark(missing); c.branch("native_fault")
        # device_file_write(f, i, value): 1 when written, 0 when the device refused (full, no folder).
        # Writing past the end makes the file longer; the words in between read as 0.
        c.mark("device_file_write"); check_index(c,0,FILE_LIMIT); check_index(c,1,WORD_LIMIT-1)
        c.enter(); c.reg(22,1); c.st(2,31,96); missing=c.unique(); opened(O_RDWR|O_CREAT,missing)
        c.reg(0,20); c.imm(1,31,96); c.mov(2,8); c.mov(9,8); c.op("mul",3,22,9); syscall(c,PWRITE); c.reg(22,0); close()
        c.cmpi(22,8); c.branch(missing,"cond",1); c.mov(0,1); c.leave()
        c.mark(missing); c.mov(0,0); c.leave()
        # Directory enumeration must apply the same regular-file rule as open.
        # Check with fstat rather than relying on d_type (which may be unknown).
        c.mark("file_regular"); c.enter(); missing=c.unique()
        opened(O_RDONLY,missing); close(); c.mov(0,1); c.leave()
        c.mark(missing); c.mov(0,0); c.leave()
        # device_file_delete(f): 1 when f existed and is gone, 0 otherwise.
        # device_file_state(field): supported and ready when the app has a files folder (else
        # unsupported, availability unknown); no permission needed for the app's own files.
        c.mark("device_file_state"); check_index(c,0,2); global_(c,9); c.ld(10,9,PATHLEN); ret=c.unique()
        f1,f2=c.unique(),c.unique(); c.cmpi(0,1); c.branch(f1,"cond",0); c.cmpi(0,2); c.branch(f2,"cond",0)
        c.mov(0,1); c.branch(ret,"nonzero",10); c.mov(0,2); c.branch(ret)
        c.mark(f1); c.mov(0,1); c.branch(ret,"nonzero",10); c.mov(0,0); c.branch(ret)
        c.mark(f2); c.mov(0,1); c.mark(ret); c.emit(0xd65f03c0)
        c.mark("device_file_delete"); check_index(c,0,FILE_LIMIT); c.enter(); global_(c); missing=c.unique()
        c.ld(9,19,PATHLEN); c.branch(missing,"zero",9); c.call("file_path"); c.reg(1,0); c.mov(0,AT_FDCWD); c.mov(2,0)
        syscall(c,UNLINKAT); c.branch(missing,"nonzero",0); c.mov(0,1); c.leave()
        c.mark(missing); c.mov(0,0); c.leave()
        # device_file_next(f): the smallest file number above f that exists, or -1. f = -1 starts.
        # Only names AXIOM itself writes count: digits without a leading zero, then ".axw".
        c.mark("device_file_next"); c.imm(9,0,1); check_index(c,9,FILE_LIMIT+1)
        c.enter(4080); c.reg(21,0); c.mov(22,1<<62); missing=c.unique(); out=c.unique()
        global_(c); c.ld(9,19,PATHLEN); c.branch(missing,"zero",9); c.imm(10,19,PATH); c.op("add",10,10,9); strb_post(c,31,10)
        c.mov(0,AT_FDCWD); c.imm(1,19,PATH); c.mov(2,O_RDONLY|O_DIRECTORY|O_CLOEXEC); c.mov(3,0); syscall(c,OPENAT)
        c.cmpi(0,0); c.branch(missing,"cond",11); c.reg(20,0)
        batch,entry,dl,notd,skip,done=[c.unique() for _ in range(6)]
        c.mark(batch); c.reg(0,20); c.imm(1,31,96); c.mov(2,3968); syscall(c,GETDENTS); c.cmpi(0,0); c.branch(done,"cond",13)
        c.imm(23,31,96); c.op("add",24,23,0)
        c.mark(entry); c.cmp(23,24); c.branch(batch,"cond",2); c.imm(25,23,19); c.mov(26,0); c.mov(27,0)
        c.mark(dl); ldrb_post(c,9,25); c.imm(10,9,ord("0"),True); c.cmpi(10,9); c.branch(notd,"cond",8)
        lead=c.unique(); c.branch(lead,"zero",27); c.branch(skip,"zero",26); c.mark(lead)   # "0" then a digit: leading zero
        c.cmpi(27,9); c.branch(skip,"cond",10)
        c.mov(11,10); c.op("mul",26,26,11); c.op("add",26,26,10); c.imm(27,27,1); c.branch(dl)
        c.mark(notd); c.branch(skip,"zero",27); c.cmpi(9,ord(".")); c.branch(skip,"cond",1)
        for ch in b"axw\0": ldrb_post(c,9,25); c.cmpi(9,ch); c.branch(skip,"cond",1)
        c.cmp(26,21); c.branch(skip,"cond",13); c.cmp(26,22); c.branch(skip,"cond",10)
        c.reg(0,26); c.call("file_regular"); c.branch(skip,"zero",0); c.reg(22,26)
        c.mark(skip); ldrh(c,9,23,16); c.op("add",23,23,9); c.branch(entry)
        c.mark(done); close(); c.mov(9,1<<62); c.cmp(22,9); c.branch(missing,"cond",0); c.reg(0,22); c.leave(4080)
        c.mark(missing); c.mov(0,-1); c.leave(4080)
