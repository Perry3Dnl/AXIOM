"""Required direct-IP DHMP execution, only in a privileged GitHub-hosted Linux job.
No SKIP path: inability to create namespaces/raw sockets is a test failure.
A Python raw-IP wire peer is independent of the C codec/session implementation.
"""
import json
import os
from pathlib import Path
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
A, B = "fd42:da:684::1", "fd42:da:684::2"
SCHEMA = b"AXIOM-DHMP-TEST!"
REPLY = b"PONG from native DHMP".ljust(32, b"!")
BASE = {k: v for k, v in os.environ.items() if not k.startswith("AXIOM_DHMP")}
PROCESSES = []

def require(ok, message):
    if not ok:
        raise AssertionError(message)

def wire(size=32, kind=1, corr=12345, reason=0):
    return struct.pack("!4sBBBBHH16sI", b"DHMC", 1, kind, 1, reason,
                       size, size, SCHEMA, corr)

def payload(size):
    return wire() if size == 32 else b"Q" * size

def reply(size):
    return REPLY if size == 32 else b"R" * size

def byte_expr(values):
    if all(32 <= b < 127 for b in values):
        return "enc(Utf8, " + json.dumps(values.decode("ascii")) + ")"
    return "[" + ", ".join(f"{b} as U8" for b in values) + "]"

def raw(protocol, local, remote):
    s = socket.socket(socket.AF_INET6, socket.SOCK_RAW, protocol)
    s.setsockopt(socket.IPPROTO_IPV6, 23, 2)   # IPV6_MTU_DISCOVER, PMTUDISC_DO
    s.setsockopt(socket.IPPROTO_IPV6, 62, 1)   # IPV6_DONTFRAG
    s.bind((local, 0))
    s.connect((remote, 0))
    s.settimeout(4)
    return s

def peer(case, size):
    with raw(254, B, A) as control, raw(253, B, A) as data, \
         socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x86dd)) as capture:
        capture.bind(("dhmp0", 0))
        capture.settimeout(4)
        print("READY", flush=True)
        hello = control.recv(4096)
        require(hello == wire(size), f"native HELLO differs: {hello.hex()}")
        if case == "reject":
            control.send(wire(size, 3, reason=3))
            return
        if case == "malformed-control":
            control.send(b"DHMC")
            return
        if case == "stale-only":
            control.send(wire(size, 2, corr=12346))
            return
        # A stale ACCEPT must not complete the negotiation or reset its deadline.
        control.send(wire(size, 2, corr=12346))
        control.send(wire(size, 2))
        try:
            received = data.recv(4096)
        except TimeoutError:
            frames = []
            capture.setblocking(False)
            while True:
                try:
                    packet = capture.recv(8192)
                except BlockingIOError:
                    break
                if len(packet) >= 54 and packet[20] in (253, 254):
                    frames.append((packet[20], socket.inet_ntop(socket.AF_INET6, packet[22:38]),
                                   socket.inet_ntop(socket.AF_INET6, packet[38:54]), packet[54:].hex()))
            raise AssertionError(("native data absent", control.getsockname(), control.getpeername(), frames))
        require(received == payload(size), "253 payload is not the exact application record")
        # Observe an actual Ethernet/IPv6 packet, not just a socket API result.
        while True:
            frame = capture.recv(8192)
            if (len(frame) >= 54 and frame[14] >> 4 == 6 and frame[20] == 253
                    and frame[22:38] == socket.inet_pton(socket.AF_INET6, A)):
                length = struct.unpack("!H", frame[18:20])[0]
                require(frame[54:54+length] == payload(size), "extra framing in direct-IP data")
                break
        if size == 32:
            data.send(b"")
            data.send(b"x" * 31)
            data.send(b"x" * 33)
        if case != "bad-data-only":
            data.send(reply(size))
        print(f"PASS raw wire: Next Header 253, {size} exact data bytes; control 254", flush=True)

def env(local=A, remote=B):
    return dict(BASE, AXIOM_DHMP_ENABLE="1", AXIOM_DHMP_ALLOW_PLAINTEXT="1",
                AXIOM_DHMP_ALLOW_EXPERIMENTAL="1", AXIOM_DHMP_LOCAL=local,
                AXIOM_DHMP_REMOTE=remote)   # transport deliberately omitted: native is default

def main():
    require(sys.platform.startswith("linux") and os.geteuid() == 0,
            "This test requires the hosted Linux namespace/raw-IP job")
    host = str(Path(sys.argv[1]).resolve())
    prefix = f"axdh{os.getpid()}"
    na, nb = prefix+"a", prefix+"b"

    def ip(*args, check=True):
        return subprocess.run(["ip", *args], check=check, capture_output=True, text=True, timeout=10)
    def inside(ns, command):
        return ["ip", "netns", "exec", ns, *command]
    def spawn(command, **kwargs):
        p = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
        PROCESSES.append(p)
        return p

    with tempfile.TemporaryDirectory(prefix="axiom-native-dhmp-") as tmp:
        work = Path(tmp)
        work.chmod(0o755)
        def compile_(name, size=32, role=1, ports="0, 0, 0, 0"):
            src, binary = work/(name+".axc"), work/(name+".axiom")
            if role == 1:
                body = f'''sent = dhmp_send(h, {byte_expr(payload(size))});
  got = dhmp_recv(h, 500);
  closed = dhmp_close(h);
  >Out dec(Utf8, got)'''
            else:
                body = f'''got = dhmp_recv(h, 1000);
  need got == {byte_expr(payload(size))} !Bad;
  sent = dhmp_send(h, {byte_expr(reply(size))});
  closed = dhmp_close(h);
  >Out "verified request"'''
            src.write_text(f'''main =
  h = dhmp_open({role}, {ports}, {size}, enc(Utf8, "AXIOM-DHMP-TEST!"), {12345 if role == 1 else 0}, 1000);
  {body}
''', encoding="utf-8")
            subprocess.run([sys.executable, "-I", str(ROOT/"compiler/axc.py"), str(src),
                            "-o", str(binary)], check=True, timeout=30)
            binary.chmod(0o644)
            return str(binary)

        client = compile_("client")
        big = compile_("maximum", 1240)
        server_binary = compile_("server", role=2)
        bad_ports = compile_("badports", ports="47530, 47532, 47531, 47533")
        oversized = compile_("oversized", 1241)

        # Configuration checks do not require or open sockets.
        def describe(config):
            r = subprocess.run([host, "--describe"], env=config, check=True,
                               capture_output=True, text=True, timeout=5)
            return json.loads(r.stdout)["dhmp"]
        require(describe(BASE)["configured"] is False, "authority enabled by default")
        d = describe(env())
        require(d == dict(configured=True, transport="raw6", raw_ipv6_built=True,
                          data_protocol=253, control_protocol=254, record_limit=1240), d)
        for key in ("AXIOM_DHMP_ALLOW_PLAINTEXT", "AXIOM_DHMP_ALLOW_EXPERIMENTAL"):
            config = env()
            config.pop(key)
            require(describe(config)["configured"] is False, f"{key} gate missing")
        for change in ({"AXIOM_DHMP_TRANSPORT": "auto"}, {"AXIOM_DHMP_TRANSPORT": "tcp"},
                       {"AXIOM_DHMP_LOCAL": "::"}, {"AXIOM_DHMP_REMOTE": A},
                       {"AXIOM_DHMP_REMOTE": "::ffff:127.0.0.1"}):
            require(describe(dict(env(), **change))["configured"] is False, change)
        udp = describe(dict(env(), AXIOM_DHMP_TRANSPORT="udp"))
        require(udp["transport"] == "udp" and udp["data_protocol"] == 0
                and udp["record_limit"] == 1232, "UDP selection not observable")
        r = subprocess.run([host, client], env=BASE, capture_output=True, timeout=5)
        require(r.returncode == 1 and b"!Deny" in r.stderr, r)
        for binary in (bad_ports, oversized):
            r = subprocess.run([host, binary], env=env(), capture_output=True, timeout=5)
            require(r.returncode == 1 and b"!Range" in r.stderr, r)
        print("PASS native-default configuration, explicit UDP, authority and argument gates", flush=True)

        try:
            ip("netns", "add", na)
            ip("netns", "add", nb)
            # Link names exist only in these disposable namespaces.
            va, vb = prefix+"x", prefix+"y"
            ip("link", "add", va, "type", "veth", "peer", "name", vb)
            ip("link", "set", va, "netns", na)
            ip("link", "set", vb, "netns", nb)
            ip("-n", na, "link", "set", va, "name", "dhmp0")
            ip("-n", nb, "link", "set", vb, "name", "dhmp0")
            for ns, address in ((na, A), (nb, B)):
                ip("-n", ns, "link", "set", "lo", "up")
                ip("-n", ns, "link", "set", "dhmp0", "mtu", "1280", "up")
                ip("-n", ns, "-6", "addr", "add", address+"/64", "dev", "dhmp0", "nodad")
            # Deterministic L2 fixture, independent of multicast neighbor-discovery timing.
            mac_a = json.loads(ip("-n", na, "-j", "link", "show", "dhmp0").stdout)[0]["address"]
            mac_b = json.loads(ip("-n", nb, "-j", "link", "show", "dhmp0").stdout)[0]["address"]
            ip("-n", na, "-6", "neigh", "replace", B, "lladdr", mac_b, "dev", "dhmp0", "nud", "permanent")
            ip("-n", nb, "-6", "neigh", "replace", A, "lladdr", mac_a, "dev", "dhmp0", "nud", "permanent")

            # Finish IPv6 neighbor discovery before measuring a one-shot handshake.
            # This is fixture setup, not a DHMP retry or delivery guarantee.
            for ns, remote in ((na, B), (nb, A)):
                ping = subprocess.run(inside(ns, ["ping", "-6", "-c", "1", "-W", "2", remote]),
                                      capture_output=True, timeout=5)
                require(ping.returncode == 0, (ping, ip("-n", ns, "-6", "addr").stdout,
                                                ip("-n", ns, "-6", "route").stdout,
                                                ip("-n", ns, "-6", "neigh").stdout))

            for case in ("echo", "echo-baseline", "reject", "malformed-control", "stale-only", "bad-data-only", "maximum"):
                size = 1240 if case == "maximum" else 32
                p = spawn(inside(nb, [sys.executable, str(Path(__file__).resolve()),
                                     "--peer", "echo" if case=="echo-baseline" else case, str(size)]), text=True)
                ready, _, _ = select.select([p.stdout], [], [], 5)
                require(ready and p.stdout.readline().strip() == "READY", "raw peer did not become ready")
                syscalls = work/"raw-syscalls.log"
                tracing = os.environ.get("AXIOM_DHMP_TEST_STRACE") and shutil.which("strace")
                command = inside(na, (["strace", "-f", "-e", "trace=network,pselect6",
                                       "-o", str(syscalls)] if tracing else []) + [host])
                trace = work/"native.axtrace"
                if case == "echo":
                    command += ["--record", str(trace)]
                command += [big if size == 1240 else client]
                started = time.monotonic()
                run_env=env()
                if case=="echo-baseline": run_env["AXIOM_VM_NO_DIRECT_BYTES"]="1"
                r = subprocess.run(command, env=run_env, capture_output=True, timeout=5)
                out, err = p.communicate(timeout=5)
                if p.returncode != 0:
                    detail = trace.read_text() if trace.exists() else ""
                    calls = syscalls.read_text() if syscalls.exists() else ""
                    require(False, (case, r, out, err, detail, calls))
                if case in ("echo", "echo-baseline", "maximum"):
                    require(r.returncode == 0 and r.stdout == reply(size), (case, r))
                    if tracing and case=="echo":
                        calls=syscalls.read_text()
                        require("recvmsg(" in calls and "MSG_TRUNC" in calls, "direct raw receive and oversize rejection not observed")
                else:
                    failure = b"!Empty" if case in ("stale-only", "bad-data-only") else b"!Parse"
                    require(r.returncode == 1 and failure in r.stderr, (case, r))
                    require(time.monotonic()-started < 3, "deadline extended by rejected packets")
                print(f"PASS independent raw peer: {case}; {out.strip()}", flush=True)

            replay = subprocess.run([host, "--replay", str(work/"native.axtrace"), client],
                                    env=BASE, capture_output=True, timeout=5)
            require(replay.returncode == 0 and replay.stdout == REPLY,
                    ("raw replay requires no authority or sockets", replay))
            baseline = subprocess.run([host, "--replay", str(work/"native.axtrace"), client],
                                      env=dict(BASE, AXIOM_VM_NO_DIRECT_BYTES="1", AXIOM_VM_NO_FRAMES="1"),
                                      capture_output=True, timeout=5)
            require((baseline.returncode,baseline.stdout,baseline.stderr)==(replay.returncode,replay.stdout,replay.stderr), "storage-independent replay diverged")
            print("PASS native recording replayed outside the network namespaces with either storage path", flush=True)

            # Permission failure is terminal: no silent UDP attempt.
            r = subprocess.run(inside(na, ["setpriv", "--reuid=65534", "--regid=65534",
                                           "--clear-groups", host, client]),
                               env=env(), capture_output=True, timeout=5)
            require(r.returncode == 1 and b"!Io" in r.stderr, ("raw permission failure", r))
            print("PASS raw-socket privilege refusal; no UDP downgrade", flush=True)

            # Two real AXIOM programs, one in each network namespace.
            server = spawn(inside(nb, [host, server_binary]), env=env(B, A))
            time.sleep(0.2)   # test readiness only; the protocol does not retransmit
            r = subprocess.run(inside(na, [host, client]), env=env(), capture_output=True, timeout=5)
            stdout, stderr = server.communicate(timeout=5)
            require(r.returncode == 0 and r.stdout == REPLY, r)
            require(server.returncode == 0 and stdout == b"verified request", (stdout, stderr))
            print("PASS native AXIOM -> raw IPv6 -> native AXIOM, both directions", flush=True)
        finally:
            for p in PROCESSES:
                if p.poll() is None:
                    p.kill()
                    p.communicate()
            ip("netns", "del", na, check=False)
            ip("netns", "del", nb, check=False)
    print("ALL PASS: actual native DHMP, no UDP/TCP encapsulation", flush=True)

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--peer":
        peer(sys.argv[2], int(sys.argv[3]))
    else:
        main()
