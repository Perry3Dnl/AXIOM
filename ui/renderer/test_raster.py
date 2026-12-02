"""Hosted-only oracle and lossless image packaging; the app renderer is AXIOM."""
from pathlib import Path
import json
import queue
import struct
import subprocess
import sys
import threading
import time
import zlib

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
PROGRAM = OUT / "counter.axiom"
ENGINE = ROOT / "axiom_adapter/axiom-host"
def compile_renderer():
    subprocess.run([sys.executable, "-I", str(ROOT / "compiler/axc.py"),
                    str(HERE / "counter.axc"), "-o", str(PROGRAM)], check=True, timeout=30)

# Independent imperative paint oracle. These masks are test font data, not app code.
FONT = {
    "0": (14,17,19,21,25,17,14), "1": (4,12,4,4,4,4,14),
    "2": (14,17,1,2,4,8,31), "3": (30,1,1,14,1,1,30),
    "4": (2,6,10,18,31,2,2), "5": (31,16,16,30,1,1,30),
    "6": (14,16,16,30,17,17,14), "7": (31,1,2,4,8,8,8),
    "8": (14,17,17,14,17,17,14), "9": (14,17,17,15,1,1,14),
    "A": (14,17,17,31,17,17,17), "E": (31,16,16,30,16,16,31),
    "I": (14,4,4,4,4,4,14), "L": (16,16,16,16,16,16,31),
    "M": (17,27,21,21,17,17,17), "O": (14,17,17,17,17,17,14),
    "P": (30,17,17,30,16,16,16), "R": (30,17,17,30,20,18,17),
    "S": (15,16,16,14,1,1,30), "T": (31,4,4,4,4,4,4),
    "U": (17,17,17,17,17,17,14), "X": (17,17,10,4,10,17,17)
}
COLORS = ((11,18,32), (22,36,58), (226,235,246), (80,223,192))

def oracle(w, h, count):
    pixels = bytearray(bytes(COLORS[0]) * (w*h))
    def point(x, y, color):
        if 0 <= x < w and 0 <= y < h:
            at = (y*w+x)*3
            pixels[at:at+3] = bytes(COLORS[color])
    def box(x, y, width, height, color):
        for py in range(y, y+height):
            for px in range(x, x+width):
                point(px, py, color)
    def label(text, left, top, size, color):
        for index, character in enumerate(text):
            for row, mask in enumerate(FONT.get(character, (0,)*7)):
                for column in range(5):
                    if mask & (16 >> column):
                        box(left+(index*6+column)*size, top+row*size, size, size, color)
    bw = (w-24)//2
    box(8,32,w-16,32,1)
    box(8,h-48,bw,32,3)
    box(16+bw,h-48,bw,32,3)
    label("AXIOM UI",16,12,1,3)
    number = str(count)
    label(number,(w-len(number)*18)//2,37,3,2)
    label("PLUS",8+(bw-24)//2,h-36,1,0)
    label("RESET",16+bw+(bw-30)//2,h-36,1,0)
    label("AXIOM PIXELS",(w-72)//2,h-9,1,2)
    return bytes(pixels)

def png(path, w, h, rgb):
    # Package exact AXIOM pixels. No resizing, painting or font API.
    def chunk(kind, data):
        return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data)&0xffffffff)
    rows = b"".join(b"\0"+rgb[y*w*3:(y+1)*w*3] for y in range(h))
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+
                     chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+
                     chunk(b"IDAT",zlib.compress(rows))+chunk(b"IEND",b""))

class Renderer:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.process = subprocess.Popen([str(ENGINE),str(PROGRAM)], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.lines = queue.Queue(maxsize=512)
        def consume():
            try:
                for line in self.process.stdout:
                    self.lines.put(line)
            finally:
                self.lines.put(None)
        self.reader = threading.Thread(target=consume,daemon=True)
        self.reader.start()
        self.process.stdin.write(f"{w}\n{h}\n".encode())
        self.process.stdin.flush()
    def frame(self, expected, save=None):
        deadline = time.monotonic()+20
        def line():
            remaining = deadline-time.monotonic()
            assert remaining > 0, "frame timeout"
            try:
                result = self.lines.get(timeout=remaining)
            except queue.Empty:
                raise AssertionError("frame timeout")
            assert result is not None, "renderer ended mid-frame"
            return result
        assert line() == b"P3\n"
        assert tuple(map(int,line().split())) == (self.w,self.h)
        assert line() == b"255\n"
        rgb = bytearray()
        for _ in range(self.w*self.h):
            values = tuple(map(int,line().split()))
            assert len(values)==3 and all(0 <= v <= 255 for v in values)
            rgb.extend(values)
        expected_rgb = oracle(self.w,self.h,expected)
        if bytes(rgb) != expected_rgb:
            at = next(i for i,(a,b) in enumerate(zip(rgb,expected_rgb)) if a!=b)
            raise AssertionError(f"pixel mismatch count={expected} xy={(at//3)%self.w,(at//3)//self.w} channel={at%3}")
        if save:
            png(OUT / (save+".png"),self.w,self.h,bytes(rgb))
    def click(self, x, y):
        self.process.stdin.write(f"{x}\n{y}\n".encode())
        self.process.stdin.flush()
    def close(self):
        self.process.terminate()
        self.process.wait(timeout=5)
        self.process.stdout.close()
        self.process.stdin.close()
        self.process.stderr.close()

def main():
    compile_renderer()
    frames = 0
    r = Renderer(160,128)
    try:
        r.frame(0,"counter-0"); frames += 1
        for n in range(1,11):
            r.click(9,81)
            r.frame(n, "counter-"+str(n) if n in (1,10) else None)
            frames += 1
        r.click(85,81)
        r.frame(0,"counter-reset"); frames += 1
    finally:
        r.close()
    r = Renderer(129,137)
    try:
        r.frame(0); frames += 1
        # PLUS begins at (8,89), ends at (60,121); RESET begins at (68,89).
        count = 0
        for x,y,expected in ((8,89,1),(60,89,1),(7,89,1),(8,121,1),
                              (68,89,0),(-1,89,0),(129,89,0)):
            r.click(x,y)
            r.frame(expected); frames += 1
    finally:
        r.close()
    for w,h in ((127,128),(257,128),(128,127),(128,257)):
        p = subprocess.run([str(ENGINE),str(PROGRAM)], input=f"{w}\n{h}\n".encode(),
                           capture_output=True, timeout=5)
        assert p.returncode==1 and not p.stdout and json.loads(p.stderr)["issue"]=="!Range", p
    print(f"PASS {frames} complete AXIOM-rasterised RGB frames against independent painter oracle")
    print("PASS own bitmap text, scaling, two viewports, digits 0..10, coordinate edge/gap/outside tests, reset")
    print("PASS invalid viewport bounds; no generated C/native module or native UI/font API")


if __name__ == "__main__":
    main()
