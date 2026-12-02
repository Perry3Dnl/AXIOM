"""Headless reference host for the AXIOM editor, for tests on any OS.

It does what the Windows window host does, minus the window: it starts the engine with the editor,
feeds it events, applies the pixel patches it emits to an in-memory framebuffer, and serves the
check / post / run / clip requests. It never draws anything itself: every pixel comes from AXIOM.

post is answered from a canned reply file (fake=...) or, when ANTHROPIC_API_KEY is set and fake is
None, by a real HTTPS call to the Claude Messages API.
"""
from pathlib import Path
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zlib

ROOT = Path(__file__).resolve().parents[3]
COMPILER = ROOT / "compiler" / "axc.py"


def find_engine():
    for p in (os.environ.get("AXIOM_ENGINE"), ROOT / "axiom_adapter" / "axiom-host"):
        if p and Path(p).exists():
            return str(p)
    raise SystemExit("engine not found: build it with make -C axiom_adapter axiom-host")


def build_editor(out_dir):
    out = Path(out_dir) / "editor.axiom"
    subprocess.run([sys.executable, "-I", str(COMPILER), str(ROOT / "ui/editor/editor.axc"), "-o", str(out)],
                   check=True, timeout=120)
    return out


class Host:
    def __init__(self, program, file_path, w=480, h=270, fake=None, model=None, manual=None):
        self.tmp = Path(tempfile.mkdtemp(prefix="axed-"))
        self.w, self.h = w, h
        self.fb = bytearray(w * h)
        self.palette = {}
        self.fake = fake
        self.requests = []          # request JSON bodies sent to "Claude"
        self.frames = 0
        self.patches = 0
        self.patch_pixels = 0
        self.quit = False
        self.lines = []
        self.pending = []           # replies that services produced, not yet sent
        self.proc = subprocess.Popen([find_engine(), str(program)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, bufsize=0)
        self.out_buf = b""
        self.clock = 1000
        self.lock = threading.Lock()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.send("tmp " + str(self.tmp))
        self.send("model " + (model or "claude-opus-5-5"))
        self.send("manual " + str(manual or ROOT / "docs/AXIOM_Language_Manual_v0_5.md"))
        self.send("file " + str(file_path))
        self.send(f"size {w} {h}")
        self.settle()

    # -------- engine I/O
    def _read(self):
        f = self.proc.stdout
        while True:
            line = f.readline()
            if not line:
                break
            with self.lock:
                self.lines.append(line.decode("utf-8").rstrip("\n"))

    def send(self, text, advance=10):
        self.clock += advance
        self.proc.stdin.write(f"{self.clock} {text}\n".encode("utf-8"))
        self.proc.stdin.flush()

    def settle(self, timeout=30.0):
        """Process engine output until it has answered everything sent so far (a 'show' or quiet)."""
        end = time.time() + timeout
        quiet = 0
        while time.time() < end:
            with self.lock:
                batch, self.lines = self.lines, []
            if batch:
                quiet = 0
                for line in batch:
                    self.command(line)
            else:
                quiet += 1
                if quiet > 15:
                    return
                time.sleep(0.02)
            if self.quit:
                return
        raise TimeoutError("engine did not settle")

    # -------- commands from AXIOM
    def command(self, line):
        verb, _, rest = line.partition(" ")
        if verb == "palette":
            k, r, g, b = rest.split()
            self.palette[k] = (int(r), int(g), int(b))
        elif verb == "fill":
            x, y, w, h, k = rest.split()
            for yy in range(int(y), min(self.h, int(y) + int(h))):
                for xx in range(int(x), min(self.w, int(x) + int(w))):
                    self.fb[yy * self.w + xx] = ord(k)
        elif verb == "px":
            x, y, w, h, data = rest.split(" ", 4)
            x, y, w, h = int(x), int(y), int(w), int(h)
            assert len(data) == w * h, (len(data), w, h)
            self.patches += 1
            self.patch_pixels += w * h
            for r in range(h):
                if y + r >= self.h:
                    break
                row = data[r * w:(r + 1) * w].encode("ascii")
                n = min(w, self.w - x)
                self.fb[(y + r) * self.w + x:(y + r) * self.w + x + n] = row[:n]
        elif verb == "show":
            self.frames += 1
        elif verb == "check":
            ident, src, out = rest.split(" ")
            src, out = self.tmp / src, self.tmp / out
            r = subprocess.run([sys.executable, "-I", str(COMPILER), str(src), "-o", str(self.tmp / "check.axiom")],
                               capture_output=True, text=True, timeout=60)
            Path(out).write_text(r.stdout + r.stderr, encoding="utf-8")
            self.pending.append(f"checked {ident} {r.returncode}")
        elif verb == "post":
            ident, req, resp = rest.split(" ")
            req, resp = self.tmp / req, self.tmp / resp
            body = Path(req).read_text(encoding="utf-8")
            self.requests.append(json.loads(body))
            status = self.post(body, resp)
            self.pending.append(f"posted {ident} {status}")
        elif verb == "run":
            ident, src, out = rest.split(" ")
            src, out = self.tmp / src, self.tmp / out
            prog = self.tmp / "run.axiom"
            r = subprocess.run([sys.executable, "-I", str(COMPILER), str(src), "-o", str(prog)],
                               capture_output=True, text=True, timeout=60)
            text = r.stdout + r.stderr
            rc = r.returncode
            if rc == 0:
                p = subprocess.run([find_engine(), str(prog)], stdin=subprocess.DEVNULL, capture_output=True,
                                   text=True, timeout=10)
                text, rc = p.stdout + p.stderr, p.returncode
            Path(out).write_text(text, encoding="utf-8")
            self.pending.append(f"ran {ident} {rc}")
        elif verb == "quit":
            self.quit = True
        else:
            raise AssertionError("unknown command from AXIOM: " + line[:80])

    def post(self, body, resp):
        if self.fake is not None:
            reply = self.fake(json.loads(body)) if callable(self.fake) else self.fake
            Path(resp).write_text(reply, encoding="utf-8")
            return 200
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body.encode("utf-8"), headers={
            "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2026-10-21",
            "anthropic-beta": "server-side-fallback-2026-07-01", "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                Path(resp).write_bytes(r.read())
                return r.status
        except urllib.error.HTTPError as e:
            Path(resp).write_bytes(e.read())
            return e.code

    # -------- driving
    def type(self, text, gap=60):
        for ch in text:
            if ch == "\n":
                self.send("key enter", gap)
            else:
                self.send("char " + ch, gap)
        self.settle()

    def paste(self, text):
        (self.tmp / "clip.txt").write_text(text, encoding="utf-8")
        self.send("pasted")
        self.settle()

    def key(self, name):
        self.send("key " + name)
        self.settle()

    def pause(self, ms=1500):
        """Let time pass with ticks, and answer service requests, until nothing is pending."""
        self.send("tick", ms)
        self.settle()
        for _ in range(20):
            if not self.pending:
                break
            batch, self.pending = self.pending, []
            for reply in batch:
                self.send(reply)
            self.settle()

    def close(self):
        if self.proc.poll() is None:
            self.send("close")
            self.settle()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def png(self, path):
        raw = b"".join(b"\0" + b"".join(bytes(self.palette.get(chr(k), (255, 0, 255))) for k in
                                        self.fb[y * self.w:(y + 1) * self.w]) for y in range(self.h))
        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
                               + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def api_reply(text, stop="end_turn"):
    """A Messages API reply body in the API's compact JSON shape, for fakes."""
    return json.dumps({"id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                       "content": [{"type": "thinking", "thinking": "", "signature": "c2ln"},
                                   {"type": "text", "text": text}],
                       "stop_reason": stop, "usage": {"input_tokens": 1, "output_tokens": 1}},
                      separators=(",", ":"))
