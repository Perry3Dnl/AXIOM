"""Tests for the shared registry (registry/registry.json; manual section 13 issue 10).

Usage: python3 compiler/tests/test_registry.py path/to/axiom-host   (headless; no network)

Checks that the compiler uses the generated tables and, end to end, that every
built-in failure code the compiler emits is reported under the same name by the
engine. Freshness and the validator are checked in EXONOMS: tools/registry/build.sh
--check and --fixtures=registry/fixtures (workflow registry.yml).
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
AXC = HERE.parent / "axc.py"
sys.path.insert(0, str(HERE.parent))
import axc  # noqa: E402
import axc_registry  # noqa: E402


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = str(Path(sys.argv[1]).resolve())
    failures = []

    def check(name, cond, detail=""):
        print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    reg = json.loads((ROOT / "registry" / "registry.json").read_text(encoding="utf-8"))
    check("compiler uses the generated tables",
          axc.OPS is axc_registry.OPS and axc.BUILTIN_FAIL is axc_registry.BUILTIN_FAIL
          and axc.SERVICES is axc_registry.SERVICES and axc.BUILTINS is axc_registry.BUILTINS)
    check("every registry opcode is in OPS",
          {e["name"]: (e["code"], e["operands"]) for e in reg["opcodes"]} == axc.OPS)
    check("reserved services are not offered to programs",
          all(e["name"] not in axc.SERVICES for e in reg["services"] if e.get("status") == "reserved"))

    check('clock observation is explicit', axc.APP_CALLS['native_ms'][2] == ('@Clock',))
    check('shared-state write is explicit', axc.APP_CALLS['native_store'][2] == ('>AppState',))
    check('rendering write is explicit', axc.APP_CALLS['native_fill'][2] == ('>Frame',))

    # End to end: the compiler's failure numbers and the engine's failure names come from one table.
    with tempfile.TemporaryDirectory(prefix="axiom-registry-") as tmp:
        for e in reg["failures"] + [{"name": "UserNamed"}]:
            src = Path(tmp) / "f.axc"
            out = Path(tmp) / "f.axiom"
            src.write_text(f'main = need 1 == 2 !{e["name"]}; >Out "x"\n', encoding="utf-8")
            c = subprocess.run([sys.executable, str(AXC), str(src), "-o", str(out)], capture_output=True, text=True)
            if c.returncode != 0:
                check(f"!{e['name']} compiles", False, c.stderr.strip())
                continue
            run = subprocess.run([host, str(out)], capture_output=True, text=True)
            try:
                issue = json.loads((run.stdout + run.stderr).strip().splitlines()[-1]).get("issue")
            except (ValueError, IndexError):
                issue = None
            check(f"engine reports !{e['name']}", issue == f"!{e['name']}", run.stdout + run.stderr)

    print(f"{len(failures)} failure(s)" if failures else "all registry checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
