"""Record/replay tests for the effect trace (axiom_adapter/TRACE.md). Headless, no network.

Usage: python3 compiler/tests/test_trace.py path/to/axiom-host
Real recordings use the real devices of the given host (stdin, files, entropy); replays use none.
The screen case replays a checked-in recording made on Xvfb, so it needs no display.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"
EXAMPLES = HERE.parent / "examples"


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = Path(sys.argv[1]).resolve()
    failures = []

    def check(name, cond, detail=""):
        print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    with tempfile.TemporaryDirectory(prefix="axiom-trace-") as tmp:
        work = Path(tmp)

        def run(*args, data=b""):
            return subprocess.run([str(host), *map(str, args)], cwd=work, input=data,
                                  capture_output=True, timeout=30, check=False)

        def build(name, source):
            src, out = work / (name + ".axc"), work / (name + ".axiom")
            src.write_text(source, encoding="utf-8")
            subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out)], check=True, timeout=30)
            return out

        def error(r):
            try:
                return json.loads(r.stderr.decode().strip().splitlines()[-1])
            except (ValueError, IndexError):
                return {}

        # Entropy: two real runs differ; a replay reproduces its recording exactly without a device.
        rnd = build("rnd", (HERE / "rnd.axc").read_text(encoding="utf-8"))
        a, b = run("--record", "a.tr", rnd), run("--record", "b.tr", rnd)
        check("real runs keep Rnd unpredictable", a.returncode == 0 and b.returncode == 0 and a.stdout != b.stdout)
        r = run("--replay", "a.tr", rnd)
        check("replay reproduces recorded Rnd output", r.returncode == 0 and r.stdout == a.stdout and r.stderr == b"",
              r.stderr)
        check("replay is repeatable", run("--replay", "a.tr", rnd).stdout == a.stdout)

        # Input: replay needs no stdin.
        ask = build("ask", (EXAMPLES / "ask_name.axc").read_text(encoding="utf-8"))
        rec = run("--record", "ask.tr", ask, data="Zoë 世界\n".encode())
        r = run("--replay", "ask.tr", ask)
        check("replay of @In.line without stdin",
              rec.returncode == 0 and r.returncode == 0 and r.stdout == rec.stdout == "What's your name? Hello Zoë 世界!\n".encode())

        # Failures are part of the recording: end of input -> !Empty, replayed with the same report.
        rec = run("--record", "eof.tr", ask)
        r = run("--replay", "eof.tr", ask)
        check("recorded failure replays identically",
              rec.returncode == r.returncode == 1 and rec.stdout == r.stdout and rec.stderr == r.stderr)

        # Files: recording writes for real; replay checks path and bytes but writes nothing.
        fw = build("fw", 'main = >File["out.txt"] "hello\\n"; >Out "done\\n"\n')
        rec = run("--record", "fw.tr", fw)
        written = (work / "out.txt").read_bytes() if (work / "out.txt").exists() else None
        (work / "out.txt").unlink(missing_ok=True)
        r = run("--replay", "fw.tr", fw)
        check("replay of >File writes nothing", rec.returncode == 0 and written == b"hello\n"
              and r.returncode == 0 and r.stdout == b"done\n" and not (work / "out.txt").exists())
        failing = build("fd", 'main = >File["no/such/dir/x.txt"] "x"\n')
        rec = run("--record", "fd.tr", failing)
        r = run("--replay", "fd.tr", failing)
        check("recorded !Io from >File replays", rec.returncode == r.returncode == 1 and b"!Io" in rec.stderr
              and r.stderr == rec.stderr, (rec.stderr, r.stderr))

        # Divergence: another program, tampered output, truncated and extended recordings.
        r = run("--replay", "ask.tr", rnd)
        check("other effect diverges", r.returncode == 1 and error(r).get("issue") == "F_REPLAY_DIVERGED"
              and error(r).get("event") == 1, r.stderr)
        lines = (work / "ask.tr").read_text().splitlines(keepends=True)
        tampered = [l.replace("out 1 4865", "out 1 4866", 1) for l in lines]
        (work / "t.tr").write_text("".join(tampered), newline="\n")
        r = run("--replay", "t.tr", ask)
        e = error(r)
        check("changed output diverges at its event", e.get("issue") == "F_REPLAY_DIVERGED" and e.get("event") == 3
              and "output" in e.get("detail", ""), r.stderr)
        (work / "t.tr").write_text("".join(lines[:-2]), newline="\n")
        e = error(run("--replay", "t.tr", ask))
        check("truncated recording diverges", e.get("issue") == "F_REPLAY_DIVERGED", e)
        (work / "t.tr").write_text("".join(lines[:-1]) + "out 1 21\n" + lines[-1], newline="\n")
        e = error(run("--replay", "t.tr", ask))
        check("unused recorded effect diverges", e.get("issue") == "F_REPLAY_DIVERGED"
              and "ended before" in e.get("detail", ""), e)
        (work / "t.tr").write_text("AXTRACE 2 0 0000000000000000\n", newline="\n")
        e = error(run("--replay", "t.tr", ask))
        check("unknown trace version is rejected", e.get("issue") == "F_TRACE_FORMAT", e)
        (work / "t.tr").write_text(lines[0] + "out 1 zz\n", newline="\n")
        e = error(run("--replay", "t.tr", ask))
        check("malformed event is rejected", e.get("issue") == "F_TRACE_FORMAT", e)

        # Secrets are not written to a recording unless asked for.
        sec = build("sec", 'main = s = @In.secret; >Out enc(Dec, len(s)) ++ "\\n"\n')
        run("--record", "s1.tr", sec, data=b"hunter2\n")
        e = error(run("--replay", "s1.tr", sec))
        check("secret is redacted by default", b"hunter2".hex() not in (work / "s1.tr").read_text()
              and e.get("issue") == "F_REPLAY_REDACTED", e)
        run("--record", "s2.tr", "--record-secrets", sec, data=b"hunter2\n")
        r = run("--replay", "s2.tr", sec)
        check("--record-secrets makes it replayable", r.returncode == 0 and r.stdout == b"7\n", r.stderr)

        # A recompiled but equivalent program replays the same recording (with a note).
        rnd2 = build("rnd2", (HERE / "rnd.axc").read_text(encoding="utf-8") + "unused(n:N) = n + 1\n")
        r = run("--replay", "a.tr", rnd2)
        check("equivalent program replays the recording", r.returncode == 0 and r.stdout == a.stdout
              and b"differ" in r.stderr, r.stderr)

        # Screen: recorded on Xvfb (64x48, paint.c pattern); replayed here without any display.
        step3 = build("step3", (HERE / "step3.axc").read_text(encoding="utf-8"))
        r = run("--replay", HERE / "step3.axtrace", step3)
        expected = (HERE / "step3_screen.expected").read_text(encoding="utf-8").split("\n")[:4]
        got = r.stdout.decode().split("\n")
        check("screen observation replays without a display", r.returncode == 0 and got[2:6] == expected, r.stderr)

        r = run("--replay", "a.tr")
        check("usage error", r.returncode == 2)
    print("all trace tests passed" if not failures else f"{len(failures)} trace test(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
