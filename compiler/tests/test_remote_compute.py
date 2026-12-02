"""Request -> compute -> reply with evidence between two mailbox environments (docs/REMOTE_COMPUTE.md).

Usage: python3 compiler/tests/test_remote_compute.py path/to/axiom-host   (headless; no network)
The requester (send.axc, collect.axc) and the worker (worker.axc) are AXIOM programs in
compiler/examples/remote. They are run in turns, first in one shared mailbox root, then in two separate
environments linked by the git relay through a local bare repository (standing in for GitHub).
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
AXC = ROOT / "compiler/axc.py"
EX = ROOT / "compiler/examples/remote"
SYNC = ROOT / "axiom_adapter/tools/dhmp_relay_sync.py"
BATCH = "7 F 91; 8 R 50; 9 G 240 46; 10 F 97; 11 F 1000000000039; 12 Z 3; 13 R 123456789012345678901234567890; 14 F 10000000019; 15 F 1000001"
VERDICTS = [
    "[7 F 91] checked   91 = 7 * 13",
    "[8 R 50] checked   isqrt(50) = 7",
    "[9 G 240 46] checked   gcd(240, 46) = 2 = 240*-9 + 46*47",
    "[10 F 97] checked   97 is prime (below 1000, by trial division)",
    "[11 F 1000000000039] refused   over the worker's step budget",
    "[12 Z 3] refused   worker answered: unknown",
    "[13 R 123456789012345678901234567890] checked   isqrt(123456789012345678901234567890) = 351364182882014",
    "[14 F 10000000019] checked   10000000019 is prime (Pratt certificate, 4 lines)",
    "[15 F 1000001] checked   1000001 = 101 * 9901",
    "received 9",
]
# A dishonest worker: wrong answers, a reply to a request nobody sent, a wrong shape, garbage, a second
# reply to the same request, a false primality certificate, and a primality claim without one.
FORGER = '''use "%s" (record_size, schema, pad)
put(h:N, t:Text) = mbox_send(h, enc(Utf8, pad(t))) ? b → "" | !_ → "not sent "
main =
  h = mbox_open(2, record_size(), schema(), 0);
  >Out put(h, "A 7 F 91 = ok 7 12") ++ put(h, "A 9 G 240 46 = ok 2 -9 48") ++ put(h, "A 99 F 91 = ok 7 13")
       ++ put(h, "A 8 R 50 = ok") ++ put(h, "nonsense") ++ put(h, "A 7 F 91 = ok 7 13")
       ++ put(h, "C 15 1000001 2 2 5") ++ put(h, "A 15 F 1000001 = prime cert") ++ put(h, "A 10 F 97 = prime") ++ "forged\\n"
''' % (EX / "protocol.axc").as_posix()
# Pratt checks on their own: each line is "n | m a q1 q2 ...; m a ..." and the program prints whether
# the lines prove n prime.
PRATT = '''use "%s" (Line, certify, proves)
use "%s" (words)
num(w:Text) = dec(Dec, w) as N
line(t:Text) : Line = w = words(t); {m: num(w[0]), a: num(w[1]), qs: [num(w[k]) | k <- 2..len(w) - 1]}
one(t:Text) = p = split(t, '|'); ls = [line(x) | x <- split(p[1], ';'), len(words(x)) > 0];
  enc(BoolText, proves(num(join(words(p[0]), "")), ls))
gen(t:Text) = n = num(t); ls = certify(n, 64); enc(BoolText, proves(n, ls)) ++ " " ++ enc(Dec, len(ls))
main = >Out join([(t ? _ → (len(split(t, '|')) == 2 ? true → one(t) | false → gen(t))) ++ "\\n"
                  | t <- split(@In.line, ',')], "")
''' % ((EX / "pratt.axc").as_posix(), (ROOT / "compiler/modules/std/text.axc").as_posix())
PRATT_CASES = [
    ("1000003 | 1000003 2 2 3 166667; 166667 2 2 167 499", "true"),      # a valid certificate
    ("1000003 | 1000003 3 2 3 166667; 166667 2 2 167 499", "false"),     # 3 does not have order n-1
    ("1000003 | 1000003 2 2 3; 166667 2 2 167 499", "false"),            # a prime of n-1 is missing
    ("1000003 | 1000003 2 2 3 166667", "false"),                         # a large factor without its own line
    ("1000001 | 1000001 2 2 5", "false"),                                # composite
    ("1000003 | 1000003 2 0 3 166667; 166667 2 2 167 499", "false"),     # a factor below 2
    ("997 | ", "true"),                                                  # small: trial division
    ("999 | ", "false"),
]
PRATT_GEN = [1009, 65537, 1000003, 2147483647, 1000000007, 998244353]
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
    with tempfile.TemporaryDirectory(prefix="axiom-remote-") as tmp:
        w = Path(tmp)
        prog, review = {}, {}
        for name in ("send", "worker", "collect"):
            r = subprocess.run([sys.executable, "-I", str(AXC), str(EX / f"{name}.axc"), "-o", str(w / f"{name}.axiom"), "--review"],
                               capture_output=True, text=True, timeout=120)
            check(f"{name}.axc compiles", r.returncode == 0, r.stderr)
            prog[name], review[name] = w / f"{name}.axiom", r.stdout
        (w / "forger.axc").write_text(FORGER, encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", str(AXC), str(w / "forger.axc"), "-o", str(w / "forger.axiom")],
                           capture_output=True, text=True, timeout=120)
        check("the forger compiles", r.returncode == 0, r.stderr)
        prog["forger"] = w / "forger.axiom"
        (w / "pratt_t.axc").write_text(PRATT, encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", str(AXC), str(w / "pratt_t.axc"), "-o", str(w / "pratt_t.axiom")],
                           capture_output=True, text=True, timeout=120)
        check("the Pratt test program compiles", r.returncode == 0, r.stderr)
        line = ",".join([c for c, _ in PRATT_CASES] + [str(n) for n in PRATT_GEN])
        r = subprocess.run([host, str(w / "pratt_t.axiom")], input=line + "\n", capture_output=True, text=True, timeout=300)
        got = r.stdout.split()
        want = [v for _, v in PRATT_CASES]
        check("Pratt checks: one valid certificate, and each kind of broken one refused", got[:len(want)] == want, (got, r.stderr))
        gen = got[len(want):]
        check("certify then proves for six known primes", len(gen) == 2 * len(PRATT_GEN) and gen[0::2] == ["true"] * len(PRATT_GEN), gen)

        mains = {n: next((l for l in review[n].splitlines() if l.strip().startswith("main()")), "") for n in review}
        check("worker and collector handle !Pending and every reply failure inside",
              all("!Pending" not in mains[n] and "@Relay" in mains[n] for n in ("worker", "collect")), mains)

        f = subprocess.run([sys.executable, "-I", str(ROOT / "tools/flow.py"), str(prog["worker"])], capture_output=True, text=True)
        check("flow: the worker's replies depend only on what it received (no clock, input or entropy)",
              f.returncode == 0 and f.stdout.split("\n")[:2] == [">Out: @Relay (data)", ">Relay: @Relay (data)"], f.stdout + f.stderr)

        def run(name, me, peer, root, stdin=BATCH):
            env = dict(os.environ, AXIOM_DHMP_MAILBOX=str(root), AXIOM_DHMP_ME=me, AXIOM_DHMP_PEER=peer)
            r = subprocess.run([host, str(prog[name])], input=stdin, env=env, capture_output=True, text=True, timeout=120)
            return r.stdout.strip().splitlines() if r.returncode == 0 else [f"exit {r.returncode}: {r.stderr.strip()}"]

        # One shared root: the requester is "req", the worker "wrk".
        root = w / "shared"
        req = lambda name: run(name, "req", "wrk", root)
        wrk = lambda name="worker": run(name, "wrk", "req", root)
        t1 = req("send")
        check("turn 1: no session yet, every request is pending", len(t1) == 9 and all(l.startswith("pending") for l in t1), t1)
        check("turn 2: the worker answers the HELLO; no requests yet", wrk() == ["answered 0"])
        t3 = req("send")
        check("turn 3: requests sent", len(t3) == 9 and all(l.startswith("sent") for l in t3), t3)
        t4 = wrk()
        check("turn 4: the worker answers each request under its budget",
              t4[-1] == "answered 9" and "Q 11 F 1000000000039  ->  A 11 F 1000000000039 = budget" in t4, t4)
        t5 = req("collect")
        check("turn 5: every reply gets an evidence level", t5 == VERDICTS, t5)
        check("a reply is delivered once", req("collect") == ["received 0"])
        check("the worker has nothing left", wrk() == ["answered 0"])

        # A dishonest worker in a fresh session.
        root = w / "forged"
        run("send", "req", "wrk", root)
        run("worker", "wrk", "req", root)
        run("send", "req", "wrk", root)
        forged = run("forger", "wrk", "req", root)
        out = run("collect", "req", "wrk", root)
        check("the forger's replies were sent", forged == ["forged"], forged)
        check("wrong answers are INVALID", out[:2] == ["[7 F 91] INVALID   wrong answer: 91 = 7 * 12",
                                                       "[9 G 240 46] INVALID   wrong answer: gcd(240, 46) = 2 = 240*-9 + 46*48"], out)
        check("a reply to a request not sent is INVALID", out[2].startswith("INVALID   reply to a request that was not sent: A 99 F 91"), out)
        check("a reply of the wrong shape is INVALID", out[3] == "[8 R 50] INVALID   answer has the wrong shape", out)
        check("garbage is INVALID", out[4] == "INVALID   malformed reply: nonsense", out)
        check("a second reply to the same request is INVALID", out[5] == "INVALID   second reply to the same request: A 7 F 91 = ok 7 13", out)
        check("a false primality certificate is INVALID", out[6] == "[15 F 1000001] INVALID   wrong certificate: 1000001 is not shown prime", out)
        check("a primality claim without a certificate is only reported, and the collector never fails",
              out[7] == "[10 F 97] reported  97 is prime (no certificate)" and out[8] == "received 8", out)

        # Two environments linked by the git relay.
        hub = w / "hub.git"
        subprocess.run(["git", "init", "-q", "--bare", str(hub)], check=True)
        env_of = {}
        for who in ("linux", "windows"):
            clone = w / f"{who}-env/repo"
            subprocess.run(["git", "clone", "-q", str(hub), str(clone)], check=True, capture_output=True)
            for k, v in (("user.name", who), ("user.email", f"{who}@example.invalid")):
                subprocess.run(["git", "-C", str(clone), "config", k, v], check=True)
            env_of[who] = (clone, w / f"{who}-env/box")

        def turn(who, other, name):
            clone, box = env_of[who]

            def sync():
                for args in (["push", "--me", who], ["pull", "--peer", other]):
                    r = subprocess.run([sys.executable, str(SYNC), args[0], "--repo", str(clone), "--box", str(box), *args[1:]],
                                       capture_output=True, text=True, timeout=120)
                    if r.returncode:
                        raise RuntimeError(r.stderr)
            sync()
            out = run(name, who, other, box)
            sync()
            return out

        seq = [turn("linux", "windows", "send"), turn("windows", "linux", "worker"), turn("linux", "windows", "send"),
               turn("windows", "linux", "worker"), turn("linux", "windows", "collect")]
        check("across two environments via git: pending, answered, sent, computed, checked",
              all(l.startswith("pending") for l in seq[0]) and seq[1] == ["answered 0"]
              and all(l.startswith("sent") for l in seq[2]) and seq[3][-1] == "answered 9" and seq[4] == VERDICTS, seq)

    print("all remote compute tests passed" if not failures else f"{len(failures)} remote compute test(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
