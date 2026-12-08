#!/bin/sh
# Local checks only: real Linux execution against API models, plus PE structure.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
AXIOM_STORAGE_MODEL=windows sh "$root/core/native/linux/check-storage.sh"
python3 - "$root" <<'PY'
import os, subprocess, sys, tempfile
from pathlib import Path
root=Path(sys.argv[1])
with tempfile.TemporaryDirectory(prefix='axiom-windows-storage-',dir=Path.cwd()) as temp:
    tmp=Path(temp); env=dict(os.environ,TMPDIR=str(tmp))
    source=root/'core/native/device/storage_contract.axc'
    pe1,pe2=tmp/'first.exe',tmp/'second.exe'
    for exe in (pe1,pe2):
        subprocess.run(['sh',root/'core/native/windows/build-storage.sh',source,exe],check=True,env=env)
    assert pe1.read_bytes()==pe2.read_bytes()
    headers=subprocess.run(['objdump','-p',pe1],check=True,capture_output=True,text=True).stdout
    assert 'PE32+' in headers and 'NX_COMPAT' in headers and 'DYNAMIC_BASE' in headers
    for name in ('NtCreateFile','NtQueryDirectoryFile','GetFileInformationByHandle','SetFileInformationByHandle','ReadFile','WriteFile'):
        assert name in headers
    # Every saved-register wrapper has unwind entries; check all three frame sizes.
    for frame in ('0x188','0x588','0xd88'):
        assert 'rsp = rsp - '+frame in headers
    assert headers.count('push r15')==7 # entry, file_open, size, read, write, delete, next
    sections=subprocess.run(['objdump','-h',pe1],check=True,capture_output=True,text=True).stdout
    assert '.pdata' in sections and '.xdata' in sections
    print('PASS reproducible PE, imports, and all saved-frame unwind records',flush=True)
    original=(root/'core/native/windows/files.S').read_text()
    cases=[('zero-gap',original.replace(' jbe .Lwrite_position',' jmp .Lwrite_position'),source),
           ('reparse-check',original.replace('test eax, 0x410','test eax, 0x10'),None)]
    for name,mutant,src in cases:
        assert mutant!=original
        file=tmp/(name+'.S');file.write_text(mutant)
        private=tmp/name;private.mkdir(mode=0o700)
        if src is None:
            src=tmp/'reparse.axc'
            src.write_text('ui_init() @File @AppState >AppState = device_file_size(1) == (0-1) ? true -> native_set(0,0) | false -> native_get(32)\nui_frame()=0\nui_touch(x:I,y:I)=0\n')
            target=tmp/'outside';target.write_bytes(b'UNCHANGED')
            (private/'1.axw').symlink_to(target)
        exe=tmp/(name+'-model')
        mutant_env=dict(env,AXIOM_STORAGE_MODEL_SOURCE=str(file))
        subprocess.run(['sh',root/'core/native/windows/build-storage-model.sh',src,exe],env=mutant_env,check=True)
        p=subprocess.run([exe,private],timeout=3)
        assert p.returncode==70,(name,p.returncode)
        if name=='reparse-check':assert target.read_bytes()==b'UNCHANGED'
        print('PASS detected mutation: '+name,flush=True)
print('All local Windows backend checks passed; native Windows launch and NTFS checks remain pending.')
PY
