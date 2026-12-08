#!/bin/sh
# Independent real-filesystem checks; no emulator or CI dispatch.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
python3 - "$root" <<'PY'
import os, stat, struct, subprocess, sys, tempfile
from pathlib import Path
root = Path(sys.argv[1])
model = os.environ.get('AXIOM_STORAGE_MODEL') == 'windows'
builder = root/('core/native/windows/build-storage-model.sh' if model else 'core/native/linux/build-storage.sh')
with tempfile.TemporaryDirectory(prefix='axiom-storage-', dir=Path.cwd()) as temp:
    tmp = Path(temp)
    store = tmp/'private'
    store.mkdir(mode=0o700)
    env = dict(os.environ, TMPDIR=str(tmp))
    counter = 0
    def build(source):
        global counter
        counter += 1
        src, exe = tmp/f'p{counter}.axc', tmp/f'p{counter}'
        src.write_text(source)
        subprocess.run(['sh', builder, src, exe],
                       check=True, env=env, capture_output=True, text=True, timeout=30)
        return exe
    def program(body, effects='@File >File'):
        body = body.replace('==', ',')
        return ('check(got:I,want:I) = got == want ? true -> 0 | false -> native_get(32)\n'
                f'export ui_init(): I !Range {effects} @AppState >AppState = {body}; native_set(0,0)\n'
                'ui_frame() = 0\nui_touch(x:I,y:I) = 0\n')
    def run(exe, expected=0, directory=store):
        p = subprocess.run([exe, directory], timeout=3)
        assert p.returncode == expected, (exe.name, expected, p.returncode)
    fixture = build((root/'core/native/device/storage_contract.axc').read_text())
    run(fixture)
    assert stat.S_IMODE((store/'42.axw').stat().st_mode) == 0o600
    assert (store/'42.axw').read_bytes() == struct.pack('<qqqq', -(1<<63), 0, 0, (1<<63)-1)
    assert (store/'100.axw').read_bytes() == struct.pack('<q',100)
    run(build(program('check(device_file_size(42)==4); check(device_file_read(42,3)==9223372036854775807)')))
    print('PASS common AXIOM fixture, independent bytes and restart persistence', flush=True)
    outside = tmp/'outside'
    outside.write_bytes(struct.pack('<q',123))
    (store/'1.axw').symlink_to(outside)
    (store/'8.axw').mkdir()
    os.mkfifo(store/'9.axw')
    (store/'10.axw').write_bytes(b'bad')
    (store/'01.axw').write_bytes(struct.pack('<q',1))
    (store/'9999999999.axw').write_bytes(struct.pack('<q',1))
    (store/'11.axw').write_bytes(struct.pack('<q',11))
    os.link(store/'11.axw', store/'12.axw')
    body = '; '.join(f'check(device_file_size({n})==(0-1)); check(device_file_write({n},0,55)==0)' for n in (1,8,9,10,11,12))
    body += '; check(device_file_next(0-1)==42); check(device_file_next(42)==100); check(device_file_next(100)==(0-1))'
    run(build(program(body)))
    assert outside.read_bytes() == struct.pack('<q',123)
    assert (store/'10.axw').read_bytes() == b'bad'
    run(build(program('check(device_file_delete(1)==1)')))
    assert not (store/'1.axw').is_symlink() and outside.exists()
    print('PASS symlink, FIFO, directory, hard-link, malformed length and canonical enumeration', flush=True)
    # More than one getdents64 batch, numeric order independent of creation order.
    for i in range(900,200,-1):
        (store/f'{i}.axw').write_bytes(struct.pack('<q',i))
    run(build(program('check(device_file_next(100)==201); check(device_file_next(899)==900); check(device_file_next(900)==(0-1))')))
    print('PASS multi-batch enumeration', flush=True)
    run(build(program('check(device_file_write(999999999,1048575,(0-7))==1); check(device_file_size(999999999)==1048576); check(device_file_read(999999999,1048574)==0); check(device_file_read(999999999,1048575)==(0-7))')))
    with (store/'999999999.axw').open('rb') as f:
        f.seek(8388600)
        assert f.read() == struct.pack('<q',-7)
    print('PASS inclusive file/index boundaries and sparse zero gap', flush=True)
    faults = ['device_file_size(0-1)', 'device_file_size(1000000000)',
              'device_file_read(42,0-1)', 'device_file_read(42,1048576)',
              'device_file_write(42,0-1,0)', 'device_file_write(42,1048576,0)',
              'device_file_next(0-2)', 'device_file_next(1000000000)',
              'device_file_delete(0-1)', 'device_file_delete(1000000000)',
              'device_file_state(0-1)', 'device_file_state(3)',
              'device_file_read(43,0)', 'device_file_read(42,4)',
              'device_file_read(8,0)', 'device_file_read(9,0)', 'device_file_read(10,0)']
    for expr in faults:
        run(build(program(expr)), 70)
    # Pinned directory: reject an absent root, symlink root or non-private root.
    run(fixture,70,tmp/'missing')
    alias=tmp/'alias'
    alias.symlink_to(store,target_is_directory=True)
    run(fixture,70,alias)
    store.chmod(0o755)
    run(fixture,70)
    store.chmod(0o700)
    print('PASS argument/read faults and private-root rejection', flush=True)
    if model:
        for fault,body,expected in [
            ('write','check(device_file_write(43,0,9)==0)',0),
            ('seek','check(device_file_write(43,0,9)==0)',0),
            ('read','device_file_read(42,0)',70),
            ('query','check(device_file_next(0-1)==(0-1))',0),
            ('bad-record','check(device_file_next(0-1)==(0-1))',0),
            ('delete','check(device_file_delete(42)==0)',0),
            ('create-info','check(device_file_size(42)==4)',0),
            ('create-pending','check(device_file_size(42)==(0-1))',0)]:
            exe=build(program(body))
            result=subprocess.run([exe,store],env=dict(env,AX_STORAGE_MODEL_FAIL=fault),timeout=3)
            assert result.returncode==expected,(fault,result.returncode)
        print('PASS Windows API model failure injection and malformed directory records',flush=True)
    # Unsupported device effects and undeclared file effects are compilation errors.
    for source in (program('device_screen(0)', '@Screen'), program('device_file_size(0)', '')):
        try: build(source)
        except subprocess.CalledProcessError: pass
        else: raise AssertionError('unsupported/undeclared effect compiled')
    print('PASS unsupported and undeclared effects rejected', flush=True)
    headers = subprocess.run(['readelf','-lW',fixture],check=True,capture_output=True,text=True).stdout
    assert 'RWE' not in headers
    if not model:assert 'INTERP' not in headers
    stack = next(line for line in headers.splitlines() if 'GNU_STACK' in line)
    assert ' E ' not in stack and 'RWE' not in stack
    if not model:assert not subprocess.run(['nm','-u',fixture],check=True,capture_output=True,text=True).stdout.strip()
    print('ALL Windows API model checks passed on Linux; Windows execution pending' if model else 'ALL Linux x86-64 storage checks passed', flush=True)
PY
