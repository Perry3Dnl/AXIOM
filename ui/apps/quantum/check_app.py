"""Runs the AXIOM Quantum app's ARM64 code in Unicorn: every preset, shots, proof, bench, step and
circuit editing, checking the exact results the screen shows. Saves screenshots to OUT_DIR.
python3 ui/apps/quantum/check_app.py OUT_DIR"""
import sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'core/quantum'))
import harness

SRC = (ROOT / 'core/quantum/engine.axc').read_text() + '\n' + (ROOT / 'ui/apps/quantum/quantum.axc').read_text()
REG = 512

def exact(m, x): return [m.call('q_exact', REG, x, k) for k in range(4)]

def main(out):
    out.mkdir(parents=True, exist_ok=True)
    # openat fails (no app files in Unicorn), so the app starts from its first preset
    m = harness.Machine(SRC, 180, 320, 18432, extra_syscalls={56: -2, 34: 0, 57: 0})
    m.call('ui_init'); m.call('ui_frame')
    # The accelerometer with negative readings on every axis (the first phone build crashed on
    # this: it divided a negative number), then a shake, which takes 1000 shots.
    import struct
    acc = m.state + 1536 + 80 * 1
    def accel(x, y, z, n):
        m.uc.mem_write(acc, struct.pack('<q', 1)); m.uc.mem_write(acc + 24, struct.pack('<q', n))
        m.uc.mem_write(acc + 32, struct.pack('<qqq', x, y, z))
    accel(-700000, -9500000, -1300000, 5); m.call('ui_frame'); assert m.load(4) == 0
    m.clock += 5 * 10**9; accel(-31000000, -9500000, -1300000, 6); m.call('ui_frame'); assert m.load(4) == 1000, m.load(4)
    accel(0, 0, 0, 0); m.uc.mem_write(acc, struct.pack('<q', 0))
    for x, y in ((-5, 237), (0, 237), (1, 237), (500, 900), (90, -40), (179, 319)): m.call('ui_touch', x, y)   # margins and edges
    tap = lambda x, y: (m.call('ui_touch', x, y), m.call('ui_frame'))
    seen = {}
    for p in range(1, 10):
        tap(20, 237)                                   # NEXT: presets 4, 5, ..., 9, 1, 2, 3
        name = m.load(1); seen[name] = True
        m.png(out / ('preset-%d.png' % name))
        n = m.load(REG + 6)
        sel = m.load(3)
        print('preset', name, 'ops', n, 'selected', sel, 'exact', exact(m, sel))
        if name == 1: assert exact(m, 0) == [1, 0, 2, 1] and exact(m, 3) == [1, 0, 2, 1]
        if name == 2: assert exact(m, 0) == [1, 0, 2, 1] and exact(m, 15) == [1, 0, 2, 1]
        if name == 3: assert exact(m, 3) == [1, 0, 1, 1]
        if name == 4: assert exact(m, 7) == [121, 0, 128, 1]
        if name == 5: assert exact(m, 13) == [1, 0, 1, 1]
        if name == 7: assert all(exact(m, x) == [1, 0, 8, 1] for x in range(8))
        if name == 8: assert exact(m, 0) == [2, 1, 4, 1] and exact(m, 1) == [2, -1, 4, 1]
        if name == 6:   # teleportation: qubit 2 holds (|0> + w|1>)/sqrt2 whatever was measured
            mm = m.load(REG + 8) + 2 * m.load(REG + 9)
            assert exact(m, mm) == [1, 0, 2, 1] and exact(m, mm + 4) == [1, 0, 2, 1], (mm,)
    assert sorted(seen) == list(range(1, 10))
    # Grover 3Q again, then shots, proof and bench
    while m.load(1) != 4: tap(20, 237)
    tap(90, 237); counts = [m.load(32 + x) for x in range(16)]
    print('shots', counts); assert sum(counts) == 1000 and counts[7] > 900
    tap(126, 237)
    t = time.time(); frames = 0
    while m.load(6) == 1: m.call('ui_frame'); frames += 1
    print('proof', m.load(6), m.load(5), 'exact' if m.load(7) == 1 else 'DRIFT', frames, 'frames', round(time.time() - t, 1), 's')
    assert m.load(6) == 4 and m.load(5) == 1000 and m.load(7) == 1
    m.png(out / 'proof.png')
    # long numbers (a slow phone, huge counts) never draw past the frame's edge
    m.store(8, 98765432100); m.store(5, 123456789012); m.call('ui_frame')
    m.store(5, 1000); m.store(8, 4321000); m.call('ui_frame'); m.png(out / 'proof-ms.png')
    tap(160, 237); print('bench gates', m.load(10), 'us/gate (unicorn clock)', m.load(9)); assert m.load(10) == 58
    m.png(out / 'bench.png')
    # teleport has measurements: the proof says it has no inverse
    while m.load(1) != 6: tap(20, 237)
    tap(126, 237); assert m.load(6) == 2
    # STEP walks the columns: after one step only column 0 runs
    while m.load(1) != 1: tap(20, 237)
    tap(55, 237); assert m.load(2) == 0 and m.load(REG + 6) == 0
    tap(55, 237); assert m.load(2) == 1 and exact(m, 0) == [1, 0, 2, 1] and exact(m, 1) == [1, 0, 2, 1]
    tap(55, 237); tap(55, 237); m.png(out / 'step.png'); assert m.load(2) == -1
    # editing: pick T, put it on qubit 1 column 3, then H around it: P = (2 +- sqrt2)/4
    tap(165, 99)                                       # T tool
    assert m.load(0) == 7
    tap(10 + 3 * 12 + 6, 24 + 16 + 8)
    tap(20, 99); tap(10 + 2 * 12 + 6, 48); tap(10 + 4 * 12 + 6, 48)
    assert m.load(1) == 9                              # an edited circuit is "yours"
    assert exact(m, 0) == [1, 1, 4, 1] or exact(m, 0)[2] in (4, 8), exact(m, 0)
    tap(10 + 2 * 12 + 6, 48); assert m.load(64 + 14 + 2) == 0   # tap again removes it
    tap(2 + 11 * 5 + 3, 160); assert m.load(3) == 5
    m.png(out / 'edited.png')
    print('ok')

if __name__ == '__main__':
    main(Path(sys.argv[1] if len(sys.argv) > 1 else 'quantum-unicorn'))
