"""Headless native-host smoke tests, suitable for Windows and Linux.

Run with Python 3: python compiler/tests/native_smoke.py path/to/WindowsAdapter.exe
No network, no CI, no prebuilt AXIOM bytecode. The real compiler and host are used.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
AXC = ROOT / "compiler" / "axc.py"


def invoke(args, cwd, data=None):
    return subprocess.run([str(a) for a in args], cwd=cwd, input=data,
                          capture_output=True, timeout=30, check=False)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = Path(sys.argv[1]).resolve()
    try:
        with tempfile.TemporaryDirectory(prefix="axiom native ") as tmp:
            work = Path(tmp)
            def build(name, source):
                src = work / (name + ".axc")
                out = work / (name + ".axiom")
                src.write_bytes(source.encode("utf-8"))
                r = invoke([sys.executable, "-I", AXC, src, "-o", out], work)
                require(r.returncode == 0 and out.is_file(),
                        f"compile {name}: {r.stderr!r}")
                return out
            def check(name, program, expected, data=None):
                r = invoke([host, program], work, data)
                require(r.returncode == 0 and r.stdout == expected,
                        f"{name}: exit={r.returncode}, stdout={r.stdout!r}, stderr={r.stderr!r}")
                print(f"{name}: PASS")

            check("UTF-8 output and Unicode program path",
                  build("unicode-é", 'main = >Out "héllø 世界 😀\\n"\n'),
                  "héllø 世界 😀\n".encode("utf-8"))
            ask = (ROOT / "compiler/examples/ask_name.axc").read_text(encoding="utf-8")
            check("UTF-8 redirected input with CRLF", build("ask", ask),
                  "What's your name? Hello Zoë 世界!\n".encode("utf-8"),
                  "Zoë 世界\r\n".encode("utf-8"))
            gcd = (ROOT / "compiler/examples/gcd.axc").read_text(encoding="utf-8")
            check("exact arithmetic and recursion", build("gcd", gcd), b"6\n")
            file_program = build("file", 'main = >File["output.txt"] "hello\\n"\n')
            for payload in (b"old content", b"another old value"):
                (work / "output.txt").write_bytes(payload)
                check("replace existing file", file_program, b"")
                require((work / "output.txt").read_bytes() == b"hello\n",
                        "file replacement changed bytes")
            missing = invoke([host, work / "missing.axiom"], work)
            require(missing.returncode != 0 and missing.stdout == b"",
                    "missing program was not rejected cleanly")
            error = json.loads(missing.stderr)
            require(error.get("status") == "failed" and error.get("issue") == "F_PROGRAM_OPEN",
                    "unexpected missing-program diagnostic")
            print("structured host failure: PASS")
        return 0
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
