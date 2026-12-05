#!/bin/sh
# Transitional bootstrap checks. No CI, no persistent executables.
set -eu
cd "$(dirname "$0")"
python3 - <<'PY'
import struct
import pe

def u16(b, p): return struct.unpack_from("<H", b, p)[0]
def u32(b, p): return struct.unpack_from("<I", b, p)[0]
def u64(b, p): return struct.unpack_from("<Q", b, p)[0]

def parse(b, machine):
    p = u32(b, 60)
    assert b[:2] == b"MZ" and b[p:p+4] == b"PE\0\0"
    assert u16(b,p+4) == machine
    n = u16(b,p+6)
    o = p+24
    assert u16(b,o) == 0x20b and u16(b,p+20) == 240
    sections = {}
    for i in range(n):
        q = o+240+i*40
        name = b[q:q+8].rstrip(b"\0").decode()
        size, rva, raw, off = struct.unpack_from("<IIII",b,q+8)
        flags = u32(b,q+36)
        assert not (flags & 0x20000000 and flags & 0x80000000)
        assert rva % 4096 == 0 and (not raw or off % 512 == 0)
        assert not raw or off+raw <= len(b)
        sections[name] = (rva,size,off,raw)
    def read(rva, count):
        for start,size,off,raw in sections.values():
            if start <= rva and rva+count <= start+min(size,raw):
                return b[off+rva-start:off+rva-start+count]
        raise AssertionError(("unmapped",rva,count))
    def directory(i):
        return struct.unpack_from("<II",b,o+112+8*i)
    return sections, read, directory

for target,machine in (("x64",0x8664),("arm64",0xaa64)):
    # Data contains preferred-base addresses on two pages.
    data = bytearray(8192)
    for off in (0,8,4096):
        struct.pack_into("<Q",data,off,0x140001000)
    if target == "x64":
        # sub rsp,40; add rsp,40; ret. UWOP_ALLOC_SMALL, 40 bytes.
        code = bytes.fromhex("4883ec284883c428c3")
        unwind = [(0,len(code),bytes.fromhex("0104010004420000"))]
    else:
        # A leaf of two instructions; packed length=2, all saves zero.
        code = bytes.fromhex("00008052c0035fd6")
        unwind = [(0,1|(2<<2))]
    kwargs = dict(data=bytes(data),bss=4096,
                  imports=(("kernel32.dll",("ExitProcess",)),),
                  relocations=[(".data",0),(".data",8),(".data",4096)],
                  unwind=unwind)
    b, rv, iat = pe.image(target,code,**kwargs)
    assert b == pe.image(target,code,**kwargs)[0]
    sections, read, directory = parse(b,machine)
    assert sections[".data"][1] == 12288
    rr,rs = directory(5)
    raw = read(rr,rs)
    pos = 0
    fixups = []
    while pos < len(raw):
        page, size = struct.unpack_from("<II",raw,pos)
        assert size >= 8 and size%4 == 0 and pos+size <= len(raw)
        for q in range(pos+8,pos+size,2):
            item = u16(raw,q)
            if item:
                assert item>>12 == 10
                fixups.append(page+(item&4095))
        pos += size
    assert fixups == [rv[".data"]+i for i in (0,8,4096)]
    for addr in fixups:
        assert u64(read(addr,8),0) == 0x140001000
    pr,ps = directory(3)
    assert pr == rv[".pdata"]
    assert ps == (12 if target=="x64" else 8)
    record = read(pr,ps)
    assert u32(record,0) == rv[".text"]
    if target=="x64":
        assert u32(record,4) == rv[".text"]+len(code)
        assert read(u32(record,8),8) == unwind[0][2]
    else:
        assert u32(record,4) == unwind[0][1]
    ir,isz = directory(1)
    assert isz == 40
    desc = read(ir,40)
    assert desc[20:] == bytes(20)
    assert read(u32(desc,12),13) == b"kernel32.dll\0"
    thunk = u32(desc,16)
    assert thunk == iat[("kernel32.dll","ExitProcess")]
    assert read(u64(read(thunk,8),0)+2,12) == b"ExitProcess\0"
    assert read(thunk+8,8) == bytes(8)
    print("PASS",target,"PE structure, imports, DIR64 blocks, unwind records")
    for bad in ([(".data",8190)], [(".data",0),(".data",4)], [(".bss",0)]):
        try:
            pe.image(target,code,data=bytes(data),relocations=bad)
        except ValueError:
            pass
        else:
            raise AssertionError(("accepted invalid relocation",bad))
    print("PASS",target,"invalid relocation rejection")
print("Structural verification only; no Windows execution performed.")
PY
