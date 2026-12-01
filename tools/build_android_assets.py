"""Compile portable bytecode on the GitHub build runner, never on the phone."""
from pathlib import Path
import subprocess
import sys
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "android/app/src/main/assets/programs"
OUT.mkdir(parents=True, exist_ok=True)
for name in ("hello", "semantics", "input", "failure"):
    subprocess.run([sys.executable, "-I", str(ROOT / "compiler/axc.py"),
                    str(ROOT / f"runtime/examples/{name}.axc"), "-o", str(OUT / f"{name}.axiom")],
                   check=True, timeout=30)
# Acceptance fixtures are test assets; they do not ship in the app.
TEST = ROOT / "android/app/src/androidTest/assets/programs"
TEST.mkdir(parents=True, exist_ok=True)
long_source = TEST / "long.axc"
long_source.write_text('main = >Out enc(Dec, until(s -> false,s -> s+1,0,1000000000)) ++ "\\n"\n', encoding="utf-8")
subprocess.run([sys.executable, "-I", str(ROOT / "compiler/axc.py"), str(long_source),
                "-o", str(TEST / "long.axiom")], check=True, timeout=30)
(TEST / "invalid.axiom").write_bytes(b"nope")
