"""Real AXIOM loopback integration tests; no external network or Actions required."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]


def main():
    if len(sys.argv) != 2:
        print("usage: python compiler/tests/test_network.py path/to/axiom-host")
        return 2
    host = Path(sys.argv[1]).resolve()
    env = dict(os.environ, AXIOM_LOOPBACK="1")
    denied = dict(os.environ)
    denied.pop("AXIOM_LOOPBACK", None)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        def build(name, text):
            src = work / (name + ".axc")
            dst = work / (name + ".axiom")
            src.write_bytes(text.encode("utf-8"))
            subprocess.run([sys.executable, "-I", str(ROOT / "compiler/axc.py"),
                            str(src), "-o", str(dst)], check=True, timeout=30)
            return dst
        def run(program, environment):
            return subprocess.run([str(host), str(program)], env=environment,
                                  capture_output=True, timeout=8)
        def failure(result, issue):
            if result.returncode == 0 or issue not in result.stderr:
                raise RuntimeError(f"expected {issue!r}, got {result}")
        send = build("send", f'main = net_send({port}, "AXIOM héllo 世界")\n')
        recv = build("recv", f'main = >Out net_recv({port})\n')
        bad = build("bad", 'main = net_recv(0)\n')
        failure(run(send, denied), b"!Deny")
        failure(run(recv, denied), b"!Deny")
        failure(run(bad, env), b"!Range")
        server = subprocess.Popen([str(host), str(recv)], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 3
            while True:
                result = run(send, env)
                if result.returncode == 0:
                    break
                if time.monotonic() >= deadline or server.poll() is not None:
                    raise RuntimeError(f"sender failed: {result}")
                time.sleep(0.05)
            output, error = server.communicate(timeout=8)
            if server.returncode or output != "AXIOM héllo 世界".encode("utf-8"):
                raise RuntimeError(f"receiver failed: {output!r}, {error!r}")
        finally:
            if server.poll() is None:
                server.kill()
                server.communicate()
        # A listener without a peer must terminate with a typed error.
        failure(run(recv, env), b"!Io")
        print("loopback UTF-8 transfer, denied access, invalid port and timeout: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
