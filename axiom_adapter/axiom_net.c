#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "axiom_net.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
typedef SOCKET Sock;
#define BAD INVALID_SOCKET
#define close_sock closesocket
static int init(void) { WSADATA w; return WSAStartup(MAKEWORD(2,2),&w)==0; }
static void done(void) { WSACleanup(); }
static int nonblock(Sock s) { u_long one=1; return ioctlsocket(s,FIONBIO,&one)==0; }
static int pending(void) { int e=WSAGetLastError(); return e==WSAEWOULDBLOCK||e==WSAEINPROGRESS; }
static uint64_t now_ms(void) { return GetTickCount64(); }
typedef int SockLen;
#else
#include <sys/socket.h>
#include <sys/select.h>
#include <netinet/in.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <time.h>
typedef int Sock;
#define BAD (-1)
#define close_sock close
static int init(void) { return 1; }
static void done(void) {}
static int nonblock(Sock s) { int f=fcntl(s,F_GETFL); return f>=0 && fcntl(s,F_SETFL,f|O_NONBLOCK)==0; }
static int pending(void) { return errno==EAGAIN||errno==EWOULDBLOCK||errno==EINPROGRESS||errno==EINTR; }
static uint64_t now_ms(void) { struct timespec t; if(clock_gettime(CLOCK_MONOTONIC,&t)!=0) return UINT64_MAX; return (uint64_t)t.tv_sec*1000u+(uint64_t)t.tv_nsec/1000000u; }
typedef socklen_t SockLen;
#endif

static int ready(Sock s,int writing,uint64_t end) {
#ifndef _WIN32
    if(s<0||s>=FD_SETSIZE) return 0;
#endif
    uint64_t now=now_ms(); if(now>=end) return 0;
    uint64_t ms=end-now;
    struct timeval tv; tv.tv_sec=(long)(ms/1000); tv.tv_usec=(long)((ms%1000)*1000);
    fd_set set, errors; FD_ZERO(&set); FD_ZERO(&errors); FD_SET(s,&set); FD_SET(s,&errors);
#ifdef _WIN32
    int nfds=0;
#else
    int nfds=s+1;
#endif
    int r=select(nfds,writing?NULL:&set,writing?&set:NULL,&errors,&tv);
    return r>0 && FD_ISSET(s,&set) && !FD_ISSET(s,&errors);
}
static struct sockaddr_in address(unsigned port) {
    struct sockaddr_in a; memset(&a,0,sizeof a);
    a.sin_family=AF_INET; a.sin_port=htons((unsigned short)port); a.sin_addr.s_addr=htonl(INADDR_LOOPBACK); return a;
}
static int transfer(Sock s,unsigned char *p,size_t n,int writing,uint64_t end) {
    while(n) {
        if(!ready(s,writing,end)) return 0;
#ifdef _WIN32
        int k=writing?send(s,(const char*)p,(int)n,0):recv(s,(char*)p,(int)n,0);
#else
        ssize_t k=writing?send(s,p,n,MSG_NOSIGNAL):recv(s,p,n,0);
#endif
        if(k<0 && pending()) continue;
        if(k<=0) return 0;
        p+=(size_t)k; n-=(size_t)k;
    }
    return 1;
}
int ax_net_send(unsigned port,const unsigned char *data,size_t n) {
    if(!port||port>65535||n>AX_NET_MAX||!init()) return 0;
    int ok=0; Sock s=socket(AF_INET,SOCK_STREAM,IPPROTO_TCP);
    uint64_t start=now_ms(), end=start+5000;
    struct sockaddr_in a=address(port);
    if(start==UINT64_MAX||s==BAD||!nonblock(s)) goto finish;
    if(connect(s,(struct sockaddr*)&a,sizeof a)!=0) {
        if(!pending()||!ready(s,1,end)) goto finish;
        int err=0; SockLen len=sizeof err;
        if(getsockopt(s,SOL_SOCKET,SO_ERROR,(char*)&err,&len)!=0||err) goto finish;
    }
    unsigned char h[4]={(unsigned char)(n>>24),(unsigned char)(n>>16),(unsigned char)(n>>8),(unsigned char)n};
    ok=transfer(s,h,4,1,end)&&transfer(s,(unsigned char*)data,n,1,end);
finish:
    if(s!=BAD) close_sock(s);
    done(); return ok;
}
int ax_net_recv(unsigned port,unsigned char **data,size_t *n) {
    *data=NULL; *n=0;
    if(!port||port>65535||!init()) return 0;
    Sock listener=socket(AF_INET,SOCK_STREAM,IPPROTO_TCP), s=BAD;
    unsigned char *p=NULL; int ok=0;
    uint64_t start=now_ms(), end=start+5000;
    struct sockaddr_in a=address(port);
    if(start==UINT64_MAX||listener==BAD||!nonblock(listener)) goto finish;
#ifdef _WIN32
    BOOL exclusive=TRUE;
    if(setsockopt(listener,SOL_SOCKET,SO_EXCLUSIVEADDRUSE,(const char*)&exclusive,sizeof exclusive)!=0) goto finish;
#else
    int reuse=1;
    if(setsockopt(listener,SOL_SOCKET,SO_REUSEADDR,&reuse,sizeof reuse)!=0) goto finish;
#endif
    if(bind(listener,(struct sockaddr*)&a,sizeof a)!=0||listen(listener,1)!=0) goto finish;
    if(!ready(listener,0,end)) goto finish;
    s=accept(listener,NULL,NULL);
    if(s==BAD||!nonblock(s)) goto finish;
    unsigned char h[4];
    if(!transfer(s,h,4,0,end)) goto finish;
    uint32_t size=((uint32_t)h[0]<<24)|((uint32_t)h[1]<<16)|((uint32_t)h[2]<<8)|h[3];
    if(size>AX_NET_MAX) goto finish;
    p=malloc(size?size:1);
    if(!p||!transfer(s,p,size,0,end)) goto finish;
    *data=p; *n=size; p=NULL; ok=1;
finish:
    free(p);
    if(s!=BAD) close_sock(s);
    if(listener!=BAD) close_sock(listener);
    done(); return ok;
}
