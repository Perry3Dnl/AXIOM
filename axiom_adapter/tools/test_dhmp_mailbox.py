"""Tests for the DHMP mailbox (dhmp_mailbox) and its git relay (dhmp_relay_sync.py).
Run: python3 tools/test_dhmp_mailbox.py ./dhmp_mailbox      (no network; a local bare repo stands in for GitHub)
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

SYNC = Path(__file__).resolve().parent / "dhmp_relay_sync.py"
SCHEMA = "4158494f4d2d44484d502d52454c4159"   # "AXIOM-DHMP-RELAY"
failures = []


def check(name, cond, detail=""):
    print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    tool = str(Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory(prefix="dhmp-mailbox-é測試-") as tmp:
        w = Path(tmp)

        def mb(*args, cwd=w):
            return subprocess.run([tool, *map(str, args)], cwd=cwd, capture_output=True, text=True, timeout=30)

        def state(out, inn, cwd=w):
            lines = [json.loads(l) for l in mb("show", out, inn, cwd=cwd).stdout.splitlines()]
            return lines[-1], lines

        # Handshake, idempotent answer, data both ways.
        check("send before any session is refused", mb("send", "a", "b", "00" * 8).returncode == 1)
        mb("hello", "a", 8, SCHEMA, 7)
        check("pending until answered", state("a", "b")[0].get("state") == "pending")
        r1, r2 = mb("answer", "b", "a", 8, SCHEMA), mb("answer", "b", "a", 8, SCHEMA)
        check("answer is idempotent", "ACCEPT" in r1.stdout and r2.stdout == "" and
              len(list((w / "b/control").iterdir())) == 1, (r1.stdout, r2.stdout))
        check("initiator sees established", state("a", "b")[0] == {"session": 7, "role": "initiator", "state": "established",
                                                                   "reason": 0, "record_size": 8})
        check("acceptor sees established", state("b", "a")[0].get("role") == "acceptor" and state("b", "a")[0]["state"] == "established")
        ok = mb("send", "a", "b", b"PING!!!!".hex()).returncode == 0 and mb("send", "b", "a", b"PONG!!!!".hex()).returncode == 0
        _, lines = state("a", "b")
        data = [(l["dir"], bytes.fromhex(l["bytes"])) for l in lines if l.get("channel") == "data"]
        check("data records both ways", ok and data == [("out", b"PING!!!!"), ("in", b"PONG!!!!")], lines)
        check("wrong record size refused", mb("send", "a", "b", "00" * 9).returncode == 1)

        # Rejections come from the native codec's evaluation.
        mb("hello", "c", 8, "ff" * 16, 9)
        r = mb("answer", "d", "c", 8, SCHEMA)
        check("schema mismatch -> REJECT reason 3", '"reason":3' in r.stdout and state("c", "d")[0]["state"] == "rejected")
        mb("hello", "e", 8, SCHEMA, 10)
        mb("answer", "f", "e", 16, SCHEMA)
        check("size mismatch -> REJECT reason 2", state("e", "f")[0].get("reason") == 2)
        check("bad arguments rejected", all(mb(*a).returncode == 2 for a in (
            ("hello", "g", 0, SCHEMA, 1), ("hello", "g", 8, "00", 1), ("hello", "g", 8, SCHEMA, 0), ("hello", "g", 2000, SCHEMA, 1))))

        # Malformed or hostile files are reported, never trusted.
        (w / "h/control").mkdir(parents=True)
        (w / "h/control/00000001.hex").write_text("44484d43" + "00" * 28 + "\n", newline="\n")   # magic ok, invalid fields
        (w / "h/control/notes.txt").write_text("hi\n")
        (w / "h/control/00000002.hex").write_text("zz\n", newline="\n")
        r = mb("show", "i", "h")
        check("malformed packets reported, exit 1", r.returncode == 1 and r.stdout.count('"invalid"') == 2
              and '"INVALID"' in r.stdout and '"session":null' in r.stdout, r.stdout)

        # Relay through git: a bare repository stands in for GitHub.
        hub = w / "hub.git"
        subprocess.run(["git", "init", "-q", "--bare", str(hub)], check=True)
        envs = {}
        for who in ("claude", "gpt"):
            clone = w / f"{who}-env/repo"
            subprocess.run(["git", "clone", "-q", str(hub), str(clone)], check=True, capture_output=True)
            for k, v in (("user.name", who), ("user.email", f"{who}@example.invalid")):
                subprocess.run(["git", "-C", str(clone), "config", k, v], check=True)
            envs[who] = (clone, w / f"{who}-env/box")

        def sync(who, action, other):
            clone, box = envs[who]
            flag = ["--me", who] if action == "push" else ["--peer", other]
            return subprocess.run([sys.executable, str(SYNC), action, "--repo", clone, "--box", box, *flag],
                                  capture_output=True, text=True, timeout=120)

        r = sync("gpt", "pull", "claude")
        check("pull before the peer published", r.returncode == 0 and "does not exist yet" in r.stdout, r)
        cbox, gbox = envs["claude"][1], envs["gpt"][1]
        mb("hello", cbox / "claude", 16, SCHEMA, 2026, cwd=w)
        sync("claude", "push", "gpt")
        sync("gpt", "pull", "claude")
        mb("answer", gbox / "gpt", gbox / "claude", 16, SCHEMA)
        mb("send", gbox / "gpt", gbox / "claude", b"hello from gpt!!".hex())
        r = sync("gpt", "push", "claude")
        check("each side pushes only its own branch", r.returncode == 0 and "gpt/dhmp-relay" in r.stdout, r)
        sync("claude", "pull", "gpt")
        st, lines = state(cbox / "claude", cbox / "gpt")
        got = [bytes.fromhex(l["bytes"]) for l in lines if l.get("dir") == "in" and l.get("channel") == "data"]
        check("handshake and data cross the relay", st.get("state") == "established" and got == [b"hello from gpt!!"], lines)
        heads = subprocess.run(["git", "-C", str(hub), "for-each-ref", "--format=%(refname:short)"],
                               capture_output=True, text=True).stdout.split()
        check("relay branches are separate", sorted(heads) == ["claude/dhmp-relay", "gpt/dhmp-relay"], heads)
        check("repeat sync is a no-op", "nothing new" in sync("claude", "push", "gpt").stdout
              and "0 new" in sync("claude", "pull", "gpt").stdout)

        # A published packet may never change, in either direction.
        (cbox / "claude/control/00000001.hex").write_text("00" * 32 + "\n", newline="\n")
        r = sync("claude", "push", "gpt")
        check("push refuses to change a published packet", r.returncode == 1 and "differs" in r.stderr, r)
        (gbox / "claude/control/00000001.hex").write_text("00" * 32 + "\n", newline="\n")
        r = sync("gpt", "pull", "claude")
        check("pull refuses to overwrite a changed packet", r.returncode == 1 and "changed" in r.stderr, r)
    print("all DHMP mailbox tests passed" if not failures else f"{len(failures)} DHMP mailbox test(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
