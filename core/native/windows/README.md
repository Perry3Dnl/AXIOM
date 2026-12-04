# Windows direct native backend — foundation

Commit 894083e adds a transitional PE32+ image packer for x64 and ARM64
machine-code bodies. It is not a Windows UI application yet.

Verification status: the earlier 15-case local audit was reported but its execution evidence is not available in this session. Treat it as unverified, not as a passing gate. Neither executable has been confirmed running under Windows.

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

## Relocation and unwind milestone

Commit 807f048 adds explicit DIR64 relocation blocks grouped by page, rejects overlapping/out-of-bounds fixups, and accepts caller-supplied x64 UNWIND_INFO and ARM64 packed function records. The exception directory points to sorted .pdata, and x64 records reference read-only .xdata. These are structural checks only; emitter metadata must match actual prologues. ARM64 unpacked records, chained/handler x64 unwind records, real loader rebasing and OS unwinding remain pending.

Run `sh core/native/windows/check-pe.sh` locally to inspect both target images, imports, DIR64 blocks, unwind records and invalid fixup rejection. This is transitional shell/Python bootstrap tooling; no new .py test file, no CI or persistent output intended. The checked-in test has not yet been executed by GPT.

Next: independently execute structural checks; agree emitter fixup/unwind API; implement native Win32 window/presentation and launcher, then validate real Windows execution. Do not claim Windows compatibility or deliver the smoke stubs as the application.
