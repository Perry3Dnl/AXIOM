#include "axiom_trace.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"FAIL %d: %s\n",__LINE__,#x); exit(1); } } while(0)
static unsigned calls;
static int op(void *c,const uint32_t a[8],const unsigned char s[16],uint32_t *h){
    (void)c; CHECK(a[0]==1 && s[0]==42); calls++; *h=17; return 1;
}
static int send_record(void *c,uint32_t h,const unsigned char *p,size_t n){
    (void)c; CHECK(h==17 && n==3 && !memcmp(p,"abc",3)); calls++; return 1;
}
static int receive_record(void *c,uint32_t h,unsigned tm,unsigned char *p,size_t cap,size_t *n){
    (void)c; CHECK(h==17 && cap>=3); calls++;
    if(tm==10) return -3;
    CHECK(tm==20); memcpy(p,"xyz",3); *n=3; return 1;
}
static int close_record(void *c,uint32_t h){(void)c;CHECK(h==17);calls++;return 1;}
static void exercise(AxHost h){
    uint32_t a[8]={1,2,3,4,5,6,7,8},handle=0;
    unsigned char schema[16]={42},out[4]={0}; size_t n=99;
    CHECK(h.dh_open(h.context,a,schema,&handle)==1 && handle==17);
    CHECK(h.dh_send(h.context,handle,(const unsigned char*)"abc",3)==1);
    CHECK(h.dh_recv(h.context,handle,10,out,sizeof out,&n)==-3 && n==99);
    CHECK(h.dh_recv(h.context,handle,20,out,sizeof out,&n)==1 && n==3 && !memcmp(out,"xyz",3));
    CHECK(h.dh_close(h.context,handle)==1);
}
int main(void){
    AxHost real={0},none={0}; AxRunResult result={0}; size_t event=0;
    const char *detail=NULL,*issue=NULL; int same=0;
    unsigned char program[]={0},buf[4096]; FILE *file=tmpfile(); CHECK(file);
    real.dh_open=op;real.dh_send=send_record;real.dh_recv=receive_record;real.dh_close=close_record;
    AxTrace *t=ax_trace_record(file,real,program,sizeof program,0);CHECK(t);
    exercise(ax_trace_host(t));CHECK(calls==5);
    CHECK(!ax_trace_finish(t,result,&event,&detail));ax_trace_free(t);
    rewind(file);size_t len=fread(buf,1,sizeof buf,file);CHECK(len>0 && len<sizeof buf);fclose(file);
    t=ax_trace_replay(buf,len,none,program,sizeof program,&same,&issue);CHECK(t && same);
    exercise(ax_trace_host(t));CHECK(calls==5);
    CHECK(!ax_trace_finish(t,result,&event,&detail));ax_trace_free(t);
    t=ax_trace_replay(buf,len,none,program,sizeof program,&same,&issue);CHECK(t);
    AxHost h=ax_trace_host(t);uint32_t args[8]={2,2,3,4,5,6,7,8},id=0;unsigned char schema[16]={42};
    CHECK(h.dh_open(h.context,args,schema,&id)==0);
    issue=ax_trace_finish(t,result,&event,&detail);
    CHECK(issue && !strcmp(issue,"F_REPLAY_DIVERGED") && event==1);ax_trace_free(t);
    puts("DHMP trace regression PASS");return 0;
}
