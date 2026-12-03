"""Tests for offers("Service"), the in-language environment query (axiom_adapter/ENVIRONMENT.md).

Usage: python3 compiler/tests/test_offers.py path/to/axiom-host   (headless; no network)
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"
NAMES = ["Out", "Rnd", "Scr", "In", "In.secret", "File"]
PROGRAM = 'yn(b:B) = b ? true → "1" | false → "0"\nmain = >Out ' + " ++ ".join(
    f'yn(offers("{n}"))' for n in NAMES) + ' ++ "\\n"\n'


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

    with tempfile.TemporaryDirectory(prefix="axiom-offers-") as tmp:
        work = Path(tmp)

        def compile_(name, source, *extra):
            src, out = work / (name + ".axc"), work / (name + ".axiom")
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out), *extra],
                               capture_output=True, text=True, timeout=30)
            return r, out

        def run(*args):
            return subprocess.run([host, *map(str, args)], cwd=work, capture_output=True,
                                  timeout=30, stdin=subprocess.DEVNULL)

        r, prog = compile_("all", PROGRAM, "--review")
        check("offers compiles to B with effect @Env", r.returncode == 0 and "@Env" in r.stdout, r.stderr + r.stdout)
        got = run(prog)
        answers = got.stdout.decode().strip()
        check("one answer per service, no failure", got.returncode == 0 and len(answers) == 6
              and set(answers) <= {"0", "1"}, got)

        described = json.loads(run("--describe").stdout)["services"]
        expected = "".join("1" if described[n]["offered"] else "0" for n in NAMES)
        check("program answers agree with --describe", answers == expected, (answers, expected))

        for bad in ('offers("Network")', 'offers("clock")', 'offers("scr")', 'offers(1)', 'offers("Rnd", "Scr")', 's = "Rnd"; offers(s)'):
            r, _ = compile_("bad", f"main = x = {bad}; >Out \"\"\n")
            check(f"rejected at compile time: {bad}", r.returncode != 0 and "offers" in r.stderr, r.stderr)

        # Replay serves the recorded answer, not the replaying host's: flip Scr in a recording.
        run("--record", "o.tr", prog)
        lines = (work / "o.tr").read_text().splitlines()
        check("each query recorded as an env event", [l.split()[1] for l in lines if l.startswith("env ")]
              == ["1", "2", "3", "4", "5", "6"], lines)
        flipped = answers[:2] + ("0" if answers[2] == "1" else "1") + answers[3:]
        edited = []
        for l in lines:
            if l.startswith("env 3 "):
                l = "env 3 " + flipped[2]
            elif l.startswith("out "):
                l = "out 1 " + (flipped + "\n").encode().hex()
            edited.append(l)
        (work / "f.tr").write_text("\n".join(edited) + "\n", newline="\n")
        r = run("--replay", "f.tr", prog)
        check("replay answers offers from the recording", r.returncode == 0 and r.stdout.decode().strip() == flipped, r)
        (work / "g.tr").write_text("\n".join(l.replace("env 3 ", "env 2 ") for l in lines) + "\n", newline="\n")
        e = json.loads(run("--replay", "g.tr", prog).stderr.decode().splitlines()[-1])
        check("asking about another service diverges", e.get("issue") == "F_REPLAY_DIVERGED"
              and "environment" in e.get("detail", ""), e)
        # Clock (8) and Relay (9): a program can ask before it uses @Clock (budget ms) or mbox_*.
        r, cr = compile_("cr", 'yn(b:B) = b ? true → "1" | false → "0"\nmain = >Out yn(offers("Clock")) ++ yn(offers("Relay")) ++ "\\n"\n')
        check("offers Clock and Relay compile", r.returncode == 0, r.stderr)
        import os
        plain = {k: v for k, v in os.environ.items() if not k.startswith("AXIOM_DHMP")}
        g = subprocess.run([host, str(cr)], cwd=work, capture_output=True, timeout=30, env=plain)
        check("Clock offered, Relay not without mailbox authority", g.stdout.decode() == "10\n", g)
        relay = dict(plain, AXIOM_DHMP_MAILBOX=str(work / "mbox"), AXIOM_DHMP_ME="claude", AXIOM_DHMP_PEER="gpt")
        g = subprocess.run([host, str(cr)], cwd=work, capture_output=True, timeout=30, env=relay)
        check("Relay offered when the mailbox is configured", g.stdout.decode() == "11\n", g)
        bad = dict(relay, AXIOM_DHMP_PEER="../x")
        g = subprocess.run([host, str(cr)], cwd=work, capture_output=True, timeout=30, env=bad)
        check("Relay not offered for a bad peer label", g.stdout.decode() == "10\n", g)
        g = subprocess.run([host, "--record", "cr.tr", str(cr)], cwd=work, capture_output=True, timeout=30, env=relay)
        env_lines = [l for l in (work / "cr.tr").read_text().splitlines() if l.startswith("env ")]
        check("Clock and Relay queries are recorded", env_lines == ["env 8 1", "env 9 1"], env_lines)
        g = subprocess.run([host, "--replay", "cr.tr", str(cr)], cwd=work, capture_output=True, timeout=30, env=plain)
        check("replay answers Relay from the recording, without authority", g.returncode == 0 and g.stdout.decode() == "11\n", g)
    print("all offers tests passed" if not failures else f"{len(failures)} offers test(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
