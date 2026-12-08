"""Tests for the shared registry (registry/registry.json, tools/gen_registry.py; manual section 13 issue 10).

Usage: python3 compiler/tests/test_registry.py path/to/axiom-host   (headless; no network)

Checks that the generated engine and compiler tables are current, that the
validator rejects the mistakes that cause silent drift (duplicate numbers,
unknown operand kinds, gaps), and, end to end, that every built-in failure code
the compiler emits is reported under the same name by the engine.
"""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
AXC = HERE.parent / "axc.py"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE.parent))
import gen_registry  # noqa: E402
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

    r = subprocess.run([sys.executable, str(ROOT / "tools" / "gen_registry.py"), "--check"], capture_output=True, text=True)
    check("generated files match registry.json", r.returncode == 0, r.stderr.strip())

    reg = gen_registry.load()
    check("compiler uses the generated tables",
          axc.OPS is axc_registry.OPS and axc.BUILTIN_FAIL is axc_registry.BUILTIN_FAIL
          and axc.SERVICES is axc_registry.SERVICES and axc.BUILTINS is axc_registry.BUILTINS)
    check("every registry opcode is in OPS",
          {e["name"]: (e["code"], e["operands"]) for e in reg["opcodes"]} == axc.OPS)
    check("reserved services are not offered to programs",
          all(e["name"] not in axc.SERVICES for e in reg["services"] if e.get("status") == "reserved"))

    def rejects(name, mutate, expect):
        bad = copy.deepcopy(reg)
        mutate(bad)
        try:
            gen_registry.validate(bad)
            check(name, False, "accepted")
        except gen_registry.RegistryError as e:
            check(name, expect in str(e), str(e))

    rejects("duplicate opcode number rejected",
            lambda g: g["opcodes"].append({"code": 65, "name": "DUPE", "operands": "r", "group": "x",
                                           "status": "provisional", "source": "test", "evidence": "proposed", "defs": [0]}),
            "duplicate code 65")
    rejects("duplicate mnemonic rejected",
            lambda g: g["opcodes"].append({"code": 999, "name": "ADD", "operands": "r", "group": "x",
                                           "status": "provisional", "source": "test", "evidence": "proposed", "defs": [0]}),
            "duplicate name 'ADD'")
    rejects("unknown operand kind rejected",
            lambda g: g["opcodes"].append({"code": 999, "name": "ODD", "operands": "rz", "group": "x",
                                           "status": "provisional", "source": "test", "evidence": "proposed"}),
            "unknown operand kinds")
    rejects("provisional entry without a source rejected",
            lambda g: g["opcodes"].append({"code": 999, "name": "NOSRC", "operands": "r", "group": "x",
                                           "status": "provisional"}),
            "needs a 'source'")
    rejects("unknown evidence level rejected",
            lambda g: g["opcodes"][0].update(evidence="probably"), "evidence must be one of")
    rejects("verified without a reference rejected",
            lambda g: g["opcodes"][0].update(evidence="verified"), "needs 'verified_by'")
    rejects("flow defs naming a non-register operand rejected",
            lambda g: g["opcodes"][1].update(defs=[1]), "'defs' must list register operand")
    rejects("flow calls naming a written operand rejected",
            lambda g: g["opcodes"][27].update(calls=[0]), "'calls' must name")
    rejects("observes without @ rejected",
            lambda g: g["opcodes"][39].update(observes="Rnd"), "observes must be an effect name")
    rejects("gap in failure codes rejected",
            lambda g: g["failures"].append({"code": 12, "name": "Gap", "status": "provisional", "source": "test"}),
            "contiguous")
    rejects("failure code in the user range rejected",
            lambda g: g["failures"].append({"code": 16, "name": "User", "status": "provisional", "source": "test"}),
            "code must be in")
    rejects("duplicate service code rejected",
            lambda g: g["services"].append({"code": 6, "name": "Other", "c_name": "AX_SERVICE_OTHER"}),
            "duplicate code 6")
    rejects("app signature must match arity",
            lambda g: g['app_calls'][0].update(sig='native_get() : I'), 'signature must match')
    rejects("app ownership contract required",
            lambda g: g['app_calls'][0].pop('ownership'), 'needs ownership contract')
    rejects("app domain contract required",
            lambda g: g['app_calls'][0].pop('domain'), 'needs domain contract')
    rejects("app effects may not be omitted",
            lambda g: g['app_calls'][0].pop('effects'), 'needs a unique effects list')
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
