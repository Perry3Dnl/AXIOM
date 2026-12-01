"""AXIOM programs talking over the DHMP relay mailbox (docs/DHMP_RELAY.md). Headless, no network.

Usage: python3 compiler/tests/test_relay_programs.py path/to/axiom-host
Two AXIOM programs (an initiator "claude" and an acceptor "gpt") are run in turns, as two agents
in separate environments would run them. Each turn either makes progress or reports !Pending;
nothing waits. The last part repeats the exchange with separate roots linked by the git relay.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
AXC = ROOT / "compiler/axc.py"
SYNC = ROOT / "axiom_adapter/tools/dhmp_relay_sync.py"
SCHEMA = 'enc(Utf8, "AXIOM-DHMP-TEST!")'

INITIATOR = '''show(b:B) = b ? true → "sent" | false → "?"
main =
  h = mbox_open(1, 16, %s, 777);
  >Out (mbox_send(h, enc(Utf8, "PING from Claude")) ? b → show(b) | !Pending → "pending") ++ " ";
  >Out (mbox_recv(h) ? m → dec(Utf8, m) | !Pending → "nothing") ++ "\\n"
''' % SCHEMA
ACCEPTOR = '''show(b:B) = b ? true → "sent" | false → "?"
main =
  h = mbox_open(2, 16, %s, 0);
  >Out (mbox_recv(h) ? m → dec(Utf8, m) | !Pending → "nothing") ++ " ";
  >Out (mbox_send(h, enc(Utf8, "PONG from GPT!!!")) ? b → show(b) | !Pending → "pending") ++ "\\n"
''' % SCHEMA
failures = []


def check(name, cond, detail=""):
    print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = str(Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory(prefix="axiom-relay-é測試-") as tmp:
        w = Path(tmp)

        def build(name, src):
            (w / f"{name}.axc").write_text(src, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(w / f"{name}.axc"), "-o", str(w / f"{name}.axiom"), "--review"],
                               capture_output=True, text=True, timeout=30)
            if r.returncode:
                raise RuntimeError(r.stderr)
            return w / f"{name}.axiom", r.stdout

        def run(prog, me, peer, root):
            env = dict(os.environ, AXIOM_DHMP_MAILBOX=str(root), AXIOM_DHMP_ME=me, AXIOM_DHMP_PEER=peer)
            r = subprocess.run([host, str(prog)], env=env, capture_output=True, text=True, timeout=30)
            return r.stdout.strip() if r.returncode == 0 else f"exit {r.returncode}: {r.stderr.strip()}"

        a, sig = build("a", INITIATOR)
        b, _ = build("b", ACCEPTOR)
        check("effect @Relay, !Pending handled inside", "@Relay" in sig and "!Pending" not in sig, sig)

        # Turn-based exchange in one shared root.
        root = w / "shared"
        turns = [run(a, "claude", "gpt", root), run(b, "gpt", "claude", root),
                 run(a, "claude", "gpt", root), run(b, "gpt", "claude", root), run(b, "gpt", "claude", root)]
        check("turn 1: initiator is pending", turns[0] == "pending nothing", turns)
        check("turn 2: acceptor answers, nothing to read yet, sends", turns[1] == "nothing sent", turns)
        check("turn 3: initiator established, sends, reads PONG", turns[2] == "sent PONG from GPT!!!", turns)
        check("turn 4: acceptor reads PING", turns[3] == "PING from Claude sent", turns)
        check("turn 5: cursor is durable (no re-delivery)", turns[4].startswith("nothing"), turns)
        # At-most-once, stated and tested: the cursor advances before the record reaches the program,
        # so a program that fails after mbox_recv loses that record; the next run sees the one after it.
        loser, _ = build("loser", f'''main =
  h = mbox_open(2, 16, {SCHEMA}, 0);
  m = mbox_recv(h);
  need len(m) > 99 !Crashed;
  >Out "unreachable"
''')
        run(a, "claude", "gpt", root); run(a, "claude", "gpt", root)        # two more PINGs from claude
        lost = run(loser, "gpt", "claude", root)
        after = run(b, "gpt", "claude", root)
        cursor = (root / "gpt/.state/recv-cursor").read_text()
        check("a program failing after mbox_recv loses that record (at most once)",
              "!Crashed" in lost and after.startswith("PING from Claude") and cursor == "3\n", (lost, after, cursor))
        check("then nothing is left: !Pending, not !Empty or !Io", run(b, "gpt", "claude", root).startswith("nothing"))
        hellos = list((root / "claude/control").iterdir())
        check("rerunning the initiator does not repeat its HELLO", len(hellos) == 1, hellos)

        # Authority and arguments.
        r = subprocess.run([host, str(a)], capture_output=True, text=True, timeout=30,
                           env={k: v for k, v in os.environ.items() if not k.startswith("AXIOM_DHMP")})
        check("no authority without AXIOM_DHMP_MAILBOX: !Deny", r.returncode == 1 and "!Deny" in r.stderr, r.stderr)
        env = dict(os.environ, AXIOM_DHMP_MAILBOX=str(root), AXIOM_DHMP_ME="claude", AXIOM_DHMP_PEER="../x")
        r = subprocess.run([host, str(a)], capture_output=True, text=True, timeout=30, env=env)
        check("peer label must be a plain name (no path)", r.returncode == 1 and "!Deny" in r.stderr, r.stderr)
        bad = {
            "short schema": f'main = h = mbox_open(1, 16, enc(Utf8, "short"), 5); >Out "x"\n',
            "role 3": f'main = h = mbox_open(3, 16, {SCHEMA}, 5); >Out "x"\n',
            "corr 0 for initiator": f'main = h = mbox_open(1, 16, {SCHEMA}, 0); >Out "x"\n',
            "same corr, other size": f'main = h = mbox_open(1, 8, {SCHEMA}, 777); >Out "x"\n',
            "unknown handle": 'main = m = mbox_recv(5); >Out "x"\n',
        }
        for name, src in bad.items():
            p, _ = build("bad", src)
            out = run(p, "claude", "gpt", root)
            check(f"!Range: {name}", "!Range" in out, out)
        p, _ = build("wrong", f'main = h = mbox_open(1, 16, {SCHEMA}, 777); s = mbox_send(h, enc(Utf8, "short")); >Out "x"\n')
        check("!Range: record of the wrong size", "!Range" in run(p, "claude", "gpt", root))

        # Record and replay (TRACE.md): the relay calls are recorded as mbo/mbs/mbr events; replay
        # serves them from the recording and touches no mailbox, so no cursor moves and no file appears.
        rr = w / "rr"
        def host_run(prog, me, peer, *opts, root=rr):
            env = dict(os.environ, AXIOM_DHMP_MAILBOX=str(root), AXIOM_DHMP_ME=me, AXIOM_DHMP_PEER=peer)
            return subprocess.run([host, *opts, str(prog)], env=env, capture_output=True, text=True, timeout=30)
        host_run(a, "claude", "gpt"); host_run(b, "gpt", "claude")
        trace = w / "a.axtrace"
        live = host_run(a, "claude", "gpt", "--record", str(trace))
        events = [l.split(" ")[0] for l in trace.read_text().splitlines()[1:]]
        check("recording a relay run works and logs mbo/mbs/mbr", live.returncode == 0 and live.stdout == "sent PONG from GPT!!!\n"
              and events == ["mbo", "mbs", "out", "mbr", "out", "end"], (live.stdout, live.stderr, events))
        before = sorted(str(f.relative_to(rr)) + ":" + f.read_text() for f in rr.rglob("*") if f.is_file())
        rep = subprocess.run([host, "--replay", str(trace), str(a)], capture_output=True, text=True, timeout=30,
                             env={k: v for k, v in os.environ.items() if not k.startswith("AXIOM_DHMP")})
        after = sorted(str(f.relative_to(rr)) + ":" + f.read_text() for f in rr.rglob("*") if f.is_file())
        check("replay reproduces the run without mailbox authority", rep.returncode == 0 and rep.stdout == live.stdout, (rep.stdout, rep.stderr))
        check("replay writes no packet and moves no cursor", before == after)
        other, _ = build("other", INITIATOR.replace("PING from Claude", "PING from Other"))
        rep = subprocess.run([host, "--replay", str(trace), str(other)], capture_output=True, text=True, timeout=30)
        check("replay notices a different relay record", rep.returncode == 1 and "F_REPLAY_DIVERGED" in rep.stderr
              and "relay record differs" in rep.stderr, rep.stderr)
        denied = w / "denied.axtrace"
        r = subprocess.run([host, "--record", str(denied), str(a)], capture_output=True, text=True, timeout=30,
                           env={k: v for k, v in os.environ.items() if not k.startswith("AXIOM_DHMP")})
        rep = subprocess.run([host, "--replay", str(denied), str(a)], capture_output=True, text=True, timeout=30)
        check("without authority the denial is recorded and replayed", "!Deny" in r.stderr and "!Deny" in rep.stderr
              and denied.read_text().splitlines()[1].startswith("mbo -1 "), (r.stderr, rep.stderr))

        # Separate environments linked by the git relay (a bare repository stands in for GitHub).
        hub = w / "hub.git"
        subprocess.run(["git", "init", "-q", "--bare", str(hub)], check=True)
        env_of = {}
        for who in ("claude", "gpt"):
            clone = w / f"{who}-env/repo"
            subprocess.run(["git", "clone", "-q", str(hub), str(clone)], check=True, capture_output=True)
            for k, v in (("user.name", who), ("user.email", f"{who}@example.invalid")):
                subprocess.run(["git", "-C", str(clone), "config", k, v], check=True)
            env_of[who] = (clone, w / f"{who}-env/box")

        def sync(who, other):
            clone, box = env_of[who]
            for args in (["push", "--me", who], ["pull", "--peer", other]):
                r = subprocess.run([sys.executable, str(SYNC), args[0], "--repo", str(clone), "--box", str(box), *args[1:]],
                                   capture_output=True, text=True, timeout=120)
                if r.returncode:
                    raise RuntimeError(r.stderr)

        out = []
        for who, prog, other in (("claude", a, "gpt"), ("gpt", b, "claude"), ("claude", a, "gpt"), ("gpt", b, "claude")):
            sync(who, other)
            out.append(run(prog, who, other, env_of[who][1]))
            sync(who, other)
        check("same exchange across two environments via git", out ==
              ["pending nothing", "nothing sent", "sent PONG from GPT!!!", "PING from Claude sent"], out)
    print("all relay program tests passed" if not failures else f"{len(failures)} relay program test(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
