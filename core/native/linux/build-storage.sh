#!/bin/sh
# Transitional bootstrap: compile AXIOM scalar code and link direct Linux syscalls.
# Usage: build-storage.sh SOURCE.axc OUTPUT
set -eu
[ "$#" -eq 2 ] || { echo 'usage: build-storage.sh SOURCE.axc OUTPUT' >&2; exit 2; }
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
# All intermediates remain in the caller's workspace and are removed on exit.
work=$(mktemp -d "${TMPDIR:-.}/axiom-storage.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
python3 - "$root" "$1" "$work/app.S" <<'PY'
import sys
from pathlib import Path
root, source, output = map(Path, sys.argv[1:])
sys.path[:0] = [str(root/'core/native/android'), str(root/'core/native/x64')]
import direct
from emit import X64, memory_capabilities
direct.OPTIMIZE, direct.BUFFER_WORDS, direct.TOUCH_EVENTS = True, 0, False
c = X64()
memory_capabilities(c, 0)
p = direct.ScalarCompiler(c, source.read_text())
p.compile()
direct.require(p.uses <= {'@File', '>File', '@AppState', '>AppState'}, 'headless Linux storage supports only @File and >File')
external = {name for _, name, _ in c.fix if name not in c.labels and not name.startswith("fault:")}
# finish appends fault stubs/messages. Relocations below are resolved by the linker.
c.finish(0, {name: 0 for name in external} | {'native_fault': 0})
allowed = {'state', 'buffer', 'native_fault', 'native_frame'} | {
    name for name in direct.device.CAPS if name.startswith('device_file_')}
external = {name for _, name, _ in c.fix if name not in c.labels and not name.startswith("fault:")}
direct.require(external <= allowed, 'unsupported Linux capability: '+', '.join(sorted(external-allowed)))
lines = ['.section .text', '.globl axiom_init', '.globl native_get',
         '.set axiom_init, AX_code+%d' % c.labels['axiom:ui_init'],
         '.set native_get, AX_code+%d' % c.labels['native_get'], 'AX_code:']
at = 0
for off, name, kind in sorted(c.fix):
    if off > at:
        lines.append('.byte '+','.join(str(v) for v in c.code[at:off]))
    symbol = 'AX_code+%d' % c.labels[name] if name in c.labels else name
    lines.append('.long '+symbol+'-.-4')
    at = off+4
if at < len(c.code):
    lines.append('.byte '+','.join(str(v) for v in c.code[at:]))
lines.append('.section .note.GNU-stack,"",@progbits')
output.write_text('\n'.join(lines)+'\n')
PY
as --64 -o "$work/app.o" "$work/app.S"
as --64 -o "$work/files.o" "$root/core/native/linux/files.S"
as --64 -o "$work/entry.o" "$root/core/native/linux/entry.S"
ld -z noexecstack --build-id=none -o "$2" "$work/entry.o" "$work/app.o" "$work/files.o"
