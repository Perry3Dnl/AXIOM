#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "axiom_dhmp_carrier.h"
#include "axiom_dhmp.h"
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
typedef SOCKET Sock;
#define BAD INVALID_SOCKET
#define close_sock closesocket
static int startup(void) { WSADATA w; return WSAStartup(MAKEWORD(2,2),&w)==0; }
static void cleanup(void) { WSACleanup(); }
static int nonblocking(Sock s) { u_long v=1; return ioctlsocket(s,FIONBIO,&v)==0; }
#else
#include <sys/socket.h>
#include <sys/uio.h>
#include <sys/select.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <time.h>
typedef int Sock;
#define BAD (-1)
#define close_sock close
static int startup(void) { return 1; }
static void cleanup(void) {}
static int nonblocking(Sock s) {
    int flags=fcntl(s,F_GETFL), fdflags=fcntl(s,F_GETFD);
    return flags>=0 && fdflags>=0 && fcntl(s,F_SETFL,flags|O_NONBLOCK)==0 &&
        fcntl(s,F_SETFD,fdflags|FD_CLOEXEC)==0;
}
#endif

struct AxDhmpCarrier { Sock socket; size_t size; int mode, control; };

static int endpoint(struct sockaddr_in6 *a,const char *ip,unsigned port) {
    memset(a,0,sizeof *a);
    a->sin6_family=AF_INET6; a->sin6_port=htons((unsigned short)port);
    if(!ip||inet_pton(AF_INET6,ip,&a->sin6_addr)!=1) return 0;
    const unsigned char *b=(const unsigned char*)&a->sin6_addr;
    static const unsigned char zero[16]={0};
    static const unsigned char mapped[12]={0,0,0,0,0,0,0,0,0,0,255,255};
    /* No implicit IPv4 mapping or scope-ID inference. */
    return memcmp(b,zero,16)!=0&&b[0]!=255&&memcmp(b,mapped,12)!=0
        &&!(b[0]==0xfe&&(b[1]&0xc0)==0x80);
}

/* Configuration validation only: no sockets or network effects. */
int ax_dhmp_endpoints_valid(const char *local,const char *remote,int distinct) {
    struct sockaddr_in6 a,b;
    return endpoint(&a,local,0) && endpoint(&b,remote,0) &&
        (!distinct || memcmp(&a.sin6_addr,&b.sin6_addr,sizeof a.sin6_addr)!=0);
}

static AxDhmpCarrier *open_channel(int mode,int control,const char *local,unsigned lp,
    const char *remote,unsigned rp,size_t size,int allow_plaintext,int allow_experimental) {
    if(allow_plaintext!=1) return NULL;
    if(mode!=AX_DHMP_UDP&&mode!=AX_DHMP_RAW6) return NULL;
    if(mode==AX_DHMP_UDP&&(!lp||!rp||lp>65535||rp>65535)) return NULL;
    if(mode==AX_DHMP_RAW6&&(lp||rp||allow_experimental!=1)) return NULL;
#ifndef __linux__
    if(mode==AX_DHMP_RAW6) return NULL;
#endif
    size_t limit=mode==AX_DHMP_UDP?1232u:1240u;
    if(!ax_dhmp_record_valid(size,size,limit)||!startup()) return NULL;
    struct sockaddr_in6 l,r;
    Sock s=BAD; AxDhmpCarrier *c=NULL;
    if(!endpoint(&l,local,lp)||!endpoint(&r,remote,rp)) goto fail;
    s=socket(AF_INET6,mode==AX_DHMP_UDP?SOCK_DGRAM:SOCK_RAW,
        mode==AX_DHMP_UDP?IPPROTO_UDP:(control?254:253));
    if(s==BAD) goto fail;
#ifdef __linux__
    if(mode==AX_DHMP_RAW6) {
        /* DONTFRAG alone does not enforce PMTU for arbitrary raw Next Headers.
           Match the reference raw backend: never silently source-fragment DHMP. */
        int pmtu=IPV6_PMTUDISC_DO;
        if(setsockopt(s,IPPROTO_IPV6,IPV6_MTU_DISCOVER,&pmtu,sizeof pmtu)!=0) goto fail;
    }
#endif
    int one=1;
    /* Raw IPv6 is already constrained by AF_INET6 and numeric endpoint validation.
       IPV6_V6ONLY is a UDP setting here; Linux raw sockets can reject it. */
    if(mode==AX_DHMP_UDP && setsockopt(s,IPPROTO_IPV6,IPV6_V6ONLY,(const char*)&one,sizeof one)!=0) goto fail;
#ifdef _WIN32
    if(setsockopt(s,SOL_SOCKET,SO_EXCLUSIVEADDRUSE,(const char*)&one,sizeof one)!=0) goto fail;
#endif
#ifdef IPV6_DONTFRAG
    if(setsockopt(s,IPPROTO_IPV6,IPV6_DONTFRAG,(const char*)&one,sizeof one)!=0) goto fail;
#else
    /* Do not silently use raw IP fragmentation. */
    if(mode==AX_DHMP_RAW6) goto fail;
#endif
    if(bind(s,(struct sockaddr*)&l,sizeof l)!=0||connect(s,(struct sockaddr*)&r,sizeof r)!=0||!nonblocking(s)) goto fail;
    c=malloc(sizeof *c); if(!c) goto fail;
    c->socket=s; c->size=size; c->mode=mode; c->control=control; return c;
fail:
    if(s!=BAD) close_sock(s);
    cleanup(); return NULL;
}
AxDhmpCarrier *ax_dhmp_carrier_open(int mode,const char *local,unsigned lp,
    const char *remote,unsigned rp,size_t size,int allow_plaintext,int allow_experimental) {
    return open_channel(mode,0,local,lp,remote,rp,size,allow_plaintext,allow_experimental);
}
AxDhmpCarrier *ax_dhmp_control_open(int mode,const char *local,unsigned lp,
    const char *remote,unsigned rp,int allow_plaintext,int allow_experimental) {
    return open_channel(mode,1,local,lp,remote,rp,32,allow_plaintext,allow_experimental);
}
int ax_dhmp_carrier_send(AxDhmpCarrier *c,const uint8_t *p,size_t n) {
    if(!c||!p||n!=c->size) return AX_DHMP_BAD_RECORD;
#ifdef _WIN32
    int k=send(c->socket,(const char*)p,(int)n,0);
#else
    ssize_t k=send(c->socket,p,n,0);
#endif
    return k>=0&&(size_t)k==n?AX_DHMP_OK:AX_DHMP_IO;
}
static int monotonic_ms(uint64_t *v) {
#ifdef _WIN32
    *v=GetTickCount64(); return 1;
#else
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)!=0) return 0;
    *v=(uint64_t)t.tv_sec*1000u+(uint64_t)t.tv_nsec/1000000u; return 1;
#endif
}
static int recv_record(AxDhmpCarrier *c,uint8_t *p,size_t n,unsigned timeout_ms,int private_dest) {
    (void)private_dest;
    if(!c||!p||n!=c->size||timeout_ms>60000u) return AX_DHMP_BAD_RECORD;
#ifndef _WIN32
    if(c->socket<0||c->socket>=FD_SETSIZE) return AX_DHMP_IO;
#endif
    uint64_t start=0,now=0;
    if(!monotonic_ms(&start)) return AX_DHMP_IO;
    unsigned left=timeout_ms;
    for(;;) {
        fd_set readset; FD_ZERO(&readset); FD_SET(c->socket,&readset);
        struct timeval tv; tv.tv_sec=(long)(left/1000u); tv.tv_usec=(long)((left%1000u)*1000u);
#ifdef _WIN32
        int ready=select(0,&readset,NULL,NULL,&tv);
#else
        int ready=select(c->socket+1,&readset,NULL,NULL,&tv);
#endif
        if(ready<=0) return ready==0?AX_DHMP_TIMEOUT:AX_DHMP_IO;
        /* DHMP direct-write contract: Linux raw data may land in private
           destination storage. MSG_TRUNC detects packets longer than the
           exact record capacity; failed writes are never published.
           Public receive, UDP, control and other platforms keep staging. */
        uint8_t tmp[1241];
#if defined(__linux__)
        int direct=private_dest && c->mode==AX_DHMP_RAW6 && !c->control;
        int truncated=0;
        ssize_t k;
        if(direct) {
            struct iovec iov={p,n};
            struct msghdr msg={0}; msg.msg_iov=&iov; msg.msg_iovlen=1;
            k=recvmsg(c->socket,&msg,0);
            truncated=(msg.msg_flags&MSG_TRUNC)!=0;
        } else k=recv(c->socket,tmp,n+1,0);
        if(k<0) return AX_DHMP_IO;
        if((size_t)k==n && !truncated) {
            if(!direct) memcpy(p,tmp,n);
            return AX_DHMP_OK;
        }
#else
#ifdef _WIN32
        int k=recv(c->socket,(char*)tmp,(int)(n+1),0);
        if(k<0&&WSAGetLastError()==WSAEMSGSIZE) return AX_DHMP_BAD_RECORD;
#else
        ssize_t k=recv(c->socket,tmp,n+1,0);
#endif
        if(k<0) return AX_DHMP_IO;
        if((size_t)k==n) { memcpy(p,tmp,n); return AX_DHMP_OK; }
#endif
        /* Native V1 data: ignore a whole wrong-sized packet before publication.
           Control remains fail-closed; UDP keeps its explicit malformed outcome.
           Dropping a packet never resets the caller's single receive deadline. */
        if(c->mode!=AX_DHMP_RAW6 || c->control) return AX_DHMP_BAD_RECORD;
        if(!monotonic_ms(&now)) return AX_DHMP_IO;
        if(now-start>=timeout_ms) return AX_DHMP_TIMEOUT;
        left=(unsigned)(timeout_ms-(now-start));
    }
}
int ax_dhmp_carrier_recv(AxDhmpCarrier *c,uint8_t *p,size_t n,unsigned timeout_ms) {
    return recv_record(c,p,n,timeout_ms,0);
}
int ax_dhmp_carrier_recv_private(AxDhmpCarrier *c,uint8_t *p,size_t n,unsigned timeout_ms) {
    return recv_record(c,p,n,timeout_ms,1);
}
void ax_dhmp_carrier_close(AxDhmpCarrier *c) {
    if(c) { close_sock(c->socket); free(c); cleanup(); }
}
