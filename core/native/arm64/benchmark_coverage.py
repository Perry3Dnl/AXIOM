"""Bounded smoke coverage of unchanged benchmark sources.
Unsupported programs are explicitly reported, never timed through a fallback.
"""
import json, os, subprocess, tempfile
from pathlib import Path
import direct
from collection_source import CollectionNative
ROOT=Path(__file__).resolve().parents[3]
CASES=(
 ("segmented-sieve","solver.axc","carry(10,3,20)",22,True),
 ("segmented-sieve","solver.axc","carry(22,3,20)",22,True),
 ("segmented-sieve","solver.axc","segbytes(100,16)",25,False),
 ("segmented-sieve","solver.axc","segbits(100,1)",25,False),
 ("nqueens","nqueens.axc","nqtasks(8)",64,True),
 ("nqueens","nqueens.axc","nqhash(1)",0,True),
 ("nqueens","nqueens.axc","nqmirror(8)",92,False),
 ("nqueens","nqueens.axc","nqsym(8)",92,False),
)
def main():
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);exe=root/"program";empty=root/"empty";empty.mkdir()
        for bench,file,expr,expected,required in CASES:
            source=(ROOT/"benchmarks"/bench/file).read_text()+f"\nmain = >Out enc(Dec, {expr})\n"
            try: image=CollectionNative(source).build().image
            except direct.CompileError as e:
                print(json.dumps({"benchmark":bench,"expression":expr,"status":"unsupported","reason":str(e)}),flush=True)
                if required:raise
                continue
            exe.write_bytes(image);exe.chmod(0o755)
            p=subprocess.run([str(exe)],capture_output=True,timeout=5,env=dict(os.environ,PATH=str(empty)))
            assert p.returncode==0 and p.stdout.strip()==str(expected).encode(),(expr,p.returncode,p.stdout,p.stderr,expected)
            print(json.dumps({"benchmark":bench,"expression":expr,"status":"pass","result":expected}),flush=True)
if __name__=="__main__":main()
