/* Standalone: cc -std=c11 -Wall -Wextra -Werror axiom_axd.c axiom_num.c test_axd.c -o test_axd */
#include "axiom_axd.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>

static void check(const char *decimal, const unsigned char *want, size_t n) {
    AxBig a={0}, b={0};
    assert(axb_from_decimal(&a,decimal,strlen(decimal)));
    assert(axd_int_size(&a)==n);
    unsigned char *buf=malloc(n); assert(buf);
    assert(axd_int_write(buf,&a)==n && !memcmp(buf,want,n));
    const unsigned char *p=buf;
    assert(axd_int_read(&p,buf+n,&b)==1 && p==buf+n && axb_cmp(&a,&b)==0);
    for(size_t i=0;i<n;++i) {
        AxBig c={0}; p=buf;
        assert(axd_int_read(&p,buf+i,&c)==0 && p==buf);
    }
    free(buf); axb_free(&a); axb_free(&b);
}
int main(void) {
    const unsigned char zero[]={0,0}, minus[]={1,1,1}, plus[]={0,2,0,1};
    const unsigned char big[]={0,17,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1};
    check("0",zero,sizeof zero);
    check("-1",minus,sizeof minus);
    check("256",plus,sizeof plus);
    check("340282366920938463463374607431768211456",big,sizeof big);
    const unsigned char bad[][4]={{1,0,0,0},{2,0,0,0},{0,1,0,0},{0,128,0,0}};
    for(size_t i=0;i<sizeof bad/sizeof *bad;++i) {
        const unsigned char *p=bad[i]; AxBig v={0};
        assert(axd_int_read(&p,bad[i]+4,&v)==0 && p==bad[i]);
    }
    size_t lens[]={0,127,128,16384,SIZE_MAX};
    for(size_t i=0;i<sizeof lens/sizeof *lens;++i) {
        unsigned char buf[sizeof(size_t)*8]; size_t n=axd_length_write(buf,lens[i]), v=0;
        const unsigned char *p=buf;
        assert(axd_length_read(&p,buf+n,&v) && v==lens[i] && p==buf+n);
    }
    puts("AXD scalar vectors passed");
    return 0;
}
