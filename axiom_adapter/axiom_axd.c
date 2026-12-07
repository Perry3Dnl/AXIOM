#include "axiom_axd.h"
#include <stdlib.h>
#include <limits.h>

size_t axd_length_write(unsigned char *dst, size_t value) {
    size_t n=0;
    do {
        unsigned char b=(unsigned char)(value & 127u);
        value >>= 7;
        if(dst) dst[n]=(unsigned char)(b | (value ? 128u : 0u));
        ++n;
    } while(value);
    return n;
}
bool axd_length_read(const unsigned char **p, const unsigned char *end, size_t *value) {
    const unsigned char *q=*p;
    size_t v=0;
    unsigned shift=0;
    while(q<end) {
        unsigned char b=*q++;
        size_t digit=b&127u;
        if(shift>=sizeof(size_t)*CHAR_BIT || digit>(SIZE_MAX>>shift)) return false;
        v |= digit<<shift;
        if(!(b&128u)) {
            if(shift && !digit) return false;
            *value=v; *p=q; return true;
        }
        shift+=7;
    }
    return false;
}
static size_t mag_bytes(const AxBig *v) {
    size_t bits=axb_bit_length(v);
    return bits/8+(bits%8!=0);
}
size_t axd_int_size(const AxBig *v) {
    size_t n=mag_bytes(v), overhead=1+axd_length_write(NULL,n);
    return n>SIZE_MAX-overhead ? 0 : n+overhead;
}
size_t axd_int_write(unsigned char *dst, const AxBig *v) {
    size_t n=mag_bytes(v);
    if(!axd_int_size(v)) return 0;
    dst[0]=(unsigned char)(n && v->neg);
    size_t k=1+axd_length_write(dst+1,n);
    for(size_t i=0;i<n;++i) dst[k+i]=(unsigned char)(v->d[i/4]>>(8*(i%4)));
    return k+n;
}
int axd_int_read(const unsigned char **p, const unsigned char *end, AxBig *out) {
    const unsigned char *q=*p;
    if(q==end || *q>1) return 0;
    bool neg=*q++!=0;
    size_t n;
    if(!axd_length_read(&q,end,&n) || n>(size_t)(end-q)) return 0;
    if((!n && neg) || (n && !q[n-1])) return 0;
    size_t limbs=n/4+(n%4!=0);
    if(limbs>SIZE_MAX/sizeof(uint32_t)) return 0;
    AxBig v={0};
    if(limbs) {
        v.d=calloc(limbs,sizeof *v.d);
        if(!v.d) return -1;
        v.n=limbs; v.neg=neg;
        for(size_t i=0;i<n;++i) v.d[i/4]|=(uint32_t)q[i]<<(8*(i%4));
    }
    *out=v; *p=q+n; return 1;
}
