"""Exercise the actual AXIOM bytecode through an interactive hosted console engine."""
import json
from pathlib import Path
import selectors
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ui"))
from protocol import Session

TOKEN = "0123456789abcdef0123456789abcdef"
program = ROOT / "ui/platforms/android/app/src/main/assets/counter.axiom"
engine = ROOT / "axiom_adapter/axiom-host"
process = subprocess.Popen([str(engine), str(program)], stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
selector = selectors.DefaultSelector()
selector.register(process.stdout, selectors.EVENT_READ)

def read_exact(n):
    out = bytearray()
    end = time.monotonic() + 10
    while len(out) < n:
        remaining = end-time.monotonic()
        if remaining <= 0 or not selector.select(remaining):
            raise AssertionError("AXIOM response timeout")
        data = process.stdout.read(n-len(out))
        if not data:
            raise AssertionError("AXIOM ended before completing a frame")
        out.extend(data)
    return bytes(out)

def screen():
    header = bytearray()
    while True:
        b = read_exact(1)
        if b == b"\n":
            break
        header.extend(b)
        assert len(header) <= 5 and b in b"0123456789"
    size = int(header)
    assert 0 < size <= 65536
    return read_exact(size)

try:
    session = Session(TOKEN, granted=True)
    process.stdin.write((TOKEN+"\n").encode())
    revision = 1
    def check(expected):
        obj = session.present(screen())
        assert obj["revision"] == revision
        children = obj["root"]["children"]
        assert next(n["text"] for n in children if n["id"] == "count") == str(expected), obj
        assert {n["id"] for n in children if n["kind"] == "button"} == {"increment","reset"}
    check(0)
    for seq, (target, expected) in enumerate((("increment",1),("increment",2),("reset",0),("increment",1)), 1):
        event = dict(version=1, session=TOKEN, revision=revision, seq=seq, target=target, kind="activate")
        accepted = session.event(json.dumps(event).encode())
        process.stdin.write((accepted["target"]+"\n").encode())
        revision += 1
        check(expected)
    assert process.poll() is None, "engine must stay alive waiting for the next event"
    print("PASS actual AXIOM counter: live snapshots, increments, reset, revisions and blocking input")
finally:
    process.terminate()
    process.communicate(timeout=5)
    selector.close()
