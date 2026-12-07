"""Matched numerical kernel benchmarks, baseline vs checked-out candidate.
Timing is uninstrumented; allocation metrics are a separate execution.
Requested bytes exclude allocator metadata and input buffers.
"""
import pathlib
import subprocess as sp
import tempfile
import statistics
import json
import platform
import argparse
ROOT=pathlib.Path(__file__).resolve().parents[2]
BASE="011c2b86a078eabf007d3afeea5e96bcfe735383"
DRIVER=r'''
#define _POSIX_C_SOURCE 200809L
#include <stdlib.h>
#include <stdio.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <time.h>
#include "axiom_num.h"
#ifdef TRACK
typedef union { max_align_t align; size_t bytes; } Header;
static size_t live, peak, calls;
static void *tracked_malloc(size_t n) {
    if (n>SIZE_MAX-sizeof(Header)) return NULL;
    Header *h=malloc(sizeof(Header)+n);
    if (!h) return NULL;
    h->bytes=n; live+=n; ++calls;
    if (live>peak) peak=live;
    return h+1;
}
static void *tracked_calloc(size_t n,size_t s) {
    if (s && n>SIZE_MAX/s) return NULL;
    void *p=tracked_malloc(n*s);
    if (p) memset(p,0,n*s);
    return p;
}
static void tracked_free(void *p) {
    if (p) { Header *h=(Header*)p-1; live-=h->bytes; free(h); }
}
#define malloc tracked_malloc
#define calloc tracked_calloc
#define free tracked_free
#endif
#include "axiom_num.c"
#ifdef TRACK
#undef malloc
#undef calloc
#undef free
#endif
static uint64_t rng=UINT64_C(0x9e3779b97f4a7c15);
static uint32_t next(void) {
    rng^=rng<<13; rng^=rng>>7; rng^=rng<<17; return (uint32_t)rng;
}
static uint64_t now(void) {
    struct timespec t; if(clock_gettime(CLOCK_MONOTONIC,&t)) abort();
    return (uint64_t)t.tv_sec*1000000000u+t.tv_nsec;
}
int main(int argc,char **argv) {
    if(argc!=4) return 2;
    int op=atoi(argv[1]); size_t n=strtoul(argv[2],0,10), reps=strtoul(argv[3],0,10);
    enum { COUNT=16 };
    AxBig a[COUNT],b[COUNT];
    size_t digits=n*10;
    char *decimal=malloc(digits+1);
    if(!decimal) return 2;
    for(size_t i=0;i<digits;++i) decimal[i]='0'+next()%10;
    decimal[0]='9'; decimal[digits]=0;
    for(size_t j=0;j<COUNT;++j) {
        size_t m=n>1 ? n/2 : 1;
        a[j]=(AxBig){n,malloc(n*4),false};
        b[j]=(AxBig){m,malloc(m*4),false};
        if(!a[j].d||!b[j].d) return 2;
        for(size_t i=0;i<n;++i) a[j].d[i]=next();
        for(size_t i=0;i<m;++i) b[j].d[i]=next();
        a[j].d[n-1]|=0x80000000u; b[j].d[m-1]|=0x80000000u;
        if(op==2) b[j].neg=(j&1)!=0;
    }
    uint64_t checksum=0,start=now();
    for(size_t i=0;i<reps;++i) {
        AxBig r,q; size_t j=i%COUNT; bool ok;
        switch(op) {
        case 0: ok=axb_from_decimal(&r,decimal,digits); break;
        case 1: ok=axb_mul(&r,&a[j],&b[j]); break;
        case 2: ok=axb_bitop(&r,&a[j],&b[j],AXB_XOR); break;
        case 3: ok=axb_divmod_trunc(&q,&r,&a[j],&b[j]); if(ok) {checksum+=q.n?q.d[0]:0; axb_free(&q);} break;
        default: ok=axb_isqrt(&r,&a[j]); break;
        }
        if(!ok) return 3;
        checksum+=r.n+(r.n?r.d[0]:0)+(uint64_t)r.neg;
        axb_free(&r);
    }
    uint64_t elapsed=now()-start;
#ifdef TRACK
    if(live) return 4;
    printf("%llu %zu %zu %llu\n",(unsigned long long)elapsed,calls,peak,(unsigned long long)checksum);
#else
    printf("%llu 0 0 %llu\n",(unsigned long long)elapsed,(unsigned long long)checksum);
#endif
    for(size_t j=0;j<COUNT;++j) {free(a[j].d);free(b[j].d);}
    free(decimal);
    return 0;
}
'''
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base',default=BASE)
    parser.add_argument('--ops',nargs='+',choices=['decimal','multiply','xor','division','isqrt'])
    args=parser.parse_args()
    print("AAM BENCHMARK",platform.platform(),platform.processor(),"baseline",args.base,flush=True)
    print(sp.check_output(["cc","--version"],text=True).splitlines()[0],flush=True)
    with tempfile.TemporaryDirectory() as td:
        tmp=pathlib.Path(td)
        for tag in ("base","head"):
            d=tmp/tag; d.mkdir()
            for name in ("axiom_num.c","axiom_num.h"):
                data=(sp.check_output(["git","show",f"{args.base}:axiom_adapter/{name}"],cwd=ROOT)
                      if tag=="base" else (ROOT/"axiom_adapter"/name).read_bytes())
                (d/name).write_bytes(data)
            (d/"bench.c").write_text(DRIVER)
            for mode in ("time","alloc"):
                sp.run(["cc","-O3","-std=c11","-Wall","-Wextra","-Werror",
                        *(["-DTRACK"] if mode=="alloc" else []),str(d/"bench.c"),"-o",str(d/mode)],check=True)
        def run(tag,mode,op,n,reps):
            return list(map(int,sp.check_output([str(tmp/tag/mode),str(op),str(n),str(reps)],text=True).split()))
        for op,name in enumerate(("decimal","multiply","xor","division","isqrt")):
            if args.ops and name not in args.ops: continue
            for n in (1,2,8,32,128,512):
                # Calibrate matched repetition count to at least ~30ms on baseline.
                reps=32
                while reps<1048576 and run("base","time",op,n,reps)[0]<30000000: reps*=2
                times={"base":[],"head":[]}
                for trial in range(7):
                    values={}
                    for tag in (("base","head") if trial%2==0 else ("head","base")):
                        v=run(tag,"time",op,n,reps); times[tag].append(v[0]/reps); values[tag]=v[3]
                    assert values["base"]==values["head"],(name,n,values)
                a,b=(run(t,"alloc",op,n,16) for t in ("base","head"))
                assert a[3]==b[3],(name,n,a,b)
                x,y=(statistics.median(times[t]) for t in ("base","head"))
                print("AAM_RESULT "+json.dumps(dict(op=name,bits=n*32,decimal_digits=n*10 if name=='decimal' else None,baseline=args.base,reps=reps,base_ns=round(x,2),head_ns=round(y,2),
                      speedup=round(x/y,3),base_alloc=a[1]/16,head_alloc=b[1]/16,base_peak=a[2],head_peak=b[2],
                      base_samples=times["base"],head_samples=times["head"])),flush=True)
if __name__=="__main__": main()
