"""Run an unpacked, runtime-only distribution with no compiler/tool directory on PATH.
Python orchestrates this CI test; the engine's subprocess environment cannot find
Python, make or C compiler commands. No optional native module is supplied.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import zipfile

EXPECTED = (str(123456789012345678901234567890*10+7) +
            "\n1/2\n55\n50\n6\n3\ncaught\nbudget\n").encode()

def require(ok, detail):
    if not ok:
        raise AssertionError(detail)

def unpack(archive, destination):
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for entry in z.infolist():
                parts = Path(entry.filename).parts
                require(not Path(entry.filename).is_absolute() and ".." not in parts, entry.filename)
            z.extractall(destination)
    else:
        with tarfile.open(archive, "r:gz") as t:
            t.extractall(destination, filter="data")
    roots = list(destination.iterdir())
    require(len(roots) == 1 and roots[0].is_dir(), roots)
    root = roots[0]
    sums = json.loads((root / "SHA256SUMS.json").read_text(encoding="utf-8"))
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    require(actual == set(sums) | {"SHA256SUMS.json"}, actual)
    for relative, expected in sums.items():
        path = root / relative
        require(hashlib.sha256(path.read_bytes()).hexdigest() == expected, relative)
    require(not any(p.suffix in (".c", ".h", ".py", ".so", ".dll", ".axc") for p in root.rglob("*")), actual)
    return root

def run_bundle(archive):
    with tempfile.TemporaryDirectory(prefix="axiom-runtime-only-") as tmp:
        base = Path(tmp)
        stage = base / "unpacked"
        stage.mkdir()
        root = unpack(archive, stage)
        metadata = json.loads((root / "runtime.json").read_text(encoding="utf-8"))
        host = (root / metadata["engine"]).resolve()
        empty = base / "empty-tools"
        empty.mkdir()
        # Keep standard OS settings such as SystemRoot so system DLLs can load.
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("AXIOM_", "PYTHON")) and k not in
               ("CC", "CXX", "CL", "_CL_", "CFLAGS", "CXXFLAGS", "LD_LIBRARY_PATH", "LD_PRELOAD")}
        env["PATH"] = str(empty)
        for command in ("cc", "gcc", "clang", "cl", "python", "python3", "make"):
            require(shutil.which(command, path=env["PATH"]) is None, command)
        def run(*args, stdin=b""):
            return subprocess.run([str(host), *map(str, args)], cwd=root, env=env,
                                  input=stdin, capture_output=True, timeout=15)
        description = run("--describe")
        require(description.returncode == 0 and not description.stderr, description)
        require(2 in json.loads(description.stdout)["formats"], description.stdout)
        hello = run("programs/hello.axiom")
        require(hello.returncode == 0 and hello.stdout == b"Hello from AXIOM.\n" and not hello.stderr, hello)
        result = run("programs/semantics.axiom")
        require(result.returncode == 0 and result.stdout == EXPECTED and not result.stderr, result)
        result = run("programs/input.axiom", stdin="hé測試\n".encode())
        require(result.returncode == 0 and result.stdout == "echo:hé測試\n".encode() and not result.stderr, result)
        result = run("programs/failure.axiom")
        require(result.returncode == 1 and not result.stdout
                and json.loads(result.stderr)["issue"] == "!Expected", result)
        recorded = run("--record", "hello.axtrace", "programs/hello.axiom")
        replayed = run("--replay", "hello.axtrace", "programs/hello.axiom")
        require(recorded.returncode == replayed.returncode == 0
                and recorded.stdout == replayed.stdout == hello.stdout
                and not recorded.stderr and not replayed.stderr, (recorded, replayed))
        require(not any(p.suffix in (".c", ".so", ".dll", ".py") for p in root.rglob("*")),
                "runtime generated or loaded a source/native artifact")
        print("PASS runtime-only package: description, exact big/rational arithmetic, sequences, "
              "records/closure, bitwise, scatter, failures, budgets, Unicode input, record/replay")
        print("PASS no compiler/Python tool directory on child PATH; no native module supplied")

def compare(archives):
    with tempfile.TemporaryDirectory(prefix="axiom-bytecode-portability-") as tmp:
        programs = []
        for i, archive in enumerate(archives):
            destination = Path(tmp) / str(i)
            destination.mkdir()
            root = unpack(archive, destination)
            programs.append({p.name: p.read_bytes() for p in (root / "programs").glob("*.axiom")})
        require(programs and programs[0], "no bytecode programs")
        require(all(p == programs[0] for p in programs[1:]), "OS builds produced different bytecode")
        print(f"PASS {len(programs[0])} byte-identical AXIOM programs across {len(programs)} OS packages")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--archive", type=Path)
    group.add_argument("--compare", type=Path, nargs="+")
    args = parser.parse_args()
    if args.archive:
        run_bundle(args.archive)
    else:
        compare(args.compare)

if __name__ == "__main__":
    main()
