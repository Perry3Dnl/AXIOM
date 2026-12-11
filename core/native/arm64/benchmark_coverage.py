"""Bounded smoke coverage of unchanged benchmark sources.
Unsupported programs are explicitly reported, never timed through a fallback.
"""
import json, os, platform, shutil, subprocess, sys, tempfile
from pathlib import Path
import direct
import bytecode_native
import lowering
from types import SimpleNamespace
from collection_source import CollectionNative
ROOT=Path(__file__).resolve().parents[3]
CASES=(
 ("segmented-sieve","solver.axc","carry(10,3,20)",22,True),
 ("segmented-sieve","solver.axc","carry(22,3,20)",22,True),
 ("segmented-sieve","solver.axc","segbytes(100,16)",25,False),
 ("segmented-sieve","solver.axc","segbits(100,1)",25,False),
 ("nqueens","nqueens.axc","nqtasks(8)",64,True),
 ("nqueens","nqueens.axc","nqmirror(8)",92,True),
 ("nqueens","nqueens.axc","nqsym(8)",92,True),
)
def check_dying_operands():
    # Force all nine caller-saved homes to be occupied by other live inputs.
    # Keep eight inputs live after the operation, and one operand dead. The
    # result must reuse that operand or unnecessarily consume a saved register.
    for op in ('IDIV', 'MOD', 'SHL', 'SHR'):
        for operand in (0, 1):
            args = [0, 1] if operand == 0 else [1, 0]
            code = [lowering.Ins(op, [9, *args]),
                    lowering.Ins('RET', [[9, *range(1, 9)]])]
            low = SimpleNamespace(code=code, param_regs=list(range(9)))
            homes = lowering.allocate(low, {i:[i] for i in range(10)}, [], list(range(9)))
            assert homes[0] == homes[9] and homes[0] is not None, (op, operand, homes)
            assert len({homes[i] for i in range(1, 10)}) == 9, (op, homes)
    print('PASS native division/remainder/shift dead-operand register reuse', flush=True)


def main():
    check_dying_operands()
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
