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

# UI lab uses the same AXIOM raster helpers; device timing is input, never host UI drawing.
lab_kernel = kernel.split("\nrow(",1)[0].replace(
    "    'X' ->", """    'B' -> [30,17,17,30,17,17,30] |
    'C' -> [14,17,16,16,16,17,14] |
    'F' -> [31,16,16,30,16,16,16] |
    'H' -> [17,17,17,31,17,17,17] |
    'N' -> [17,25,25,21,19,19,17] |
    'K' -> [17,18,20,24,20,18,17] |
    '+' -> [0,4,4,31,4,4,0] |
    '-' -> [0,0,0,31,0,0,0] |
    'X' ->""")
lab_source = lab_kernel + "\n" + (ROOT / "ui/renderer/lab.axc").read_text()
lab_path = TEST / "lab.axc"
lab_path.write_text(lab_source,encoding="utf-8")
subprocess.run([sys.executable,"-I",str(ROOT / "compiler/axc.py"),str(lab_path),
                "-o",str(OUT / "lab.axiom")],check=True,timeout=30)
