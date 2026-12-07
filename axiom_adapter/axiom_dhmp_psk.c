#include "axiom_dhmp_psk.h"
#include "axiom_crypto.h"
#include <string.h>
static int nonzero(const uint8_t *p, size_t n) {
    unsigned v=0; while(n--) v |= *p++; return v!=0;
}
static uint32_t be32(const uint8_t *p) {
    return ((uint32_t)p[0]<<24)|((uint32_t)p[1]<<16)|((uint32_t)p[2]<<8)|p[3];
}
static int shape(const uint8_t *p) {
    return p && !memcmp(p,"DHMS",4) && p[4]==2 && p[5]>=1 && p[5]<=4 &&
        p[6]==1 && p[7]==0 && nonzero(p+8,16) &&
        (nonzero(p+24,16)==(p[5]!=1)) && be32(p+40) && be32(p+44);
}
static int tag(const uint8_t *p,const uint8_t *key,size_t n,uint8_t out[32]) {
    return key && n==32 && ax_hmac_sha256(key,n,p,48,out);
}
int ax_dhmp_psk_sign(uint8_t p[64],const uint8_t *key,size_t n) {
    uint8_t mac[32]; int ok=shape(p)&&tag(p,key,n,mac);
    if(ok) memcpy(p+48,mac,16);
    ax_wipe(mac,sizeof mac); return ok;
}
int ax_dhmp_psk_verify(const uint8_t *p,size_t len,const uint8_t *key,size_t n,uint32_t keyid) {
    uint8_t mac[32];
    int ok=len==64 && shape(p) && keyid && be32(p+40)==keyid &&
        tag(p,key,n,mac) && ax_equal_ct(p+48,mac,16);
    ax_wipe(mac,sizeof mac); return ok;
}
int ax_dhmp_psk_id(const uint8_t p[64],const uint8_t *key,size_t n,uint32_t keyid,uint8_t id[16]) {
    static const char domain[]="DHMP-PSK-SETUP-V2-ID";
    uint8_t input[sizeof domain-1+48], digest[32];
    if(!id || !ax_dhmp_psk_verify(p,64,key,n,keyid) || p[5]==1) return 0;
    memcpy(input,domain,sizeof domain-1); memcpy(input+sizeof domain-1,p,48);
    input[sizeof domain-1+5]=2;
    if(!ax_sha256(input,sizeof input,digest) || !nonzero(digest,16)) return 0;
    memcpy(id,digest,16); return 1;
}
