"""The ordinary internet from AXIOM through its DHMP door: http / dhmp_request (HTTP/1.1 and HTTPS), dhmp_connect
streams, dec(Json[T], …) and the @Net effect. DHMP-M1 itself is tested by test_dhmp_request.py.

Usage: python compiler/tests/test_internet.py path/to/axiom-host [--live]

Everything runs against servers this script starts on 127.0.0.1 (plain HTTP, HTTPS with a throw-away
certificate authority when the host uses OpenSSL and the openssl tool exists, raw TCP), so no outside
network is needed. --live also sends one real HTTPS POST to api.anthropic.com without a key and
expects the API's 401 JSON answer (AXIOM_NET_PROXY / SSL_CERT_FILE are passed through when set).
Expected values come from Python (json, http.server). Linux and Windows.
"""
import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"


class Api(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, body, ctype="application/json", extra=()):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        for k, v in extra:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("content-length", 0))
        body = self.rfile.read(n)
        if self.path.startswith("/v1/messages"):
            req = json.loads(body)
            text = "echo: " + req["messages"][0]["content"]
            out = {"id": "msg_test", "type": "message", "role": "assistant", "model": req["model"],
                   "content": [{"type": "text", "text": text}],
                   "stop_reason": "end_turn", "usage": {"input_tokens": 7, "output_tokens": 3},
                   "seen": {"key": "ok" if self.headers.get("x-api-key") == "sk-test" else "wrong", "version": self.headers.get("anthropic-version"),
                            "ua": self.headers.get("user-agent"), "path": self.path}}
            if self.path.startswith("/v1/messages/thinking"):
                out["content"] = [{"type": "thinking", "thinking": "", "signature": "c2ln"}] + out["content"] + \
                                 [{"type": "text", "text": " (2)", "citations": None}]
            self.reply(200, json.dumps(out).encode())
        else:
            self.reply(200, body, "text/plain")

    do_PUT = do_POST

    def do_HEAD(self):
        self.reply(200, b"0123456789", "text/plain")

    def do_GET(self):
        if self.path == "/chunked":
            self.send_response(404)
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("X-Multi", "  spaced value  ")
            self.end_headers()
            for part in ["not ", "found é", " 世界"]:
                b = part.encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(b), b))
            self.wfile.write(b"0\r\n\r\n")
        elif self.path == "/slow":
            time.sleep(2)
            self.reply(200, b"late", "text/plain")
        elif self.path == "/latin1":
            self.reply(200, b"caf\xe9", "text/plain")
        elif self.path == "/redirect":
            self.reply(302, b"", "text/plain", [("Location", "/elsewhere")])
        elif self.path == "/big":
            self.reply(200, b"x" * 1_000_000, "text/plain")
        else:
            self.reply(200, ("hello " + self.path).encode(), "text/plain")


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass    # a client that gave up (the timeout case) is expected


def serve(server):
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server


class Echo(socketserver.BaseRequestHandler):
    def handle(self):
        data = self.request.recv(65536)
        if data == b"quiet":            # say nothing for a while, then close
            time.sleep(1.5)
            return
        self.request.sendall(b"echo:" + data)
        # then the peer closes: dhmp_recv answers []


class TcpServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def raw_server(answer):
    """A TCP listener that answers every connection with fixed bytes (malformed HTTP)."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(8)

    def loop():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            try:
                c.recv(65536)
                c.sendall(answer)
            finally:
                c.close()
    threading.Thread(target=loop, daemon=True).start()
    return s


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_ca(work):
    """A throw-away CA and a server certificate for 127.0.0.1 / localhost, with the openssl tool."""
    tool = shutil.which("openssl")
    if not tool:
        return None
    def run(*args):
        subprocess.run([tool, *args], cwd=work, check=True, capture_output=True, timeout=60)
    (work / "ext.cnf").write_text("subjectAltName=IP:127.0.0.1,DNS:localhost\nbasicConstraints=CA:FALSE\n"
                                  "keyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n")
    run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "2",
        "-subj", "/CN=AXIOM test CA", "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign")
    run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "srv.key", "-out", "srv.csr", "-subj", "/CN=localhost")
    run("x509", "-req", "-in", "srv.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-out", "srv.pem",
        "-days", "2", "-extfile", "ext.cnf")
    return work / "ca.pem", work / "srv.pem", work / "srv.key"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    live = "--live" in sys.argv
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    host = Path(args[0]).resolve()
    failures = []

    def check(name, cond, detail=""):
        print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    describe = json.loads(subprocess.run([str(host), "--describe"], capture_output=True, timeout=30).stdout)
    tls = describe["services"].get("Net", {}).get("tls")
    check("--describe lists Net", "Net" in describe["services"] and describe["services"]["Net"]["http"] is True
          and describe["services"]["Net"]["offered"] is False, describe["services"].get("Net"))
    check("engine accepts opcodes up to 81", describe["format2_opcodes"]["max"] >= 81, describe["format2_opcodes"])

    base_env = {k: v for k, v in os.environ.items() if not k.startswith("AXIOM_NET")}

    with tempfile.TemporaryDirectory(prefix="axiom-net-") as tmp:
        work = Path(tmp)

        def build(name, source, *extra):
            src, out = work / f"{name}.axc", work / f"{name}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(AXC), str(src), "-o", str(out), *extra],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, check=False)
            return out, r

        def run(prog, allow=None, extra_env=None, args=(), timeout=60):
            env = dict(base_env)
            if allow is not None:
                env["AXIOM_NET"] = allow
            env.update(extra_env or {})
            return subprocess.run([str(host), *map(str, args), str(prog)], cwd=work, env=env,
                                  capture_output=True, timeout=timeout, check=False, stdin=subprocess.DEVNULL)

        def out(res):
            return res.stdout.decode("utf-8", "replace")

        api = serve(Server(("127.0.0.1", 0), Api))
        port = api.server_address[1]
        base = f"http://127.0.0.1:{port}"
        allow = f"127.0.0.1:{port}"

        # --- compile-time: types, effects, failures
        ok_src = ('ask(url:Text, key:Text, q:Text) : Text !Deny !Io !Oob !Parse !Range @Net = (\n'
                  '  r = http("POST", url, [{name: "x-api-key", value: key}, {name: "anthropic-version", value: "2023-06-01"},\n'
                  '                         {name: "content-type", value: "application/json"}],\n'
                  '           enc(Json, {model: "claude-test", max_tokens: 64, messages: [{role: "user", content: q}]}));\n'
                  '  m = dec(Json[{content: Seq[{type: Text, text: Text}], usage: {input_tokens: N, output_tokens: N},\n'
                  '                seen: {key: Text, version: Text, ua: Text, path: Text}}], r.body);\n'
                  '  enc(Dec, r.status) ++ " " ++ m.content[0].text ++ " " ++ enc(Dec, m.usage.input_tokens + m.usage.output_tokens)\n'
                  '    ++ " " ++ m.seen.key ++ " " ++ m.seen.version ++ " " ++ m.seen.ua ++ " " ++ m.seen.path)\n'
                  f'main = >Out ask("{base}/v1/messages?beta=1", "sk-test", "héllo 世界") ++ "\\n"\n')
        ask, r = build("ask", ok_src)
        check("a Messages-API call compiles", r.returncode == 0, r.stderr)
        _, r = build("badhdr", 'main = >Out http("GET", "http://x", [{name: "a"}], "").body\n')
        check("headers must be {name, value} records", r.returncode != 0, r.stderr)
        _, r = build("nodomain", 'main = >Out enc(Json, dec(Json, "[1]"))\n')
        check("dec(Json, …) without a domain is rejected", r.returncode != 0 and "Json[" in r.stderr, r.stderr)

        # --- authority: denied unless the person allows the destination
        res = run(ask)
        check("no AXIOM_NET: !Deny", res.returncode != 0 and b"!Deny" in res.stdout + res.stderr, res)
        res = run(ask, allow="example.com,127.0.0.1:1")
        check("destination not on the allowlist: !Deny", res.returncode != 0 and b"!Deny" in res.stdout + res.stderr, res)
        offers, _ = build("offers", 'main = >Out enc(BoolText, offers("Net"))\n')
        check('offers("Net") is false without authority', out(run(offers)) == "false")
        check('offers("Net") is true with authority', out(run(offers, allow=allow)) == "true")

        # --- HTTP: a Messages-API-shaped exchange, JSON both ways
        for spec in (allow, "127.0.0.1", "*", f"example.com, 127.0.0.1:{port}"):
            res = run(ask, allow=spec)
            want = f"200 echo: héllo 世界 10 ok 2023-06-01 axiom-host /v1/messages?beta=1\n"
            check(f"POST JSON round trip (AXIOM_NET={spec})", out(res) == want and res.returncode == 0, (out(res), res.stderr))

        prog, r = build("misc", (
            'show(r:{status: N, headers: Seq[{name: Text, value: Text}], body: Text}) : Text =\n'
            '  enc(Dec, r.status) ++ "|" ++ r.body ++ "|" ++ join([h.name ++ "=" ++ h.value | h <- r.headers, h.name != "date" and h.name != "server"], ";")\n'
            'try(m:Text, u:Text, h:Seq[{name: Text, value: Text}], b:Text, t:N) : Text =\n'
            '  http(m, u, h, b, t) ? r → show(r) | !Deny → "!Deny" | !Io → "!Io" | !Range → "!Range" | !Parse → "!Parse"\n'
            f'main = >Out enc(Json, [\n'
            f'  try("GET", "{base}/chunked", [], "", 5000),\n'
            f'  try("HEAD", "{base}/", [], "", 5000),\n'
            f'  try("GET", "{base}/redirect", [], "", 5000),\n'
            f'  try("PUT", "{base}/echo", [], "ü", 5000),\n'
            f'  try("GET", "{base}/latin1", [], "", 5000),\n'
            f'  try("GET", "{base}/slow", [], "", 300),\n'
            f'  try("GET", "ftp://127.0.0.1:{port}/", [], "", 5000),\n'
            f'  try("GET", "{base}/a b", [], "", 5000),\n'
            f'  try("GET", "{base}/", [{{name: "x-a", value: "1\\nInjected: 1"}}], "", 5000),\n'
            f'  try("GET", "{base}/", [{{name: "Host", value: "evil"}}], "", 5000),\n'
            f'  try("GET", "{base}/", [{{name: "bad name", value: "1"}}], "", 5000),\n'
            f'  try("G T", "{base}/", [], "", 5000),\n'
            f'  try("GET", "{base}/", [], "", 0),\n'
            f'  try("GET", "http://user@127.0.0.1:{port}/", [], "", 5000),\n'
            f'  try("GET", "{base}/big", [], "", 5000)\n'
            ']) ++ "\\n"\n'))
        check("edge-case program compiles", r.returncode == 0, r.stderr)
        res = run(prog, allow=allow)
        try:
            got = json.loads(out(res))
        except ValueError:
            got = None
        check("edge cases run", got is not None and len(got) == 15, (out(res), res.stderr))
        if got:
            ct = lambda t: "content-type=" + t
            check("chunked body, 404 is a result, header names lower-case, values trimmed",
                  got[0] == "404|not found é 世界|transfer-encoding=chunked;x-multi=spaced value", got[0])
            head = got[1].split("|")
            check("HEAD has no body", head[:2] == ["200", ""] and set(head[2].split(";")) == {ct("text/plain"), "content-length=10"}, got[1])
            check("redirects are not followed", got[2].startswith("302||") and "location=/elsewhere" in got[2], got[2])
            check("PUT with a UTF-8 body", got[3].startswith("200|ü|"), got[3])
            check("a body that is not UTF-8: !Parse", got[4] == "!Parse", got[4])
            check("timeout: !Io", got[5] == "!Io", got[5])
            check("not http(s): !Range", got[6] == "!Range", got[6])
            check("blank in URL: !Range", got[7] == "!Range", got[7])
            check("CR/LF in a header value: !Range", got[8] == "!Range", got[8])
            check("Host header is the host's: !Range", got[9] == "!Range", got[9])
            check("header name not a token: !Range", got[10] == "!Range", got[10])
            check("method not a token: !Range", got[11] == "!Range", got[11])
            check("timeout 0: !Range", got[12] == "!Range", got[12])
            check("user info in URL: !Range", got[13] == "!Range", got[13])
            check("1 MB body", got[14].startswith("200|" + "x" * 1000) and len(got[14]) > 1_000_000, got[14][:40])

        closed = free_port()
        refused, _ = build("refused", f'main = >Out (http("GET", "http://127.0.0.1:{closed}/", [], "", 3000) ? r → "ok" | !Io → "!Io")\n')
        res = run(refused, allow="127.0.0.1")
        check("connection refused: !Io", out(res) == "!Io", (out(res), res.stderr))
        garbage = raw_server(b"SMTP ready\r\n\r\n")
        g_port = garbage.getsockname()[1]
        mal, _ = build("mal", f'main = >Out (http("GET", "http://127.0.0.1:{g_port}/", [], "", 3000) ? r → "ok" | !Parse → "!Parse" | !Io → "!Io")\n')
        res = run(mal, allow="127.0.0.1")
        check("not an HTTP answer: !Parse", out(res) == "!Parse", (out(res), res.stderr))
        garbage.close()

        # --- blocks of different shapes: Json keeps each as its own text, read further by type
        mixed, r = build("mixed", (
            'Reply = {content: Seq[Json], usage: {input_tokens: N}}\n'
            'text_of(m:{content: Seq[Text], usage: {input_tokens: N}}) : Text =\n'
            '  join([dec(Json[{text: Text}], b).text | b <- m.content, dec(Json[{type: Text}], b).type == "text"], "")\n'
            f'main = (r = http("POST", "{base}/v1/messages/thinking", [{{name: "x-api-key", value: "sk-test"}}],\n'
            '    enc(Json, {model: "m", messages: [{role: "user", content: "q"}]}));\n'
            '  m = dec(Json[Reply], r.body);\n'
            '  >Out enc(Dec, len(m.content)) ++ " " ++ text_of(m) ++ " " ++ dec(Json[{signature: Text}], m.content[0]).signature)\n'))
        check("Json parts compile", r.returncode == 0, r.stderr)
        res = run(mixed, allow=allow)
        check("thinking and text blocks: read each by its type", out(res) == "3 echo: q (2) c2ln", (out(res), res.stderr))
        example = HERE.parent / "examples" / "ask_claude.axc"
        ex, r = build("ask_claude", example.read_text(encoding="utf-8"))
        check("the ask_claude example compiles", r.returncode == 0, r.stderr)

        # --- record and replay: the replay answers from the recording, the server is not needed
        trace = work / "ask.axtrace"
        res = run(ask, allow=allow, args=("--record", trace))
        text = trace.read_text(encoding="utf-8") if trace.exists() else ""
        check("recording an http call", res.returncode == 0 and "\nhttp 1 " in text, (res.stderr, text[:200]))
        check("the recording holds no header value", b"sk-test".hex() not in text and "sk-test" not in text)
        res = run(ask, args=("--replay", trace))
        check("replay without network or authority", res.returncode == 0 and out(res).startswith("200 echo: héllo"), (out(res), res.stderr))
        other, _ = build("other", ok_src.replace('"sk-test"', '"sk-other"').replace("x-api-key", "x-api-kez"))
        res = run(other, args=("--replay", trace))
        check("replay of another request diverges", res.returncode != 0 and b"F_REPLAY_DIVERGED" in res.stdout + res.stderr, res)

        # --- modules v2: the header names the effect
        mods = work / "mods" / "perry"
        mods.mkdir(parents=True)
        def iface(src):
            (mods / "probe.axc").write_text(src, encoding="utf-8")
            return subprocess.run([sys.executable, "-I", "-X", "utf8", str(AXC), "--interface", "perry.probe", f"--path={work / 'mods'}"],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        r = iface('export f(u:Text) : N !Deny !Io !Parse !Range = http("GET", u, [], "").status\n')
        check("an export without @Net is rejected", r.returncode != 0 and "@Net" in r.stderr, r.stderr)
        r = iface('export f(u:Text) : N @Net = http("GET", u, [], "").status\n')
        check("an export without the failures is rejected", r.returncode != 0 and "!Deny" in r.stderr, r.stderr)
        (mods / "probe.axc").unlink()
        (mods / "web.axc").write_text('# perry.web\nexport status_of(url:Text) : N !Deny !Io !Parse !Range @Net = http("GET", url, [], "").status\n', encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(AXC), "--interface", "perry.web", f"--path={work / 'mods'}"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        line = next((l.split("header ", 1)[1].split("   ")[0] for l in r.stdout.splitlines() if l.strip().startswith("header ")), "")
        _, r1 = build("usemod0", f'{line}\nmain = >Out enc(Dec, web.status_of("{base}/x"))\n', f"--path={work / 'mods'}")
        check("a header without @Net is rejected", r1.returncode != 0 and "@Net" in r1.stderr, r1.stderr)
        usemod, r2 = build("usemod", f'{line} @Net\nmain = >Out enc(Dec, web.status_of("{base}/x"))\n', f"--path={work / 'mods'}")
        check("a module call with @Net in its header", r2.returncode == 0 and out(run(usemod, allow=allow)) == "200", (line, r2.stderr))

        # --- HTTPS with a throw-away CA (OpenSSL hosts)
        if tls == "openssl":
            try:
                ca = make_ca(work)
            except subprocess.SubprocessError as e:
                ca = None
                print(f"HTTPS local test skipped: openssl failed ({e})")
            if ca:
                ca_pem, srv_pem, srv_key = ca
                tls_server = Server(("127.0.0.1", 0), Api)
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.load_cert_chain(str(srv_pem), str(srv_key))
                tls_server.socket = ctx.wrap_socket(tls_server.socket, server_side=True)
                serve(tls_server)
                tport = tls_server.server_address[1]
                secure, _ = build("secure", ok_src.replace(base, f"https://localhost:{tport}"))
                res = run(secure, allow=f"localhost:{tport}", extra_env={"AXIOM_NET_CA": str(ca_pem)})
                check("HTTPS with a trusted CA", out(res).startswith("200 echo: héllo 世界 10 ok"), (out(res), res.stderr))
                res = run(secure, allow=f"localhost:{tport}")
                check("HTTPS with an unknown CA: !Io", res.returncode != 0 and b"!Io" in res.stdout + res.stderr, res)
                byip, _ = build("byip", ok_src.replace(base, f"https://127.0.0.1:{tport}"))
                res = run(byip, allow=f"127.0.0.1:{tport}", extra_env={"AXIOM_NET_CA": str(ca_pem)})
                check("HTTPS to an IP address in the certificate", out(res).startswith("200 echo:"), (out(res), res.stderr))
                tls_server.shutdown()
        else:
            print(f"HTTPS local test skipped: host TLS is {tls}")

        # --- TCP
        echo = TcpServer(("127.0.0.1", 0), Echo)
        threading.Thread(target=echo.serve_forever, daemon=True).start()
        eport = echo.server_address[1]
        tcp, r = build("tcp", (
            f'main = (h = dhmp_connect("127.0.0.1:{eport}", 3000);\n'
            '  dhmp_send(h, enc(Utf8, "ping é"));\n'
            '  got = dec(Utf8, dhmp_recv(h, 3000));\n'
            '  eof = dhmp_recv(h, 3000);\n'
            '  dhmp_close(h);\n'
            f'  q = dhmp_connect("localhost:{eport}", 3000);\n'
            '  dhmp_send(q, enc(Utf8, "quiet"));\n'
            '  w = dhmp_recv(q, 200) ? b → "data" | !Empty → "!Empty";\n'
            '  dhmp_close(q);\n'
            '  c = dhmp_close(h) ? b → "closed twice" | !Range → "!Range";\n'
            f'  d = dhmp_connect("127.0.0.1:{closed}", 2000) ? b → "open" | !Io → "!Io";\n'
            '  e = dhmp_connect("127.0.0.1", 2000) ? b → "open" | !Range → "!Range";\n'
            '  >Out got ++ " " ++ enc(Dec, len(eof)) ++ " " ++ w ++ " " ++ c ++ " " ++ d ++ " " ++ e)\n'))
        check("dhmp_connect stream program compiles", r.returncode == 0, r.stderr)
        res = run(tcp, allow="127.0.0.1,localhost")
        check("stream: echo, EOF, !Empty on silence, stale handle, refused, no port", out(res) == "echo:ping é 0 !Empty !Range !Io !Range", (out(res), res.stderr))
        res = run(tcp, allow=f"127.0.0.1:{eport + 1}")
        check("stream to a port not allowed: !Deny", b"!Deny" in res.stdout + res.stderr, res)
        trace2 = work / "tcp.axtrace"
        res = run(tcp, allow="127.0.0.1,localhost", args=("--record", trace2))
        echo.shutdown()
        res2 = run(tcp, args=("--replay", trace2))
        check("stream record and replay", res.returncode == 0 and out(res2) == out(res), (out(res2), res2.stderr))

        # --- dec(Json[T], …)
        jprog, r = build("json", (
            'R = {a: N, b: Seq[Text], c: {d: B, e: Q}, f: I, g: Ch, h: U8}\n'
            'rd(t:Text) : Text = dec(Json[R], t) ? v → enc(Json, v) | !Parse → "!Parse"\n'
            'main = >Out enc(Json, [\n'
            '  rd(@File["ok.json"]),\n'
            '  rd("{\\"a\\": -1, \\"b\\": [], \\"c\\": {\\"d\\": true, \\"e\\": 1}, \\"f\\": 0, \\"g\\": \\"x\\", \\"h\\": 1}"),\n'
            '  rd("{\\"a\\": 1, \\"b\\": [], \\"c\\": {\\"d\\": true, \\"e\\": 1}, \\"f\\": 0, \\"g\\": \\"x\\"}"),\n'
            '  rd("{\\"a\\": 1, \\"a\\": 1, \\"b\\": [], \\"c\\": {\\"d\\": true, \\"e\\": 1}, \\"f\\": 0, \\"g\\": \\"x\\", \\"h\\": 1}"),\n'
            '  rd("{\\"a\\": 1.5, \\"b\\": [], \\"c\\": {\\"d\\": true, \\"e\\": 1}, \\"f\\": 0, \\"g\\": \\"x\\", \\"h\\": 1}"),\n'
            '  rd("{\\"a\\": 1, \\"b\\": [], \\"c\\": {\\"d\\": true, \\"e\\": 1}, \\"f\\": 0, \\"g\\": \\"xy\\", \\"h\\": 1}"),\n'
            '  rd("{\\"a\\": 1, \\"b\\": [], \\"c\\": {\\"d\\": true, \\"e\\": 1}, \\"f\\": 0, \\"g\\": \\"x\\", \\"h\\": 256}"),\n'
            '  rd("{\\"a\\": 1, \\"b\\": [null], \\"c\\": {\\"d\\": true, \\"e\\": 1}, \\"f\\": 0, \\"g\\": \\"x\\", \\"h\\": 1}"),\n'
            '  rd("{\\"a\\": 1, \\"b\\": [], \\"c\\": {\\"d\\": true, \\"e\\": 1}, \\"f\\": 0, \\"g\\": \\"x\\", \\"h\\": 1} x"),\n'
            '  rd("{\\"a\\": 01, \\"b\\": [], \\"c\\": {\\"d\\": true, \\"e\\": 1}, \\"f\\": 0, \\"g\\": \\"x\\", \\"h\\": 1}"),\n'
            '  rd("{\\"a\\": 1, \\"b\\": [\\"\\\\ud800\\"], \\"c\\": {\\"d\\": true, \\"e\\": 1}, \\"f\\": 0, \\"g\\": \\"x\\", \\"h\\": 1}"),\n'
            '  rd("[1, 2]"),\n'
            '  rd("")\n'
            ']) ++ "\\n"\n'))
        check("JSON program compiles", r.returncode == 0, r.stderr)
        doc = {"zz": {"skip": [1, {"deep": [None, True, False, -1.5e300, "\\"]}]}, "a": 12345678901234567890123,
               "b": ["", "é\n\t\"\\/", "😀 世界", "\u0001"], "c": {"e": 2.5e-3, "d": False, "extra": None},
               "f": -2e3, "g": "ß", "h": 255.0}
        (work / "ok.json").write_text(json.dumps(doc, ensure_ascii=True), encoding="utf-8")
        res = run(jprog)
        try:
            got = json.loads(out(res))
        except ValueError:
            got = None
        check("JSON cases run", got is not None and len(got) == 13, (out(res), res.stderr))
        if got:
            first = json.loads(got[0])
            want = {"a": 12345678901234567890123, "b": doc["b"], "c": {"d": False, "e": "1/400"}, "f": -2000, "g": "ß", "h": 255}
            check("JSON into a record: big integers, escapes, surrogate pairs, exact decimals, extra fields skipped",
                  first == want, (first, want))
            names = ["negative N", "missing field", "duplicate field", "1.5 as N", "two characters as Ch", "256 as U8",
                     "null", "trailing text", "leading zero", "lone surrogate", "wrong shape", "empty text"]
            for name, value in zip(names, got[1:]):
                check(f"JSON {name}: !Parse", value == "!Parse", value)

        # --- live: a real HTTPS POST to api.anthropic.com (no key: expect the 401 JSON error)
        if live:
            lv, _ = build("live", (
                'main = (r = http("POST", "https://api.anthropic.com/v1/messages",\n'
                '    [{name: "content-type", value: "application/json"}, {name: "anthropic-version", value: "2023-06-01"}],\n'
                '    enc(Json, {model: "claude-test", max_tokens: 8, messages: [{role: "user", content: "hi"}]}), 30000);\n'
                '  e = dec(Json[{type: Text, error: {type: Text, message: Text}}], r.body);\n'
                '  >Out enc(Dec, r.status) ++ " " ++ e.type ++ " " ++ e.error.type)\n'))
            extra = {k: os.environ[k] for k in ("AXIOM_NET_PROXY", "SSL_CERT_FILE") if k in os.environ}
            res = run(lv, allow="api.anthropic.com", extra_env=extra, timeout=90)
            check("live HTTPS POST to api.anthropic.com", out(res) == "401 error authentication_error", (out(res), res.stderr))
        api.shutdown()

    print(f"{'ALL PASS' if not failures else f'{len(failures)} FAILED: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
