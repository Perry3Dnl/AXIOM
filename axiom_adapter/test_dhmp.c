#include "axiom_dhmp.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
/* Independent acceptance rule for a 32-byte control, written from the layout in AXIOM_DHMP.md
   (magic, wire version 1, type, version, reason, record size, receive limit, schema, correlation),
   not from axiom_dhmp.c. */
static int spec_accepts(const uint8_t *p) {
    unsigned type=p[5], version=p[6], reason=p[7];
    unsigned record=((unsigned)p[8]<<8)|p[9], limit=((unsigned)p[10]<<8)|p[11];
    unsigned long corr=((unsigned long)p[28]<<24)|((unsigned long)p[29]<<16)|((unsigned long)p[30]<<8)|p[31];
    if (p[0]!='D'||p[1]!='H'||p[2]!='M'||p[3]!='C'||p[4]!=1) return 0;
    if (!version||!record||!limit||!corr) return 0;
    if (type==3) return reason>=1&&reason<=5;
    return (type==1||type==2)&&reason==0;
}
/* Every single-byte change of a valid control: the decoder accepts exactly what the rule accepts, and
   whatever it accepts encodes back to the same bytes (no field is dropped or normalized). */
static void tamper_sweep(const uint8_t wire[32]) {
    unsigned accepted=0, refused=0;
    for (unsigned i=0;i<32;i++) for (unsigned v=0;v<256;v++) {
        uint8_t m[32], back[32]; AxDhmpControl c;
        memcpy(m,wire,32); if (m[i]==v) continue; m[i]=(uint8_t)v;
        int ok=ax_dhmp_decode(&c,m,32);
        if (ok!=spec_accepts(m)) { fprintf(stderr,"byte %u = %u: decoder %d, rule %d\n",i,v,ok,spec_accepts(m)); assert(0); }
        if (ok) { assert(ax_dhmp_encode(back,&c)&&memcmp(back,m,32)==0); accepted++; } else refused++;
    }
    assert(refused>=5*255);   /* the magic and the wire version alone refuse that many */
    printf("DHMP tamper sweep: %u single-byte changes accepted as other valid controls, %u refused\n",accepted,refused);
}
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
    tamper_sweep(wire);
    puts("DHMP wire codec: PASS");
    return 0;
}
