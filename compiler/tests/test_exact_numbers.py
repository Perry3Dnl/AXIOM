"""Independent signed division/GCD differential, including ASan/UBSan process."""
import ctypes as C
import sys
import math
from pathlib import Path
import random
import subprocess as S
import tempfile

ROOT=Path(__file__).resolve().parents[2]
class Big(C.Structure):
    _fields_=[("n",C.c_size_t),("d",C.POINTER(C.c_uint32)),("neg",C.c_bool)]
def value(a):
    n=sum(int(a.d[i])<<(32*i) for i in range(a.n))
    return -n if a.neg else n
def expected(a,b):
    q=abs(a)//abs(b)
    if (a<0)!=(b<0): q=-q
    return q,a-b*q,math.gcd(a,b)

def main():
    if hasattr(sys, 'set_int_max_str_digits'):
        sys.set_int_max_str_digits(0)  # Test-generated trusted exact integers.
    rng=random.Random(20261202)
    cases=[]
    boundaries=[0,1,2,2**31-1,2**31,2**32-1,2**32,2**63-1,2**63,2**64-1,2**64,2**128-1,2**256]
    for a in boundaries:
        for b in boundaries[1:]:
            for sa,sb in [(1,1),(-1,1),(1,-1),(-1,-1)]: cases.append((sa*a,sb*b))
    # Quotient estimates near a radix boundary, near-exact division, large common powers.
    for limbs in (2,3,4,8,16,32):
        for top in (1,2,0x7fffffff,0x80000000,0xffffffff):
            for low in (0,1,0x7fffffff,0xffffffff):
                b=(top<<(32*(limbs-1)))+low
                for q in (1,2,2**32-1,2**32,2**64-1):
                    for rem in (0,1,b-1): cases.append((b*q+rem,b))
    for k in (0,1,31,32,63,64,127,255,1024,2048):
        cases += [(3<<k,5<<k),(-(7<<k),21<<k),(0,1<<k)]
    for _ in range(10000):
        a=rng.getrandbits(rng.choice((1,31,32,33,63,64,65,127,128,256,512,1024,2048,4096)))
        b=rng.getrandbits(rng.choice((1,31,32,33,63,64,65,127,128,256,512,1024,2048))) or 1
        cases.append((a if rng.randrange(2) else -a,b if rng.randrange(2) else -b))
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td)
        lib=tmp/"num.so"
        S.run(["cc","-O2","-std=c11","-Wall","-Wextra","-Wpedantic","-Werror","-shared","-fPIC",
               str(ROOT/"axiom_adapter/axiom_num.c"),"-o",str(lib)],check=True)
        api=C.CDLL(str(lib))
        api.axb_from_decimal.argtypes=[C.POINTER(Big),C.c_char_p,C.c_size_t]
        api.axb_from_decimal.restype=C.c_bool
        api.axb_divmod_trunc.argtypes=[C.POINTER(Big)]*4
        api.axb_divmod_trunc.restype=C.c_bool
        api.axb_mul.argtypes=[C.POINTER(Big)]*3
        api.axb_mul.restype=C.c_bool
        api.axb_gcd.argtypes=[C.POINTER(Big)]*3
        api.axb_gcd.restype=C.c_bool
        api.axb_free.argtypes=[C.POINTER(Big)]
        # Decimal chunk boundaries, leading zeros and canonical negative zero.
        decimal_cases = ["0", "-0", "000000000000000000", "-000000000000000001"]
        for digits in (1, 8, 9, 10, 17, 18, 19, 27, 28, 63, 64, 65, 256, 1024, 4096):
            for raw in ("9"*digits, "1"+"0"*(digits-1),
                        "1"+"0"*(digits-2)+"1" if digits>1 else "1"):
                decimal_cases.extend((raw, "-"+raw, "0"*37+raw, "-"+"0"*37+raw))
        for raw in decimal_cases:
            out=Big()
            data=raw.encode()
            assert api.axb_from_decimal(C.byref(out),data,len(data))
            assert value(out)==int(raw),raw
            assert out.n==0 or out.d[out.n-1]!=0
            assert out.n!=0 or not out.neg
            api.axb_free(C.byref(out))
        print(f"PASS: {len(decimal_cases)} decimal conversion cases",flush=True)
        # Exact square roots at machine and limb boundaries and near squares.
        api.axb_isqrt.argtypes=[C.POINTER(Big)]*2
        api.axb_isqrt.restype=C.c_bool
        roots=[0,1,2,3]
        for bits in (15,16,31,32,33,63,64,65,95,96,127,128,255,256,511,512,1024,2048):
            roots.extend(((1<<bits)-1,1<<bits,(1<<bits)+1))
        roots.extend(rng.getrandbits(rng.choice((32,64,128,256,512,1024,2048))) for _ in range(160))
        squares={0,1,2,3}
        for root in roots:
            squares.update(root*root+d for d in (-1,0,1) if root*root+d>=0)
        # Tight-seed extraction crosses word boundaries at every even offset.
        seed_rng=random.Random(20261207)
        for bits in list(range(1,260))+[511,512,513,1023,1024,1025,2047,2048,2049,4095,4096,4097,8192,16384]:
            squares.update((1<<(bits-1),(1<<bits)-1,seed_rng.getrandbits(bits)))
            k=seed_rng.getrandbits((bits+1)//2)
            squares.update(k*k+d for d in (-1,0,1) if k*k+d>=0)
        for _ in range(2500):
            squares.add(seed_rng.getrandbits(seed_rng.randrange(1,4097)))
        for n in squares:
            aa,rr=Big(),Big()
            data=str(n).encode()
            assert api.axb_from_decimal(C.byref(aa),data,len(data))
            assert api.axb_isqrt(C.byref(rr),C.byref(aa))
            assert value(rr)==math.isqrt(n),(n,value(rr))
            assert value(aa)==n and not rr.neg
            assert not rr.n or rr.d[rr.n-1]!=0
            api.axb_free(C.byref(rr));api.axb_free(C.byref(aa))
        print(f"PASS: {len(squares)} exact square-root cases",flush=True)
        # Infinite two's complement across unequal lengths and signs, including
        # values whose XOR needs an extra magnitude limb (e.g. -1 ^ (2^32-1)).
        api.axb_bitop.argtypes=[C.POINTER(Big)]*3+[C.c_int]
        api.axb_bitop.restype=C.c_bool
        import operator
        bit_cases=list(cases)
        bit_cases.extend((a,b) for a in boundaries for b in (0,-1,1,-a))
        for a,b in bit_cases:
            aa,bb=Big(),Big()
            for out,n in ((aa,a),(bb,b)):
                raw=str(n).encode()
                assert api.axb_from_decimal(C.byref(out),raw,len(raw))
            for op,oracle in enumerate((operator.and_,operator.or_,operator.xor)):
                out=Big()
                assert api.axb_bitop(C.byref(out),C.byref(aa),C.byref(bb),op)
                assert value(out)==oracle(a,b),(a,b,op,value(out))
                assert not out.n or out.d[out.n-1]!=0
                assert out.n or not out.neg
                api.axb_free(C.byref(out))
            assert (value(aa),value(bb))==(a,b)
            api.axb_free(C.byref(aa));api.axb_free(C.byref(bb))
        print(f"PASS: {3*len(bit_cases)} exact bitwise cases",flush=True)
        for a,b in cases:
            aa,bb,q,r,g=Big(),Big(),Big(),Big(),Big()
            for out,n in ((aa,a),(bb,b)):
                text=str(n).encode()
                assert api.axb_from_decimal(C.byref(out),text,len(text))
            assert api.axb_divmod_trunc(C.byref(q),C.byref(r),C.byref(aa),C.byref(bb))
            assert api.axb_gcd(C.byref(g),C.byref(aa),C.byref(bb))
            assert (value(q),value(r),value(g))==expected(a,b),(a,b,value(q),value(r),value(g))
            product=Big()
            assert api.axb_mul(C.byref(product),C.byref(aa),C.byref(bb))
            assert value(product)==a*b,(a,b,value(product))
            assert not (product.n==0 and product.neg)
            api.axb_free(C.byref(product))
            assert (value(aa),value(bb))==(a,b)
            assert not (q.n==0 and q.neg) and not (r.n==0 and r.neg) and not g.neg
            for out in (aa,bb,q,r,g): api.axb_free(C.byref(out))
        # Modular exponentiation returns the canonical nonnegative residue.
        api.axb_powmod.argtypes=[C.POINTER(Big)]*4
        api.axb_powmod.restype=C.c_bool
        mod_rng=random.Random(20261207)
        mod_cases=[]
        for m in (1,2,3,2**32-1,2**32,2**32+1,2**64-1,2**64,2**128+51):
            for a in (0,1,-1,m-1,m,m+1,-m+1,-m,-m-1,2**256+7,-2**256-7):
                for e in (0,1,2,3,17,64,127):
                    mod_cases.extend(((a,e,m),(a,e,-m)))
        for _ in range(500):
            m=mod_rng.getrandbits(mod_rng.choice((1,31,32,33,63,64,65,128,256,512))) or 1
            a=mod_rng.getrandbits(mod_rng.choice((1,32,64,128,256,512,1024)))
            e=mod_rng.getrandbits(mod_rng.choice((1,8,16,32,64,128)))
            mod_cases.append((a if mod_rng.randrange(2) else -a,e,m if mod_rng.randrange(2) else -m))
        for a,e,m in mod_cases:
            aa,ee,mm,out=Big(),Big(),Big(),Big()
            for v,n in ((aa,a),(ee,e),(mm,m)):
                raw=str(n).encode()
                assert api.axb_from_decimal(C.byref(v),raw,len(raw))
            assert api.axb_powmod(C.byref(out),C.byref(aa),C.byref(ee),C.byref(mm))
            assert value(out)==pow(a,e,abs(m)),(a,e,m,value(out))
            assert not out.neg and (not out.n or out.d[out.n-1]!=0)
            assert (value(aa),value(ee),value(mm))==(a,e,m)
            for v in (aa,ee,mm,out): api.axb_free(C.byref(v))
        print(f"PASS: {len(mod_cases)} exact modular exponentiation cases",flush=True)
        # Explicit zero products in both operand orders.
        z,large,p=Big(),Big(),Big()
        assert api.axb_from_decimal(C.byref(z),b"0",1)
        s=str(2**4096).encode()
        assert api.axb_from_decimal(C.byref(large),s,len(s))
        for a,b in ((z,z),(z,large),(large,z)):
            assert api.axb_mul(C.byref(p),C.byref(a),C.byref(b))
            assert p.n==0 and not p.neg
            api.axb_free(C.byref(p))
        api.axb_free(C.byref(z));api.axb_free(C.byref(large))
        print(f"PASS: {len(cases)+3} exact multiplication cases",flush=True)
        # Also validate gcd(0,0), beyond the nonzero-divisor cases.
        z,g=Big(),Big()
        assert api.axb_from_decimal(C.byref(z),b"0",1)
        assert api.axb_gcd(C.byref(g),C.byref(z),C.byref(z)) and value(g)==0
        api.axb_free(C.byref(z));api.axb_free(C.byref(g))
        print(f"PASS: {len(cases)} signed division/GCD cases against Python, unchanged inputs; gcd(0,0)",flush=True)
        driver=tmp/"driver.c"
        driver.write_text(r'''
#include "axiom_num.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(void) {
    char sa[2048],sb[2048];
    while (scanf("%2047s %2047s",sa,sb)==2) {
        AxBig a,b,q,r,g;
        if (!axb_from_decimal(&a,sa,strlen(sa)) || !axb_from_decimal(&b,sb,strlen(sb))) return 2;
        if (!axb_divmod_trunc(&q,&r,&a,&b) || !axb_gcd(&g,&a,&b)) return 2;
        for(int op=AXB_AND;op<=AXB_XOR;++op) {
            AxBig bits;
            if(!axb_bitop(&bits,&a,&b,op)) return 2;
            axb_free(&bits);
        }
        AxBig root;
        a.neg=false;
        if (!axb_isqrt(&root,&a)) return 2;
        axb_free(&root);
        AxBig *values[]={&q,&r,&g};
        for (size_t i=0;i<3;++i) {
            char *text;size_t length;
            if (!axb_to_decimal(values[i],&text,&length)) return 2;
            printf("%.*s%c",(int)length,text,i==2?'\n':' ');
            free(text);
        }
        axb_free(&a);axb_free(&b);axb_free(&q);axb_free(&r);axb_free(&g);
    }
    return 0;
}
''')
        exe=tmp/"sanitized"
        S.run(["cc","-O1","-g","-std=c11","-Wall","-Wextra","-Wpedantic","-Werror",
               "-fsanitize=address,undefined","-fno-omit-frame-pointer","-fno-pie","-no-pie",
               "-I"+str(ROOT/"axiom_adapter"),str(ROOT/"axiom_adapter/axiom_num.c"),str(driver),"-o",str(exe)],check=True)
        checked=cases[:3000]+cases[-1000:]
        p=S.run([str(exe)],input="".join(f"{a} {b}\n" for a,b in checked),capture_output=True,text=True,timeout=40)
        assert p.returncode==0,(p.returncode,p.stderr)
        assert not p.stderr,p.stderr
        assert [tuple(map(int,line.split())) for line in p.stdout.splitlines()]==[expected(a,b) for a,b in checked]
        print(f"PASS: {len(checked)} independent cases under ASan+UBSan",flush=True)
if __name__=="__main__": main()
