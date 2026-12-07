#!/bin/sh
# GNU object bootstrap -> direct Windows x64 PE, using the existing PE packer.
set -eu
[ "$#" -eq 2 ] || { echo 'usage: build-storage.sh SOURCE.axc OUTPUT.exe' >&2; exit 2; }
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
work=$(mktemp -d "${TMPDIR:-.}/axiom-win-storage.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
sh "$root/core/native/device/compile-storage.sh" "$1" "$work/app.o"
as --64 -o "$work/files.o" "$root/core/native/windows/files.S"
as --64 -o "$work/entry.o" "$root/core/native/windows/storage-entry.S"
ld -r -o "$work/combined.o" "$work/entry.o" "$work/app.o" "$work/files.o"
python3 - "$root" "$work/combined.o" "$2" <<'PY'
import struct, sys
from pathlib import Path
root, obj, output = map(Path, sys.argv[1:])
sys.path.insert(0,str(root/'core/native/windows'))
import pe
raw=obj.read_bytes()
assert raw[:6]==b'\x7fELF\x02\x01' and struct.unpack_from('<H',raw,18)[0]==62
shoff=struct.unpack_from('<Q',raw,40)[0]
entsize,count,namesidx=struct.unpack_from('<HHH',raw,58)
assert entsize==64
sections=[struct.unpack_from('<IIQQQQIIQQ',raw,shoff+i*64) for i in range(count)]
def contents(s):return raw[s[4]:s[4]+s[5]]
strings=contents(sections[namesidx])
def cstr(data,off):return data[off:data.index(0,off)].decode('ascii')
names=[cstr(strings,s[0]) for s in sections]
textidx,bssidx=names.index('.text'),names.index('.bss')
assert all(s[5]==0 for n,s in zip(names,sections) if n in ('.data','.rodata'))
code=bytearray(contents(sections[textidx]))
bss=sections[bssidx][5]
symsec=sections[names.index('.symtab')]
symstrings=contents(sections[symsec[6]])
symbols=[]
for off in range(symsec[4],symsec[4]+symsec[5],24):
    n,info,other,idx,value,size=struct.unpack_from('<IBBHQQ',raw,off)
    symbols.append((cstr(symstrings,n),idx,value))
imports=(('kernel32.dll',('GetCommandLineW','CreateFileW','GetFileType','LocalFree',
    'GetFileInformationByHandle','SetFileInformationByHandle','SetFilePointerEx',
    'ReadFile','WriteFile','CloseHandle','ExitProcess')),
    ('shell32.dll',('CommandLineToArgvW',)),
    ('ntdll.dll',('NtCreateFile','NtQueryDirectoryFile')))
entry=next(v for n,i,v in symbols if n=='entry')
# Correct fixed-frame unwind records for AXIOM functions and saved-register wrappers.
callable_offsets={v for n,i,v in symbols if i==textidx and (n.startswith(('AX_fn_','device_file_')) or n in ('file_open','file_name','entry','native_fault','native_frame'))}
starts=sorted(callable_offsets)
unwind=[]
saved=bytes.fromhex('535556574154415541564157')
for j,start in enumerate(starts):
    end=starts[j+1] if j+1<len(starts) else len(code)
    prologue=code.find(saved,start,min(start+64,end))
    if prologue>=0 and code[prologue+12:prologue+15]==bytes.fromhex('4881ec'):
        prefix=prologue-start
        size=struct.unpack_from('<I',code,prologue+15)[0]
        u=bytes([1,prefix+19,10,0,prefix+19,1])+struct.pack('<H',size//8)
        u+=b''.join(bytes([prefix+off,op]) for off,op in [(12,0xf0),(10,0xe0),(8,0xd0),(6,0xc0),(4,0x70),(3,0x60),(2,0x50),(1,0x30)])
        unwind.append((start,end,u))
    elif code[start:start+3]==bytes.fromhex('4881ec'):
        size=struct.unpack_from('<I',code,start+3)[0]
        unwind.append((start,end,bytes([1,7,2,0,7,1])+struct.pack('<H',size//8)))
    elif code[start:start+3]==bytes.fromhex('4883ec'):
        size=code[start+3]
        assert 8<=size<=128 and size%8==0
        unwind.append((start,end,bytes([1,4,1,0,4,((size//8-1)<<4)|2,0,0])))
_,rvas,iat=pe.image('x64',bytes(code),entry=entry,bss=bss,imports=imports,unwind=unwind)
resolved={'iat_'+name:rva for (_,name),rva in iat.items()}
def symbol_address(index):
    name,idx,val=symbols[index]
    if idx==textidx:return rvas['.text']+val
    if idx==bssidx:return rvas['.data']+val
    if idx==0 and name in resolved:return resolved[name]
    raise ValueError('unsupported symbol '+repr(symbols[index]))
for name,s in zip(names,sections):
    if s[1]!=4 or not s[5]:continue # SHT_RELA
    assert s[7]==textidx, 'relocations outside .text are forbidden'
    for off in range(s[4],s[4]+s[5],24):
        at,info,addend=struct.unpack_from('<QQq',raw,off)
        assert (info&0xffffffff) in (2,4), 'only PC32/PLT32 relocations'
        assert at+4<=len(code)
        delta=symbol_address(info>>32)+addend-(rvas['.text']+at)
        struct.pack_into('<i',code,at,delta)
image,rvas2,iat2=pe.image('x64',bytes(code),entry=entry,bss=bss,imports=imports,unwind=unwind)
assert rvas2==rvas and iat2==iat
output.write_bytes(image)
print('Built Windows x64 storage PE; native Windows execution still required.')
PY
