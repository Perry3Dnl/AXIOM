# Windows direct native backend — foundation

Commit 894083e adds a transitional PE32+ image packer for x64 and ARM64
machine-code bodies. It is not a Windows UI application yet.

Local verification on Linux: the tested source's Git blob SHA was
331da42d24c1fdf89a50254e5d995bc73270005e, identical to the committed file.
15 structural and invalid-input cases passed: both machines, zero/one/multiple
DLL imports, import names and thunk termination, IAT address mapping,
deterministic bytes, section alignment and no writable+executable sections,
initialized data and virtual zero-fill layout, invalid entry/bss/imports,
and ARM64 instruction alignment. Both leaf smoke images are 2560 bytes.
The file utility recognized both as PE32+ GUI executables for the intended
machines. GNU objdump parsed the x64 import and relocation tables; this
installation cannot parse ARM64 PE. Neither executable was run under Windows.

Reproduce the two minimal images locally from the repository root:

```sh
out=$(mktemp -d)
PYTHONPATH=core/native/windows python3 - "$out" <<'PY'
import pe, sys
from pathlib import Path
for target in pe.MACHINES:
    p = Path(sys.argv[1]) / (target + ".exe")
    p.write_bytes(pe.smoke(target))
    assert p.read_bytes() == pe.smoke(target)
    print(p)
PY
file "$out"/*.exe
objdump -p "$out/x64.exe"
rm -rf "$out"
```

The Python invocation is transitional build tooling, not part of emitted
executables. The smoke entry is a leaf returning zero; its ExitProcess import
is present for table inspection, not exercised. No APK, image artifacts or
CI jobs are needed. The 15-case local structural audit is not yet a checked-in
automated regression fixture; migrate it to the native test infrastructure.

Next: agree emitter symbol/fixup API; support actual DIR64 relocations if
absolute addresses become necessary and architecture-specific unwind metadata
for non-leaf code; validate real loader rebasing/import resolution and native
execution; implement Win32 window/input/presentation and launcher. The current
relocation directory contains ABSOLUTE padding only, suitable for the intended
position-independent code, not a general absolute relocation facility.
Do not claim Windows compatibility or deliver this as the application.
