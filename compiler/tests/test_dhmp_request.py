"""DHMP Message Profile 1 (docs/DHMP_MESSAGES.md): an AXIOM program serves requests over DHMP and
another AXIOM program calls it with dhmp_request (http), directly, through a lossy relay, after an
Alt-Svc advertisement, and with HTTP as the fallback carrier. An independent Python peer checks the
wire format byte by byte.

Usage: python compiler/tests/test_dhmp_request.py path/to/axiom-host

Everything runs on 127.0.0.1 (UDP and one plain HTTP server). The relay drops, delays and duplicates
datagrams with a fixed seed. Linux and Windows.
"""
import heapq
import http.server
import json
import os
from pathlib import Path
import random
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"

REC, HEAD = 1232, 40
PAY = REC - HEAD
OPEN, OPENED, PIECE, MAP, CLOSE, REFUSE = 1, 2, 3, 4, 5, 6

SERVER = '''Req = {body: Text, headers: Seq[{name: Text, value: Text}], id: N, method: Text, url: Text}
hv(rq:Req) : Text = join([h.name ++ "=" ++ h.value | h <- rq.headers], ";")
reply(rq:Req) : B = dhmp_answer(rq.id, 200, [{name: "x-carrier", value: "dhmp"}],
  rq.method ++ " " ++ rq.url ++ " " ++ hv(rq) ++ " " ++ rq.body ++ rq.body)
one(i:N) : B = reply(dhmp_serve(SERVE_MS))
main = (done = [one(i) | i <- 1..COUNT]; >Out "served " ++ enc(Dec, len(done)) ++ "\\n")
'''
CLIENT = '''big(k:N) : Text = fold("ab", [i | i <- 1..k], (s, i) -> s ++ s)
call(u:Text, b:Text) : Text = (r = http("POST", u, [{name: "x-a", value: "1"}], b, 60000);
  want = "POST " ++ u ++ " x-a=1 " ++ b ++ b;
  enc(Dec, r.status) ++ " " ++ ((r.body == want) ? true → "same" | false → "differs") ++ " " ++ enc(Dec, len(r.body)))
main = (>Out call(URL, "hi é") ++ "\\n"; >Out call(URL, big(BIG)) ++ "\\n"; >Out call(URL, "") ++ "\\n")
'''
GET_TWICE = '''get(u:Text) : Text = (r = http("GET", u, [], "", 20000); slice(r.body, 0, 40))
main = (>Out get(URL) ++ "\\n"; >Out get(URL) ++ "\\n")
'''


def seal(kind, flags, sid, msg=0, index=0, count=0, total=0, payload=b"", stamp=0):
    b = bytearray(REC)
    b[0:2] = b"DM"
    b[2], b[3], b[4] = 1, kind, flags
    struct.pack_into(">H", b, 6, len(payload))
    struct.pack_into(">QIIIII", b, 8, sid, msg, index, count, total, stamp)
    b[HEAD:HEAD + len(payload)] = payload
    struct.pack_into(">I", b, 36, zlib.crc32(bytes(b)) & 0xFFFFFFFF)
    return bytes(b)


def unseal(b):
    if len(b) != REC or b[0:2] != b"DM" or b[2] != 1:
        return None
    crc = struct.unpack_from(">I", b, 36)[0]
    z = bytearray(b)
    z[36:40] = b"\0\0\0\0"
    if zlib.crc32(bytes(z)) & 0xFFFFFFFF != crc:
        return None
    n = struct.unpack_from(">H", b, 6)[0]
    sid, msg, index, count, total, stamp = struct.unpack_from(">QIIIII", b, 8)
    return {"kind": b[3], "flags": b[4], "sid": sid, "msg": msg, "index": index, "count": count,
            "total": total, "stamp": stamp, "payload": b[HEAD:HEAD + n]}


def py_call(s, port, sid, num, message, timeout=10.0):
    """An independent DHMP-M1 opener on socket s: one small message out (one piece), the whole answer back."""
    s.settimeout(0.2)
    dest = ("127.0.0.1", port)
    end = time.time() + timeout
    if num == 1:
        while True:
            s.sendto(seal(OPEN, 1, sid, payload=b"DHMP-M1\0" + struct.pack(">I", 34 << 20)), dest)
            try:
                r = unseal(s.recvfrom(4096)[0])
            except socket.timeout:
                r = None
            if r and r["kind"] == OPENED and r["sid"] == sid and r["flags"] == 0:
                break
            if time.time() > end:
                raise TimeoutError("no OPENED")
    pieces, count = {}, None
    piece = seal(PIECE, 1, sid, num, 0, 1, len(message), message, 1)
    s.sendto(piece, dest)
    while count is None or len(pieces) < count:
        if time.time() > end:
            raise TimeoutError("no answer")
        try:
            r = unseal(s.recvfrom(4096)[0])
        except socket.timeout:
            s.sendto(piece, dest)          # our piece or its map may have been lost
            continue
        if not r or r["sid"] != sid or r["flags"] != 0:
            continue
        if r["kind"] == PIECE and r["msg"] == num:
            count = r["count"]
            pieces[r["index"]] = r["payload"]
    s.sendto(seal(MAP, 1, sid, num, count, count), dest)
    return b"".join(pieces[i] for i in range(count))


def udp_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Relay:
    """Between one client and one server: drops `loss` of the datagrams each way, delays 3% by 4 ms
    (reordering them) and sends 2% twice. Seeded, so the run is the same each time."""
    def __init__(self, target_port, loss, seed=7):
        self.rnd = random.Random(seed)
        self.loss = loss
        self.stats = {"dropped": 0, "delayed": 0, "duplicated": 0, "passed": 0}
        self.front = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.front.bind(("127.0.0.1", 0))
        self.back = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.back.bind(("127.0.0.1", 0))
        for s in (self.front, self.back):
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
            except OSError:
                pass
            s.settimeout(0.2)
        self.port = self.front.getsockname()[1]
        self.target = ("127.0.0.1", target_port)
        self.client = None
        self.later = []
        self.lock = threading.Lock()
        self.stop = False
        for f in (self.a, self.b, self.c):
            threading.Thread(target=f, daemon=True).start()

    def fwd(self, sock, data, addr):
        with self.lock:
            r = self.rnd.random()
            if r < self.loss:
                self.stats["dropped"] += 1
                return
            self.stats["passed"] += 1
            if r < self.loss + 0.03:
                self.stats["delayed"] += 1
                heapq.heappush(self.later, (time.time() + 0.004, self.stats["passed"], sock, data, addr))
                return
            twice = r > 0.98
            if twice:
                self.stats["duplicated"] += 1
        for _ in range(2 if twice else 1):
            try:
                sock.sendto(data, addr)
            except OSError:
                pass

    def a(self):
        while not self.stop:
            try:
                d, addr = self.front.recvfrom(4096)
            except (socket.timeout, OSError):
                continue
            self.client = addr
            self.fwd(self.back, d, self.target)

    def b(self):
        while not self.stop:
            try:
                d, _ = self.back.recvfrom(4096)
            except (socket.timeout, OSError):
                continue
            if self.client:
                self.fwd(self.front, d, self.client)

    def c(self):
        while not self.stop:
            time.sleep(0.001)
            due = []
            with self.lock:
                while self.later and self.later[0][0] <= time.time():
                    due.append(heapq.heappop(self.later))
            for _, _, sock, d, addr in due:
                try:
                    sock.sendto(d, addr)
                except OSError:
                    pass


class Origin(http.server.BaseHTTPRequestHandler):
    """A plain HTTP origin that advertises a DHMP-M1 peer on the same host."""
    hits = 0
    alt = ""

    def log_message(self, *args):
        pass

    def do_GET(self):
        type(self).hits += 1
        body = b"via http"
        self.send_response(200)
        if self.alt:
            self.send_header("Alt-Svc", self.alt)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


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

    with tempfile.TemporaryDirectory(prefix="axiom-dhmp-m1-") as tmp:
        work = Path(tmp)

        def build(name, source, *extra):
            src, out = work / f"{name}.axc", work / f"{name}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(AXC), str(src), "-o", str(out), *extra],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            return out, r

        def env_with(**kw):
            e = dict(base_env)
            e.update({k: str(v) for k, v in kw.items()})
            return e

        def run(prog, env, args=(), timeout=90):
            return subprocess.run([host, *map(str, args), str(prog)], cwd=work, env=env, capture_output=True,
                                  timeout=timeout, stdin=subprocess.DEVNULL)

        def start_server(count, port, serve_ms=30000, args=()):
            prog, r = build(f"server{count}", SERVER.replace("COUNT", str(count)).replace("SERVE_MS", str(serve_ms)))
            if r.returncode:
                raise SystemExit("server does not compile: " + r.stderr)
            env = env_with(AXIOM_DHMP_SERVE=f"udp:127.0.0.1:{port}", AXIOM_DHMP_ALLOW_PLAINTEXT=1)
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

        def client(url, big, peers, extra=None, args=()):
            prog, r = build("client", CLIENT.replace("URL", json.dumps(url)).replace("BIG", str(big)))
            check("client compiles", r.returncode == 0, r.stderr)
            env = env_with(AXIOM_NET="svc.test,127.0.0.1,secure.test", AXIOM_DHMP_PEERS=peers, **(extra or {}))
            t = time.time()
            res = run(prog, env, args)
            return res.stdout.decode("utf-8", "replace"), res.stderr.decode("utf-8", "replace"), time.time() - t, prog

        def expected(big):
            n = 2 * 2 ** big   # "ab" doubled big times
            return "200 same {}\n200 same {}\n200 same {}\n".format(
                len("POST http://svc.test/up x-a=1 ") + 2 * len("hi é"),
                len("POST http://svc.test/up x-a=1 ") + 2 * n,
                len("POST http://svc.test/up x-a=1 "))

        # --- the language side
        _, r = build("types", 'main = (r = dhmp_serve(1000); ok = dhmp_answer(r.id, 200, [], r.body); >Out r.method ++ r.url)\n',
                     "--review")
        check("dhmp_serve / dhmp_answer compile with @Net", r.returncode == 0 and "@Net" in r.stdout, r.stderr + r.stdout)
        mods = work / "mods" / "perry"
        mods.mkdir(parents=True)
        (mods / "srv.axc").write_text('export f(t:N) : Text !Deny !Io !Range !Empty !Parse = dhmp_serve(t).body\n', encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(AXC), "--interface", "perry.srv", f"--path={work / 'mods'}"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        check("an export that serves must declare @Net", r.returncode != 0 and "@Net" in r.stderr, r.stderr + r.stdout)
        _, r = build("badargs", 'main = >Out (dhmp_answer(1, 200, [], ) ? b → "x")\n')
        check("dhmp_answer arguments are checked", r.returncode != 0, r.stderr)
        deny, r = build("deny", 'main = >Out (dhmp_serve(100) ? r → "got" | !Deny → "!Deny")\n')
        res = run(deny, env_with())
        check("no AXIOM_DHMP_SERVE: dhmp_serve is !Deny", res.stdout.decode() == "!Deny", res)
        res = run(deny, env_with(AXIOM_DHMP_SERVE=f"udp:127.0.0.1:{udp_port()}"))
        check("serving needs AXIOM_DHMP_ALLOW_PLAINTEXT=1", res.stdout.decode() == "!Deny", res)
        empty, r = build("empty", 'main = >Out (dhmp_serve(300) ? r → "got" | !Empty → "!Empty")\n')
        res = run(empty, env_with(AXIOM_DHMP_SERVE=f"udp:127.0.0.1:{udp_port()}", AXIOM_DHMP_ALLOW_PLAINTEXT=1))
        check("nobody calls: dhmp_serve is !Empty", res.stdout.decode() == "!Empty", res)
        stale, r = build("stale", 'main = >Out (dhmp_answer(7, 200, [], "x") ? b → "ok" | !Range → "!Range")\n')
        res = run(stale, env_with(AXIOM_DHMP_SERVE=f"udp:127.0.0.1:{udp_port()}", AXIOM_DHMP_ALLOW_PLAINTEXT=1))
        check("answering an unknown id is !Range", res.stdout.decode() == "!Range", res)
        described = json.loads(run("--describe", env_with(AXIOM_NET="x", AXIOM_DHMP_PEERS="a=udp:127.0.0.1:1,b:8=udp:[::1]:2",
                                                          AXIOM_DHMP_SERVE="udp:127.0.0.1:9", AXIOM_DHMP_ALLOW_PLAINTEXT=1)).stdout)
        net = described["services"]["Net"]
        dh = dict(net.get("dhmp", {}))
        crypto = dh.pop("crypto", None)
        check("--describe reports the DHMP carrier", dh == {"profile": "DHMP-M1", "named_peers": 2,
              "serve": "udp:127.0.0.1:9", "protected": False} and crypto in ("openssl", "cng", "none"), net)

        # --- AXIOM to AXIOM, directly
        port = udp_port()
        srv = start_server(3, port)
        out, err, secs, _ = client("http://svc.test/up", 17, f"svc.test=udp:127.0.0.1:{port}")
        so, se = finish(srv)
        check("AXIOM client and server over DHMP: text, 256 KB up, 512 KB back, empty", out == expected(17), (out, err))
        check("the server answered all three", so == "served 3\n", (so, se))

        # --- through a relay that loses 10% each way, reorders and duplicates
        port = udp_port()
        srv = start_server(3, port)
        relay = Relay(port, 0.10)
        out, err, secs, _ = client("http://svc.test/up", 20, f"svc.test=udp:127.0.0.1:{relay.port}")
        so, se = finish(srv)
        relay.stop = True
        check("10% loss: 2 MB up and 4 MB back arrive whole", out == expected(20), (out, err))
        check("the relay really lost, delayed and duplicated records",
              relay.stats["dropped"] > 500 and relay.stats["delayed"] > 50 and relay.stats["duplicated"] > 20, relay.stats)
        check("the server answered all three under loss", so == "served 3\n", (so, se))
        print(f"  (10% loss: {secs:.1f} s, relay {relay.stats})")

        port = udp_port()
        srv = start_server(3, port)
        relay = Relay(port, 0.30, seed=11)
        out, err, secs, _ = client("http://svc.test/up", 18, f"svc.test=udp:127.0.0.1:{relay.port}")
        so, se = finish(srv)
        relay.stop = True
        check("30% loss: 512 KB up and 1 MB back arrive whole", out == expected(18), (out, err))
        print(f"  (30% loss: {secs:.1f} s, relay {relay.stats})")

        # --- an independent peer: the wire format as docs/DHMP_MESSAGES.md writes it
        port = udp_port()
        srv = start_server(1, port, args=("--record", work / "peer.tr"))
        sid = 0x1122334455667788
        peer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        a = py_call(peer, port, sid, 1, b"Q\x01\xff")                       # not a request: the host answers 400 itself
        check("a malformed request gets 400 from the host, the program never sees it", a[:4] == b"A\x01\x01\x90", a[:8])
        req = b"Q\x01" + bytes([3]) + b"GET" + struct.pack(">H", 14) + b"dhmp://py/path" + struct.pack(">H", 1) \
            + struct.pack(">H", 1) + b"k" + struct.pack(">H", 2) + b"v1" + struct.pack(">I", 3) + b"abc"
        a = py_call(peer, port, sid, 2, req)
        peer.sendto(seal(CLOSE, 1, sid), ("127.0.0.1", port))
        peer.close()
        status, nh = struct.unpack_from(">HH", a, 2)
        p = 6
        hs = []
        for _ in range(nh):
            n = struct.unpack_from(">H", a, p)[0]; name = a[p + 2:p + 2 + n]; p += 2 + n
            n = struct.unpack_from(">H", a, p)[0]; value = a[p + 2:p + 2 + n]; p += 2 + n
            hs.append((name, value))
        n = struct.unpack_from(">I", a, p)[0]
        body = a[p + 4:p + 4 + n]
        check("independent peer: request and answer encode as specified",
              a[:2] == b"A\x01" and status == 200 and hs == [(b"x-carrier", b"dhmp")] and body == b"GET dhmp://py/path k=v1 abcabc"
              and p + 4 + n == len(a), (status, hs, body))
        so, se = finish(srv)
        check("the server served the one good request", so == "served 1\n", (so, se))
        trace = (work / "peer.tr").read_text()
        check("a server recording keeps header names, not values (without --record-secrets)",
              "\ndsv 1 " in trace and b"k: *".hex() in trace and b"k: v1".hex() not in trace, trace[:300])

        # --- carrier choice: Alt-Svc advertisement, then DHMP; fallback to HTTP
        port = udp_port()
        Origin.alt = f'h3=":443", dhmp=":{port}"; ma=600'
        origin = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Origin)
        threading.Thread(target=origin.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{origin.server_address[1]}/a"
        srv = start_server(1, port)
        twice, r = build("twice", GET_TWICE.replace("URL", json.dumps(url)))
        res = run(twice, env_with(AXIOM_NET="127.0.0.1"))
        so, se = finish(srv)
        lines = res.stdout.decode("utf-8", "replace").splitlines()
        check("first request over HTTP learns the advertisement, the second goes over DHMP",
              lines == ["via http", f"GET {url}  "] and Origin.hits == 1 and so == "served 1\n", (lines, Origin.hits, so, se))

        Origin.hits, Origin.alt = 0, ""
        dead = udp_port()
        t = time.time()
        res = run(twice, env_with(AXIOM_NET="127.0.0.1", AXIOM_DHMP_PEERS=f"127.0.0.1=udp:127.0.0.1:{dead}"))
        lines = res.stdout.decode("utf-8", "replace").splitlines()
        check("a named peer that is silent: HTTP carries it, and the peer is not asked again",
              lines == ["via http", "via http"] and Origin.hits == 2 and time.time() - t < 6, (lines, Origin.hits, time.time() - t))

        # https stays on TLS unless the person named the peer and allowed plaintext DHMP
        port = udp_port()
        srv = start_server(1, port, serve_ms=8000)
        sec, r = build("sec", 'main = >Out (http("GET", "https://secure.test/x", [], "", 8000) ? r → r.body | !Io → "!Io")\n')
        res = run(sec, env_with(AXIOM_NET="secure.test", AXIOM_DHMP_PEERS=f"secure.test=udp:127.0.0.1:{port}"))
        check("https to a named peer without AXIOM_DHMP_ALLOW_PLAINTEXT stays on TLS", res.stdout.decode() == "!Io", res)
        res = run(sec, env_with(AXIOM_NET="secure.test", AXIOM_DHMP_PEERS=f"secure.test=udp:127.0.0.1:{port}",
                                AXIOM_DHMP_ALLOW_PLAINTEXT=1))
        so, se = finish(srv)
        check("with the person's permission it goes over DHMP", res.stdout.decode() == "GET https://secure.test/x  ", (res, so, se))

        res = run(sec, env_with(AXIOM_DHMP_PEERS=f"secure.test=udp:127.0.0.1:{port}", AXIOM_DHMP_ALLOW_PLAINTEXT=1))
        check("the allowlist still decides first", b"!Deny" in res.stdout + res.stderr, res)

        # --- record and replay, client and server
        port = udp_port()
        srv = start_server(3, port, args=("--record", work / "srv.tr", "--record-secrets"))
        out, err, _, prog = client("http://svc.test/up", 12, f"svc.test=udp:127.0.0.1:{port}", args=("--record", work / "cli.tr"))
        so, se = finish(srv)
        check("recorded runs", out == expected(12) and so == "served 3\n", (out, err, so, se))
        rep = run(prog, env_with(), args=("--replay", work / "cli.tr"))
        check("client replays without network", rep.returncode == 0 and rep.stdout.decode() == out, rep)
        srv_prog = work / "server3.axiom"
        rep = run(srv_prog, env_with(), args=("--replay", work / "srv.tr"))
        check("server replays without network or authority", rep.returncode == 0 and rep.stdout.decode() == "served 3\n", rep)
        trace = (work / "srv.tr").read_text()
        check("server recording has one dsv and one dan event per request",
              trace.count("\ndsv 1 ") == 3 and trace.count("\ndan 1 ") == 3, trace[:400])

    print("all DHMP request tests passed" if not failures else f"{len(failures)} DHMP request test(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
