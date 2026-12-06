"""Runs the AXIOM GPU test app's ARM64 code in Unicorn (no Vulkan there: every run is the CPU's) and
checks that both loops agree with Python at every size. Saves screenshots to OUT_DIR.
python3 ui/apps/gpu/check_app.py OUT_DIR"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import unicorn_run as harness
import direct

def h(x):
    a, b = x % 32768, x // 32768
    v = a
    for r in range(16):
        v = ((v * 31421 + (b if r % 2 == 0 else a)) % 32768) ^ (v // 64)
    return v

def expected(n):
    s = 0
    for x in range(n): s ^= h(x)
    return s

def main(out):
    out.mkdir(parents=True, exist_ok=True)
    # openat fails (no app files in Unicorn): no record of an earlier start, and steps are not kept
    m = harness.Machine((ROOT / 'ui/apps/gpu/gpu.axc').read_text(), 180, 320, 64, extra_syscalls={56: -2, 34: 0, 57: 0})
    opened = []
    dl = 0x5000000 + 4 * direct.IMPORTS.index('dlopen')
    m.fake[dl] = lambda name, *_: opened.append(m.text(name))
    m.call('ui_init'); assert m.load(0) == 0 and m.load(1) == 1 and m.load(10) == 0
    sizes = [1000, 10000, 100000, 1000000]
    for i, n in enumerate(sizes):
        m.store(0, i); m.store(1, 1)
        m.call('ui_frame'); assert m.load(1) == 2
        m.png(out / ('running-%d.png' % n))
        m.call('ui_frame', limit=20_000_000_000); assert m.load(1) == 0, m.load(1)
        assert not m.fault, m.logs
        want = expected(n)
        print(n, 'engine', m.load(5), 'cpu-only', m.load(6), 'python', want, 'gpu', m.load(7), 'status', m.get(31), m.get(30))
        assert m.load(5) == want and m.load(6) == want and m.load(7) == 0
        if n < 2000: assert (m.get(31), opened) == (0, []), 'a run the CPU keeps never starts the GPU'
        m.png(out / ('result-%d.png' % n))
    assert (m.get(30), m.get(31)) == (0, 2)              # no Vulkan here: the GPU did not start
    assert m.get(29) == 1                                 # ... at its first step (dlopen)
    assert opened == ['libvulkan.so'], opened             # asked once: a failed start is remembered
    m.call('ui_touch', 90, 160); assert m.load(0) == 4 and m.load(1) == 1
    print('ok')

if __name__ == '__main__':
    main(Path(sys.argv[1] if len(sys.argv) > 1 else 'gpu-unicorn'))
