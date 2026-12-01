#include "axiom_dhmp_psk.h"
#include <stdlib.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
#include <stdio.h>
#include <string.h>
int main(void) {
    const char *hex="44484d530202010000112233445566778899aabbccddeeffffeeddccbbaa99887766554433221100000000070000002ad3706e9b78b650c4319b635047caeb7b";
    const uint8_t expected[16]={0xb2,0x0c,0x9b,0x03,0x7c,0x97,0x28,0x51,0x6f,0x58,0x7b,0xad,0x66,0xf0,0x82,0xa0};
    uint8_t p[64],q[64],key[32]={0},id[16]; unsigned x;
    for(size_t i=0;i<64;i++){CHECK(sscanf(hex+2*i,"%2x",&x)==1);p[i]=(uint8_t)x;}
    CHECK(ax_dhmp_psk_verify(p,64,key,32,7));
    CHECK(ax_dhmp_psk_id(p,key,32,7,id)&&!memcmp(id,expected,16));
    for(size_t i=0;i<64;i++){
        memcpy(q,p,64);q[i]^=1;
        CHECK(!ax_dhmp_psk_verify(q,64,key,32,7));
        CHECK(!ax_dhmp_psk_verify(p,i,key,32,7));
    }
    CHECK(!ax_dhmp_psk_verify(p,64,key,32,8));
    key[0]=1;CHECK(!ax_dhmp_psk_verify(p,64,key,32,7));key[0]=0;
    for(unsigned t=2;t<=4;t++){
        memcpy(q,p,64);q[5]=(uint8_t)t;
        CHECK(ax_dhmp_psk_sign(q,key,32));
        CHECK(ax_dhmp_psk_id(q,key,32,7,id)&&!memcmp(id,expected,16));
    }
    puts("DHMP PSK V2 codec PASS");return 0;
}
