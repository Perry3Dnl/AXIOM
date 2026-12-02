"""Headless hosted tests: real AXIOM bytecode, bounded patches, independent UI-state/pixel oracle."""
from pathlib import Path
import queue, subprocess, threading
ROOT=Path(__file__).resolve().parents[2]
p=subprocess.Popen([str(ROOT/"axiom_adapter/axiom-host"),str(ROOT/"ui/platforms/android/app/src/main/assets/lab.axiom")],
    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0)
q=queue.Queue(maxsize=32)
def reader():
    try:
        while True:
            header=p.stdout.readline()
            if not header: q.put(None); return
            assert header.strip().isdigit() and 0<int(header)<=65536
            n=int(header); data=bytearray()
            while len(data)<n:
                chunk=p.stdout.read(n-len(data)); assert chunk; data.extend(chunk)
            q.put(bytes(data))
    except BaseException as e: q.put(e)
threading.Thread(target=reader,daemon=True).start()
front=bytearray(160*128*3)
palette=((11,18,32),(22,36,58),(226,235,246),(80,223,192))
def colour(x,y):
    i=(y*160+x)*3
    return tuple(front[i:i+3])
def frame(tick,load,checked,initial=False):
    pixels=0
    while True:
        chunk=q.get(timeout=30)
        assert isinstance(chunk,bytes),chunk
        if chunk==b"AXDONE\n": break
        fields=chunk.split()
        assert fields[0]==b"AXP1"
        w,h,x,y,pw,ph=map(int,fields[1:7])
        assert (w,h)==(160,128) and 0<=x<x+pw<=w and 0<=y<y+ph<=h
        rgb=bytes(map(int,fields[7:])); assert len(rgb)==pw*ph*3
        for row in range(ph):
            at=((y+row)*w+x)*3
            front[at:at+pw*3]=rgb[row*pw*3:(row+1)*pw*3]
        pixels+=pw*ph
    assert pixels<=20480
    if initial: assert pixels==20480
    # Compare every pixel of the moving-shape panel, independently from AXIOM's renderer.
    rects=[(8+(tick*3+i*17)%136,36+(tick+i*7)%24) for i in range(load)]
    for y in range(34,68):
        for x in range(8,152):
            lit=any(sx<=x<sx+8 and sy<=y<sy+8 for sx,sy in rects)
            assert colour(x,y)==palette[(2 if checked else 3) if lit else 1],(tick,load,x,y)
    assert colour(14,108)==palette[3 if checked else 1]
try:
    p.stdin.write(b"160\n128\n"); frame(0,1,0,True)
    cases=[(-1,-1,0,1,0),(9,81,1,1,0),(-1,-1,2,1,0),
           (109,81,3,2,0),(109,81,4,4,0),(109,81,5,8,0),
           (109,81,6,16,0),(109,81,7,16,0),(9,101,8,16,1),
           (9,81,8,16,1),(-1,-1,8,16,1),(59,81,8,8,1),
           (76,97,8,8,1),(9,101,8,8,0)]
    for x,y,tick,load,checked in cases:
        p.stdin.write(f"{x}\n{y}\n7\n123\n".encode())
        frame(tick,load,checked)
    print("PASS UI lab: full initial surface, animation/freeze, checkbox, gaps, load 1..16/cap and exact scene RGB")
finally:
    p.terminate(); p.wait(timeout=5)
