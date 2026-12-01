import sys
def uv(n):
    out=bytearray()
    while True:
        b=n&127; n>>=7
        if n: out.append(b|128)
        else: out.append(b); return bytes(out)
def zz(n): return uv(2*n if n>=0 else -2*n-1)
def rec(b): return uv(len(b))+b
def prog(consts, code, slots, req):
    pool=b''.join(b'\x01'+uv(len(c))+c for c in consts)
    return b'AXM\x01'+uv(1)+uv(slots)+uv(len(consts))+pool+uv(len(req))+b''.join(uv(i)+uv(1) for i in req)+b''.join(code)+rec(b'\x04')
# B1: 400k small additions chained through one slot, then print decimal
code=[rec(b'\x05'+uv(0)+b'\x01'+zz(0)+b'\x01'+zz(0))]+[rec(b'\x05'+uv(0)+b'\x00'+uv(0)+b'\x01'+zz(3)) for _ in range(400000)]
code+=[rec(b'\x06'+uv(1)+b'\x00'+uv(0)), rec(b'\x03'+b'\x00'+uv(1))]
open('b1_small_add.axiom','wb').write(prog([],code,2,(3,4,5,6)))
# B2: 100k writes of a 2000-byte text constant (read path of the memory engine)
code=[rec(b'\x03'+b'\x02'+uv(0)) for _ in range(100000)]
open('b2_text_out.axiom','wb').write(prog([b'x'*2000],code,0,(3,4)))
# B3: 50k evenness tests on a computed 2^256-sized integer
code=[rec(b'\x05'+uv(0)+b'\x01'+zz(1<<256)+b'\x01'+zz(1))]+[rec(b'\x01'+uv(1)+b'\x00'+uv(0)) for _ in range(50000)]
code+=[rec(b'\x02'+uv(2)+b'\x00'+uv(1)), rec(b'\x03'+b'\x00'+uv(2))]
open('b3_even_big.axiom','wb').write(prog([],code,3,(1,2,3,4,5)))
