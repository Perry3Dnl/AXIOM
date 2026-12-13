"""Fail closed if a packaged native preview contains app Java bytecode/old engine."""
import sys,zipfile,struct,hashlib
from pathlib import Path
for name in sys.argv[1:]:
    with zipfile.ZipFile(name) as z:
        names=z.namelist()
        assert not any(n.endswith((".dex",".class",".java",".c",".cpp")) for n in names),names
        libs=[n for n in names if n.endswith(".so")]
        assert len(libs)==1 and libs[0].endswith("arm64-v8a/libaxiom_native.so"),libs
        data=z.read(libs[0])
        assert data[:4]==b"\x7fELF" and struct.unpack_from("<H",data,18)[0]==183
        assert b"ANativeActivity_onCreate\0" in data
        assert b"axiom_runtime" not in data and b"UiNative" not in data
        assert all(name+b"\0" in data for name in
                   (b"libandroid.so", b"libc.so", b"pthread_create", b"pthread_join"))
        print("PASS native package audit:",name,hashlib.sha256(data).hexdigest())
