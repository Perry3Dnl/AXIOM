"""Compose the shared AXIOM raster kernel with the display transport on CI."""
from pathlib import Path
import subprocess
import sys
ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "ui/platforms/android/app/src"
OUT = APP / "main/assets"
TEST = APP / "androidTest/assets"
for directory in (OUT,TEST):
    directory.mkdir(parents=True,exist_ok=True)
kernel = (ROOT / "ui/renderer/counter.axc").read_text()
assert kernel.count("\nrow(") == 1
source = kernel.split("\nrow(",1)[0] + "\n" + (ROOT / "ui/renderer/display_tail.axc").read_text()
assert source.count("true -> n+1") == 1
for name,text,target in (("pixels",source,OUT),("pixels-seven",source.replace("true -> n+1","true -> n+7"),TEST)):
    path = TEST / (name+".axc")
    path.write_text(text,encoding="utf-8")
    subprocess.run([sys.executable,"-I",str(ROOT / "compiler/axc.py"),str(path),
                    "-o",str(target / (name+".axiom"))],check=True,timeout=30)
