"""Bounded smoke coverage of unchanged benchmark sources.
Unsupported programs are explicitly reported, never timed through a fallback.
"""
import json, os, platform, shutil, subprocess, sys, tempfile
from pathlib import Path
import direct
import bytecode_native
from collection_source import CollectionNative
ROOT=Path(__file__).resolve().parents[3]
CASES=(
 ("segmented-sieve","solver.axc","carry(10,3,20)",22,True),
 ("segmented-sieve","solver.axc","carry(22,3,20)",22,True),
 ("segmented-sieve","solver.axc","segbytes(100,16)",25,False),
 ("segmented-sieve","solver.axc","segbits(100,1)",25,False),
 ("nqueens","nqueens.axc","nqtasks(8)",64,True),
 ("nqueens","nqueens.axc","nqmirror(8)",92,True),
 ("nqueens","nqueens.axc","nqsym(8)",92,False),
)
def main():
    # Off ARM64, qemu-aarch64 (user mode) runs the same images: a local check before using CI.
    qemu=None if platform.machine().lower() in ("aarch64","arm64") else shutil.which("qemu-aarch64")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);exe=root/"program";empty=root/"empty";empty.mkdir()
        for bench,file,expr,expected,required in CASES:
            source=(ROOT/"benchmarks"/bench/file).read_text()+f"\nmain = >Out enc(Dec, {expr})\n"
            path="source"
            try: image=CollectionNative(source).build().image
            except direct.CompileError as first:
                # the bytecode path: axc's bytecode and the shared facts (compiler/axfacts.py)
                (root/"p.axc").write_text(source)
                subprocess.run([sys.executable,str(ROOT/"compiler"/"axc.py"),str(root/"p.axc"),"-o",str(root/"p.axiom")],check=True,capture_output=True)
                path="bytecode"
                try: image=bytecode_native.compile_program((root/"p.axiom").read_bytes())
                except direct.CompileError as e:
                    print(json.dumps({"benchmark":bench,"expression":expr,"status":"unsupported","reason":f"source: {first}; bytecode: {e}"}),flush=True)
                    if required:raise
                    continue
            exe.write_bytes(image);exe.chmod(0o755)
            p=subprocess.run([x for x in (qemu,str(exe)) if x],capture_output=True,timeout=5,env=dict(os.environ,PATH=str(empty)))
            assert p.returncode==0 and p.stdout.strip()==str(expected).encode(),(expr,p.returncode,p.stdout,p.stderr,expected)
            print(json.dumps({"benchmark":bench,"expression":expr,"status":"pass","path":path,"result":expected}),flush=True)
if __name__=="__main__":main()
