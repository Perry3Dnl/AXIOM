"""Build the Android UI demo bytecode on CI; no C translation of AXIOM programs."""
from pathlib import Path
import subprocess
import sys
ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "ui/examples/counter.axc"
OUT = ROOT / "ui/platforms/android/app/src/main/assets"
TEST = ROOT / "ui/platforms/android/app/src/androidTest/assets"
for directory in (OUT, TEST):
    directory.mkdir(parents=True, exist_ok=True)
def compile(source, target):
    subprocess.run([sys.executable, "-I", str(ROOT / "compiler/axc.py"),
                    str(source), "-o", str(target)], check=True, timeout=30)
compile(SRC, OUT / "counter.axiom")
# A second program proves that the adapter does not implement the counter arithmetic.
variant = TEST / "seven.axc"
source = SRC.read_text(encoding="utf-8")
assert source.count("s.n+1") == 1
variant.write_text(source.replace("s.n+1", "s.n+7"), encoding="utf-8")
compile(variant, TEST / "seven.axiom")
