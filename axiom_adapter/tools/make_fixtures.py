"""Authoring/test tool only: encodes AXIOM records; never translates application source."""
from pathlib import Path
import argparse
import json
import subprocess

ROOT=Path(__file__).resolve().parents[1]
def uint(n):
    result=bytearray()
    while True:
        byte=n&127; n>>=7
        result.append(byte | (128 if n else 0))
        if not n: return bytes(result)
def integer(n): return b'\x01'+uint(2*n if n>=0 else -2*n-1)
def slot(n): return b'\x00'+uint(n)
def constant(n): return b'\x02'+uint(n)
def instruction(op,*fields):
    body=uint(op)+b''.join(fields)
    return uint(len(body))+body
def program(constants,code,slots=2,required=(1,2,3,4)):
    pool=b''.join(b'\x01'+uint(len(c))+c for c in constants)
    caps=uint(len(required))+b''.join(uint(i)+uint(1) for i in required)
    return b'AXM\x01'+uint(1)+uint(slots)+uint(len(constants))+pool+caps+b''.join(code)
def finish(): return instruction(4)
def print_constant(i): return instruction(3,constant(i))
def even_program(n):
    return program([], [instruction(1,uint(0),integer(n)),
                       instruction(2,uint(1),slot(0)),instruction(3,slot(1)),finish()])

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--test');args=ap.parse_args()
    examples=ROOT/'examples';examples.mkdir(exist_ok=True)
    greeting='AXIOM is running.\nEven(42): '.encode()
    demo=program([greeting,b'\n'], [print_constant(0),instruction(1,uint(0),integer(42)),
                 instruction(2,uint(1),slot(0)),instruction(3,slot(1)),print_constant(1),finish()])
    (examples/'hello.axiom').write_bytes(demo)
    (examples/'even_large.axiom').write_bytes(even_program(1<<2000))
    (examples/'unicode.axiom').write_bytes(program(['Hallo wereld — 👋\n'.encode()],
                                               [print_constant(0),finish()],slots=0,required=(3,4)))
    if not args.test: return
    host=str(Path(args.test).resolve()); count=0
    def check(data,expected=None,issue=None):
        nonlocal count
        target=examples/'test_case.axiom';target.write_bytes(data)
        r=subprocess.run([host,str(target)],capture_output=True)
        if issue:
            assert r.returncode==1 and r.stdout==b'',(r.returncode,r.stdout,r.stderr)
            assert json.loads(r.stderr)['issue']==issue,r.stderr
        else:
            assert r.returncode==0 and r.stdout==expected and not r.stderr,(r.returncode,r.stdout,r.stderr)
        count+=1
    check(demo,b'AXIOM is running.\nEven(42): true\n')
    for n in [0,1,2,-1,-2,-3,127,128,129,1<<2000,(1<<2000)+1,-(1<<2000),-(1<<2000)-1]:
        check(even_program(n),str(n%2==0).lower().encode())
    check((examples/'unicode.axiom').read_bytes(),'Hallo wereld — 👋\n'.encode())
    check(b'bad',issue='F_PROGRAM_FORMAT')
    check(demo[:-1],issue='F_PROGRAM_FORMAT')
    check(demo+b'\x01\x04',issue='F_PROGRAM_FORMAT')
    check(program([], [instruction(1,uint(0),b'\x04'),finish()]),issue='F_VALUE_TYPE')
    check(program([], [instruction(2,uint(0),slot(1)),finish()]),issue='F_PROGRAM_FORMAT')
    check(program([], [instruction(1,uint(0),integer(2)),finish()],required=(4,)),issue='F_CAPABILITY_UNAVAILABLE')
    check(program([b'\xc0\xaf'],[print_constant(0),finish()]),issue='F_PROGRAM_FORMAT')
    check(program([], [instruction(1,uint(0),b'\x01\x80\x00'),finish()]),issue='F_PROGRAM_FORMAT')
    # Replacing an owned output must reclaim its temporary allocation.
    code=[instruction(2,uint(0),b'\x04') for _ in range(5000)]
    code += [instruction(3,slot(0)),finish()]
    check(program([],code,slots=1,required=(2,3,4)),b'true')
    # All strict prefixes of a valid program fail before emitting any output.
    for end in range(len(demo)): check(demo[:end],issue='F_PROGRAM_FORMAT')
    (examples/'test_case.axiom').unlink()
    print(f'PASS {count} CLI cases including exact output, signed huge integers, Unicode, malformed files and repeated replacement')
if __name__=='__main__': main()
