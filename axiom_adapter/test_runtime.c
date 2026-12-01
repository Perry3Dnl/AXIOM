#include "axiom_runtime.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef struct { int calls; int fail; } HostState;
static int output(void *ctx,const unsigned char *bytes,size_t n) {
    HostState *s=ctx; (void)bytes; (void)n; ++s->calls; return !s->fail;
}
int main(void) {
    /* One constant 'x'; host.write_text then core.finish. */
    const unsigned char valid[]={
        'A','X','M',1, 1,0,1, 1,1,'x', 2,3,1,4,1,
        3,3,2,0, 1,4
    };
    HostState state={0,0}; AxHost host={output,&state,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL};
    AxRunResult r=ax_run(valid,sizeof(valid),host);
    assert(r.status==AX_RUN_OK && state.calls==1);
    unsigned char broken[sizeof(valid)]; memcpy(broken,valid,sizeof(valid));
    broken[sizeof(broken)-1]=99; state.calls=0;
    r=ax_run(broken,sizeof(broken),host);
    assert(r.status==AX_RUN_CAPABILITY && state.calls==0);
    state.fail=1;
    r=ax_run(valid,sizeof(valid),host);
    assert(r.status==AX_RUN_OUTPUT && state.calls==1);
    state.calls=0;
    r=ax_run(NULL,0,host); assert(r.status==AX_RUN_FORMAT && state.calls==0);
    /* Deterministic malformed-input corpus checks bounds and cleanup. */
    unsigned seed=37; unsigned char fuzz[128]; state.fail=0;
    for(size_t i=0;i<10000;i++) {
        size_t n=i%sizeof(fuzz);
        for(size_t j=0;j<n;j++) {seed=seed*1664525u+1013904223u;fuzz[j]=(unsigned char)(seed>>24);}
        if(n>=4 && i%2==0) memcpy(fuzz,"AXM\1",4);
        state.calls=0; r=ax_run(fuzz,n,host);
        assert(r.status!=AX_RUN_OK && state.calls==0);
    }
    puts("PASS runtime validation before effects, host failure, and 10000 malformed inputs");
    return 0;
}
