#include "axiom_dhmp.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
int main(void) {
    const uint8_t wire[32]={
        'D','H','M','C',1,1,1,0,0,32,4,208,
        0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,0x12,0x34,0x56,0x78
    };
    AxDhmpControl a,b; uint8_t buf[32];
    assert(ax_dhmp_decode(&a,wire,sizeof wire));
    assert(a.record_size==32&&a.receive_limit==1232&&a.correlation==0x12345678);
    assert(ax_dhmp_encode(buf,&a)&&memcmp(buf,wire,32)==0);
    assert(ax_dhmp_evaluate(&a,&a)==0);
    b=a; b.version=2; assert(ax_dhmp_evaluate(&a,&b)==1);
    b=a; b.record_size=33; assert(ax_dhmp_evaluate(&a,&b)==2);
    b=a; b.schema[0]^=1; assert(ax_dhmp_evaluate(&a,&b)==3);
    b=a; b.receive_limit=31; assert(ax_dhmp_evaluate(&a,&b)==4);
    b=a; b.type=AX_DHMP_ACCEPT; assert(ax_dhmp_evaluate(&a,&b)==5);
    b=a; b.receive_limit=0; assert(!ax_dhmp_encode(buf,&b));
    memcpy(buf,wire,32); buf[10]=0; buf[11]=0; assert(!ax_dhmp_decode(&b,buf,32));
    assert(!ax_dhmp_decode(&b,wire,31));
    memcpy(buf,wire,32); buf[0]=0; assert(!ax_dhmp_decode(&b,buf,32));
    memcpy(buf,wire,32); memset(buf+28,0,4); assert(!ax_dhmp_decode(&b,buf,32));
    assert(ax_dhmp_record_valid(32,32,1232));
    assert(!ax_dhmp_record_valid(32,31,1232));
    assert(!ax_dhmp_record_valid(32,64,1232));
    assert(!ax_dhmp_record_valid(32,32,31));
    assert(!ax_dhmp_record_valid(0,0,1232));
    puts("DHMP wire codec: PASS");
    return 0;
}
