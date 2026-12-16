/* Record and replay of effects. Format and limits: TRACE.md. Platform-independent: no device
   access of its own; recording calls the real host, replay calls nothing but display output. */
#include "axiom_trace.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define MAX_TOKENS 12

struct AxTrace {
    int replay;
    AxHost real;                 /* recording: the real host; replay: display (write_text only) */
    /* recording */
    FILE *out; int keep_secrets; int write_error;
    /* replay */
    char *buf; size_t len, pos;
    char *tok[MAX_TOKENS]; int ntok;
    /* both */
    size_t event;                /* number of events written or consumed so far */
    const char *issue, *detail; size_t issue_event;
};

static uint64_t fnv1a64(const unsigned char *p, size_t n) {   /* identity hint, not security */
    uint64_t h=1469598103934665603ull;
    for (size_t i=0;i<n;i++) { h^=p[i]; h*=1099511628211ull; }
    return h;
}

/* ------------------------------------------------------------------ recording */
static void put_hex(AxTrace *t, const unsigned char *p, size_t n) {
    static const char digits[]="0123456789abcdef";
    if (!n) { if (fputs("-",t->out)<0) t->write_error=1; return; }
    for (size_t i=0;i<n;i++)
        if (fputc(digits[p[i]>>4],t->out)==EOF || fputc(digits[p[i]&15],t->out)==EOF) { t->write_error=1; return; }
}
static void end_line(AxTrace *t) {
    if (fputc('\n',t->out)==EOF || fflush(t->out)!=0) t->write_error=1;   /* flushed: a crash keeps the prefix */
    t->event++;
}
static int rec_out(void *c, const unsigned char *p, size_t n) {
    AxTrace *t=c; int ok=t->real.write_text(t->real.context,p,n) ? 1 : 0;
    fprintf(t->out,"out %d ",ok); put_hex(t,p,n); end_line(t);
    return ok;
}
static int rec_rnd(void *c, unsigned char *b, size_t n) {
    AxTrace *t=c; int ok=t->real.entropy && t->real.entropy(t->real.context,b,n) ? 1 : 0;
    fprintf(t->out,"rnd %d %zu ",ok,n); put_hex(t,b,ok?n:0); end_line(t);
    return ok;
}
static int rec_read(AxTrace *t, const char *kind, AxReadLine reader, int secret, unsigned char **line, size_t *n) {
    int r = reader ? reader(t->real.context,line,n) : -1;
    if (r<0) r=-1; else if (r>1) r=1;
    fprintf(t->out,"%s %d ",kind,r);
    if (r==1 && secret && !t->keep_secrets) fprintf(t->out,"* %zu",*n);
    else put_hex(t, r==1 ? *line : NULL, r==1 ? *n : 0);
    end_line(t);
    return r;
}
static int rec_line(void *c, unsigned char **line, size_t *n) { AxTrace *t=c; return rec_read(t,"line",t->real.read_line,0,line,n); }
static int rec_secret(void *c, unsigned char **line, size_t *n) { AxTrace *t=c; return rec_read(t,"secret",t->real.read_secret,1,line,n); }
static int rec_file(void *c, const char *path, const unsigned char *p, size_t n) {
    AxTrace *t=c; int r = t->real.write_file ? t->real.write_file(t->real.context,path,p,n) : -1;
    if (r<0) r=-1; else if (r>1) r=1;
    fprintf(t->out,"file %d ",r); put_hex(t,(const unsigned char*)path,strlen(path));
    fputc(' ',t->out); put_hex(t,p,n); end_line(t);
    return r;
}
static int rec_fread(void *c, const char *path, unsigned char **bytes, size_t *n) {
    AxTrace *t=c; *bytes=NULL; *n=0;
    int r = t->real.read_file ? t->real.read_file(t->real.context,path,bytes,n) : -1;
    if (r<0) r=-1; else if (r>1) r=1;
    if (r!=1) { free(*bytes); *bytes=NULL; *n=0; }
    fprintf(t->out,"fread %d ",r); put_hex(t,(const unsigned char*)path,strlen(path));
    fputc(' ',t->out); put_hex(t,r==1?*bytes:NULL,r==1?*n:0); end_line(t);
    return r;
}
static int rec_dlist(void *c, const char *path, unsigned char **bytes, size_t *n) {
    AxTrace *t=c; *bytes=NULL; *n=0;
    int r = t->real.list_dir ? t->real.list_dir(t->real.context,path,bytes,n) : -1;
    if (r<0) r=-1; else if (r>1) r=1;
    if (r!=1) { free(*bytes); *bytes=NULL; *n=0; }
    fprintf(t->out,"dlist %d ",r); put_hex(t,(const unsigned char*)path,strlen(path));
    fputc(' ',t->out); put_hex(t,r==1?*bytes:NULL,r==1?*n:0); end_line(t);
    return r;
}
static int rec_fop(void *c, unsigned op, const char *a, const char *b) {
    AxTrace *t=c; int r = t->real.file_op ? t->real.file_op(t->real.context,op,a,b) : -1;
    if (r<0) r=-1; else if (r>1) r=1;
    fprintf(t->out,"fop %d %u ",r,op); put_hex(t,(const unsigned char*)a,strlen(a));
    fputc(' ',t->out); put_hex(t,(const unsigned char*)b,strlen(b)); end_line(t);
    return r;
}
static int rec_sbeg(void *c, size_t *w, size_t *h) {
    AxTrace *t=c; int ok=t->real.screen_begin && t->real.screen_begin(t->real.context,w,h) ? 1 : 0;
    fprintf(t->out,"sbeg %d %zu %zu",ok,ok?*w:0,ok?*h:0); end_line(t);
    return ok;
}
static int rec_sread(void *c, size_t x, size_t y, size_t w, size_t h, unsigned char *rgb) {
    AxTrace *t=c; int ok=t->real.screen_read && t->real.screen_read(t->real.context,x,y,w,h,rgb) ? 1 : 0;
    fprintf(t->out,"sread %d %zu %zu %zu %zu ",ok,x,y,w,h); put_hex(t,rgb,ok?w*h*3:0); end_line(t);
    return ok;
}
/* Relay mailbox (mbo/mbs/mbr): the status is one of 1 0 -1 -2 -4 -5 (axiom_runtime.h); anything
   else is recorded as 0, which the engine treats the same way (!Io). */
static int mb_status(int r) { return r==1||r==-1||r==-2||r==-4||r==-5 ? r : 0; }
static int rec_mbo(void *c, uint32_t role, uint32_t size, const unsigned char schema[16], uint32_t corr, uint32_t *handle) {
    AxTrace *t=c; uint32_t hd=0;
    int r = t->real.mb_open ? mb_status(t->real.mb_open(t->real.context,role,size,schema,corr,&hd)) : -1;
    if (r==1) *handle=hd;
    fprintf(t->out,"mbo %d %lu %lu ",r,(unsigned long)role,(unsigned long)size); put_hex(t,schema,16);
    fprintf(t->out," %lu %lu",(unsigned long)corr,(unsigned long)(r==1?hd:0)); end_line(t);
    return r;
}
static int rec_mbs(void *c, uint32_t handle, const unsigned char *p, size_t n) {
    AxTrace *t=c; int r = t->real.mb_send ? mb_status(t->real.mb_send(t->real.context,handle,p,n)) : -1;
    fprintf(t->out,"mbs %d %lu ",r,(unsigned long)handle); put_hex(t,p,n); end_line(t);
    return r;
}
static int rec_mbr(void *c, uint32_t handle, unsigned char *b, size_t capacity, size_t *n) {
    AxTrace *t=c; size_t k=0;
    int r = t->real.mb_recv ? mb_status(t->real.mb_recv(t->real.context,handle,b,capacity,&k)) : -1;
    if (r==1 && k>capacity) r=0;
    if (r==1) *n=k;
    fprintf(t->out,"mbr %d %lu ",r,(unsigned long)handle); put_hex(t,b,r==1?k:0); end_line(t);
    return r;
}
/* Native DHMP trace: plaintext experimental service only. */
static int dh_status(int r) { return r>=-4 && r<=1 ? r : 0; }
static int rec_dho(void *c, const uint32_t args[8], const unsigned char schema[16], uint32_t *handle) {
    AxTrace *t=c; uint32_t h=0;
    int r=t->real.dh_open ? dh_status(t->real.dh_open(t->real.context,args,schema,&h)) : -1;
    if(r==1 && !h) r=0;
    if(r==1) *handle=h;
    fprintf(t->out,"dho %d",r);
    for(size_t i=0;i<8;i++) fprintf(t->out," %lu",(unsigned long)args[i]);
    fputc(' ',t->out); put_hex(t,schema,16);
    fprintf(t->out," %lu",(unsigned long)(r==1?h:0)); end_line(t);
    return r;
}
static int rec_dhs(void *c,uint32_t h,const unsigned char *p,size_t n) {
    AxTrace *t=c; int r=t->real.dh_send ? dh_status(t->real.dh_send(t->real.context,h,p,n)) : -1;
    fprintf(t->out,"dhs %d %lu ",r,(unsigned long)h); put_hex(t,p,n); end_line(t);
    return r;
}
static int rec_dhr(void *c,uint32_t h,unsigned timeout,unsigned char *p,size_t cap,size_t *n) {
    AxTrace *t=c; size_t k=0;
    int r=t->real.dh_recv ? dh_status(t->real.dh_recv(t->real.context,h,timeout,p,cap,&k)) : -1;
    if(r==1 && k>cap) r=0;
    if(r==1) *n=k;
    fprintf(t->out,"dhr %d %lu %u %zu ",r,(unsigned long)h,timeout,cap);
    put_hex(t,p,r==1?k:0); end_line(t); return r;
}
static int rec_dhc(void *c,uint32_t h) {
    AxTrace *t=c; int r=t->real.dh_close ? dh_status(t->real.dh_close(t->real.context,h)) : -1;
    fprintf(t->out,"dhc %d %lu",r,(unsigned long)h); end_line(t); return r;
}
/* Ordinary internet (http, tco/tcs/tcr/tcc). Header values are never written: the request is
   identified by method, URL and a hash of the header names and the body. */
static int net_status(int r) { return r>=-4 && r<=1 ? r : 0; }
static uint64_t http_hash(const AxHttpRequest *q) {
    uint64_t h=1469598103934665603ull;
    for (size_t i=0;i<q->header_count;i++) { const unsigned char *p=(const unsigned char*)q->names[i]; for (; *p; p++) { h^=*p; h*=1099511628211ull; } h^=0x0a; h*=1099511628211ull; }
    for (size_t i=0;i<q->body_length;i++) { h^=q->body[i]; h*=1099511628211ull; }
    return h;
}
static int rec_http(void *c, const AxHttpRequest *q, AxHttpResponse *rs) {
    AxTrace *t=c; memset(rs,0,sizeof *rs);
    int r = t->real.http ? net_status(t->real.http(t->real.context,q,rs)) : -1;
    if (r!=1) { free(rs->head); free(rs->body); memset(rs,0,sizeof *rs); }
    fprintf(t->out,"http %d ",r); put_hex(t,(const unsigned char*)q->method,strlen(q->method));
    fputc(' ',t->out); put_hex(t,(const unsigned char*)q->url,strlen(q->url));
    fprintf(t->out," %016llx %u ",(unsigned long long)http_hash(q),r==1?rs->status:0u);
    put_hex(t,rs->head,rs->head_length); fputc(' ',t->out); put_hex(t,rs->body,rs->body_length); end_line(t);
    return r;
}
static int rec_tco(void *c, const char *host, unsigned port, unsigned ms, uint32_t *handle) {
    AxTrace *t=c; uint32_t h=0;
    int r = t->real.tcp_open ? net_status(t->real.tcp_open(t->real.context,host,port,ms,&h)) : -1;
    if (r==1 && !h) r=0;
    if (r==1) *handle=h;
    fprintf(t->out,"tco %d ",r); put_hex(t,(const unsigned char*)host,strlen(host));
    fprintf(t->out," %u %u %lu",port,ms,(unsigned long)(r==1?h:0)); end_line(t);
    return r;
}
static int rec_tcs(void *c, uint32_t h, const unsigned char *p, size_t n) {
    AxTrace *t=c; int r = t->real.tcp_send ? net_status(t->real.tcp_send(t->real.context,h,p,n)) : -1;
    fprintf(t->out,"tcs %d %lu ",r,(unsigned long)h); put_hex(t,p,n); end_line(t);
    return r;
}
static int rec_tcr(void *c, uint32_t h, unsigned ms, unsigned char *b, size_t cap, size_t *n) {
    AxTrace *t=c; size_t k=0;
    int r = t->real.tcp_recv ? net_status(t->real.tcp_recv(t->real.context,h,ms,b,cap,&k)) : -1;
    if (r==1 && k>cap) r=0;
    if (r==1) *n=k;
    fprintf(t->out,"tcr %d %lu %u %zu ",r,(unsigned long)h,ms,cap); put_hex(t,b,r==1?k:0); end_line(t);
    return r;
}
static int rec_tcc(void *c, uint32_t h) {
    AxTrace *t=c; int r = t->real.tcp_close ? net_status(t->real.tcp_close(t->real.context,h)) : -1;
    fprintf(t->out,"tcc %d %lu",r,(unsigned long)h); end_line(t);
    return r;
}
/* Serving (dsv, dan). Request header values are written as "*" unless --record-secrets. */
static int rec_dsv(void *c, unsigned ms, AxServed *q) {
    AxTrace *t=c; memset(q,0,sizeof *q);
    int r = t->real.serve ? net_status(t->real.serve(t->real.context,ms,q)) : -1;
    if (r==1 && (!q->method || !q->url)) { free(q->method); free(q->url); free(q->head); free(q->body); memset(q,0,sizeof *q); r=0; }
    fprintf(t->out,"dsv %d %u %lu ",r,ms,(unsigned long)(r==1?q->id:0));
    if (r==1) {
        put_hex(t,(const unsigned char*)q->method,strlen(q->method)); fputc(' ',t->out);
        put_hex(t,(const unsigned char*)q->url,strlen(q->url)); fputc(' ',t->out);
        if (t->keep_secrets) put_hex(t,q->head,q->head_length);
        else {   /* names only */
            unsigned char *h=malloc(q->head_length+1); size_t hn=0; const unsigned char *p=q->head, *end=q->head+q->head_length;
            if (!h) t->write_error=1;
            while (h && p<end) {
                const unsigned char *nl=memchr(p,'\n',(size_t)(end-p)); if (!nl) nl=end;
                const unsigned char *colon=memchr(p,':',(size_t)(nl-p)); if (!colon) colon=nl;
                memcpy(h+hn,p,(size_t)(colon-p)); hn+=(size_t)(colon-p);
                if (colon<nl) { memcpy(h+hn,": *\r\n",5); hn+=5; }
                p=nl+1;
            }
            if (h) put_hex(t,h,hn);
            free(h);
        }
        fputc(' ',t->out); put_hex(t,q->body,q->body_length);
    } else fputs("- - - -",t->out);
    end_line(t);
    return r;
}
static uint64_t answer_hash(const AxAnswer *a) {
    AxHttpRequest q={"","",a->header_count,a->names,a->values,a->body,a->body_length,0};
    return http_hash(&q);
}
static int rec_dan(void *c, const AxAnswer *a) {
    AxTrace *t=c; int r = t->real.answer ? net_status(t->real.answer(t->real.context,a)) : -1;
    fprintf(t->out,"dan %d %lu %u %016llx",r,(unsigned long)a->id,a->status,(unsigned long long)answer_hash(a)); end_line(t);
    return r;
}
static void rec_send(void *c) {
    AxTrace *t=c; if (t->real.screen_end) t->real.screen_end(t->real.context);
    fputs("send",t->out); end_line(t);
}
static int rec_clk(void *c, uint64_t *ms) {
    AxTrace *t=c; uint64_t v=0; int ok=t->real.clock_ms && t->real.clock_ms(t->real.context,&v) ? 1 : 0;
    fprintf(t->out,"clk %d %llu",ok,(unsigned long long)(ok?v:0)); end_line(t);
    *ms=ok?v:0; return ok;
}
static int rec_offers(void *c, unsigned service) {
    AxTrace *t=c; int a=ax_host_offers(&t->real,service); if (a<0) a=0;
    fprintf(t->out,"env %u %d",service,a); end_line(t);
    return a;
}

AxTrace *ax_trace_record(FILE *out, AxHost real, const unsigned char *program, size_t length, int keep_secrets) {
    AxTrace *t=calloc(1,sizeof *t); if (!t) return NULL;
    t->real=real; t->out=out; t->keep_secrets=keep_secrets;
    if (fprintf(out,"AXTRACE 1 %zu %016llx\n",length,(unsigned long long)fnv1a64(program,length))<0) t->write_error=1;
    return t;
}

/* ------------------------------------------------------------------ replay */
static int diverge(AxTrace *t, const char *issue, const char *detail) {
    if (!t->issue) { t->issue=issue; t->detail=detail; t->issue_event=t->event; }
    return 0;
}
/* Consume the next event; it must be `kind` with `ntok` tokens (-1: any number, caller checks). */
static int next_event(AxTrace *t, const char *kind, int ntok) {
    if (t->issue) return 0;
    t->event++;
    if (t->pos>=t->len) return diverge(t,"F_REPLAY_DIVERGED","the program made an effect after the recording ended");
    char *line=t->buf+t->pos, *nl=memchr(line,'\n',t->len-t->pos);
    if (!nl) return diverge(t,"F_TRACE_FORMAT","event line is not terminated");
    *nl=0; t->pos=(size_t)(nl-t->buf)+1;
    t->ntok=0;
    for (char *s=line; ; ) {
        if (t->ntok==MAX_TOKENS) return diverge(t,"F_TRACE_FORMAT","too many fields");
        t->tok[t->ntok++]=s;
        char *sp=strchr(s,' '); if (!sp) break;
        *sp=0; s=sp+1;
    }
    if (strcmp(t->tok[0],kind)!=0) return diverge(t,"F_REPLAY_DIVERGED","the program made a different effect than recorded");
    if (ntok>=0 && t->ntok!=ntok) return diverge(t,"F_TRACE_FORMAT","wrong number of fields");
    return 1;
}
static int parse_size(const char *s, size_t *v) {
    if (!*s) return 0;
    size_t x=0;
    for (; *s; s++) { if (*s<'0'||*s>'9') return 0; unsigned d=(unsigned)(*s-'0'); if (x>(SIZE_MAX-d)/10) return 0; x=x*10+d; }
    *v=x; return 1;
}
static int parse_status(AxTrace *t, const char *s, int min, int *r) {
    if (!strcmp(s,"1")) *r=1; else if (!strcmp(s,"0")) *r=0; else if (min<0 && !strcmp(s,"-1")) *r=-1;
    else return diverge(t,"F_TRACE_FORMAT","bad status field");
    return 1;
}
static int hexval(char c) { return c>='0'&&c<='9' ? c-'0' : c>='a'&&c<='f' ? c-'a'+10 : -1; }
/* Decode a hex field ("-" is empty) into a fresh buffer with a NUL after the bytes. */
static int parse_hex(AxTrace *t, const char *s, unsigned char **p, size_t *n) {
    size_t k = strcmp(s,"-") ? strlen(s) : 0;
    if ((k&1) || (k==0 && strcmp(s,"-"))) return diverge(t,"F_TRACE_FORMAT","bad hex field");
    unsigned char *b=malloc(k/2+1); if (!b) return diverge(t,"F_MEMORY_UNAVAILABLE","replay buffer");
    for (size_t i=0;i<k/2;i++) {
        int hi=hexval(s[2*i]), lo=hexval(s[2*i+1]);
        if (hi<0||lo<0) { free(b); return diverge(t,"F_TRACE_FORMAT","bad hex field"); }
        b[i]=(unsigned char)(hi<<4|lo);
    }
    b[k/2]=0; *p=b; *n=k/2; return 1;
}
static int same_bytes(AxTrace *t, const char *hex, const unsigned char *p, size_t n, const char *detail) {
    unsigned char *b; size_t k;
    if (!parse_hex(t,hex,&b,&k)) return 0;
    int same = k==n && (n==0 || memcmp(b,p,n)==0); free(b);
    return same ? 1 : diverge(t,"F_REPLAY_DIVERGED",detail);
}
static int rep_out(void *c, const unsigned char *p, size_t n) {
    AxTrace *t=c; int ok;
    if (!next_event(t,"out",3) || !parse_status(t,t->tok[1],0,&ok)
        || !same_bytes(t,t->tok[2],p,n,"output differs from the recording")) return 0;
    if (t->real.write_text) (void)t->real.write_text(t->real.context,p,n);   /* shown only */
    return ok;
}
static int rep_rnd(void *c, unsigned char *b, size_t n) {
    AxTrace *t=c; int ok; size_t k; unsigned char *p; size_t pn;
    if (!next_event(t,"rnd",4) || !parse_status(t,t->tok[1],0,&ok)) return 0;
    if (!parse_size(t->tok[2],&k)) return diverge(t,"F_TRACE_FORMAT","bad entropy size");
    if (k!=n) return diverge(t,"F_REPLAY_DIVERGED","entropy request size differs from the recording");
    if (!parse_hex(t,t->tok[3],&p,&pn)) return 0;
    if (pn!=(ok?n:0)) { free(p); return diverge(t,"F_TRACE_FORMAT","entropy byte count does not match its size"); }
    if (ok && n) memcpy(b,p,n);
    free(p); return ok;
}
static int rep_read(AxTrace *t, const char *kind, unsigned char **line, size_t *n) {
    int r;
    if (!next_event(t,kind,-1)) return -1;
    if (t->ntok==4 && !strcmp(kind,"secret") && !strcmp(t->tok[1],"1") && !strcmp(t->tok[2],"*"))
        return diverge(t,"F_REPLAY_REDACTED","the secret line was not recorded (record with --record-secrets)"), -1;
    if (t->ntok!=3) return diverge(t,"F_TRACE_FORMAT","wrong number of fields"), -1;
    if (!parse_status(t,t->tok[1],-1,&r)) return -1;
    if (r!=1) return strcmp(t->tok[2],"-") ? (diverge(t,"F_TRACE_FORMAT","input without a line has bytes"),-1) : r;
    return parse_hex(t,t->tok[2],line,n) ? 1 : -1;
}
static int rep_line(void *c, unsigned char **line, size_t *n) { return rep_read(c,"line",line,n); }
static int rep_secret(void *c, unsigned char **line, size_t *n) { return rep_read(c,"secret",line,n); }
static int rep_file(void *c, const char *path, const unsigned char *p, size_t n) {
    AxTrace *t=c; int r;
    if (!next_event(t,"file",4) || !parse_status(t,t->tok[1],-1,&r)
        || !same_bytes(t,t->tok[2],(const unsigned char*)path,strlen(path),"file path differs from the recording")
        || !same_bytes(t,t->tok[3],p,n,"file content differs from the recording")) return -1;
    return r;   /* no file is written during replay */
}
static int rep_fread(void *c, const char *path, unsigned char **bytes, size_t *n) {
    AxTrace *t=c; int r;
    if (!next_event(t,"fread",4) || !parse_status(t,t->tok[1],-1,&r)
        || !same_bytes(t,t->tok[2],(const unsigned char*)path,strlen(path),"file path differs from the recording")) return -1;
    if (r!=1) return strcmp(t->tok[3],"-") ? (diverge(t,"F_TRACE_FORMAT","a failed file read has bytes"),-1) : r;
    return parse_hex(t,t->tok[3],bytes,n) ? 1 : -1;   /* the recorded content; the disk is not read */
}
static int rep_dlist(void *c, const char *path, unsigned char **bytes, size_t *n) {
    AxTrace *t=c; int r;
    if (!next_event(t,"dlist",4) || !parse_status(t,t->tok[1],-1,&r)
        || !same_bytes(t,t->tok[2],(const unsigned char*)path,strlen(path),"folder path differs from the recording")) return -1;
    if (r!=1) return strcmp(t->tok[3],"-") ? (diverge(t,"F_TRACE_FORMAT","a failed folder listing has names"),-1) : r;
    return parse_hex(t,t->tok[3],bytes,n) ? 1 : -1;   /* the recorded names; the disk is not read */
}
static int rep_fop(void *c, unsigned op, const char *a, const char *b) {
    AxTrace *t=c; int r; char want[16];
    snprintf(want,sizeof want,"%u",op);
    if (!next_event(t,"fop",5) || !parse_status(t,t->tok[1],-1,&r)) return -1;
    if (strcmp(t->tok[2],want)) { diverge(t,"F_REPLAY_DIVERGED","file operation differs from the recording"); return -1; }
    if (!same_bytes(t,t->tok[3],(const unsigned char*)a,strlen(a),"file path differs from the recording")
        || !same_bytes(t,t->tok[4],(const unsigned char*)b,strlen(b),"file path differs from the recording")) return -1;
    return r;   /* the recorded answer; the disk is not touched */
}
static int rep_sbeg(void *c, size_t *w, size_t *h) {
    AxTrace *t=c; int ok;
    if (!next_event(t,"sbeg",4) || !parse_status(t,t->tok[1],0,&ok)) return 0;
    if (!parse_size(t->tok[2],w) || !parse_size(t->tok[3],h)) return diverge(t,"F_TRACE_FORMAT","bad screen size");
    return ok;
}
static int rep_sread(void *c, size_t x, size_t y, size_t w, size_t h, unsigned char *rgb) {
    AxTrace *t=c; int ok; size_t v[4]; unsigned char *p; size_t pn;
    if (!next_event(t,"sread",7) || !parse_status(t,t->tok[1],0,&ok)) return 0;
    for (int i=0;i<4;i++) if (!parse_size(t->tok[2+i],&v[i])) return diverge(t,"F_TRACE_FORMAT","bad screen region");
    if (v[0]!=x||v[1]!=y||v[2]!=w||v[3]!=h) return diverge(t,"F_REPLAY_DIVERGED","screen region differs from the recording");
    if (!parse_hex(t,t->tok[6],&p,&pn)) return 0;
    if (pn!=(ok?w*h*3:0)) { free(p); return diverge(t,"F_TRACE_FORMAT","pixel byte count does not match the region"); }
    if (ok && pn) memcpy(rgb,p,pn);
    free(p); return ok;
}
static int rep_offers(void *c, unsigned service) {
    AxTrace *t=c; int a; size_t id;
    if (!next_event(t,"env",3) || !parse_status(t,t->tok[2],0,&a)) return 0;
    if (!parse_size(t->tok[1],&id)) return diverge(t,"F_TRACE_FORMAT","bad service id");
    if (id!=service) return diverge(t,"F_REPLAY_DIVERGED","environment query differs from the recording");
    return a;
}
static int parse_mb_status(AxTrace *t, const char *s, int *r) {
    static const char *const ok[]={"1","0","-1","-2","-4","-5"};
    for (int i=0;i<6;i++) if (!strcmp(s,ok[i])) { *r=atoi(s); return 1; }
    return diverge(t,"F_TRACE_FORMAT","bad relay status field");
}
static int parse_u32(const char *s, uint32_t *v) {
    size_t x; if (!parse_size(s,&x) || x>0xffffffffu) return 0;
    *v=(uint32_t)x; return 1;
}
static int rep_mbo(void *c, uint32_t role, uint32_t size, const unsigned char schema[16], uint32_t corr, uint32_t *handle) {
    AxTrace *t=c; int r; uint32_t v[4];
    if (!next_event(t,"mbo",7) || !parse_mb_status(t,t->tok[1],&r)) return 0;
    if (!parse_u32(t->tok[2],&v[0]) || !parse_u32(t->tok[3],&v[1]) || !parse_u32(t->tok[5],&v[2]) || !parse_u32(t->tok[6],&v[3]))
        return diverge(t,"F_TRACE_FORMAT","bad relay open field");
    if (v[0]!=role || v[1]!=size || v[2]!=corr) return diverge(t,"F_REPLAY_DIVERGED","relay open arguments differ from the recording");
    if (!same_bytes(t,t->tok[4],schema,16,"relay schema differs from the recording")) return 0;
    if ((r==1) != (v[3]!=0)) return diverge(t,"F_TRACE_FORMAT","relay handle does not match its status");
    if (r==1) *handle=v[3];
    return r;
}
static int rep_mbs(void *c, uint32_t handle, const unsigned char *p, size_t n) {
    AxTrace *t=c; int r; uint32_t h;
    if (!next_event(t,"mbs",4) || !parse_mb_status(t,t->tok[1],&r)) return 0;
    if (!parse_u32(t->tok[2],&h)) return diverge(t,"F_TRACE_FORMAT","bad relay handle");
    if (h!=handle) return diverge(t,"F_REPLAY_DIVERGED","relay handle differs from the recording");
    return same_bytes(t,t->tok[3],p,n,"relay record differs from the recording") ? r : 0;   /* nothing is written */
}
static int rep_mbr(void *c, uint32_t handle, unsigned char *b, size_t capacity, size_t *n) {
    AxTrace *t=c; int r; uint32_t h; unsigned char *p; size_t pn;
    if (!next_event(t,"mbr",4) || !parse_mb_status(t,t->tok[1],&r)) return 0;
    if (!parse_u32(t->tok[2],&h)) return diverge(t,"F_TRACE_FORMAT","bad relay handle");
    if (h!=handle) return diverge(t,"F_REPLAY_DIVERGED","relay handle differs from the recording");
    if (!parse_hex(t,t->tok[3],&p,&pn)) return 0;
    if (r!=1 ? pn!=0 : pn>capacity) { free(p); return diverge(t,"F_TRACE_FORMAT","relay record does not match its status"); }
    if (pn) memcpy(b,p,pn);
    free(p); if (r==1) *n=pn;
    return r;   /* served from the recording; the mailbox and its cursor are not touched */
}
static int parse_dh_status(AxTrace *t,const char *s,int *r) {
    static const char *const values[]={"-4","-3","-2","-1","0","1"};
    for(int i=0;i<6;i++) if(!strcmp(s,values[i])) {*r=i-4;return 1;}
    return diverge(t,"F_TRACE_FORMAT","bad DHMP status");
}
static int rep_dho(void *c,const uint32_t args[8],const unsigned char schema[16],uint32_t *handle) {
    AxTrace *t=c; int r; uint32_t v,h;
    if(!next_event(t,"dho",12)||!parse_dh_status(t,t->tok[1],&r)) return 0;
    for(size_t i=0;i<8;i++){
        if(!parse_u32(t->tok[2+i],&v)) return diverge(t,"F_TRACE_FORMAT","bad DHMP argument");
        if(v!=args[i]) return diverge(t,"F_REPLAY_DIVERGED","DHMP open argument differs");
    }
    if(!same_bytes(t,t->tok[10],schema,16,"DHMP schema differs")) return 0;
    if(!parse_u32(t->tok[11],&h)||(r==1)!=(h!=0)) return diverge(t,"F_TRACE_FORMAT","bad DHMP handle");
    if(r==1) *handle=h;
    return r;
}
static int rep_dhs(void *c,uint32_t h,const unsigned char *p,size_t n) {
    AxTrace *t=c; int r; uint32_t v;
    if(!next_event(t,"dhs",4)||!parse_dh_status(t,t->tok[1],&r)) return 0;
    if(!parse_u32(t->tok[2],&v)) return diverge(t,"F_TRACE_FORMAT","bad DHMP handle");
    if(v!=h) return diverge(t,"F_REPLAY_DIVERGED","DHMP handle differs");
    return same_bytes(t,t->tok[3],p,n,"DHMP payload differs")?r:0;
}
static int rep_dhr(void *c,uint32_t h,unsigned timeout,unsigned char *b,size_t cap,size_t *n) {
    AxTrace *t=c; int r; uint32_t v; size_t tm,k,pn; unsigned char *p;
    if(!next_event(t,"dhr",6)||!parse_dh_status(t,t->tok[1],&r)) return 0;
    if(!parse_u32(t->tok[2],&v)||!parse_size(t->tok[3],&tm)||!parse_size(t->tok[4],&k))
        return diverge(t,"F_TRACE_FORMAT","bad DHMP receive argument");
    if(v!=h||tm!=timeout||k!=cap) return diverge(t,"F_REPLAY_DIVERGED","DHMP receive arguments differ");
    if(!parse_hex(t,t->tok[5],&p,&pn)) return 0;
    if(r==1?pn>cap:pn!=0){free(p);return diverge(t,"F_TRACE_FORMAT","bad DHMP receive length");}
    if(r==1){if(pn) memcpy(b,p,pn);*n=pn;}
    free(p);return r;
}
static int rep_dhc(void *c,uint32_t h) {
    AxTrace *t=c; int r; uint32_t v;
    if(!next_event(t,"dhc",3)||!parse_dh_status(t,t->tok[1],&r)) return 0;
    if(!parse_u32(t->tok[2],&v)) return diverge(t,"F_TRACE_FORMAT","bad DHMP handle");
    if(v!=h) return diverge(t,"F_REPLAY_DIVERGED","DHMP close handle differs");
    return r;
}
static int parse_net_status(AxTrace *t, const char *s, int *r) {
    static const char *const values[]={"-4","-3","-2","-1","0","1"};
    for (int i=0;i<6;i++) if (!strcmp(s,values[i])) { *r=i-4; return 1; }
    return diverge(t,"F_TRACE_FORMAT","bad network status");
}
static int rep_http(void *c, const AxHttpRequest *q, AxHttpResponse *rs) {
    AxTrace *t=c; int r; size_t st; memset(rs,0,sizeof *rs);
    if (!next_event(t,"http",8) || !parse_net_status(t,t->tok[1],&r)
        || !same_bytes(t,t->tok[2],(const unsigned char*)q->method,strlen(q->method),"HTTP method differs from the recording")
        || !same_bytes(t,t->tok[3],(const unsigned char*)q->url,strlen(q->url),"URL differs from the recording")) return 0;
    char hash[17]; snprintf(hash,sizeof hash,"%016llx",(unsigned long long)http_hash(q));
    if (strcmp(t->tok[4],hash)) return diverge(t,"F_REPLAY_DIVERGED","HTTP headers or body differ from the recording");
    if (!parse_size(t->tok[5],&st) || st>999) return diverge(t,"F_TRACE_FORMAT","bad HTTP status");
    if (r!=1) return strcmp(t->tok[6],"-")||strcmp(t->tok[7],"-") ? diverge(t,"F_TRACE_FORMAT","a failed request has a response") : r;
    if (!parse_hex(t,t->tok[6],&rs->head,&rs->head_length)) return 0;
    if (!parse_hex(t,t->tok[7],&rs->body,&rs->body_length)) { free(rs->head); rs->head=NULL; return 0; }
    rs->status=(unsigned)st;
    return 1;   /* served from the recording: nothing is sent */
}
static int rep_tco(void *c, const char *host, unsigned port, unsigned ms, uint32_t *handle) {
    AxTrace *t=c; int r; uint32_t v[3];
    if (!next_event(t,"tco",6) || !parse_net_status(t,t->tok[1],&r)
        || !same_bytes(t,t->tok[2],(const unsigned char*)host,strlen(host),"TCP host differs from the recording")) return 0;
    if (!parse_u32(t->tok[3],&v[0]) || !parse_u32(t->tok[4],&v[1]) || !parse_u32(t->tok[5],&v[2])) return diverge(t,"F_TRACE_FORMAT","bad TCP open field");
    if (v[0]!=port || v[1]!=ms) return diverge(t,"F_REPLAY_DIVERGED","TCP open arguments differ from the recording");
    if ((r==1)!=(v[2]!=0)) return diverge(t,"F_TRACE_FORMAT","TCP handle does not match its status");
    if (r==1) *handle=v[2];
    return r;
}
static int rep_tcs(void *c, uint32_t h, const unsigned char *p, size_t n) {
    AxTrace *t=c; int r; uint32_t v;
    if (!next_event(t,"tcs",4) || !parse_net_status(t,t->tok[1],&r)) return 0;
    if (!parse_u32(t->tok[2],&v)) return diverge(t,"F_TRACE_FORMAT","bad TCP handle");
    if (v!=h) return diverge(t,"F_REPLAY_DIVERGED","TCP handle differs from the recording");
    return same_bytes(t,t->tok[3],p,n,"TCP data differs from the recording") ? r : 0;
}
static int rep_tcr(void *c, uint32_t h, unsigned ms, unsigned char *b, size_t cap, size_t *n) {
    AxTrace *t=c; int r; uint32_t v; size_t tm,k,pn; unsigned char *p;
    if (!next_event(t,"tcr",6) || !parse_net_status(t,t->tok[1],&r)) return 0;
    if (!parse_u32(t->tok[2],&v) || !parse_size(t->tok[3],&tm) || !parse_size(t->tok[4],&k)) return diverge(t,"F_TRACE_FORMAT","bad TCP receive field");
    if (v!=h || tm!=ms || k!=cap) return diverge(t,"F_REPLAY_DIVERGED","TCP receive arguments differ from the recording");
    if (!parse_hex(t,t->tok[5],&p,&pn)) return 0;
    if (r==1 ? pn>cap : pn!=0) { free(p); return diverge(t,"F_TRACE_FORMAT","bad TCP receive length"); }
    if (r==1) { if (pn) memcpy(b,p,pn); *n=pn; }
    free(p); return r;
}
static int rep_tcc(void *c, uint32_t h) {
    AxTrace *t=c; int r; uint32_t v;
    if (!next_event(t,"tcc",3) || !parse_net_status(t,t->tok[1],&r)) return 0;
    if (!parse_u32(t->tok[2],&v)) return diverge(t,"F_TRACE_FORMAT","bad TCP handle");
    if (v!=h) return diverge(t,"F_REPLAY_DIVERGED","TCP close handle differs from the recording");
    return r;
}
static int rep_dsv(void *c, unsigned ms, AxServed *q) {
    AxTrace *t=c; int r; size_t m; uint32_t id; memset(q,0,sizeof *q);
    if (!next_event(t,"dsv",8) || !parse_net_status(t,t->tok[1],&r)) return 0;
    if (!parse_size(t->tok[2],&m) || !parse_u32(t->tok[3],&id)) return diverge(t,"F_TRACE_FORMAT","bad serve field");
    if (m!=ms) return diverge(t,"F_REPLAY_DIVERGED","serve timeout differs from the recording");
    if (r!=1) return r;
    unsigned char *mp=NULL, *up=NULL; size_t mn, un;
    if (!parse_hex(t,t->tok[4],&mp,&mn)) return 0;
    if (!parse_hex(t,t->tok[5],&up,&un)) { free(mp); return 0; }
    if (!parse_hex(t,t->tok[6],&q->head,&q->head_length) || !parse_hex(t,t->tok[7],&q->body,&q->body_length)) { free(mp); free(up); free(q->head); memset(q,0,sizeof *q); return 0; }
    q->method=malloc(mn+1); q->url=malloc(un+1);
    if (!q->method || !q->url) { free(q->method); free(q->url); free(mp); free(up); free(q->head); free(q->body); memset(q,0,sizeof *q); return 0; }
    memcpy(q->method,mp,mn); q->method[mn]=0; memcpy(q->url,up,un); q->url[un]=0; free(mp); free(up);
    q->id=id; return 1;
}
static int rep_dan(void *c, const AxAnswer *a) {
    AxTrace *t=c; int r; uint32_t id; size_t st;
    if (!next_event(t,"dan",5) || !parse_net_status(t,t->tok[1],&r)) return 0;
    if (!parse_u32(t->tok[2],&id) || !parse_size(t->tok[3],&st)) return diverge(t,"F_TRACE_FORMAT","bad answer field");
    char hash[17]; snprintf(hash,sizeof hash,"%016llx",(unsigned long long)answer_hash(a));
    if (id!=a->id || st!=a->status || strcmp(t->tok[4],hash)) return diverge(t,"F_REPLAY_DIVERGED","the answer differs from the recording");
    return r;
}
static void rep_send(void *c) { (void)next_event(c,"send",1); }
static int rep_clk(void *c, uint64_t *ms) {
    AxTrace *t=c; int ok; size_t v;
    if (!next_event(t,"clk",3) || !parse_status(t,t->tok[1],0,&ok)) return 0;
    if (!parse_size(t->tok[2],&v)) return diverge(t,"F_TRACE_FORMAT","bad clock reading");
    *ms=(uint64_t)v; return ok;
}

AxTrace *ax_trace_replay(const unsigned char *trace, size_t trace_length, AxHost display,
                         const unsigned char *program, size_t length, int *same_program, const char **issue) {
    *issue="F_MEMORY_UNAVAILABLE";
    AxTrace *t=calloc(1,sizeof *t); if (!t) return NULL;
    t->buf=malloc(trace_length+1); if (!t->buf) { free(t); return NULL; }
    if (trace_length) memcpy(t->buf,trace,trace_length);
    t->buf[trace_length]=0; t->len=trace_length; t->replay=1; t->real=display;
    if (memchr(t->buf,0,trace_length)) { *issue="F_TRACE_FORMAT"; ax_trace_free(t); return NULL; }
    char *nl=strchr(t->buf,'\n'); size_t n; unsigned long long h;
    char magic[16]; char hash[17]; int used=0;
    if (!nl || sscanf(t->buf,"%15s 1 %zu %16[0-9a-f]%n",magic,&n,hash,&used)!=3 || strcmp(magic,"AXTRACE")
        || t->buf+used!=nl || strlen(hash)!=16) { *issue="F_TRACE_FORMAT"; ax_trace_free(t); return NULL; }
    h=strtoull(hash,NULL,16);
    *same_program = n==length && h==(unsigned long long)fnv1a64(program,length);
    t->pos=(size_t)(nl-t->buf)+1; *issue=NULL;
    return t;
}

AxHost ax_trace_host(AxTrace *t) {
    AxHost h;
    memset(&h,0,sizeof h);
    h.context=t;
    if (t->replay) { h.write_text=rep_out; h.entropy=rep_rnd; h.screen_begin=rep_sbeg; h.screen_read=rep_sread;
                     h.screen_end=rep_send; h.read_line=rep_line; h.read_secret=rep_secret; h.write_file=rep_file; h.read_file=rep_fread; h.list_dir=rep_dlist; h.file_op=rep_fop; h.offers=rep_offers; h.clock_ms=rep_clk;
                     h.mb_open=rep_mbo; h.mb_send=rep_mbs; h.mb_recv=rep_mbr;
                     h.dh_open=rep_dho; h.dh_send=rep_dhs; h.dh_recv=rep_dhr; h.dh_close=rep_dhc;
                     h.http=rep_http; h.tcp_open=rep_tco; h.tcp_send=rep_tcs; h.tcp_recv=rep_tcr; h.tcp_close=rep_tcc;
                     h.serve=rep_dsv; h.answer=rep_dan; }
    else { h.write_text=rec_out; h.entropy=rec_rnd; h.screen_begin=rec_sbeg; h.screen_read=rec_sread;
           h.screen_end=rec_send; h.read_line=rec_line; h.read_secret=rec_secret; h.write_file=rec_file; h.read_file=rec_fread; h.list_dir=rec_dlist; h.file_op=rec_fop; h.offers=rec_offers; h.clock_ms=rec_clk;
           h.mb_open=rec_mbo; h.mb_send=rec_mbs; h.mb_recv=rec_mbr;
           h.dh_open=rec_dho; h.dh_send=rec_dhs; h.dh_recv=rec_dhr; h.dh_close=rec_dhc;
           h.http=rec_http; h.tcp_open=rec_tco; h.tcp_send=rec_tcs; h.tcp_recv=rec_tcr; h.tcp_close=rec_tcc;
           h.serve=rec_dsv; h.answer=rec_dan; }
    return h;   /* every service offered: a missing real service is recorded as its denial */
}

const char *ax_trace_finish(AxTrace *t, AxRunResult r, size_t *event, const char **detail) {
    const char *failure = r.status==AX_RUN_FAILURE && r.failure ? r.failure : "";
    if (!t->replay) {
        fprintf(t->out,"end %d ",(int)r.status); put_hex(t,(const unsigned char*)failure,strlen(failure));
        fprintf(t->out," %zu",r.instruction); end_line(t);
        if (t->write_error) { *event=t->event; *detail="the trace file could not be written completely"; return "F_TRACE_WRITE"; }
        return NULL;
    }
    size_t k; const char *before=t->issue; int at_end=t->pos>=t->len;
    if (next_event(t,"end",4)) {
        char status[24]; snprintf(status,sizeof status,"%d",(int)r.status);
        if (!parse_size(t->tok[3],&k)) diverge(t,"F_TRACE_FORMAT","bad end instruction");
        else if (strcmp(t->tok[1],status) || k!=r.instruction)
            diverge(t,"F_REPLAY_DIVERGED","the run ended with another result than recorded");
        if (!t->issue) same_bytes(t,t->tok[2],(const unsigned char*)failure,strlen(failure),"the run ended with another failure than recorded");
        if (!t->issue && t->pos<t->len) { t->event++; diverge(t,"F_TRACE_FORMAT","events after the end event"); }
    } else if (!before && t->issue && !strcmp(t->issue,"F_REPLAY_DIVERGED")) {
        t->detail = at_end ? "the recording has no end event (truncated)" : "the run ended before the recording did";
    }
    if (!t->issue) return NULL;
    *event=t->issue_event; *detail=t->detail; return t->issue;
}

void ax_trace_free(AxTrace *t) {
    if (!t) return;
    free(t->buf); free(t);
}
