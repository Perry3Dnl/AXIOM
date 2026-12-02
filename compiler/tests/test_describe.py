"""Checks `axiom-host --describe` (axiom_adapter/ENVIRONMENT.md). Headless, no network.

Usage: python3 compiler/tests/test_describe.py path/to/axiom-host
"""
import json
from pathlib import Path
import subprocess
import sys

SERVICES = {"Out", "Rnd", "In", "In.secret", "File", "Scr", "Clock", "Relay", "Net"}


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

    r = subprocess.run([host, "--describe"], capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        d = {}
    check("one JSON object, exit 0, nothing on stderr", r.returncode == 0 and r.stderr == b"" and isinstance(d, dict)
          and r.stdout.count(b"\n") == 1, r)
    services = d.get("services", {})
    check("every service listed with a boolean 'offered'", set(services) == SERVICES
          and all(isinstance(v.get("offered"), bool) for v in services.values()), services)
    check("redirected stdin is reported as not a terminal", services.get("In", {}).get("terminal") is False
          and services.get("In.secret", {}).get("hidden") is False)
    check("Rnd offered on this host", services.get("Rnd", {}).get("offered") is True)
    scr = services.get("Scr", {})
    check("Scr is offered only when built", not scr.get("offered") or scr.get("built"))
    ops = d.get("format2_opcodes", {})
    check("opcode range", ops.get("min") == 1 and isinstance(ops.get("max"), int) and ops["max"] >= 54, ops)
    check("trace format", d.get("trace") == {"format": 1, "record": True, "replay": True})
    # Describe must not be mistaken for a program argument, and takes nothing else.
    r = subprocess.run([host, "--describe", "x.axiom"], capture_output=True, timeout=30)
    check("--describe with a program is a usage error", r.returncode == 2 and r.stdout == b"")
    print("all describe tests passed" if not failures else f"{len(failures)} describe test(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
