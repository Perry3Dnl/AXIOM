"""Test tool: differential test of core.add / text.decimal / core.even on slots against Python integers.
Usage: python3 tools/test_integers.py ./axiom-host [count]"""
import random, subprocess, sys, tempfile, os
def uv(n):
    out=bytearray()
    while True:
        b=n&127; n>>=7
        if n: out.append(b|128)
        else: out.append(b); return bytes(out)
def zz(n): return uv(2*n if n>=0 else -2*n-1)
def rec(b): return uv(len(b))+b
def lit(n): return b'\x01'+zz(n)
def slot(i): return b'\x00'+uv(i)
def prog(code, slots, req=(1,2,3,4,5,6)):
    return b'AXM\x01'+uv(1)+uv(slots)+uv(0)+uv(len(req))+b''.join(uv(i)+uv(1) for i in req)+b''.join(code)+rec(b'\x04')
host=sys.argv[1]; random.seed(7); fails=0; N=int(sys.argv[2]) if len(sys.argv)>2 else 400
TMP=os.path.join(tempfile.mkdtemp(),'t.axiom')
def run(p):
    open(TMP,'wb').write(p)
    r=subprocess.run([host,TMP],capture_output=True,env={'ASAN_OPTIONS':'detect_leaks=0'})
    return r.returncode, r.stdout, r.stderr
for t in range(N):
    # random chain: s0 = lit, s_{k+1} = add(s_k or lit, lit or s_j); print decimal + evenness of each
    k=random.randint(1,6); vals=[]; code=[]
    def rnd(): return random.choice([0,1,-1,255,256,-256,random.randint(-10**3,10**3), random.randint(-2**300,2**300)])
    a=rnd(); code.append(rec(b'\x05'+uv(0)+lit(a)+lit(0))); vals.append(a)
    for i in range(1,k):
        if random.random()<0.5: j=random.randrange(i); b=vals[j]; arg2=slot(j)
        else: b=rnd(); arg2=lit(b)
        v=vals[i-1]+b; vals.append(v); code.append(rec(b'\x05'+uv(i)+slot(i-1)+arg2))
    out=b''
    for i,v in enumerate(vals):
        code.append(rec(b'\x06'+uv(k)+slot(i))); code.append(rec(b'\x03'+slot(k)))       # decimal, reuse slot k
        code.append(rec(b'\x01'+uv(k+1)+slot(i))); code.append(rec(b'\x02'+uv(k+2)+slot(k+1))); code.append(rec(b'\x03'+slot(k+2)))
        out+=str(v).encode()+(b'true' if v%2==0 else b'false')
    rc,so,se=run(prog(code,k+3))
    if rc!=0 or so!=out or se: fails+=1; print('FAIL',vals,rc,so[:200],se[:300]); break
print(f"differential: {N} random programs, {fails} failures")
# type errors and capability checks for the new IDs
print(run(prog([rec(b'\x05'+uv(0)+lit(1)+b'\x04')],1))[2].decode().strip())            # add(int, bool)
print(run(prog([rec(b'\x06'+uv(0)+b'\x03')],1))[2].decode().strip())                    # decimal(bool)
print(run(prog([rec(b'\x05'+uv(0)+lit(1)+lit(2))],1,req=(4,)))[2].decode().strip())      # add not required
print(run(prog([rec(b'\x05'+uv(0)+lit(1))],1))[2].decode().strip())                     # add with one input
