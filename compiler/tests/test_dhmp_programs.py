"""Exercise the actual AXIOM compiler and two native DHMP programs.
Usage: python3 compiler/tests/test_dhmp_programs.py axiom_adapter/axiom-host
"""
from pathlib import Path
import os
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]

def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)

def main():
    host = Path(sys.argv[1]).resolve()
    sockets = []
    try:
        try:
            for _ in range(4):
                sock = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
                sockets.append(sock)
                sock.bind(("::1", 0))
            ad, bd, ac, bc = [sock.getsockname()[1] for sock in sockets]
        except OSError as exc:
            print(f"DHMP programs: SKIP (IPv6 loopback unavailable: {exc})")
            return
    finally:
        for sock in sockets:
            sock.close()
    env = dict(os.environ, AXIOM_DHMP_LOOPBACK="1")
    denied = dict(os.environ)
    denied.pop("AXIOM_DHMP_LOOPBACK", None)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        def compile_program(name, source):
            src = work / (name + ".axc")
            dst = work / (name + ".axiom")
            src.write_bytes(source.encode("utf-8"))
            subprocess.run([sys.executable, "-I", str(ROOT / "compiler/axc.py"),
                            str(src), "-o", str(dst)], check=True, timeout=30)
            return dst
        a = compile_program("initiator", f'''main =
  p = dhmp_open(1, {ad}, {bd}, {ac}, {bc}, 4, enc(Utf8, "AXIOM-DHMP-TEST!"), 12345, 2000);
  sent = dhmp_send(p, enc(Utf8, "PING"));
  reply = dhmp_recv(p, 2000);
  closed = dhmp_close(p);
  >Out dec(Utf8, reply)
''')
        b = compile_program("acceptor", f'''main =
  p = dhmp_open(2, {bd}, {ad}, {bc}, {ac}, 4, enc(Utf8, "AXIOM-DHMP-TEST!"), 0, 4000);
  request = dhmp_recv(p, 2000);
  sent = dhmp_send(p, enc(Utf8, "PONG"));
  closed = dhmp_close(p);
  >Out dec(Utf8, request)
''')
        result = subprocess.run([str(host), str(a)], env=denied, capture_output=True, timeout=8)
        check(result.returncode == 1 and b"!Deny" in result.stderr, f"authority gate failed: {result}")
        server = subprocess.Popen([str(host), str(b)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            # No protocol retries. Allow the acceptor to start before the initiator.
            time.sleep(0.25)
            result = subprocess.run([str(host), str(a)], env=env, capture_output=True, timeout=8)
            check(result.returncode == 0 and result.stdout == b"PONG", f"initiator: {result}")
            stdout, stderr = server.communicate(timeout=8)
            check(server.returncode == 0 and stdout == b"PING", f"acceptor: {stdout!r} {stderr!r}")
        finally:
            if server.poll() is None:
                server.kill()
                server.communicate()
    print("DHMP programs: PASS (native AXIOM bidirectional records, default denial)")

if __name__ == "__main__":
    main()
