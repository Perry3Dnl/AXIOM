"""Exercise the native DHMP carrier against an independent IPv6 UDP peer.
Usage: python3 test_carrier.py /absolute/path/to/libdhmp.so
Linux shared library build: cc -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror -fPIC -shared axiom_dhmp.c axiom_dhmp_carrier.c -o libdhmp.so
"""
import ctypes as C
from pathlib import Path
import socket
import sys


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def main():
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as probe:
            probe.bind(("::1", 0))
    except OSError as exc:
        print(f"DHMP UDP carrier: SKIP (IPv6 loopback unavailable: {exc})")
        return
    lib = C.CDLL(str(Path(sys.argv[1]).resolve()))
    ptr = C.c_void_p
    lib.ax_dhmp_carrier_open.argtypes = [C.c_int, C.c_char_p, C.c_uint,
        C.c_char_p, C.c_uint, C.c_size_t, C.c_int, C.c_int]
    lib.ax_dhmp_carrier_open.restype = ptr
    lib.ax_dhmp_carrier_send.argtypes = [ptr, ptr, C.c_size_t]
    lib.ax_dhmp_carrier_recv.argtypes = [ptr, ptr, C.c_size_t, C.c_uint]
    lib.ax_dhmp_carrier_close.argtypes = [ptr]
    lib.ax_dhmp_carrier_close.restype = None
    loop = b"::1"
    with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as peer, \
         socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as spoof:
        peer.bind(("::1", 0))
        spoof.bind(("::1", 0))
        peer.settimeout(2)
        remote = peer.getsockname()[1]
        # Reserve then release a local port; another process could race the bind.
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as reservation:
            reservation.bind(("::1", 0))
            local = reservation.getsockname()[1]
        args = (1, loop, local, loop, remote, 32)
        require(not lib.ax_dhmp_carrier_open(*args, 0, 0), "plaintext not gated")
        require(not lib.ax_dhmp_carrier_open(2, loop, 0, loop, 0, 32, 1, 0),
                "raw experimental mode not gated")
        require(not lib.ax_dhmp_carrier_open(1, loop, local, b"::ffff:127.0.0.1",
                    remote, 32, 1, 0), "IPv4-mapped peer accepted")
        require(not lib.ax_dhmp_carrier_open(1, b"::", local, loop,
                    remote, 32, 1, 0), "wildcard local address accepted")
        c = lib.ax_dhmp_carrier_open(*args, 1, 0)
        require(c, "carrier open failed")
        try:
            payload = bytes(range(32))
            tx = C.create_string_buffer(payload)
            rx = C.create_string_buffer(b"x" * 32)
            require(lib.ax_dhmp_carrier_send(c, tx, 31) == 2, "short send accepted")
            require(lib.ax_dhmp_carrier_send(c, tx, 32) == 1, "send failed")
            data, source = peer.recvfrom(2048)
            require(data == payload and source[1] == local, "wire bytes differ")
            spoof.sendto(payload, ("::1", local))
            require(lib.ax_dhmp_carrier_recv(c, rx, 32, 100) == 0, "wrong peer accepted")
            for malformed in (b"", b"a" * 31, b"a" * 33, b"a" * 1400):
                peer.sendto(malformed, ("::1", local))
                require(lib.ax_dhmp_carrier_recv(c, rx, 32, 1000) == 2,
                        "wrong-size datagram accepted")
                require(rx.raw[:32] == b"x" * 32, "failure altered output")
            peer.sendto(payload[::-1], ("::1", local))
            require(lib.ax_dhmp_carrier_recv(c, rx, 32, 1000) == 1, "receive failed")
            require(rx.raw[:32] == payload[::-1], "receive bytes differ")
            require(lib.ax_dhmp_carrier_recv(c, rx, 32, 100) == 0, "timeout failed")
        finally:
            lib.ax_dhmp_carrier_close(c)
        c = lib.ax_dhmp_carrier_open(*args, 1, 0)
        require(c, "socket not released")
        lib.ax_dhmp_carrier_close(c)
    print("DHMP UDP carrier: PASS (wire bytes, peer filtering, size checks, timeout, cleanup)")


if __name__ == "__main__":
    main()
