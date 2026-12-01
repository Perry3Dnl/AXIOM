#include "axiom_dhmp_handshake.h"
#include "axiom_dhmp_psk.h"
#include <openssl/crypto.h>
#include <openssl/rand.h>
#include <string.h>
enum { FRESH, WAIT_OFFER, WAIT_CHALLENGE, WAIT_CONFIRM, WAIT_ACCEPT,
       ACCEPT_PENDING, READY, FAILED };
static int nz(const uint8_t *p,size_t n) {
    unsigned v=0; while(n--) v|=*p++; return v!=0;
}
static void put32(uint8_t *p,uint32_t v) {
    p[0]=(uint8_t)(v>>24);p[1]=(uint8_t)(v>>16);
    p[2]=(uint8_t)(v>>8);p[3]=(uint8_t)v;
}
static int fail(AxDhmpHandshake *h) {
    ax_dhmp_hs_clear(h); h->state=FAILED; return 0;
}
void ax_dhmp_hs_clear(AxDhmpHandshake *h) {
    if(h) OPENSSL_cleanse(h,sizeof *h);
}
static int fresh(uint8_t *p,int n) {
    return RAND_bytes(p,n)==1 && nz(p,(size_t)n);
}
static int emit(AxDhmpHandshake *h,unsigned type,uint8_t out[64]) {
    memcpy(out,h->transcript,64);out[5]=(uint8_t)type;
    return ax_dhmp_psk_sign(out,h->key,32);
}
int ax_dhmp_hs_start(AxDhmpHandshake *h,int initiator,const uint8_t key[32],
                     uint32_t keyid,uint8_t offer[64]) {
    if(!h) return 0;
    if(h->state!=FRESH || !key || !keyid ||
       (initiator!=0 && initiator!=1) || (initiator && !offer)) return fail(h);
    memcpy(h->key,key,32);h->keyid=keyid;
    if(!initiator){h->state=WAIT_OFFER;return 1;}
    memset(h->transcript,0,64);memcpy(h->transcript,"DHMS",4);
    h->transcript[4]=2;h->transcript[5]=1;h->transcript[6]=1;
    put32(h->transcript+40,keyid);
    if(!fresh(h->transcript+8,16)||!fresh(h->transcript+44,4)||
       !emit(h,1,offer)) return fail(h);
    h->state=WAIT_CHALLENGE;return 1;
}
int ax_dhmp_hs_receive(AxDhmpHandshake *h,const uint8_t *in,size_t len,
                       uint8_t out[64],size_t *out_len) {
    if(out_len) *out_len=0;
    if(!h) return 0;
    if(!out_len || !in || !ax_dhmp_psk_verify(in,len,h->key,32,h->keyid))
        return fail(h);
    switch(h->state){
    case WAIT_OFFER:
        if(in[5]!=1 || !out) return fail(h);
        memcpy(h->transcript,in,64);
        if(!fresh(h->transcript+24,16)||!emit(h,2,out)) return fail(h);
        memcpy(h->transcript,out,64);
        h->state=WAIT_CONFIRM;*out_len=64;return 1;
    case WAIT_CHALLENGE:
        if(in[5]!=2 || !out ||
           memcmp(in+8,h->transcript+8,16) ||
           memcmp(in+40,h->transcript+40,8)) return fail(h);
        memcpy(h->transcript,in,64);
        if(!emit(h,3,out)) return fail(h);
        h->state=WAIT_ACCEPT;*out_len=64;return 1;
    case WAIT_CONFIRM:
        if(in[5]!=3 || !out || memcmp(in+8,h->transcript+8,40))
            return fail(h);
        if(!emit(h,4,out)) return fail(h);
        h->state=ACCEPT_PENDING;*out_len=64;return 1;
    case WAIT_ACCEPT:
        if(in[5]!=4 || memcmp(in+8,h->transcript+8,40)) return fail(h);
        h->state=READY;return 1;
    default: return fail(h);
    }
}
int ax_dhmp_hs_accept_sent(AxDhmpHandshake *h) {
    if(!h) return 0;
    if(h->state!=ACCEPT_PENDING) return fail(h);
    h->state=READY;return 1;
}
int ax_dhmp_hs_session_id(const AxDhmpHandshake *h,uint8_t id[16]) {
    return h && h->state==READY &&
        ax_dhmp_psk_id(h->transcript,h->key,32,h->keyid,id);
}
