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

static bool rational_shape(const AxBig *num, const AxBig *den) {
    return num->n && !den->neg && den->n &&
           (den->n>1 || den->d[0]>1);
}
size_t axd_rat_size(const AxBig *num, const AxBig *den) {
    if(!rational_shape(num,den)) return 0;
    size_t a=axd_int_size(num), b=axd_int_size(den);
    return a && b && a<=SIZE_MAX-b ? a+b : 0;
}
size_t axd_rat_write(unsigned char *dst, const AxBig *num, const AxBig *den) {
    size_t n=axd_rat_size(num,den);
    if(!n) return 0;
    size_t a=axd_int_write(dst,num);
    axd_int_write(dst+a,den);
    return n;
}
int axd_rat_read(const unsigned char **p, const unsigned char *end, AxBig *num, AxBig *den) {
    const unsigned char *q=*p;
    AxBig a={0}, b={0}, g={0};
    int r=axd_int_read(&q,end,&a);
    if(r!=1) return r;
    r=axd_int_read(&q,end,&b);
    if(r!=1) goto done;
    if(!rational_shape(&a,&b)) {r=0;goto done;}
    if(!axb_gcd(&g,&a,&b)) {r=-1;goto done;}
    if(g.n!=1 || g.d[0]!=1) {r=0;goto done;}
    *num=a; *den=b; *p=q;
    axb_free(&g);
    return 1;
done:
    axb_free(&a); axb_free(&b); axb_free(&g);
    return r;
}
static bool scalar_ok(size_t c) {
    return c<=0x10ffffu && !(c>=0xd800u && c<=0xdfffu);
}
size_t axd_char_write(unsigned char *dst, uint32_t scalar) {
    return scalar_ok(scalar) ? axd_length_write(dst,scalar) : 0;
}
bool axd_char_read(const unsigned char **p, const unsigned char *end, uint32_t *scalar) {
    const unsigned char *q=*p;
    size_t v;
    if(!axd_length_read(&q,end,&v) || !scalar_ok(v)) return false;
    *scalar=(uint32_t)v; *p=q; return true;
}
