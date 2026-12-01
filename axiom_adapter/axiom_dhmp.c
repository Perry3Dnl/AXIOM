#include "axiom_dhmp.h"
#include <string.h>

int ax_dhmp_record_valid(size_t expected,size_t actual,size_t path_limit) {
    return expected>0 && expected<=UINT16_MAX && expected<=path_limit && actual==expected;
}
static uint16_t get16(const uint8_t *p) {
    return (uint16_t)(((uint16_t)p[0]<<8)|p[1]);
}
static uint32_t get32(const uint8_t *p) {
    return ((uint32_t)p[0]<<24)|((uint32_t)p[1]<<16)|((uint32_t)p[2]<<8)|p[3];
}
static void put16(uint8_t *p,uint16_t v) {
    p[0]=(uint8_t)(v>>8); p[1]=(uint8_t)v;
}
static void put32(uint8_t *p,uint32_t v) {
    p[0]=(uint8_t)(v>>24); p[1]=(uint8_t)(v>>16);
    p[2]=(uint8_t)(v>>8); p[3]=(uint8_t)v;
}
static int valid(const AxDhmpControl *c) {
    if(!c||!c->correlation||!c->record_size||!c->receive_limit||!c->version) return 0;
    if(c->type==AX_DHMP_REJECT) return c->reason>=1&&c->reason<=5;
    return (c->type==AX_DHMP_HELLO||c->type==AX_DHMP_ACCEPT)&&c->reason==0;
}
int ax_dhmp_encode(uint8_t out[AX_DHMP_CONTROL_SIZE],const AxDhmpControl *c) {
    if(!out||!valid(c)) return 0;
    memcpy(out,"DHMC",4); out[4]=1; out[5]=c->type; out[6]=c->version; out[7]=c->reason;
    put16(out+8,c->record_size); put16(out+10,c->receive_limit);
    memcpy(out+12,c->schema,16); put32(out+28,c->correlation); return 1;
}
int ax_dhmp_decode(AxDhmpControl *out,const uint8_t *p,size_t n) {
    if(!out||!p||n!=AX_DHMP_CONTROL_SIZE||memcmp(p,"DHMC",4)||p[4]!=1) return 0;
    AxDhmpControl c={0};
    c.type=p[5]; c.version=p[6]; c.reason=p[7]; c.record_size=get16(p+8);
    c.receive_limit=get16(p+10); memcpy(c.schema,p+12,16); c.correlation=get32(p+28);
    if(!valid(&c)) return 0;
    *out=c; return 1;
}
unsigned ax_dhmp_evaluate(const AxDhmpControl *local,const AxDhmpControl *hello) {
    if(!local||!valid(hello)||hello->type!=AX_DHMP_HELLO) return 5;
    if(hello->version!=AX_DHMP_VERSION||local->version!=AX_DHMP_VERSION) return 1;
    if(hello->record_size!=local->record_size) return 2;
    if(memcmp(hello->schema,local->schema,16)) return 3;
    if(hello->receive_limit<hello->record_size||local->receive_limit<local->record_size) return 4;
    return 0;
}
