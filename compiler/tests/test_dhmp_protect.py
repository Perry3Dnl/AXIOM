"""DHMP-M1 with protection (docs/DHMP_MESSAGES.md, "Protection"): two AXIOM programs that share a
pre-shared key run DHMP's PSK setup V2 and then exchange only sealed records (ChaCha20-Poly1305).

Checks: protected calls directly and under loss; the wire carries no plaintext; tampered records are
dropped and resent; a wrong key, a plaintext client and a plaintext server all end on the next carrier
(HTTP) instead of a plaintext DHMP session; https:// goes over DHMP to a protected named peer; an
unusable key shuts the DHMP carrier; the key never shows up in a trace or on the console.

Usage: python compiler/tests/test_dhmp_protect.py path/to/axiom-host

Skips (exit 0) when the host has no cryptographic provider (built with AX_TLS=none, or a Windows
without ChaCha20-Poly1305 in CNG). Everything runs on 127.0.0.1. Linux and Windows.
"""
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dhmp_request import (AXC, CLIENT, GET_TWICE, REC, SERVER, Origin, Relay, udp_port)  # noqa: E402

SETUP, SEALED = 7, 8
KEY_HEX = "8f3a" * 16
OTHER_HEX = "11" * 32


class Watch(Relay):
    """A relay that also keeps every datagram it sees and can flip one bit in some sealed records."""
    def __init__(self, target_port, loss, seed=7, tamper=0.0):
        self.seen = []
        self.tamper = tamper
        self.tampered = 0
        super().__init__(target_port, loss, seed)

    def fwd(self, sock, data, addr):
        self.seen.append(bytes(data))
        if self.tamper and len(data) == REC and data[3] == SEALED and self.rnd.random() < self.tamper:
            d = bytearray(data)
            d[100 + self.rnd.randrange(REC - 100)] ^= 0x04   # ciphertext or tag
            data = bytes(d)
            self.tampered += 1
        super().fwd(sock, data, addr)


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

    base_env = {k: v for k, v in os.environ.items() if not k.startswith(("AXIOM_NET", "AXIOM_DHMP"))}
    described = json.loads(subprocess.run([host, "--describe"], env=base_env, capture_output=True, timeout=30).stdout)
    crypto = described["services"]["Net"]["dhmp"].get("crypto")
    if crypto in (None, "none"):
        print(f"no cryptographic provider in this host ({crypto}): DHMP protection tests skipped")
        return 0

    with tempfile.TemporaryDirectory(prefix="axiom-dhmp-psk-") as tmp:
        work = Path(tmp)
        (work / "key.hex").write_text(KEY_HEX + "\n", encoding="ascii")
        (work / "key.bin").write_bytes(bytes.fromhex(KEY_HEX))
        (work / "other.hex").write_text(OTHER_HEX, encoding="ascii")
        (work / "short.hex").write_text(KEY_HEX[:60], encoding="ascii")
        KEY = {"AXIOM_DHMP_PSK_FILE": work / "key.hex", "AXIOM_DHMP_PSK_ID": 7}
        RAWKEY = {"AXIOM_DHMP_PSK_FILE": work / "key.bin", "AXIOM_DHMP_PSK_ID": 7}

        def build(name, source):
            src, out = work / f"{name}.axc", work / f"{name}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(AXC), str(src), "-o", str(out)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            if r.returncode:
                raise SystemExit(f"{name} does not compile: " + r.stderr)
            return out

        def env_with(**kw):
            e = dict(base_env)
            e.update({k: str(v) for k, v in kw.items()})
            return e

        def run(prog, env, args=(), timeout=90):
            return subprocess.run([host, *map(str, args), str(prog)], cwd=work, env=env, capture_output=True,
                                  timeout=timeout, stdin=subprocess.DEVNULL)

        def start_server(count, port, extra, serve_ms=30000, args=()):
            prog = build(f"server{count}_{serve_ms}", SERVER.replace("COUNT", str(count)).replace("SERVE_MS", str(serve_ms)))
            env = env_with(AXIOM_DHMP_SERVE=f"udp:127.0.0.1:{port}", **extra)
            p = subprocess.Popen([host, *map(str, args), str(prog)], cwd=work, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
            time.sleep(0.3)
            return p

        def finish(p, timeout=60):
            try:
                o, e = p.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                p.kill()
                o, e = p.communicate()
            return o.decode("utf-8", "replace"), e.decode("utf-8", "replace")

        client_prog = {}

        def client(big, peer_port, extra, args=()):
            if big not in client_prog:
                client_prog[big] = build(f"client{big}", CLIENT.replace("URL", json.dumps("http://svc.test/up")).replace("BIG", str(big)))
            env = env_with(AXIOM_NET="svc.test", AXIOM_DHMP_PEERS=f"svc.test=udp:127.0.0.1:{peer_port}", **extra)
            t = time.time()
            res = run(client_prog[big], env, args)
            return res.stdout.decode("utf-8", "replace"), res.stderr.decode("utf-8", "replace"), time.time() - t

        def expected(big):
            n = 2 * 2 ** big
            return "200 same {}\n200 same {}\n200 same {}\n".format(
                len("POST http://svc.test/up x-a=1 ") + 2 * len("hi é"),
                len("POST http://svc.test/up x-a=1 ") + 2 * n,
                len("POST http://svc.test/up x-a=1 "))

        # --- configuration
        d = json.loads(run("--describe", env_with(**KEY)).stdout)["services"]["Net"]["dhmp"]
        check("--describe says the carrier is protected", d.get("protected") is True and d.get("crypto") == crypto, d)
        d = json.loads(run("--describe", env_with(AXIOM_DHMP_PSK_FILE=work / "short.hex", AXIOM_DHMP_PSK_ID=7)).stdout)
        check("a key that is too short does not count", d["services"]["Net"]["dhmp"].get("protected") is False, d)
        deny = build("deny", 'main = >Out (dhmp_serve(300) ? r → "got" | !Deny → "!Deny" | !Empty → "!Empty")\n')
        res = run(deny, env_with(AXIOM_DHMP_SERVE=f"udp:127.0.0.1:{udp_port()}", **KEY))
        check("with a key, serving needs no AXIOM_DHMP_ALLOW_PLAINTEXT", res.stdout.decode() == "!Empty", res)
        res = run(deny, env_with(AXIOM_DHMP_SERVE=f"udp:127.0.0.1:{udp_port()}", AXIOM_DHMP_ALLOW_PLAINTEXT=1,
                                 AXIOM_DHMP_PSK_FILE=work / "short.hex", AXIOM_DHMP_PSK_ID=7))
        check("an unusable key turns serving off, even with plaintext allowed", res.stdout.decode() == "!Deny", res)
        res = run(deny, env_with(AXIOM_DHMP_SERVE=f"udp:127.0.0.1:{udp_port()}", AXIOM_DHMP_PSK_FILE=work / "key.hex"))
        check("a key without AXIOM_DHMP_PSK_ID does not count", res.stdout.decode() == "!Deny", res)

        # --- protected, directly; the key as hex on one side and raw bytes on the other
        port = udp_port()
        srv = start_server(3, port, KEY)
        relay = Watch(port, 0.0)
        out, err, secs = client(17, relay.port, RAWKEY)
        so, se = finish(srv)
        relay.stop = True
        check("protected: text, 256 KB up, 512 KB back, empty", out == expected(17), (out, err))
        check("the protected server answered all three", so == "served 3\n", (so, se))
        kinds = [x[3] for x in relay.seen if len(x) == REC and x[:3] == b"DM\x01"]
        setup = [k for k in kinds if k == SETUP]
        check("the wire carries four setup records, then only sealed ones",
              len(setup) == 4 and kinds[:4] == [SETUP] * 4 and all(k == SEALED for k in kinds[4:]) and len(kinds) == len(relay.seen),
              (kinds[:8], len(kinds), len(relay.seen)))
        wire = b"".join(relay.seen)
        check("no request or answer text on the wire",
              b"abababab" not in wire and b"svc.test" not in wire and b"x-carrier" not in wire and b"DHMP-M1" not in wire)
        check("the key is not on the wire", bytes.fromhex(KEY_HEX) not in wire)
        print(f"  (protected, direct: {secs:.1f} s, {len(kinds)} records)")

        # --- under loss, reordering and duplication
        port = udp_port()
        srv = start_server(3, port, KEY)
        relay = Watch(port, 0.10)
        out, err, secs = client(19, relay.port, KEY)
        so, se = finish(srv)
        relay.stop = True
        check("protected under 10% loss: 1 MB up and 2 MB back arrive whole", out == expected(19), (out, err))
        check("the relay really lost records, setup ones included",
              relay.stats["dropped"] > 200, relay.stats)
        print(f"  (protected, 10% loss: {secs:.1f} s, relay {relay.stats})")

        # --- tampering: changed records fail authentication, are dropped and sent again
        port = udp_port()
        srv = start_server(3, port, KEY)
        relay = Watch(port, 0.0, seed=5, tamper=0.05)
        out, err, secs = client(17, relay.port, KEY)
        so, se = finish(srv)
        relay.stop = True
        check("5% of sealed records changed on the way: the messages still arrive whole",
              out == expected(17) and so == "served 3\n" and relay.tampered > 20, (out, err, so, relay.tampered))
        print(f"  (tampered records: {relay.tampered})")

        # --- a peer that does not share the key is not a DHMP peer: HTTP carries the request
        Origin.hits, Origin.alt = 0, ""
        origin = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Origin)
        threading.Thread(target=origin.serve_forever, daemon=True).start()
        oport = origin.server_address[1]
        url = f"http://127.0.0.1:{oport}/a"
        twice = build("twice", GET_TWICE.replace("URL", json.dumps(url)))

        def fallback(name, server_extra, client_extra):
            port = udp_port()
            srv = start_server(1, port, server_extra, serve_ms=6000)
            Origin.hits = 0
            t = time.time()
            res = run(twice, env_with(AXIOM_NET="127.0.0.1", AXIOM_DHMP_PEERS=f"127.0.0.1:{oport}=udp:127.0.0.1:{port}", **client_extra))
            secs = time.time() - t
            so, se = finish(srv)
            lines = res.stdout.decode("utf-8", "replace").splitlines()
            check(name, lines == ["via http", "via http"] and Origin.hits == 2 and so == "" and secs < 8,
                  (lines, Origin.hits, so, se, f"{secs:.1f}s"))

        fallback("a wrong key: no DHMP session, HTTP carries both requests",
                 KEY, {"AXIOM_DHMP_PSK_FILE": work / "other.hex", "AXIOM_DHMP_PSK_ID": 7})
        fallback("the same key under another key number: HTTP carries both",
                 KEY, {"AXIOM_DHMP_PSK_FILE": work / "key.hex", "AXIOM_DHMP_PSK_ID": 8})
        fallback("a plaintext client is refused by a protected server: HTTP carries both",
                 KEY, {"AXIOM_DHMP_ALLOW_PLAINTEXT": 1})
        fallback("a protected client does not talk plaintext to an unprotected server: HTTP carries both",
                 {"AXIOM_DHMP_ALLOW_PLAINTEXT": 1}, KEY)

        # --- https:// to a named, protected peer goes over DHMP (no AXIOM_DHMP_ALLOW_PLAINTEXT)
        port = udp_port()
        srv = start_server(1, port, KEY, serve_ms=8000, args=("--record", work / "srv.tr", "--record-secrets"))
        sec = build("sec", 'main = >Out (http("GET", "https://secure.test/x", [], "", 8000) ? r → r.body | !Io → "!Io")\n')
        res = run(sec, env_with(AXIOM_NET="secure.test", AXIOM_DHMP_PEERS=f"secure.test=udp:127.0.0.1:{port}", **KEY),
                  args=("--record", work / "cli.tr", "--record-secrets"))
        so, se = finish(srv)
        check("https to a protected named peer goes over DHMP", res.stdout.decode() == "GET https://secure.test/x  "
              and so == "served 1\n", (res, so, se))
        res2 = run(sec, env_with(AXIOM_NET="secure.test", AXIOM_DHMP_PEERS=f"secure.test=udp:127.0.0.1:{udp_port()}",
                                 AXIOM_DHMP_PSK_FILE=work / "short.hex", AXIOM_DHMP_PSK_ID=7))
        check("with an unusable key https stays on TLS", res2.stdout.decode() == "!Io", res2)
        seen = b""
        for f in ("srv.tr", "cli.tr"):
            seen += (work / f).read_bytes()
        seen += res.stdout + res.stderr + so.encode() + se.encode()
        kb = bytes.fromhex(KEY_HEX)
        check("the key is in no trace or console output, not even with --record-secrets",
              KEY_HEX.encode() not in seen.lower() and kb not in seen and kb.hex().encode() not in seen
              and b"key.hex" not in seen)
        rep = run(sec, env_with(), args=("--replay", work / "cli.tr"))
        check("the protected call replays without network or key", rep.stdout == res.stdout, rep)
        origin.shutdown()

    if failures:
        print(f"{len(failures)} failed: " + ", ".join(failures))
        return 1
    print("all DHMP protection tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
