/* Ordinary internet for the console host: allowlist, URL parsing, TCP, and HTTP/1.1 with TLS.
   See axiom_web.h and docs/INTERNET.md. The engine has already checked every argument's shape. */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "axiom_web.h"
#include "axiom_crypto.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <winhttp.h>
typedef SOCKET Sock;
#define BAD_SOCK INVALID_SOCKET
#define close_sock closesocket
static int net_init(void) { static int done; if (!done) { WSADATA w; if (WSAStartup(MAKEWORD(2,2),&w)!=0) return 0; done=1; } return 1; }
static int nonblock(Sock s, int on) { u_long v=(u_long)on; return ioctlsocket(s,FIONBIO,&v)==0; }
static int would_block(void) { int e=WSAGetLastError(); return e==WSAEWOULDBLOCK||e==WSAEINPROGRESS||e==WSAEINTR; }
static uint64_t now_ms(void) { return GetTickCount64(); }
#else
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/select.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <netdb.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <time.h>
typedef int Sock;
#define BAD_SOCK (-1)
#define close_sock close
static int net_init(void) { return 1; }
static int nonblock(Sock s, int on) { int f=fcntl(s,F_GETFL); return f>=0 && fcntl(s,F_SETFL,on?(f|O_NONBLOCK):(f&~O_NONBLOCK))==0; }
static int would_block(void) { return errno==EAGAIN||errno==EWOULDBLOCK||errno==EINPROGRESS||errno==EINTR; }
static uint64_t now_ms(void) { struct timespec t; if (clock_gettime(CLOCK_MONOTONIC,&t)!=0) return 0; return (uint64_t)t.tv_sec*1000u+(uint64_t)t.tv_nsec/1000000u; }
#if !defined(AX_NO_TLS)
#include <openssl/ssl.h>
#include <openssl/err.h>
#include <openssl/x509v3.h>
#define AX_OPENSSL 1
#endif
#endif

enum { MAX_HEAD = 64*1024, MAX_BODY = 32*1024*1024, MAX_TCP = 64 };

/* ------------------------------------------------------------------ authority */
static int lower(int c) { return c>='A'&&c<='Z' ? c+32 : c; }
static int same_host(const char *a, size_t an, const char *b) {
    size_t bn=strlen(b); if (an!=bn) return 0;
    for (size_t i=0;i<an;i++) if (lower((unsigned char)a[i])!=lower((unsigned char)b[i])) return 0;
    return 1;
}
int ax_web_allowed(const char *host, unsigned port) {
    const char *list=getenv("AXIOM_NET");
    if (!list) return 0;
    const char *p=list;
    while (*p) {
        while (*p==','||*p==' '||*p=='\t') p++;
        const char *s=p; while (*p && *p!=',' && *p!=' ' && *p!='\t') p++;
        size_t n=(size_t)(p-s); if (!n) continue;
        if (n==1 && *s=='*') return 1;
        const char *h=s; size_t hn=n; long want=-1;
        if (*s=='[') {                                    /* [v6] or [v6]:port */
            const char *close=memchr(s,']',n); if (!close) continue;
            h=s+1; hn=(size_t)(close-s-1);
            if (close+1<s+n) { if (close[1]!=':') continue; want=strtol(close+2,NULL,10); }
        } else {
            const char *colon=NULL; for (const char *q=s;q<s+n;q++) if (*q==':') colon=q;
            if (colon && memchr(s,':',(size_t)(colon-s))==NULL) { hn=(size_t)(colon-s); want=strtol(colon+1,NULL,10); }
        }
        if (same_host(h,hn,host) && (want<0 || (unsigned long)want==port)) return 1;
    }
    return 0;
}
int ax_web_configured(void) { const char *v=getenv("AXIOM_NET"); return v && *v; }
const char *ax_web_tls(void) {
#ifdef _WIN32
    return "winhttp";
#elif defined(AX_OPENSSL)
    return "openssl";
#else
    return "none";
#endif
}

/* ------------------------------------------------------------------ URL */
typedef struct { int https; char host[256]; unsigned port; const char *target; int default_port; } Url;
/* scheme://host[:port][/path][?query][#fragment]; no user info. 1 ok, 0 bad. */
static int parse_url(const char *url, Url *u) {
    memset(u,0,sizeof *u);
    const char *p;
    if (!strncmp(url,"https://",8) || !strncmp(url,"HTTPS://",8)) { u->https=1; p=url+8; }
    else if (!strncmp(url,"http://",7) || !strncmp(url,"HTTP://",7)) p=url+7;
    else {
        size_t k=0; while (url[k] && url[k]!=':') k++;
        if (k==5 && same_host(url,5,"https") && !strncmp(url+5,"://",3)) { u->https=1; p=url+8; }
        else if (k==4 && same_host(url,4,"http") && !strncmp(url+4,"://",3)) p=url+7;
        else return 0;
    }
    const char *end=p; while (*end && *end!='/' && *end!='?' && *end!='#') end++;
    if (memchr(p,'@',(size_t)(end-p))) return 0;
    const char *hs=p, *he; const char *portp=NULL;
    if (*p=='[') { he=memchr(p,']',(size_t)(end-p)); if (!he) return 0; hs=p+1; if (he+1<end) { if (he[1]!=':') return 0; portp=he+2; } }
    else { he=memchr(p,':',(size_t)(end-p)); if (he) portp=he+1; else he=end; }
    size_t hn=(size_t)(he-hs); if (!hn || hn>=sizeof u->host) return 0;
    for (size_t i=0;i<hn;i++) { char c=hs[i]; if (!((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||c=='-'||c=='.'||c==':'||c=='_'||c=='%')) return 0; }
    memcpy(u->host,hs,hn); u->host[hn]=0;
    if (portp) {
        unsigned long v=0; const char *q=portp; if (q==end) return 0;
        for (;q<end;q++) { if (*q<'0'||*q>'9') return 0; v=v*10+(unsigned long)(*q-'0'); if (v>65535) return 0; }
        if (!v) return 0;
        u->port=(unsigned)v;
    } else u->port = u->https ? 443 : 80;
    u->default_port = u->port == (u->https ? 443u : 80u);
    u->target=end;
    return 1;
}

/* ------------------------------------------------------------------ connections */
typedef struct {
    Sock s;
#ifdef AX_OPENSSL
    SSL *ssl;
#endif
} Conn;
static int wait_sock(Sock s, int writing, uint64_t end) {   /* 1 ready, 0 timeout, -1 error */
#ifndef _WIN32
    if (s<0 || s>=FD_SETSIZE) return -1;
#endif
    uint64_t now=now_ms(); if (now>=end) return 0;
    uint64_t ms=end-now; struct timeval tv; tv.tv_sec=(long)(ms/1000); tv.tv_usec=(long)((ms%1000)*1000);
    fd_set set, errs; FD_ZERO(&set); FD_ZERO(&errs); FD_SET(s,&set); FD_SET(s,&errs);
#ifdef _WIN32
    int nfds=0;
#else
    int nfds=s+1;
#endif
    int r=select(nfds,writing?NULL:&set,writing?&set:NULL,&errs,&tv);
    if (r==0) return 0;            /* the time is up (Windows may wake a tick early: still a timeout) */
    return r>0 && FD_ISSET(s,&set) ? 1 : -1;
}
/* Resolve and connect within the deadline: 1 ok, 0 I/O. */
static int tcp_connect(const char *host, unsigned port, uint64_t end, Sock *out) {
    if (!net_init()) return 0;
    char ps[8]; snprintf(ps,sizeof ps,"%u",port);
    struct addrinfo hints, *res=NULL; memset(&hints,0,sizeof hints);
    hints.ai_family=AF_UNSPEC; hints.ai_socktype=SOCK_STREAM; hints.ai_protocol=IPPROTO_TCP;
    if (getaddrinfo(host,ps,&hints,&res)!=0 || !res) return 0;
    int ok=0;
    for (struct addrinfo *a=res; a && !ok; a=a->ai_next) {
        Sock s=socket(a->ai_family,a->ai_socktype,a->ai_protocol);
        if (s==BAD_SOCK) continue;
        if (!nonblock(s,1)) { close_sock(s); continue; }
        int r=connect(s,a->ai_addr,(int)a->ai_addrlen);
        if (r!=0) {
            if (!would_block() || wait_sock(s,1,end)<=0) { close_sock(s); continue; }
            int err=0; socklen_t len=sizeof err;
            if (getsockopt(s,SOL_SOCKET,SO_ERROR,(char*)&err,&len)!=0 || err) { close_sock(s); continue; }
        }
        int one=1; (void)setsockopt(s,IPPROTO_TCP,TCP_NODELAY,(const char*)&one,sizeof one);
        *out=s; ok=1;
    }
    freeaddrinfo(res);
    return ok;
}
static int raw_send(Sock s, const unsigned char *p, size_t n, uint64_t end) {
    while (n) {
        int chunk = n>65536 ? 65536 : (int)n;
#ifdef _WIN32
        int k=send(s,(const char*)p,chunk,0);
#else
        ssize_t k=send(s,p,(size_t)chunk,MSG_NOSIGNAL);
#endif
        if (k>0) { p+=k; n-=(size_t)k; continue; }
        if (k<0 && would_block() && wait_sock(s,1,end)>0) continue;
        return 0;
    }
    return 1;
}
/* >0 bytes, 0 closed by the peer, -1 error, -3 timeout. */
static long raw_recv(Sock s, unsigned char *p, size_t cap, uint64_t end) {
    for (;;) {
        int chunk = cap>65536 ? 65536 : (int)cap;
#ifdef _WIN32
        int k=recv(s,(char*)p,chunk,0);
#else
        ssize_t k=recv(s,p,(size_t)chunk,0);
#endif
        if (k>=0) return (long)k;
        if (!would_block()) return -1;
        int w=wait_sock(s,0,end);
        if (w<=0) return w==0 ? -3 : -1;
    }
}

#ifdef AX_OPENSSL
static SSL_CTX *tls_ctx(void) {
    static SSL_CTX *ctx; static int tried;
    if (ctx || tried) return ctx;
    tried=1;
    SSL_CTX *c=SSL_CTX_new(TLS_client_method());
    if (!c) return NULL;
    SSL_CTX_set_min_proto_version(c,TLS1_2_VERSION);
    SSL_CTX_set_verify(c,SSL_VERIFY_PEER,NULL);
    if (SSL_CTX_set_default_verify_paths(c)!=1) ERR_clear_error();
    const char *extra=getenv("AXIOM_NET_CA");
    if (extra && *extra && SSL_CTX_load_verify_locations(c,extra,NULL)!=1) { SSL_CTX_free(c); return NULL; }
    SSL_CTX_set_mode(c,SSL_MODE_ACCEPT_MOVING_WRITE_BUFFER|SSL_MODE_ENABLE_PARTIAL_WRITE);
    return ctx=c;
}
/* Wait for what OpenSSL asked for after a WANT_READ / WANT_WRITE. */
static int tls_wait(Conn *c, int r, uint64_t end) {
    int e=SSL_get_error(c->ssl,r);
    if (e==SSL_ERROR_WANT_READ) return wait_sock(c->s,0,end)>0;
    if (e==SSL_ERROR_WANT_WRITE) return wait_sock(c->s,1,end)>0;
    return 0;
}
static int tls_start(Conn *c, const char *host, uint64_t end) {
    SSL_CTX *ctx=tls_ctx(); if (!ctx) return 0;
    c->ssl=SSL_new(ctx); if (!c->ssl) return 0;
    if (SSL_set_fd(c->ssl,c->s)!=1) return 0;
    unsigned char ip[16];
    int literal = inet_pton(AF_INET,host,ip)==1 || inet_pton(AF_INET6,host,ip)==1;
    if (literal) { if (X509_VERIFY_PARAM_set1_ip_asc(SSL_get0_param(c->ssl),host)!=1) return 0; }
    else if (SSL_set_tlsext_host_name(c->ssl,host)!=1 || SSL_set1_host(c->ssl,host)!=1) return 0;
    for (;;) {
        int r=SSL_connect(c->ssl);
        if (r==1) return SSL_get_verify_result(c->ssl)==X509_V_OK;
        if (!tls_wait(c,r,end)) { ERR_clear_error(); return 0; }
    }
}
#endif
static void conn_close(Conn *c) {
#ifdef AX_OPENSSL
    if (c->ssl) { (void)SSL_shutdown(c->ssl); SSL_free(c->ssl); c->ssl=NULL; ERR_clear_error(); }
#endif
    if (c->s!=BAD_SOCK) { close_sock(c->s); c->s=BAD_SOCK; }
}
static int conn_send(Conn *c, const unsigned char *p, size_t n, uint64_t end) {
#ifdef AX_OPENSSL
    if (c->ssl) {
        while (n) {
            int k=SSL_write(c->ssl,p,n>65536?65536:(int)n);
            if (k>0) { p+=k; n-=(size_t)k; continue; }
            if (!tls_wait(c,k,end)) { ERR_clear_error(); return 0; }
        }
        return 1;
    }
#endif
    return raw_send(c->s,p,n,end);
}
static long conn_recv(Conn *c, unsigned char *p, size_t cap, uint64_t end) {
#ifdef AX_OPENSSL
    if (c->ssl) {
        for (;;) {
            int k=SSL_read(c->ssl,p,cap>65536?65536:(int)cap);
            if (k>0) return k;
            int e=SSL_get_error(c->ssl,k);
            if (e==SSL_ERROR_ZERO_RETURN) return 0;
            if (e==SSL_ERROR_SYSCALL && ERR_peek_error()==0) { ERR_clear_error(); return 0; }   /* closed without close_notify */
            if (e==SSL_ERROR_SSL) {
                unsigned long er=ERR_peek_error(); ERR_clear_error();
#ifdef SSL_R_UNEXPECTED_EOF_WHILE_READING
                if (ERR_GET_REASON(er)==SSL_R_UNEXPECTED_EOF_WHILE_READING) return 0;
#endif
                (void)er; return -1;
            }
            if (!tls_wait(c,k,end)) { ERR_clear_error(); return now_ms()>=end ? -3 : -1; }
        }
    }
#endif
    return raw_recv(c->s,p,cap,end);
}

/* ------------------------------------------------------------------ growable buffer */
typedef struct { unsigned char *p; size_t n, cap; int ok; } WBuf;
static void wput(WBuf *b, const void *s, size_t n) {
    if (!b->ok) return;
    if (b->n+n+1>b->cap) {
        size_t cap=b->cap?b->cap:1024; while (cap<b->n+n+1) cap*=2;
        unsigned char *m=realloc(b->p,cap); if (!m) { b->ok=0; return; }
        b->p=m; b->cap=cap;
    }
    memcpy(b->p+b->n,s,n); b->n+=n; b->p[b->n]=0;
}
static void wputs(WBuf *b, const char *s) { wput(b,s,strlen(s)); }
#ifdef _WIN32
static int wreserve(WBuf *b, size_t more) {   /* room for more bytes after n (and a NUL) */
    if (!b->ok) return 0;
    if (b->n+more+1<=b->cap) return 1;
    size_t cap=b->cap?b->cap:1024; while (cap<b->n+more+1) cap*=2;
    unsigned char *m=realloc(b->p,cap); if (!m) { b->ok=0; return 0; }
    b->p=m; b->cap=cap; return 1;
}
#endif

/* ------------------------------------------------------------------ TCP handles */
typedef struct { uint32_t id; Conn c; } Slot;
static Slot slots[MAX_TCP];
static uint32_t next_id=0x40000001u;   /* stream handles: 0x40000000 and up (the engine routes by range) */
static Slot *slot_of(uint32_t h) { for (int i=0;i<MAX_TCP;i++) if (slots[i].id==h && h) return &slots[i]; return NULL; }

/* An optional CONNECT proxy (AXIOM_NET_PROXY=http://host:port). 1 ok, 0 I/O, -2 bad setting. */
static int open_route(const char *host, unsigned port, uint64_t end, Sock *out) {
    const char *proxy=getenv("AXIOM_NET_PROXY");
    if (!proxy || !*proxy) return tcp_connect(host,port,end,out);
    Url pu; if (!parse_url(proxy,&pu) || pu.https) return -2;
    Sock s; if (!tcp_connect(pu.host,pu.port,end,&s)) return 0;
    char req[640]; int brackets=strchr(host,':')!=NULL;
    snprintf(req,sizeof req,"CONNECT %s%s%s:%u HTTP/1.1\r\nHost: %s%s%s:%u\r\n\r\n",
             brackets?"[":"",host,brackets?"]":"",port,brackets?"[":"",host,brackets?"]":"",port);
    if (!raw_send(s,(const unsigned char*)req,strlen(req),end)) { close_sock(s); return 0; }
    unsigned char head[4096]; size_t n=0;
    while (n<sizeof head-1) {                                  /* byte by byte: nothing past the blank line */
        long k=raw_recv(s,head+n,1,end); if (k<=0) { close_sock(s); return 0; }
        n++; head[n]=0;
        if (n>=4 && !memcmp(head+n-4,"\r\n\r\n",4)) break;
    }
    if (n<12 || memcmp(head,"HTTP/1.",7) || head[9]!='2') { close_sock(s); return 0; }
    *out=s; return 1;
}

int ax_web_tcp_open(void *context, const char *host, unsigned port, unsigned timeout_ms, uint32_t *handle) {
    (void)context;
    if (!ax_web_allowed(host,port)) return -1;
    Slot *free_slot=NULL; for (int i=0;i<MAX_TCP;i++) if (!slots[i].id) { free_slot=&slots[i]; break; }
    if (!free_slot) return -2;
    Sock s; int r=open_route(host,port,now_ms()+timeout_ms,&s);
    if (r!=1) return r;
    free_slot->c.s=s;
#ifdef AX_OPENSSL
    free_slot->c.ssl=NULL;
#endif
    free_slot->id=next_id++; *handle=free_slot->id;
    return 1;
}
int ax_web_tcp_send(void *context, uint32_t handle, const unsigned char *bytes, size_t n) {
    (void)context; Slot *s=slot_of(handle); if (!s) return -2;
    return conn_send(&s->c,bytes,n,now_ms()+60000) ? 1 : 0;
}
int ax_web_tcp_recv(void *context, uint32_t handle, unsigned timeout_ms, unsigned char *buffer, size_t capacity, size_t *n) {
    (void)context; Slot *s=slot_of(handle); if (!s) return -2;
    long k=conn_recv(&s->c,buffer,capacity,now_ms()+timeout_ms);
    if (k==-3) return -3;
    if (k<0) return 0;
    *n=(size_t)k; return 1;
}
int ax_web_tcp_close(void *context, uint32_t handle) {
    (void)context; Slot *s=slot_of(handle); if (!s) return -2;
    conn_close(&s->c); s->id=0; return 1;
}
void ax_web_shutdown(void) {
    ax_dm_shutdown(3000);
    for (int i=0;i<MAX_TCP;i++) if (slots[i].id) { conn_close(&slots[i].c); slots[i].id=0; }
}

/* ------------------------------------------------------------------ HTTP */
static int has_header(const AxHttpRequest *rq, const char *name) {
    for (size_t i=0;i<rq->header_count;i++) if (same_host(rq->names[i],strlen(rq->names[i]),name)) return 1;
    return 0;
}

#ifndef _WIN32
/* Find "\r\n\r\n"; returns the offset after it or 0. */
static size_t head_end(const unsigned char *p, size_t n) {
    for (size_t i=3;i<n;i++) if (p[i]=='\n' && p[i-1]=='\r' && p[i-2]=='\n' && p[i-3]=='\r') return i+1;
    return 0;
}
/* Value of a header (case-insensitive name) inside head[0..n), NUL-terminated into out. */
static int header_value(const unsigned char *head, size_t n, const char *name, char *out, size_t cap) {
    size_t nl=strlen(name); const unsigned char *p=head, *end=head+n;
    while (p<end) {
        const unsigned char *e=memchr(p,'\n',(size_t)(end-p)); if (!e) e=end;
        if ((size_t)(e-p)>nl && p[nl]==':' && same_host((const char*)p,nl,name)) {
            const unsigned char *v=p+nl+1, *ve=e; while (v<ve && (*v==' '||*v=='\t')) v++;
            while (ve>v && (ve[-1]=='\r'||ve[-1]==' '||ve[-1]=='\t')) ve--;
            size_t k=(size_t)(ve-v); if (k>=cap) k=cap-1; memcpy(out,v,k); out[k]=0; return 1;
        }
        p=e+1;
    }
    return 0;
}
typedef struct { Conn c; unsigned char *buf; size_t n, pos; uint64_t end; } Reader;
/* Make at least want bytes available at pos (fewer only at end of stream). -1 error, -3 timeout. */
static int fill(Reader *r, size_t want, WBuf *store) {
    while (r->n-r->pos<want) {
        unsigned char tmp[16384]; long k=conn_recv(&r->c,tmp,sizeof tmp,r->end);
        if (k==0) return 0;
        if (k<0) return (int)k;
        if (r->pos>0 && r->pos==r->n) { store->n=0; r->pos=0; r->n=0; }
        wput(store,tmp,(size_t)k); if (!store->ok) return -1;
        r->buf=store->p; r->n=store->n;
        if (r->n-r->pos > MAX_BODY+MAX_HEAD) return -2;
    }
    return 1;
}
static int status_of(int k) { return k==-2 ? -2 : 0; }   /* timeouts are I/O for http */
static int http_exchange(const AxHttpRequest *rq, AxHttpResponse *rs) {
    Url u; if (!parse_url(rq->url,&u)) return -2;
    if (!ax_web_allowed(u.host,u.port)) return -1;
#ifndef AX_OPENSSL
    if (u.https) return 0;
#endif
    uint64_t end=now_ms()+rq->timeout_ms;
    Reader r; memset(&r,0,sizeof r); r.end=end; r.c.s=BAD_SOCK;
    int o=open_route(u.host,u.port,end,&r.c.s); if (o!=1) return o;
#ifdef AX_OPENSSL
    if (u.https && !tls_start(&r.c,u.host,end)) { conn_close(&r.c); return 0; }
#endif
    WBuf q={NULL,0,0,1}; char line[512];
    const char *target = *u.target=='/' ? u.target : NULL;
    size_t tn = target ? strcspn(target,"#") : 0;
    wputs(&q,rq->method); wputs(&q," ");
    if (target) wput(&q,target,tn); else { wputs(&q,"/"); if (*u.target=='?') wput(&q,u.target,strcspn(u.target,"#")); }
    wputs(&q," HTTP/1.1\r\nHost: ");
    int v6=strchr(u.host,':')!=NULL;
    wputs(&q,v6?"[":""); wputs(&q,u.host); wputs(&q,v6?"]":"");
    if (!u.default_port) { snprintf(line,sizeof line,":%u",u.port); wputs(&q,line); }
    wputs(&q,"\r\n");
    if (!has_header(rq,"user-agent")) wputs(&q,"User-Agent: axiom-host\r\n");
    for (size_t i=0;i<rq->header_count;i++) { wputs(&q,rq->names[i]); wputs(&q,": "); wputs(&q,rq->values[i]); wputs(&q,"\r\n"); }
    int head_req = !strcmp(rq->method,"HEAD"), get_req = !strcmp(rq->method,"GET");
    if (rq->body_length || !(head_req||get_req)) { snprintf(line,sizeof line,"Content-Length: %zu\r\n",rq->body_length); wputs(&q,line); }
    wputs(&q,"Connection: close\r\n\r\n");
    if (rq->body_length) wput(&q,rq->body,rq->body_length);
    if (!q.ok) { conn_close(&r.c); free(q.p); return 0; }
    int ok=conn_send(&r.c,q.p,q.n,end); free(q.p);
    if (!ok) { conn_close(&r.c); return 0; }

    WBuf in={NULL,0,0,1}; int result=0; size_t he=0; unsigned status=0;
    for (;;) {                                              /* skip 1xx interim answers */
        he=0;
        while (!r.buf || !(he=head_end(r.buf+r.pos,r.n-r.pos))) {
            if (r.n-r.pos>MAX_HEAD) { result=-4; goto out; }
            int k=fill(&r,r.n-r.pos+1,&in); if (k<=0) { result = k==0 ? -4 : status_of(k); goto out; }
        }
        const unsigned char *h=r.buf+r.pos;
        if (he<12 || memcmp(h,"HTTP/1.",7) || h[8]!=' ' || h[9]<'1'||h[9]>'9'||h[10]<'0'||h[10]>'9'||h[11]<'0'||h[11]>'9'||(he>12&&h[12]!=' '&&h[12]!='\r')) { result=-4; goto out; }
        status=(unsigned)((h[9]-'0')*100+(h[10]-'0')*10+(h[11]-'0'));
        if (status>=200 || status==101) break;
        r.pos+=he;
    }
    {
        const unsigned char *h=r.buf+r.pos; const unsigned char *first=memchr(h,'\n',he);
        size_t hs=(size_t)(first-h)+1, hl=he-hs-2;            /* header lines without the blank line */
        unsigned char *head=malloc(hl+1); if (!head) { result=0; goto out; }
        memcpy(head,h+hs,hl);
        char te[128]="", cl[64]="";
        int chunked = header_value(head,hl,"transfer-encoding",te,sizeof te) && strstr(te,"chunked")!=NULL;
        int has_len = header_value(head,hl,"content-length",cl,sizeof cl);
        r.pos+=he;
        WBuf body={NULL,0,0,1};
        int no_body = head_req || status==204 || status==304 || status<200;
        if (no_body) ;
        else if (chunked) {
            for (;;) {
                size_t le;
                for (;;) { const unsigned char *nl=memchr(r.buf+r.pos,'\n',r.n-r.pos); if (nl) { le=(size_t)(nl-(r.buf+r.pos))+1; break; }
                    if (r.n-r.pos>1024) { result=-4; goto bad; }
                    int k=fill(&r,r.n-r.pos+1,&in); if (k<=0) { result = k==0 ? -4 : status_of(k); goto bad; } }
                size_t size=0, i=0; const unsigned char *s=r.buf+r.pos;
                for (; i<le; i++) { int c=s[i], d=c>='0'&&c<='9'?c-'0':c>='a'&&c<='f'?c-'a'+10:c>='A'&&c<='F'?c-'A'+10:-1; if (d<0) break; if (size>MAX_BODY) { result=-2; goto bad; } size=size*16+(size_t)d; }
                if (!i) { result=-4; goto bad; }
                r.pos+=le;
                if (!size) break;
                if (body.n+size>MAX_BODY) { result=-2; goto bad; }
                int k=fill(&r,size+2,&in); if (k<=0) { result = k==0 ? -4 : status_of(k); goto bad; }
                wput(&body,r.buf+r.pos,size); r.pos+=size;
                if (r.buf[r.pos]!='\r' || r.buf[r.pos+1]!='\n') { result=-4; goto bad; }
                r.pos+=2;
            }
            /* trailers are ignored; the connection closes */
        } else if (has_len) {
            char *e; unsigned long long len=strtoull(cl,&e,10);
            if (e==cl || *e) { result=-4; goto bad; }
            if (len>MAX_BODY) { result=-2; goto bad; }
            int k=fill(&r,(size_t)len,&in); if (k<0) { result=status_of(k); goto bad; }
            if (r.n-r.pos<len) { result=-4; goto bad; }
            wput(&body,r.buf+r.pos,(size_t)len);
        } else {
            for (;;) { int k=fill(&r,r.n-r.pos+1,&in); if (k==0) break; if (k<0) { result=status_of(k); goto bad; }
                if (r.n-r.pos>MAX_BODY) { result=-2; goto bad; } }
            wput(&body,r.buf+r.pos,r.n-r.pos);
        }
        if (!body.ok) { result=0; goto bad; }
        rs->status=status; rs->head=head; rs->head_length=hl;
        rs->body=body.p; rs->body_length=body.n; result=1;
        goto out;
    bad:
        free(head); free(body.p);
    }
out:
    conn_close(&r.c); free(in.p);
    return result;
}
#else
/* ------------------------------------------------------------------ WinHTTP */
static wchar_t *wide(const char *s, size_t n) {
    int k=MultiByteToWideChar(CP_UTF8,0,s,(int)n,NULL,0);
    wchar_t *w=malloc(((size_t)k+1)*sizeof *w); if (!w) return NULL;
    if (k) MultiByteToWideChar(CP_UTF8,0,s,(int)n,w,k);
    w[k]=0; return w;
}
static int http_exchange(const AxHttpRequest *rq, AxHttpResponse *rs) {
    Url u; if (!parse_url(rq->url,&u)) return -2;
    if (!ax_web_allowed(u.host,u.port)) return -1;
    int result=0; HINTERNET session=NULL, conn=NULL, req=NULL;
    wchar_t *whost=wide(u.host,strlen(u.host)), *wmethod=wide(rq->method,strlen(rq->method)), *wtarget=NULL, *wheaders=NULL;
    WBuf hb={NULL,0,0,1}, body={NULL,0,0,1}; unsigned char *raw=NULL;
    size_t tn=strcspn(u.target,"#");
    if (*u.target=='/') wtarget=wide(u.target,tn);
    else { WBuf t={NULL,0,0,1}; wputs(&t,"/"); wput(&t,u.target,tn); wtarget = t.ok ? wide((const char*)t.p,t.n) : NULL; free(t.p); }
    if (!has_header(rq,"user-agent")) wputs(&hb,"User-Agent: axiom-host\r\n");
    for (size_t i=0;i<rq->header_count;i++) { wputs(&hb,rq->names[i]); wputs(&hb,": "); wputs(&hb,rq->values[i]); wputs(&hb,"\r\n"); }
    if (hb.ok && hb.n) wheaders=wide((const char*)hb.p,hb.n);
    if (!whost || !wmethod || !wtarget || !hb.ok || (hb.n && !wheaders)) goto out;
    uint64_t start=now_ms();
    session=WinHttpOpen(L"axiom-host",WINHTTP_ACCESS_TYPE_DEFAULT_PROXY,WINHTTP_NO_PROXY_NAME,WINHTTP_NO_PROXY_BYPASS,0);
    if (!session) goto out;
    int ms=(int)rq->timeout_ms;
    WinHttpSetTimeouts(session,ms,ms,ms,ms);
    conn=WinHttpConnect(session,whost,(INTERNET_PORT)u.port,0); if (!conn) goto out;
    req=WinHttpOpenRequest(conn,wmethod,wtarget,NULL,WINHTTP_NO_REFERER,WINHTTP_DEFAULT_ACCEPT_TYPES,u.https?WINHTTP_FLAG_SECURE:0);
    if (!req) goto out;
    DWORD off=WINHTTP_DISABLE_REDIRECTS; WinHttpSetOption(req,WINHTTP_OPTION_DISABLE_FEATURE,&off,sizeof off);
    /* waiting for the answer's headers has its own timeout (default 90 s); bound it too */
    DWORD wait=(DWORD)ms; WinHttpSetTimeouts(req,ms,ms,ms,ms);
    WinHttpSetOption(req,WINHTTP_OPTION_RECEIVE_RESPONSE_TIMEOUT,&wait,sizeof wait);
    if (!WinHttpSendRequest(req,wheaders?wheaders:WINHTTP_NO_ADDITIONAL_HEADERS,wheaders?(DWORD)-1L:0,
                            rq->body_length?(LPVOID)rq->body:WINHTTP_NO_REQUEST_DATA,(DWORD)rq->body_length,(DWORD)rq->body_length,0)
        || !WinHttpReceiveResponse(req,NULL)) goto out;
    DWORD status=0, len=sizeof status;
    if (!WinHttpQueryHeaders(req,WINHTTP_QUERY_STATUS_CODE|WINHTTP_QUERY_FLAG_NUMBER,WINHTTP_HEADER_NAME_BY_INDEX,&status,&len,WINHTTP_NO_HEADER_INDEX)) { result=-4; goto out; }
    DWORD wl=0;
    WinHttpQueryHeaders(req,WINHTTP_QUERY_RAW_HEADERS_CRLF,WINHTTP_HEADER_NAME_BY_INDEX,NULL,&wl,WINHTTP_NO_HEADER_INDEX);
    if (GetLastError()!=ERROR_INSUFFICIENT_BUFFER || !wl) { result=-4; goto out; }
    wchar_t *wh=malloc(wl+sizeof(wchar_t)); if (!wh) goto out;
    if (!WinHttpQueryHeaders(req,WINHTTP_QUERY_RAW_HEADERS_CRLF,WINHTTP_HEADER_NAME_BY_INDEX,wh,&wl,WINHTTP_NO_HEADER_INDEX)) { free(wh); result=-4; goto out; }
    int wn=(int)(wl/sizeof(wchar_t));
    int bn=WideCharToMultiByte(CP_UTF8,0,wh,wn,NULL,0,NULL,NULL);
    raw=malloc((size_t)bn+1); if (!raw) { free(wh); goto out; }
    WideCharToMultiByte(CP_UTF8,0,wh,wn,(char*)raw,bn,NULL,NULL); raw[bn]=0; free(wh);
    for (;;) {
        DWORD avail=0; if (!WinHttpQueryDataAvailable(req,&avail)) goto out;
        if (!avail) break;
        if (body.n+avail>MAX_BODY) { result=-2; goto out; }
        if (!wreserve(&body,avail)) goto out;
        DWORD got=0; if (!WinHttpReadData(req,body.p+body.n,avail,&got)) goto out;
        body.n+=got; body.p[body.n]=0;
    }
    {   /* drop the status line and the blank lines at the end */
        unsigned char *first=memchr(raw,'\n',(size_t)bn); size_t s = first ? (size_t)(first-raw)+1 : (size_t)bn;
        size_t e=(size_t)bn; while (e>s && (raw[e-1]=='\r'||raw[e-1]=='\n')) e--;
        if (e>s) e+=2;                                       /* keep the last line's CRLF */
        if (e>(size_t)bn) e=(size_t)bn;
        memmove(raw,raw+s,e-s);
        rs->head=raw; rs->head_length=e-s; raw=NULL;
    }
    /* WinHTTP may round short timeouts up: an answer that came after the deadline is a timeout all the same */
    if (now_ms()-start>rq->timeout_ms) { free(rs->head); rs->head=NULL; rs->head_length=0; SetLastError(ERROR_WINHTTP_TIMEOUT); goto out; }
    rs->status=status; rs->body=body.p; rs->body_length=body.n; body.p=NULL; result=1;
out:
    if (result==0) {
        DWORD e=GetLastError();
        if (e==ERROR_WINHTTP_INVALID_URL || e==ERROR_WINHTTP_UNRECOGNIZED_SCHEME) result=-2;
        else if (e==ERROR_WINHTTP_INVALID_SERVER_RESPONSE || e==ERROR_WINHTTP_INVALID_HEADER) result=-4;
    }
    if (req) WinHttpCloseHandle(req);
    if (conn) WinHttpCloseHandle(conn);
    if (session) WinHttpCloseHandle(session);
    free(whost); free(wmethod); free(wtarget); free(wheaders); free(hb.p); free(body.p); free(raw);
    return result;
}
#endif

/* ------------------------------------------------------------------ the DHMP carrier (docs/DHMP_MESSAGES.md)
   dhmp_request is one door with several carriers behind it. For each origin (host and port of the URL)
   the host knows whether a DHMP-M1 peer answers for it:
     - the person names it: AXIOM_DHMP_PEERS="example.org=udp:[2001:db8::7]:9400, svc:8080=udp:10.0.0.5:9400"
     - or the origin advertises it in an HTTP answer: Alt-Svc: dhmp=":9400"; ma=86400 (same host, UDP)
   Known peers are tried first; a peer that does not answer the OPEN within the first-contact time is
   set aside for ten minutes and the request goes over HTTP(S) instead. An https:// request goes to
   a DHMP peer only when the person named that peer and either gave a key (sealed records, the peer
   proves it holds the same key) or set AXIOM_DHMP_ALLOW_PLAINTEXT=1. */
enum { MAX_PEERS = 64, OPEN_MS = 1500 };
typedef struct { char host[256]; unsigned port; int any_port, named; AxDmPeer peer; uint64_t expires, down_until; } Known;
static Known known[MAX_PEERS];
static int peers_loaded;
static int env_is_one(const char *n) { const char *v=getenv(n); return v && !strcmp(v,"1"); }
/* Protection (DHMP PSK setup V2 + sealed records): AXIOM_DHMP_PSK_FILE names a file with the 32-byte
   key, as 64 hex digits or 32 raw bytes, and AXIOM_DHMP_PSK_ID its number (1..4294967295). The key
   never reaches the program, a trace or a log. A key that is named but unusable shuts the DHMP carrier
   (requests go over HTTP(S), serving is off) rather than falling back to plaintext DHMP. */
static int psk_state;   /* 0 not read yet, 1 protected, 2 no key, -1 named but unusable */
static int hexval(int c) { return c>='0'&&c<='9' ? c-'0' : c>='a'&&c<='f' ? c-'a'+10 : c>='A'&&c<='F' ? c-'A'+10 : -1; }
static int psk_load(void) {
    if (psk_state) return psk_state;
    const char *path=getenv("AXIOM_DHMP_PSK_FILE"), *idv=getenv("AXIOM_DHMP_PSK_ID");
    if (!path || !*path) return psk_state=2;
    psk_state=-1;
    char *e=NULL; unsigned long long id = idv && *idv ? strtoull(idv,&e,10) : 0;
    if (!id || id>0xFFFFFFFFull || !e || *e) return psk_state;
    unsigned char raw[200]; uint8_t key[32]; size_t n=0;
    FILE *f=fopen(path,"rb"); if (!f) return psk_state;
    n=fread(raw,1,sizeof raw,f); fclose(f);
    int ok=0;
    if (n==32) { memcpy(key,raw,32); ok=1; }
    else {
        size_t k=0; ok=1;
        for (size_t i=0;i<n && ok;i++) {
            if (raw[i]==' '||raw[i]=='\t'||raw[i]=='\r'||raw[i]=='\n') continue;
            int h=hexval(raw[i]), l = i+1<n ? hexval(raw[i+1]) : -1;
            if (h<0 || l<0 || k>=32) ok=0; else { key[k++]=(uint8_t)(h<<4|l); i++; }
        }
        ok = ok && k==32;
    }
    if (ok && ax_dm_set_psk(key,(uint32_t)id)) psk_state=1;
    ax_wipe(key,sizeof key); ax_wipe(raw,sizeof raw);
    return psk_state;
}
int ax_web_dhmp_protection(void) { int s=psk_load(); return s==1 ? 1 : s==-1 ? -1 : 0; }
static Known *known_add(void) {
    Known *k=NULL; uint64_t oldest=UINT64_MAX;
    for (int i=0;i<MAX_PEERS;i++) {
        if (!known[i].host[0]) return &known[i];
        if (!known[i].named && known[i].expires<oldest) { oldest=known[i].expires; k=&known[i]; }
    }
    return k;
}
static void load_peers(void) {
    if (peers_loaded) return;
    peers_loaded=1;
    const char *list=getenv("AXIOM_DHMP_PEERS");
    if (!list) return;
    const char *p=list;
    while (*p) {
        while (*p==','||*p==' '||*p=='\t') p++;
        const char *st=p; while (*p && *p!=',' && *p!=' ' && *p!='\t') p++;
        size_t n=(size_t)(p-st); const char *eq=memchr(st,'=',n);
        if (!n || !eq) continue;
        char origin[300], spec[300]; size_t on=(size_t)(eq-st), sn=n-on-1;
        if (on>=sizeof origin || sn>=sizeof spec) continue;
        memcpy(origin,st,on); origin[on]=0; memcpy(spec,eq+1,sn); spec[sn]=0;
        Known k; memset(&k,0,sizeof k);
        if (!ax_dm_peer_parse(spec,&k.peer)) continue;
        if (k.peer.mode==AX_DM_RAW6 && !env_is_one("AXIOM_DHMP_ALLOW_EXPERIMENTAL")) continue;
        char *colon=strrchr(origin,':');
        if (colon && origin[0]!='[' ) { *colon=0; k.port=(unsigned)strtoul(colon+1,NULL,10); }
        else if (origin[0]=='[') { char *close=strchr(origin,']'); if (!close) continue; *close=0; if (close[1]==':') k.port=(unsigned)strtoul(close+2,NULL,10); memmove(origin,origin+1,strlen(origin)); }
        k.any_port=!k.port;
        if (!origin[0] || strlen(origin)>=sizeof k.host) continue;
        strcpy(k.host,origin); k.named=1; k.expires=UINT64_MAX;
        Known *slot=known_add(); if (slot) *slot=k;
    }
}
static Known *known_for(const char *host, unsigned port) {
    load_peers();
    uint64_t now=now_ms();
    for (int i=0;i<MAX_PEERS;i++) {
        Known *k=&known[i];
        if (!k->host[0]) continue;
        if (!k->named && k->expires<=now) { memset(k,0,sizeof *k); continue; }
        if (same_host(k->host,strlen(k->host),host) && (k->any_port || k->port==port)) return k;
    }
    return NULL;
}
int ax_web_dhmp_known(int *named, int *learned) {
    load_peers(); uint64_t now=now_ms(); *named=*learned=0;
    for (int i=0;i<MAX_PEERS;i++) if (known[i].host[0]) { if (known[i].named) (*named)++; else if (known[i].expires>now) (*learned)++; }
    return *named+*learned;
}
/* Alt-Svc: dhmp=":9400"; ma=3600, h3=":443"  (only the same-host form; "clear" forgets) */
static void learn(const Url *u, const unsigned char *head, size_t n) {
    const unsigned char *p=head, *end=head+n;
    while (p<end) {
        const unsigned char *e=memchr(p,'\n',(size_t)(end-p)); if (!e) e=end;
        if ((size_t)(e-p)>8 && same_host((const char*)p,7,"alt-svc") && p[7]==':') {
            char v[1024]; size_t vn=(size_t)(e-p-8); if (vn>=sizeof v) vn=sizeof v-1;
            memcpy(v,p+8,vn); v[vn]=0;
            for (size_t i=0;i<vn;i++) v[i]=(char)lower((unsigned char)v[i]);
            Known *old=known_for(u->host,u->port);
            if (strstr(v,"clear") && old && !old->named) memset(old,0,sizeof *old);
            char *d=strstr(v,"dhmp=\":");
            if (d) {
                unsigned long port=strtoul(d+7,NULL,10), ma=86400;
                char *m=strstr(d,"ma="), *comma=strchr(d,',');
                if (m && (!comma || m<comma)) ma=strtoul(m+3,NULL,10);
                if (port && port<=65535 && (!old || !old->named)) {
                    Known *k = old ? old : known_add();
                    if (k) {
                        memset(k,0,sizeof *k);
                        snprintf(k->host,sizeof k->host,"%s",u->host); k->port=u->port;
                        k->peer.mode=AX_DM_UDP; snprintf(k->peer.host,sizeof k->peer.host,"%s",u->host); k->peer.port=(unsigned)port;
                        if (ma>30*86400ul) ma=30*86400ul;
                        k->expires=now_ms()+(uint64_t)ma*1000u;
                        if (!ma) memset(k,0,sizeof *k);
                    }
                }
            }
        }
        p=e+1;
    }
}
/* --- the request and answer messages (DHMP-M1 application layer) */
static void put_u16(WBuf *b, size_t v) { unsigned char x[2]={(unsigned char)(v>>8),(unsigned char)v}; wput(b,x,2); }
static void put_u32(WBuf *b, size_t v) { unsigned char x[4]={(unsigned char)(v>>24),(unsigned char)(v>>16),(unsigned char)(v>>8),(unsigned char)v}; wput(b,x,4); }
static void put_str16(WBuf *b, const char *s, size_t n) { put_u16(b,n); wput(b,s,n); }
static void put_headers(WBuf *b, size_t count, const char *const *names, const char *const *values) {
    put_u16(b,count);
    for (size_t i=0;i<count;i++) { put_str16(b,names[i],strlen(names[i])); put_str16(b,values[i],strlen(values[i])); }
}
typedef struct { const unsigned char *p, *end; } Rd;
static int rd_u16(Rd *r, size_t *v) { if (r->end-r->p<2) return 0; *v=(size_t)r->p[0]<<8|r->p[1]; r->p+=2; return 1; }
static int rd_u32(Rd *r, size_t *v) { if (r->end-r->p<4) return 0; *v=(size_t)r->p[0]<<24|(size_t)r->p[1]<<16|(size_t)r->p[2]<<8|r->p[3]; r->p+=4; return 1; }
static int rd_bytes(Rd *r, size_t n, const unsigned char **out) { if ((size_t)(r->end-r->p)<n) return 0; *out=r->p; r->p+=n; return 1; }
static int is_token(const unsigned char *p, size_t n) {
    if (!n || n>256) return 0;
    for (size_t i=0;i<n;i++) { unsigned char c=p[i]; if (!((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||strchr("!#$%&'*+-.^_`|~",c))) return 0; }
    return 1;
}
static int plain_value(const unsigned char *p, size_t n) {
    for (size_t i=0;i<n;i++) if (p[i]=='\r'||p[i]=='\n'||!p[i]||(p[i]<0x20&&p[i]!='\t')||p[i]==0x7f) return 0;
    return 1;
}
/* Headers into "name: value\r\n" lines; 1 ok, 0 malformed. */
static int rd_headers(Rd *r, WBuf *head) {
    size_t count; if (!rd_u16(r,&count) || count>100) return 0;
    for (size_t i=0;i<count;i++) {
        size_t nn=0, vn=0; const unsigned char *np=NULL, *vp=NULL;
        if (!rd_u16(r,&nn) || !rd_bytes(r,nn,&np) || !rd_u16(r,&vn) || !rd_bytes(r,vn,&vp)) return 0;
        if (!is_token(np,nn) || !plain_value(vp,vn)) return 0;
        wput(head,np,nn); wputs(head,": "); wput(head,vp,vn); wputs(head,"\r\n");
    }
    return head->ok && head->n<=MAX_HEAD;
}
static int dhmp_exchange(const Url *u, const AxDmPeer *peer, const AxHttpRequest *rq, AxHttpResponse *rs) {
    (void)u;
    WBuf m={NULL,0,0,1};
    wput(&m,"Q\1",2);
    size_t mn=strlen(rq->method); unsigned char ml=(unsigned char)mn; wput(&m,&ml,1); wput(&m,rq->method,mn);
    put_str16(&m,rq->url,strlen(rq->url));
    put_headers(&m,rq->header_count,rq->names,rq->values);
    put_u32(&m,rq->body_length); wput(&m,rq->body,rq->body_length);
    if (!m.ok) { free(m.p); return 0; }
    unsigned char *ans=NULL; size_t an=0;
    unsigned open_ms = rq->timeout_ms<OPEN_MS ? rq->timeout_ms : OPEN_MS;
    int k=ax_dm_call(peer,m.p,m.n,&ans,&an,open_ms,rq->timeout_ms);
    free(m.p);
    if (k!=AX_DM_OK) return k==AX_DM_NO_PEER ? AX_DM_NO_PEER : k==AX_DM_RANGE ? -2 : 0;
    Rd r={ans,ans+an}; const unsigned char *tag=NULL, *body=NULL; size_t status=0, bn=0; WBuf head={NULL,0,0,1};
    int ok = rd_bytes(&r,2,&tag) && tag[0]=='A' && tag[1]==1 && rd_u16(&r,&status) && status>=100 && status<=999
          && rd_headers(&r,&head) && rd_u32(&r,&bn) && rd_bytes(&r,bn,&body) && r.p==r.end && bn<=MAX_BODY;
    if (!ok) { free(ans); free(head.p); return -4; }
    rs->status=(unsigned)status;
    rs->head=head.p; rs->head_length=head.n;
    if (!rs->head) { rs->head=malloc(1); if (!rs->head) { free(ans); return 0; } }
    rs->body=malloc(bn?bn:1); if (!rs->body) { free(ans); free(rs->head); rs->head=NULL; return 0; }
    if (bn) memcpy(rs->body,body,bn);
    rs->body_length=bn; free(ans);
    return 1;
}

int ax_web_http(void *context, const AxHttpRequest *request, AxHttpResponse *response) {
    (void)context;
    memset(response,0,sizeof *response);
    Url u; if (!parse_url(request->url,&u)) return -2;
    if (!ax_web_allowed(u.host,u.port)) return -1;
    Known *k=known_for(u.host,u.port);
    int prot=psk_load();
    if (k && prot!=-1 && k->down_until<=now_ms() && (!u.https || (k->named && (prot==1 || env_is_one("AXIOM_DHMP_ALLOW_PLAINTEXT"))))) {
        int r=dhmp_exchange(&u,&k->peer,request,response);
        if (r!=AX_DM_NO_PEER) return r;
        k->down_until=now_ms()+600000;   /* nobody speaks DHMP there now: the next carrier, and not again for a while */
    }
    int r=http_exchange(request,response);
    if (r==1 && !u.https) learn(&u,response->head,response->head_length);
    return r;
}

/* --- serving: AXIOM_DHMP_SERVE=udp:[::1]:9400, with a key (AXIOM_DHMP_PSK_FILE) or AXIOM_DHMP_ALLOW_PLAINTEXT=1 */
static int serve_spec(AxDmPeer *where) {
    const char *spec=getenv("AXIOM_DHMP_SERVE"); int prot=psk_load();
    if (!spec || !*spec || prot==-1 || (prot!=1 && !env_is_one("AXIOM_DHMP_ALLOW_PLAINTEXT")) || !ax_dm_peer_parse(spec,where)) return 0;
    return where->mode!=AX_DM_RAW6 || env_is_one("AXIOM_DHMP_ALLOW_EXPERIMENTAL");
}
int ax_web_serve_configured(void) { AxDmPeer w; return serve_spec(&w); }
static void auto_answer(uint32_t id, unsigned status) {
    WBuf m={NULL,0,0,1}; wput(&m,"A\1",2); put_u16(&m,status); put_u16(&m,0); put_u32(&m,0);
    if (m.ok) ax_dm_answer(id,m.p,m.n,2000);
    free(m.p);
}
static int utf8_valid(const unsigned char *p, size_t n) {
    for (size_t i=0;i<n;) {
        unsigned char c=p[i]; size_t k; uint32_t v;
        if (c<0x80) { i++; continue; }
        if (c>=0xC2 && c<=0xDF) { k=1; v=c&0x1F; } else if (c>=0xE0 && c<=0xEF) { k=2; v=c&0x0F; } else if (c>=0xF0 && c<=0xF4) { k=3; v=c&0x07; } else return 0;
        for (size_t j=1;j<=k;j++) { if (i+j>=n || (p[i+j]&0xC0)!=0x80) return 0; v=v<<6|(p[i+j]&0x3F); }
        if ((k==2 && (v<0x800 || (v>=0xD800 && v<=0xDFFF))) || (k==3 && (v<0x10000 || v>0x10FFFF))) return 0;
        i+=k+1;
    }
    return 1;
}
int ax_web_serve(void *context, unsigned timeout_ms, AxServed *out) {
    (void)context; memset(out,0,sizeof *out);
    AxDmPeer where; if (!serve_spec(&where)) return -1;
    if (!ax_dm_listening() && !ax_dm_listen(&where)) return 0;
    uint64_t end=now_ms()+timeout_ms;
    for (;;) {
        uint64_t now=now_ms(); if (now>=end) return -3;
        uint32_t id=0; unsigned char *msg=NULL; size_t n=0;
        int k=ax_dm_serve((unsigned)(end-now),&id,&msg,&n);
        if (k!=AX_DM_OK) return k==AX_DM_TIMEOUT ? -3 : 0;
        Rd r={msg,msg+n}; const unsigned char *tag=NULL, *mp=NULL, *up=NULL, *bp=NULL; unsigned char ml; size_t un=0, bn=0; WBuf head={NULL,0,0,1};
        int ok = rd_bytes(&r,2,&tag) && tag[0]=='Q' && tag[1]==1 && rd_bytes(&r,1,&mp);
        ml = ok ? mp[0] : 0;
        ok = ok && rd_bytes(&r,ml,&mp) && is_token(mp,ml) && rd_u16(&r,&un) && rd_bytes(&r,un,&up) && un && plain_value(up,un) && utf8_valid(up,un)
              && rd_headers(&r,&head) && rd_u32(&r,&bn) && rd_bytes(&r,bn,&bp) && r.p==r.end && utf8_valid(bp,bn) && utf8_valid(head.p,head.n);
        if (ok) {
            out->method=malloc((size_t)ml+1); out->url=malloc(un+1); out->body=malloc(bn?bn:1);
            if (!out->method || !out->url || !out->body) { free(out->method); free(out->url); free(out->body); free(head.p); free(msg); memset(out,0,sizeof *out); auto_answer(id,503); return 0; }
            memcpy(out->method,mp,ml); out->method[ml]=0; memcpy(out->url,up,un); out->url[un]=0;
            if (bn) memcpy(out->body,bp,bn);
            out->body_length=bn; out->head=head.p; out->head_length=head.n; out->id=id;
            free(msg); return 1;
        }
        free(head.p); free(msg);
        auto_answer(id,400);   /* not a request the program can read: refused for it, and serve on */
    }
}
int ax_web_answer(void *context, const AxAnswer *a) {
    (void)context;
    if (!ax_dm_listening()) return -2;
    WBuf m={NULL,0,0,1};
    wput(&m,"A\1",2); put_u16(&m,a->status); put_headers(&m,a->header_count,a->names,a->values);
    put_u32(&m,a->body_length); wput(&m,a->body,a->body_length);
    if (!m.ok) { free(m.p); return 0; }
    int k=ax_dm_answer(a->id,m.p,m.n,a->timeout_ms);
    free(m.p);
    return k==AX_DM_OK ? 1 : k==AX_DM_RANGE ? -2 : k==AX_DM_TIMEOUT ? -3 : 0;
}
