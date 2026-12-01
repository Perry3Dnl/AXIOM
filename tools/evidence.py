#!/usr/bin/env python3
"""Check the evidence level each opcode claims in registry/registry.json against the local test suites.

    python3 tools/evidence.py path/to/axiom-host            run the suites, check claims, print a summary
    python3 tools/evidence.py path/to/axiom-host --write    also regenerate registry/EVIDENCE.md

Evidence levels (UnitTools-style provenance statuses, adapted to AXIOM's
proposed / implemented / executed / independently verified distinction):
  proposed     number reserved; no engine realization yet
  implemented  realized in the engine and the compiler; no local test program uses it
  tested       contained in at least one program that a local suite compiles and the host runs
  verified     tested, plus an independent check named in "verified_by"

"tested" is measured, not declared. Each suite runs with AXC_OPCODE_LOG set, so axc
logs the SHA-256 and mnemonics of every program it writes, and with the host
replaced by a wrapper that logs the SHA-256 of every program file it is started
on. An opcode counts as tested by a suite when a program containing it was both
compiled and started by that suite (a program compiled only to inspect the
compiler's output, or skipped because the host lacks IPv6, does not count).
A claim of tested or verified for an opcode no suite runs fails the check; an
opcode that runs but only claims "implemented" is reported as understated.
This shows that a test program containing the instruction ran; whether the
suite asserts on its behaviour is a property of that suite.
Standard library only. Runs every suite once (about a minute; network suites skip what the host lacks).
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LEVELS = ('proposed', 'implemented', 'tested', 'verified')
TESTS = ROOT / 'compiler' / 'tests'


def suites(host):
    s = [('conformance', [sys.executable, str(ROOT / 'conformance' / 'run_conformance.py'), host])]
    for p in sorted(TESTS.glob('*.py')):
        if p.name in ('test_lincert.py',):        # unittest module; takes no host argument
            s.append((p.stem, [sys.executable, str(p)]))
        else:
            s.append((p.stem, [sys.executable, str(p), host]))
    return s


WRAPPER = """#!/bin/sh
# Logs the SHA-256 of the program file, then runs the real host with the same arguments.
for a do last=$a; done
if [ -f "$last" ]; then sha256sum "$last" | cut -d' ' -f1 >> "$AXIOM_RUN_LOG"; fi
exec "$AXIOM_REAL_HOST" "$@"
"""


def measure(host):
    used, results = {}, {}
    with tempfile.TemporaryDirectory(prefix='axiom-evidence-') as tmp:
        wrapper = Path(tmp) / 'axiom-host'
        wrapper.write_text(WRAPPER, encoding='utf-8')
        wrapper.chmod(0o755)
        for name, cmd in suites(str(wrapper)):
            built, ran = Path(tmp) / f'{name}.built', Path(tmp) / f'{name}.ran'
            env = dict(os.environ, AXC_OPCODE_LOG=str(built), AXIOM_RUN_LOG=str(ran), AXIOM_REAL_HOST=host)
            env.pop('DISPLAY', None)
            r = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
            results[name] = r.returncode
            started = set(ran.read_text(encoding='utf-8').split()) if ran.exists() else set()
            if built.exists():
                for line in built.read_text(encoding='utf-8').splitlines():
                    digest, *ops = line.split()
                    if digest in started:
                        for op in ops:
                            used.setdefault(op, set()).add(name)
    return used, results


def main(argv):
    args = [a for a in argv[1:] if not a.startswith('--')]
    if len(args) != 1:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    host = str(Path(args[0]).resolve())
    reg = json.loads((ROOT / 'registry' / 'registry.json').read_text(encoding='utf-8'))
    used, results = measure(host)
    errors, understated, rows = [], [], []
    for e in reg['opcodes']:
        level = e.get('evidence')
        by = sorted(used.get(e['name'], ()))
        if level not in LEVELS:
            errors.append(f"{e['name']}: evidence must be one of {', '.join(LEVELS)}")
        elif level in ('tested', 'verified') and not by:
            errors.append(f"{e['name']}: claims {level}, but no local suite emits it")
        elif level == 'verified' and not e.get('verified_by'):
            errors.append(f"{e['name']}: claims verified without 'verified_by'")
        elif level in ('proposed', 'implemented') and by:
            understated.append(f"{e['name']} ({level}; run by {', '.join(by)})")
        rows.append((e, by))
    failed_suites = [n for n, rc in results.items() if rc != 0]
    for n in failed_suites:
        print(f'note: suite {n} exited {results[n]}; its programs still count as compiled, check the suite itself')
    for u in understated:
        print('understated: ' + u)
    for err in errors:
        print('error: ' + err)
    counts = {lv: sum(1 for e, _ in rows if e.get('evidence') == lv) for lv in LEVELS}
    print('evidence: ' + ', '.join(f'{n} {lv}' for lv, n in counts.items()) + f'; {len(errors)} error(s)')
    if '--write' in argv:
        out = ['# Opcode evidence', '',
               '<!-- Generated by tools/evidence.py --write. Do not edit. -->', '',
               'Claimed level from `registry/registry.json`; "run by" is measured by running the local suites '
               'with `AXC_OPCODE_LOG` and a logging host wrapper (see `tools/evidence.py`): a suite counts when it compiled '
               'and started a program containing the instruction. It does not show that the suite asserts on that behaviour.', '',
               '| Code | Mnemonic | Evidence | Run by |', '|---:|---|---|---|']
        out += [f"| {e['code']} | {e['name']} | {e.get('evidence')}"
                + (f" ({e['verified_by']})" if e.get('verified_by') else '')
                + f" | {', '.join(by) if by else 'none'} |" for e, by in rows]
        (ROOT / 'registry' / 'EVIDENCE.md').write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
        print('wrote registry/EVIDENCE.md')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
