"""Tests for the revision-3 program annex (axiom_adapter/FORMAT.md): axc --annex, engine, tools/flow.py.

Usage: python3 compiler/tests/test_annex.py path/to/axiom-host   (headless; no network)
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
PROGRAM = 'show(x:Text) = >Out x\nmain =\n  s = @In.secret;\n  >Out "ok\\n";\n  show(s ++ "\\n")\n'


def uv(n):
    out = bytearray()
    while True:
        b, n = n & 127, n >> 7
        out.append(b | 128 if n else b)
        if not n:
            return bytes(out)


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

    def run(prog, stdin=""):
        return subprocess.run([host, str(prog)], input=stdin, capture_output=True, text=True, timeout=30)

    with tempfile.TemporaryDirectory(prefix="axiom-annex-") as tmp:
        tmp = Path(tmp)
        src = tmp / "p.axc"; src.write_text(PROGRAM, encoding="utf-8")
        plain, annexed = tmp / "plain.axiom", tmp / "annex.axiom"
        for out, flags in ((plain, []), (annexed, ["--annex"])):
            c = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out), *flags], capture_output=True, text=True)
            check(f"compiles {' '.join(flags) or 'without annex'}", c.returncode == 0, c.stderr)
        p, a = plain.read_bytes(), annexed.read_bytes()
        check("without --annex the program is revision 2", p[4] == 2)
        check("with --annex it is revision 3", a[4] == 3)
        check("the annex only appends after the revision-2 body", a[5:len(p)] == p[5:] and len(a) > len(p))
        r2, r3 = run(plain, "pw\n"), run(annexed, "pw\n")
        check("revision 3 runs exactly like revision 2", (r2.returncode, r2.stdout) == (r3.returncode, r3.stdout),
              f"{r2.stdout!r} vs {r3.stdout!r}")

        def mutant(name, data, accepted):
            m = tmp / "m.axiom"; m.write_bytes(data)
            r = run(m, "pw\n")
            ok = (r.returncode == r3.returncode and r.stdout == r3.stdout) if accepted else \
                ("F_PROGRAM_FORMAT" in r.stdout + r.stderr or r.returncode != 0 and r.stdout == "")
            check(name, ok, r.stdout + r.stderr)

        mutant("an unknown chunk kind is skipped", a + uv(99) + uv(3) + b"xyz", True)
        mutant("an empty annex is accepted", p[:4] + bytes([3]) + p[5:], True)
        mutant("chunk kind 0 is rejected", a + uv(0) + uv(0), False)
        mutant("a chunk longer than the file is rejected", a + uv(7) + uv(50) + b"x", False)
        mutant("trailing bytes in revision 2 are still rejected", p + uv(1) + uv(0), False)

        f = subprocess.run([sys.executable, "-I", str(FLOW), str(annexed)], capture_output=True, text=True)
        check("flow names the source line of a violation", f.returncode == 1 and "at show, line 1:" in f.stdout, f.stdout + f.stderr)
        f = subprocess.run([sys.executable, "-I", str(FLOW), str(plain)], capture_output=True, text=True)
        check("without an annex flow still works, by offset", f.returncode == 1 and "at function " in f.stdout, f.stdout)
        digest = json.loads('"' + subprocess.run([sys.executable, "-I", "-c",
                            "import sys; sys.path.insert(0, sys.argv[1]); import axc_registry; print(axc_registry.REGISTRY_DIGEST)",
                            str(HERE.parent)], capture_output=True, text=True).stdout.strip() + '"')
        check("the annex records the registry digest", digest.encode() in a)
        wrong = a.replace(digest.encode(), ("0" * 64).encode())
        m = tmp / "wrong.axiom"; m.write_bytes(wrong)
        f = subprocess.run([sys.executable, "-I", str(FLOW), str(m)], capture_output=True, text=True)
        check("flow refuses a program built against another numbering", f.returncode == 2 and "another registry" in f.stderr, f.stderr)
        r = run(m, "pw\n")
        check("the engine itself ignores the digest", r.returncode == r3.returncode and r.stdout == r3.stdout)

    c = subprocess.run([sys.executable, str(ROOT / "conformance" / "run_conformance.py"), host, "--annex"], capture_output=True, text=True)
    check("all conformance cases behave the same with --annex", c.returncode == 0, c.stdout[-500:])
    print(f"{len(failures)} failure(s)" if failures else "all annex tests passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
