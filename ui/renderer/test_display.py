"""Hosted checks for AXIOM dirty patches and raw coordinate delivery."""
from pathlib import Path
import queue
import subprocess
import sys
import threading
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT / "ui/renderer"))
from test_raster import oracle, png

ASSETS=ROOT / "ui/platforms/android/app/src"
TEST=ASSETS / "androidTest/assets"
for n in (0,1,7,10):
    png(TEST / f"expected-{n}.png",160,128,oracle(160,128,n))
p=subprocess.Popen([str(ROOT / "axiom_adapter/axiom-host"),str(ASSETS / "main/assets/pixels.axiom")],
                   stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0)
q=queue.Queue(maxsize=32)
def reader():
    try:
        while True:
            header=p.stdout.readline()
            if not header:
                q.put(None); return
            assert header.strip().isdigit() and 0<int(header)<=65536
            n=int(header); data=bytearray()
            while len(data)<n:
                chunk=p.stdout.read(n-len(data))
                assert chunk
                data.extend(chunk)
            q.put(bytes(data))
    except BaseException as e:
        q.put(e)
threading.Thread(target=reader,daemon=True).start()
front=bytearray(160*128*3)
def frame(n, expected_pixels):
    changed=0
    while True:
        chunk=q.get(timeout=15)
        assert isinstance(chunk,bytes), chunk
        if chunk==b"AXDONE\n":
            break
        fields=chunk.split()
        assert fields[0]==b"AXP1"
        w,h,x,y,pw,ph=map(int,fields[1:7])
        assert (w,h)==(160,128) and 0<=x<x+pw<=w and 0<=y<y+ph<=h
        rgb=bytes(map(int,fields[7:]))
        assert len(rgb)==pw*ph*3
        for row in range(ph):
            start=((y+row)*w+x)*3
            front[start:start+pw*3]=rgb[row*pw*3:(row+1)*pw*3]
        changed+=pw*ph
    assert bytes(front)==oracle(160,128,n), f"frame {n}"
    assert changed==expected_pixels,(changed,expected_pixels)
try:
    p.stdin.write(b"160\n128\n")
    frame(0,20480)
    for x,y,n,pixels in ((9,81,1,1728),(76,81,1,0),(85,81,0,1728),(-1,81,0,0)):
        p.stdin.write(f"{x}\n{y}\n".encode())
        frame(n,pixels)
    print("PASS AXIOM display transport: full initial surface, 72x24 dirty updates, zero-pixel misses and exact RGB")
finally:
    p.terminate()
    p.wait(timeout=5)
