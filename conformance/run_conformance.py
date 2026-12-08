"""Run the language-neutral conformance cases (conformance/cases.json) against axc + an engine host.

Usage: python3 conformance/run_conformance.py path/to/axiom-host [--annex] [case-id ...]
Native: python3 conformance/run_conformance.py --native-target auto --output DIR
--annex compiles with axc --annex (revision 3); results must not change.
Exit 0 when every selected case matches; 1 otherwise. Standard library only; headless.
Another implementation can reuse cases.json directly: it holds no paths or tool names.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "compiler" / "axc.py"
TIMEOUT = 30

# Native portability uses the existing shared checker and scalar emitters. All
# mathematical assertions live in platform.axc; these adapters only launch it.
NATIVE_TARGETS = ('linux-x64', 'linux-arm64', 'windows-x64', 'macos-x64',
                  'macos-arm64', 'android-x64', 'android-arm64')
NATIVE_UI = '\nui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n'


def native_code(source, target, optimize=True):
    sys.path[:0] = [str(HERE.parent / 'core/native/android'), str(HERE.parent / 'core/native/x64')]
    import direct
    from emit import X64
    direct.OPTIMIZE, direct.BUFFER_WORDS, direct.TOUCH_EVENTS = optimize, 0, False
    arm = target.endswith('arm64')
    c = direct.A64() if arm else X64()
    # Validate before emitting even the platform entry wrapper.
    program = direct.ScalarCompiler(c, source + NATIVE_UI)
    program.check_effects()
    if program.uses:
        raise ValueError('portable calculation fixture must have no platform effects')
    if program.defs['native_test'].params:
        raise ValueError('native_test must take no arguments')
    result = next(s.result for (n, _), s in program.checked.specs.items() if n == 'native_test')
    if result not in ('U8', 'N', 'I'):
        raise ValueError('native_test must return an integer result code')
    c.mark('entry')
    def call_test():
        c.call('axiom:native_test')
        # OS exit codes are bounded; a nonzero AXIOM result must never truncate
        # to an apparent success (e.g. 256 on Unix).
        valid = c.unique()
        c.cmpi(0, 255); c.branch(valid, 'cond', 9)
        c.mov(0, 255); c.mark(valid)
    if target.startswith(('macos', 'windows')):
        start = c.frame_open()
        call_test()
        if target.startswith('windows'):
            c.reg(1, 0)  # AXIOM result rax -> Win64 argument rcx
            c.call('iat:ExitProcess')
        c.frame_close(start, 32 if target.startswith('windows') else 16)
    else:
        call_test()
        if arm:
            c.mov(8, 93); c.emit(0xd4000001)  # Linux/Android exit(x0)
        else:
            c.emit(0x48, 0x89, 0xc7)  # mov rdi, rax
            c.mov(0, 60); c.emit(0x0f, 0x05)  # exit(rdi)
    # Unexpected return from exit is a failure, never a successful fallthrough.
    if arm: c.emit(0xd4200000)
    else: c.emit(0x0f, 0x0b)
    program.compile()
    c.context = 'fault'
    c.mark('native_fault')
    if arm: c.emit(0xd4200000)
    else: c.emit(0x0f, 0x0b)
    return c, direct.TEXT if arm else 0


def build_native(source, target, output, optimize=True):
    import copy
    import struct
    c, origin = native_code(source, target, optimize)
    if target.startswith('windows'):
        sys.path.insert(0, str(HERE.parent / 'core/native/windows'))
        import pe
        imports = [('KERNEL32.dll', ('ExitProcess',))]
        probe = copy.deepcopy(c).finish(0x1000, {'iat:ExitProcess': 0x1000})
        _, _, iat = pe.image('x64', probe, imports=imports)
        code = c.finish(0x1000, {'iat:ExitProcess': iat[('KERNEL32.dll', 'ExitProcess')]})
        starts = sorted(v for n, v in c.labels.items() if n == 'entry' or n.startswith('axiom:'))
        unwind = []
        for begin, end in zip(starts, starts[1:] + [c.labels['native_fault']]):
            if code[begin:begin + 3] == b'\x48\x81\xec':
                size = struct.unpack_from('<I', code, begin + 3)[0]
                unwind.append((begin, end, bytes([1, 7, 2, 0, 7, 1]) + struct.pack('<H', size // 8)))
        image, _, _ = pe.image('x64', code, imports=imports, unwind=unwind)
        output.write_bytes(image)
    else:
        code = c.finish() if origin else c.finish(0, {})
        if target.startswith('macos'):
            # A64 ADRP fixups require the embedded blob to retain its page offset.
            # Apple clang assembles bytes and links libSystem; no generated C.
            asm = output.with_suffix('.s')
            rows = ['.text', '.p2align 14', '.globl _main', '_main:']
            rows += ['.byte ' + ','.join(str(v) for v in code[i:i + 32]) for i in range(0, len(code), 32)]
            asm.write_text('\n'.join(rows) + '\n', encoding='utf-8')
            import platform
            if platform.system() != 'Darwin':
                return 'NEEDS_MACOS', str(asm)
            arch = 'arm64' if origin else 'x86_64'
            subprocess.run(['xcrun', 'clang', '-arch', arch, '-Wl,-no_uuid', str(asm), '-o', str(output)],
                           check=True, capture_output=True, timeout=TIMEOUT)
        else:
            # Standalone RX ELF plus a non-executable RW stack, no libc/loader.
            text = 16384
            base, machine = 0x400000, 183 if origin else 62
            size = text + len(code)
            ident = b'\x7fELF' + bytes((2, 1, 1, 0, 0)) + b'\0' * 7
            header = struct.pack('<16sHHIQQQIHHHHHH', ident, 2, machine, 1,
                                 base + text, 64, 0, 0, 64, 56, 2, 0, 0, 0)
            load = struct.pack('<IIQQQQQQ', 1, 5, 0, base, base, size, size, text)
            stack = struct.pack('<IIQQQQQQ', 0x6474e551, 6, 0, 0, 0, 0, 0, 16)
            image = (header + load + stack).ljust(text, b'\0') + code
            output.write_bytes(image)
        output.chmod(0o755)
    return 'BUILT', str(output)


def native_main(argv):
    import argparse
    import hashlib
    import platform
    import uuid
    p = argparse.ArgumentParser(description='Run one AXIOM calculation script on native targets; no interpreter.')
    p.add_argument('--native-target', choices=(*NATIVE_TARGETS, 'auto', 'all'), default='auto')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--build-only', action='store_true')
    p.add_argument('--reference', action='store_true', help='use the reference native lowering')
    p.add_argument('--android-serial', help='explicit adb device; must match the requested Android ABI')
    o = p.parse_args(argv)
    machine = {'x86_64': 'x64', 'amd64': 'x64', 'aarch64': 'arm64', 'arm64': 'arm64'}.get(platform.machine().lower())
    system = {'Linux': 'linux', 'Windows': 'windows', 'Darwin': 'macos'}.get(platform.system())
    host = f'{system}-{machine}'
    translated = False
    if system == 'macos':
        r = subprocess.run(['sysctl', '-in', 'sysctl.proc_translated'], capture_output=True, text=True)
        translated = r.stdout.strip() == '1'
    targets = NATIVE_TARGETS if o.native_target == 'all' else [host if o.native_target == 'auto' else o.native_target]
    if any(t not in NATIVE_TARGETS for t in targets):
        p.error('unsupported host; choose an explicit --native-target')
    o.output.mkdir(parents=True, exist_ok=True)
    source_bytes = (HERE / 'platform.axc').read_bytes()
    report = {'format': 'axiom-platform-conformance/1', 'source': 'conformance/platform.axc',
              'source_sha256': hashlib.sha256(source_bytes).hexdigest(),
              'host': host, 'host_release': platform.release(), 'translated': translated,
              'lowering': 'reference' if o.reference else 'optimized', 'results': []}
    for target in targets:
        item = {'target': target, 'status': 'FAIL'}
        output = (o.output / (target + ('.exe' if target.startswith('windows') else ''))).resolve()
        try:
            state, artifact = build_native(source_bytes.decode('utf-8'), target, output, not o.reference)
            item.update(status=state, artifact=artifact)
            if state == 'BUILT':
                item['image_sha256'] = hashlib.sha256(output.read_bytes()).hexdigest()
                command = None
                remote = None
                if not o.build_only and target == host and not translated:
                    command = [str(output)]
                    item['execution'] = 'native-os'
                elif not o.build_only and target.startswith('android') and o.android_serial:
                    adb = ['adb', '-s', o.android_serial]
                    abi = subprocess.run([*adb, 'shell', 'getprop', 'ro.product.cpu.abi'],
                                         capture_output=True, text=True, check=True, timeout=TIMEOUT).stdout.strip()
                    wanted = 'arm64-v8a' if target.endswith('arm64') else 'x86_64'
                    if abi != wanted:
                        raise ValueError(f'Android ABI {abi!r} does not match {wanted!r}; no translation accepted')
                    remote = '/data/local/tmp/axiom-conformance-' + uuid.uuid4().hex
                    subprocess.run([*adb, 'push', str(output), remote], check=True, capture_output=True, timeout=TIMEOUT)
                    subprocess.run([*adb, 'shell', 'chmod', '700', remote], check=True, capture_output=True, timeout=TIMEOUT)
                    command = [*adb, 'shell', remote]
                    item.update(execution='android-os', device_abi=abi, android_serial=o.android_serial)
                if command:
                    try:
                        r = subprocess.run(command, capture_output=True, timeout=TIMEOUT)
                        item.update(status='PASS' if r.returncode == 0 else 'FAIL', exit=r.returncode,
                                    stdout=r.stdout.decode('utf-8', 'replace'), stderr=r.stderr.decode('utf-8', 'replace'))
                    finally:
                        if remote:
                            subprocess.run([*adb, 'shell', 'rm', '-f', remote], capture_output=True, timeout=TIMEOUT)
                elif not o.build_only:
                    item['status'] = 'NOT_RUN'
        except (ValueError, OSError, subprocess.SubprocessError) as e:
            item.update(status='FAIL', error=str(e))
            if isinstance(e, subprocess.CalledProcessError):
                item['stderr'] = e.stderr.decode('utf-8', 'replace') if isinstance(e.stderr, bytes) else e.stderr
        report['results'].append(item)
        print(f"{item['status']} {target} source={report['source_sha256']}" +
              (f" ({item['error']})" if 'error' in item else ''), flush=True)
    (o.output / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    success = {'BUILT'} if o.build_only else {'PASS'}
    return 0 if all(i['status'] in success for i in report['results']) else 1


def verify_native_reports(directory):
    """Require both lowerings on every hosted target with identical source bytes."""
    import hashlib
    expected_hash = hashlib.sha256((HERE / 'platform.axc').read_bytes()).hexdigest()
    required = {(target, lowering) for target in NATIVE_TARGETS if target != 'android-arm64'
                for lowering in ('optimized', 'reference')}
    seen = set()
    try:
        for path in Path(directory).rglob('results.json'):
            report = json.loads(path.read_text(encoding='utf-8'))
            if (report.get('format') != 'axiom-platform-conformance/1' or
                    report.get('source_sha256') != expected_hash or report.get('translated') is not False):
                raise ValueError(f'{path}: wrong source, schema or translated host')
            for item in report['results']:
                key = (item['target'], report['lowering'])
                if key not in required or key in seen:
                    raise ValueError(f'{path}: unexpected or duplicate target/lowering {key}')
                if item['status'] != 'PASS' or item.get('exit') != 0:
                    raise ValueError(f'{path}: target did not execute successfully')
                if item['target'].startswith('android'):
                    if item.get('execution') != 'android-os' or item.get('device_abi') != 'x86_64':
                        raise ValueError(f'{path}: missing Android OS/ABI evidence')
                elif item.get('execution') != 'native-os' or report.get('host') != item['target']:
                    raise ValueError(f'{path}: missing matching native OS evidence')
                seen.add(key)
        if seen != required:
            raise ValueError('missing target/lowering receipts: ' + repr(sorted(required - seen)))
    except (ValueError, KeyError, TypeError, OSError) as e:
        print('FAIL native platform matrix:', e)
        return 1
    print(f'PASS native platform matrix: {len(seen)} executions, same source SHA-256 {expected_hash}')
    return 0


def run_case(case, host, work, flags=()):
    src, prog = work / f"{case['id']}.axc", work / f"{case['id']}.axiom"
    src.write_text(case["source"] + "\n", encoding="utf-8")
    exp = case["expect"]
    c = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(prog), *flags],
                       capture_output=True, text=True, timeout=TIMEOUT)
    if exp["status"] == "compile_error":
        msg = (c.stderr or c.stdout).strip()
        rejected = c.returncode != 0 and not prog.exists()
        return rejected and exp.get("reference_message", "") in msg, f"compiler exit {c.returncode}: {msg!r}"
    if c.returncode != 0:
        return False, "does not compile: " + (c.stderr or c.stdout).strip()
    r = subprocess.run([host, str(prog)], capture_output=True, timeout=TIMEOUT)
    out = r.stdout.decode("utf-8", "replace")
    err = r.stderr.decode("utf-8", "replace").strip()
    if exp["status"] == "ok":
        good = r.returncode == 0 and out == exp["stdout"]
        return good, f"exit {r.returncode}, stdout {out!r}, stderr {err!r}"
    issue = None
    for line in reversed((out + "\n" + err).splitlines()):
        try:
            issue = json.loads(line).get("issue")
            break
        except (ValueError, AttributeError):
            continue
    # The structured failure report may follow program output on stdout; compare only the program's part.
    printed = out.split('{"status"', 1)[0]
    good = r.returncode != 0 and issue == exp["issue"] and printed == exp["stdout"]
    return good, f"exit {r.returncode}, issue {issue!r}, stdout {printed!r}"


def main(argv):
    if len(argv) == 3 and argv[1] == '--native-reports':
        return verify_native_reports(argv[2])
    if any(a.split('=', 1)[0] == '--native-target' for a in argv[1:]):
        return native_main(argv[1:])
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = str(Path(argv[1]).resolve())
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))["cases"]
    flags = [a for a in argv[2:] if a == "--annex"]
    wanted = set(a for a in argv[2:] if a != "--annex")
    unknown = wanted - {c["id"] for c in cases}
    if unknown:
        print("unknown case id(s): " + ", ".join(sorted(unknown)), file=sys.stderr)
        return 2
    failed = []
    with tempfile.TemporaryDirectory(prefix="axiom-conformance-") as tmp:
        for case in cases:
            if wanted and case["id"] not in wanted:
                continue
            good, detail = run_case(case, host, Path(tmp), flags)
            if "known_divergence" in case:
                # Expected to fail until fixed; passing means the note is stale and must be removed.
                verdict = "XPASS (remove known_divergence)" if good else "XFAIL"
                good = not good
            else:
                verdict = "PASS" if good else "FAIL"
            print(f"{case['id']} ({case['manual']}): {verdict}" + ("" if verdict == "PASS" or verdict == "XFAIL" else f" ({detail})"))
            if not good:
                failed.append(case["id"])
    total = len(wanted) if wanted else len(cases)
    xfail = sum(1 for c in cases if "known_divergence" in c and (not wanted or c["id"] in wanted))
    print(f"{total - len(failed)}/{total} conformance cases as expected ({xfail} known divergence(s))")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
