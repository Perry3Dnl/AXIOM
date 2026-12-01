"""Build-time packaging only. Does not ship Python, a C compiler or native libraries."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = ("hello", "semantics", "input", "failure")

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--target", required=True, choices=("linux-x86_64", "windows-x86_64"))
    args = parser.parse_args()
    require_windows = args.target.startswith("windows")
    if (platform.system() == "Windows") != require_windows or platform.machine().lower() not in ("amd64", "x86_64"):
        raise RuntimeError("The host binary and requested package must match this build platform")
    host = args.host.resolve()
    if not host.is_file():
        raise FileNotFoundError(host)
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    name = "axiom-" + args.target
    bundle = output / name
    bundle.mkdir()  # Never reuse stale binaries/programs from an earlier build.
    programs = bundle / "programs"
    programs.mkdir()
    engine_name = "axiom.exe" if require_windows else "axiom"
    shutil.copy2(host, bundle / engine_name)
    (bundle / engine_name).chmod(0o755)
    for program in PROGRAMS:
        subprocess.run([sys.executable, "-I", str(ROOT / "compiler/axc.py"),
                        str(ROOT / f"runtime/examples/{program}.axc"),
                        "-o", str(programs / (program + ".axiom"))],
                       check=True, timeout=30)
    # This stage uses the AXIOM bytecode compiler only, never axnative or C generation.
    description = subprocess.run([str(bundle / engine_name), "--describe"],
                                 capture_output=True, check=True, text=True, timeout=10)
    build = dict(target=args.target, engine=engine_name,
                 build_commit=os.environ.get("GITHUB_SHA", "unrecorded"),
                 host=json.loads(description.stdout),
                 system=platform.platform(), libc=platform.libc_ver(),
                 execution="AXIOM bytecode interpreter; no generated C/native module")
    (bundle / "runtime.json").write_text(json.dumps(build, indent=2) + "\n", encoding="utf-8")
    command = ".\\axiom.exe" if require_windows else "./axiom"
    readme = f"""AXIOM interpreter runtime: {args.target}

Run a precompiled AXIOM program:
  {command} programs/hello.axiom
  {command} programs/semantics.axiom

Run programs/input.axiom to read one line from standard input.
programs/failure.axiom deliberately exits with !Expected (exit status 1).

Requires the matching OS/CPU and its standard system libraries. Linux packages
target the hosted build's libc (see runtime.json); this is not a universal static
Linux executable. The Windows build uses the static MSVC C runtime.

No C compiler, Python, source checkout or generated native module is needed to RUN
these programs. AXIOM programs are interpreted bytecode, not standalone machine-code
executables. Optional --native is not used by this bundle.

Writing human-readable .axc source is a separate authoring step: compiler/axc.py
checks it and produces .axiom bytecode before deployment. That compiler requires
Python on the author's/build machine; it does not translate the program into C.
AI systems may also produce the documented bytecode format directly.

Inspect host capabilities:
  {command} --describe
Record and replay:
  {command} --record hello.axtrace programs/hello.axiom
  {command} --replay hello.axtrace programs/hello.axiom

SHA256SUMS.json records package integrity, not a publisher signature.
Hosted evidence and source: https://github.com/Perry3Dnl/AXIOM
The project currently tests execution on GitHub-hosted runners, not the owner's PC.
"""
    (bundle / "README.txt").write_text(readme, encoding="utf-8")
    sums = {p.relative_to(bundle).as_posix(): sha(p)
            for p in sorted(bundle.rglob("*")) if p.is_file()}
    (bundle / "SHA256SUMS.json").write_text(json.dumps(sums, indent=2) + "\n", encoding="utf-8")
    if require_windows:
        archive = output / (name + ".zip")
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for path in sorted(bundle.rglob("*")):
                if path.is_file():
                    z.write(path, path.relative_to(output).as_posix())
    else:
        archive = output / (name + ".tar.gz")
        with tarfile.open(archive, "w:gz") as t:
            t.add(bundle, arcname=name)
    print(archive, flush=True)

if __name__ == "__main__":
    main()
