"""Tests for tools/flow.py, the static provenance checker over compiled programs.

Usage: python3 compiler/tests/test_flow.py [path/to/axiom-host]   (the host is not needed; accepted for uniformity)
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
AXC = HERE.parent / "axc.py"
FLOW = ROOT / "tools" / "flow.py"

# (name, program, extra flow arguments, expected {sink: {source: how}}, expected exit code)
CASES = [
    ("constant output", 'main = >Out "hi"', [], {">Out": {}}, 0),
    ("input reaches output as data", 'main = n = @In.line; >Out "Hello " ++ n', [], {">Out": {"@In": "data"}}, 0),
    ("secret as data is a violation", 'main = s = @In.secret; >Out enc(Dec, len(s))', [],
     {">Out": {"@In.secret": "data"}}, 1),
    ("unused argument does not flow", 'f(a:Text, b:Text) = b\nmain = s = @In.secret; n = @In.line; >Out f(s, n)', [],
     {">Out": {"@In": "data"}}, 0),
    ("branch on entropy is control", 'main = b = @Rnd[1]; >Out (b[0] > 127 ? true → "heads" | false → "tails")', [],
     {">Out": {"@Rnd": "control"}}, 0),
    ("a possible failure controls later output",
     'main = s = @In.secret; >Out "ok"; need len(s) > 3 !Short; >Out "long"', [],
     {">Out": {"@In.secret": "control"}}, 0),
    ("--strict makes control flows violations",
     'main = s = @In.secret; >Out "ok"; need len(s) > 3 !Short; >Out "long"', ["--strict"],
     {">Out": {"@In.secret": "control"}}, 1),
    ("record fields are tracked separately",
     'mk() = {name: @In.line, pw: @In.secret}\nshow(p) = >Out p.name\nmain = p = mk(); show(p)', [],
     {">Out": {"@In": "data"}}, 0),
    ("the other field does flow",
     'mk() = {name: @In.line, pw: @In.secret}\nshow(p) = >Out p.pw\nmain = p = mk(); show(p)', [],
     {">Out": {"@In.secret": "data"}}, 1),
    ("--deny adds a rule", 'main = r = @Rnd[4]; >File["x"] enc(Dec, len(r))', ["--deny", "@Rnd:>File"],
     {">File": {"@Rnd": "data"}}, 1),
    ("--allow removes the default rule", 'main = s = @In.secret; >Out s', ["--allow", "@In.secret:*"],
     {">Out": {"@In.secret": "data"}}, 0),
    ("a literal argument prunes the branch it never takes",
     'ask(q:Text, hidden:B) = >Out q; (hidden ? true → @In.secret | false → @In.line)\nmain = n = ask("name", false); >Out n', [],
     {">Out": {"@In": "data"}}, 0),
    ("the same function with the other literal",
     'ask(q:Text, hidden:B) = >Out q; (hidden ? true → @In.secret | false → @In.line)\nmain = n = ask("pw", true); >Out n', [],
     {">Out": {"@In.secret": "data"}}, 1),
    ("an unknown argument keeps both branches",
     'ask(q:Text, hidden:B) = >Out q; (hidden ? true → @In.secret | false → @In.line)\nmain = h = @In.line; n = ask("x", len(h) > 3); >Out n', [],
     {">Out": {"@In": "data", "@In.secret": "data"}}, 1),
    ("a steps budget does not observe the clock",
     'main = n = @In.line; >Out (budget({steps: 9}, () -> n ++ "!") ? t → t | !Budget → "over")', [],
     {">Out": {"@In": "data"}}, 0),
    ("an ms budget does",
     'main = n = @In.line; >Out (budget({ms: 9}, () -> n ++ "!") ? t → t | !Budget → "over" | !Deny → "no clock")', [],
     {">Out": {"@In": "data", "@Clock": "data"}}, 0),
    ("closures are followed", 'main = s = @In.secret; >Out fold("", s, (a, c) -> a ++ [c])', [],
     {">Out": {"@In.secret": "data"}}, 1),
]


def main():
    failures = []

    def check(name, cond, detail=""):
        print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    with tempfile.TemporaryDirectory(prefix="axiom-flow-") as tmp:
        src, prog = Path(tmp) / "p.axc", Path(tmp) / "p.axiom"
        for name, program, extra, want, rc in CASES:
            src.write_text(program + "\n", encoding="utf-8")
            c = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(prog)], capture_output=True, text=True)
            if c.returncode != 0:
                check(name, False, "does not compile: " + c.stderr.strip()); continue
            r = subprocess.run([sys.executable, "-I", str(FLOW), str(prog), "--json"] + extra, capture_output=True, text=True)
            try:
                got = json.loads(r.stdout)["emits"]
            except ValueError:
                check(name, False, r.stdout + r.stderr); continue
            check(name, got == want and r.returncode == rc, f"exit {r.returncode}, {got}")
        bad = Path(tmp) / "bad.axiom"
        bad.write_bytes(b"not a program")
        r = subprocess.run([sys.executable, "-I", str(FLOW), str(bad)], capture_output=True, text=True)
        check("a non-program is a format error (exit 2)", r.returncode == 2 and "format-2" in r.stderr, r.stderr)
        # Every shipped example must analyse without error.
        for ex in sorted((ROOT / "compiler" / "examples").glob("*.axc")):
            c = subprocess.run([sys.executable, "-I", str(AXC), str(ex), "-o", str(prog)], capture_output=True, text=True)
            if c.returncode != 0:
                continue
            r = subprocess.run([sys.executable, "-I", str(FLOW), str(prog)], capture_output=True, text=True, timeout=120)
            check(f"example {ex.name} analyses", r.returncode in (0, 1), r.stderr)
            if ex.name == "form.axc":
                check("form.axc: the password is not reported as saved", "violation" not in r.stdout, r.stdout)

    print(f"{len(failures)} failure(s)" if failures else "all flow tests passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
