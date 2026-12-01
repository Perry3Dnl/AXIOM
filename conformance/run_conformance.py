"""Run the language-neutral conformance cases (conformance/cases.json) against axc + an engine host.

Usage: python3 conformance/run_conformance.py path/to/axiom-host [--annex] [case-id ...]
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
