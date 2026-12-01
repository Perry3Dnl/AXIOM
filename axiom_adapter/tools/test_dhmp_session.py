"""Exercise two native DHMP sessions over IPv6 UDP using the C library.
Run: python3 tools/test_dhmp_session.py ./libdhmp-test.so
"""
import ctypes as C
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import socket
import struct
import sys
import time

class Config(C.Structure):
    _fields_ = [("mode", C.c_int), ("local", C.c_char_p), ("remote", C.c_char_p),
        ("local_data_port", C.c_uint), ("remote_data_port", C.c_uint),
        ("local_control_port", C.c_uint), ("remote_control_port", C.c_uint),
        ("record_size", C.c_uint16), ("schema", C.c_uint8 * 16),
        ("allow_plaintext", C.c_int), ("allow_experimental", C.c_int)]

def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)

def ports():
    sockets = []
    try:
        for _ in range(4):
            s = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
            sockets.append(s)
            s.bind(("::1", 0))
        return [s.getsockname()[1] for s in sockets]
    finally:
        for s in sockets:
            s.close()

def main():
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as probe:
            probe.bind(("::1", 0))
    except OSError as exc:
        print(f"DHMP session: SKIP (IPv6 loopback unavailable: {exc})")
        return
    lib = C.CDLL(str(Path(sys.argv[1]).resolve()))
    p = C.c_void_p
    lib.ax_dhmp_session_open.argtypes = [C.POINTER(p), C.POINTER(Config),
        C.c_int, C.c_uint32, C.c_uint, C.POINTER(C.c_uint)]
    lib.ax_dhmp_session_send.argtypes = [p, p, C.c_size_t]
    lib.ax_dhmp_session_recv.argtypes = [p, p, C.c_size_t, C.c_uint]
    lib.ax_dhmp_session_close.argtypes = [p]
    lib.ax_dhmp_session_close.restype = None

    def cfg(ld, rd, lc, rc, schema=0):
        return Config(1, b"::1", b"::1", ld, rd, lc, rc, 32,
                      (C.c_uint8 * 16)(schema), 1, 0)
    def open_session(conf, role, ms=2000):
        handle, reason = p(), C.c_uint()
        status = lib.ax_dhmp_session_open(C.byref(handle), C.byref(conf),
                     role, 0x12345678, ms, C.byref(reason))
        return status, handle, reason.value
    # A Python control peer provides independent bytes and a ready socket;
    # data and control are deliberately both 32 bytes.
    ld, rd, lc, rc = ports()
    a = cfg(ld, rd, lc, rc)
    with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as ctrl, socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as data:
        ctrl.bind(("::1", rc))
        data.bind(("::1", rd))
        ctrl.settimeout(3)
        data.settimeout(3)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(open_session, a, 1)
            hello, source = ctrl.recvfrom(128)
            expected = struct.pack("!4sBBBBHH16sI", b"DHMC", 1, 1, 1, 0, 32, 32, bytes(16), 0x12345678)
            check(hello == expected, "HELLO wire bytes differ")
            accept = bytearray(expected)
            accept[5] = 2
            stale = bytearray(accept)
            stale[28:32] = struct.pack("!I", 0x12345679)
            ctrl.sendto(stale, source)
            ctrl.sendto(accept, source)
            status, h, reason = future.result()
        check(status == 1 and h and reason == 0, "initiation failed")
        try:
            tx = C.create_string_buffer(hello)
            rx = C.create_string_buffer(32)
            check(lib.ax_dhmp_session_send(h, tx, 32) == 1, "data send failed")
            check(data.recvfrom(128)[0] == hello, "headerless data changed")
            data.sendto(hello, ("::1", ld))
            check(lib.ax_dhmp_session_recv(h, rx, 32, 1000) == 1 and rx.raw == hello,
                  "control-shaped application record lost")
        finally:
            lib.ax_dhmp_session_close(h)
    # Native acceptor against a Python initiator with mismatched schema.
    ld, rd, lc, rc = ports()
    a = cfg(ld, rd, lc, rc)
    with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as ctrl:
        ctrl.bind(("::1", rc))
        ctrl.settimeout(0.1)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(open_session, a, 2)
            hello = struct.pack("!4sBBBBHH16sI", b"DHMC", 1, 1, 1, 0, 32, 32, b"x" * 16, 7)
            # Retry test stimulus only, to tolerate acceptor startup.
            response = None
            for _ in range(10):
                ctrl.sendto(hello, ("::1", lc))
                try:
                    response = ctrl.recvfrom(128)[0]
                    break
                except socket.timeout:
                    pass
            status, h, reason = future.result()
        check(status == 3 and not h and reason == 3, "schema rejection failed")
        check(response is not None and response[5] == 3 and response[7] == 3,
              "REJECT wire response missing")
    ld, rd, lc, rc = ports()
    a = cfg(ld, rd, lc, rc)
    with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as ctrl:
        ctrl.bind(("::1", rc))
        start = time.monotonic()
        status, h, _ = open_session(a, 1, 100)
        check(status == 0 and not h and time.monotonic() - start < 2,
              "bounded timeout failed")
    # Malformed control from the configured peer aborts, rather than silently
    # negotiating compatibility. A valid ACCEPT from a different attempt alone
    # cannot complete the current one.
    for malformed in (b"DHMC", b"x" * 32, None):
        ld, rd, lc, rc = ports()
        a = cfg(ld, rd, lc, rc)
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as ctrl:
            ctrl.bind(("::1", rc))
            ctrl.settimeout(2)
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(open_session, a, 1, 500)
                hello, source = ctrl.recvfrom(128)
                if malformed is None:
                    stale = bytearray(hello)
                    stale[5] = 2
                    stale[28:32] = struct.pack("!I", 0x12345679)
                    ctrl.sendto(stale, source)
                    expected_status = 0
                else:
                    ctrl.sendto(malformed, source)
                    expected_status = 2
                status, h, reason = future.result()
            check(status == expected_status and not h and reason == 0,
                  f"unexpected control input outcome: {status}, {reason}")
    a.local_control_port = a.local_data_port
    check(open_session(a, 1)[0] == 4, "overlapping channels accepted")
    # Two actual native sessions, both directions, using independent sockets.
    # A short readiness delay is test-only; the protocol does not retry.
    ld, rd, lc, rc = ports()
    a, b = cfg(ld, rd, lc, rc), cfg(rd, ld, rc, lc)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(open_session, b, 2, 3000)
        time.sleep(0.1)
        status_a, ha, reason_a = open_session(a, 1)
        status_b, hb, reason_b = future.result()
        try:
            check(status_a == status_b == 1 and ha and hb and reason_a == reason_b == 0,
                  "native peers did not establish compatible sessions")
            for sender, receiver, payload in ((ha, hb, bytes(range(32))),
                                               (hb, ha, bytes(range(31, -1, -1)))):
                tx, rx = C.create_string_buffer(payload), C.create_string_buffer(32)
                check(lib.ax_dhmp_session_send(sender, tx, 32) == 1, "native send failed")
                check(lib.ax_dhmp_session_recv(receiver, rx, 32, 1000) == 1 and rx.raw == payload,
                      "native bidirectional data failed")
        finally:
            lib.ax_dhmp_session_close(ha)
            lib.ax_dhmp_session_close(hb)
    print("DHMP session: PASS (wire HELLO, ACCEPT, stale correlation, malformed control, record isolation, REJECT, timeout, configuration, native bidirectional peers)")

if __name__ == "__main__":
    main()
