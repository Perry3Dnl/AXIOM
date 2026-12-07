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
static void rationals(void) {
    const unsigned char good[]={1,1,7,0,1,3};
    AxBig a={0}, b={0};
    const unsigned char *p=good;
    assert(axd_rat_read(&p,good+sizeof good,&a,&b)==1 && p==good+sizeof good);
    int64_t n,d;
    assert(axb_to_i64(&a,&n) && n==-7 && axb_to_i64(&b,&d) && d==3);
    unsigned char buf[sizeof good];
    assert(axd_rat_write(buf,&a,&b)==sizeof good && !memcmp(buf,good,sizeof good));
    axb_free(&a); axb_free(&b);
    for(size_t i=0;i<sizeof good;i++) {
        p=good;
        assert(axd_rat_read(&p,good+i,&a,&b)==0 && p==good);
    }
    const unsigned char bad[][6]={{0,1,2,0,1,4},{0,1,3,1,1,2},{0,1,3,0,1,1},{0,1,3,0,0,0},{0,0,0,1,2,0}};
    for(size_t i=0;i<sizeof bad/sizeof *bad;i++) {
        p=bad[i]; assert(axd_rat_read(&p,bad[i]+6,&a,&b)==0 && p==bad[i]);
    }
}
static void characters(void) {
    const uint32_t good[]={0,127,128,0xd7ff,0xe000,0x1f600,0x10ffff};
    for(size_t i=0;i<sizeof good/sizeof *good;i++) {
        unsigned char buf[8]; uint32_t v=0;
        size_t n=axd_char_write(buf,good[i]); const unsigned char *p=buf;
        assert(n && axd_char_read(&p,buf+n,&v) && v==good[i] && p==buf+n);
    }
    const uint32_t bad[]={0xd800,0xdfff,0x110000,UINT32_MAX};
    for(size_t i=0;i<sizeof bad/sizeof *bad;i++) {
        unsigned char buf[8]; uint32_t v=0;
        assert(!axd_char_write(buf,bad[i]));
        size_t n=axd_length_write(buf,bad[i]); const unsigned char *p=buf;
        assert(!axd_char_read(&p,buf+n,&v) && p==buf);
    }
}
int main(void) {
    rationals();
    characters();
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
