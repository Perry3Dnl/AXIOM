#ifndef _WIN32
#define _DEFAULT_SOURCE   /* getrandom, ssize_t under -std=c11 */
#endif
#include "axiom_runtime.h"
#include "axiom_trace.h"
#include "axiom_net.h"
#include "axiom_web.h"
#include "axiom_dhmp_session.h"
#include "axiom_dhmp_mailbox.h"
#include "axiom_crypto.h"
#include "axiom_native.h"
#include <stdio.h>
#include <stdlib.h>
#include <limits.h>
#include <string.h>
#include <errno.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include <wchar.h>

static int write_text(void *context,const unsigned char *bytes,size_t length) {
    (void)context;
    if(!length) return 1;
    if(length>INT_MAX) return 0;
    HANDLE output=GetStdHandle(STD_OUTPUT_HANDLE);
    if(!output||output==INVALID_HANDLE_VALUE) return 0;
    DWORD mode;
    if(GetConsoleMode(output,&mode)) {
        int count=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,
                                     (const char*)bytes,(int)length,NULL,0);
        if(count<=0) return 0;
        wchar_t *wide=malloc((size_t)count*sizeof(wchar_t));
        if(!wide) return 0;
        if(MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,(const char*)bytes,
                              (int)length,wide,count)!=count) {free(wide);return 0;}
        size_t offset=0;
        while(offset<(size_t)count) {
            DWORD n=(DWORD)((size_t)count-offset>32768?32768:(size_t)count-offset);
            if(offset+n<(size_t)count && wide[offset+n-1]>=0xd800 && wide[offset+n-1]<=0xdbff) --n;
            DWORD written=0;
            if(!WriteConsoleW(output,wide+offset,n,&written,NULL)||!written) {free(wide);return 0;}
            offset+=written;
        }
        free(wide); return 1;
    }
    /* Redirected output is an unchanged UTF-8 byte stream. */
    size_t offset=0;
    while(offset<length) {
        DWORD n=(DWORD)(length-offset>1048576?1048576:length-offset),written=0;
        if(!WriteFile(output,bytes+offset,n,&written,NULL)||!written) return 0;
        offset+=written;
    }
    return 1;
}
static int entropy(void *context,unsigned char *buffer,size_t length) {
    (void)context;
    if(!length) return 1;
    while(length) {
        ULONG chunk=(ULONG)(length>ULONG_MAX?ULONG_MAX:length);
        if(BCryptGenRandom(NULL,buffer,chunk,BCRYPT_USE_SYSTEM_PREFERRED_RNG)!=0) return 0;
        buffer+=chunk; length-=chunk;
    }
    return 1;
}
static int read_line(void *context,unsigned char **line,size_t *length);
static int clock_ms(void *context,uint64_t *ms) { (void)context; *ms=(uint64_t)GetTickCount64(); return 1; }
/* File paths are UTF-8 at the AXIOM boundary, UTF-16 at the Win32 boundary. */
static wchar_t *file_path(const char *path) {
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,path,-1,NULL,0);
    if(n<=0) return NULL;
    wchar_t *p=malloc((size_t)n*sizeof *p);
    if(!p) return NULL;
    if(!MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,path,-1,p,n)) {free(p);return NULL;}
    return p;
}
static int file_error(DWORD e) {
    return e==ERROR_ACCESS_DENIED||e==ERROR_WRITE_PROTECT||e==ERROR_PRIVILEGE_NOT_HELD ? -1 : 0;
}
/* Exclusive sibling staging: never truncate a pre-existing temporary file. */
static int write_file(void *context,const char *path,const unsigned char *bytes,size_t length) {
    (void)context;
    wchar_t *p=file_path(path);
    if(!p) return 0;
    size_t n=wcslen(p);
    wchar_t *tmp=malloc((n+34)*sizeof *tmp);
    if(!tmp) {free(p);return 0;}
    memcpy(tmp,p,n*sizeof *p);
    HANDLE h=INVALID_HANDLE_VALUE;
    int result=0;
    for(int attempt=0;attempt<16;attempt++) {
        unsigned char random[12];
        static const wchar_t hex[]=L"0123456789abcdef";
        if(!entropy(NULL,random,sizeof random)) break;
        memcpy(tmp+n,L".ax-tmp-",8*sizeof *tmp);
        for(size_t i=0;i<sizeof random;i++) {
            tmp[n+8+2*i]=hex[random[i]>>4]; tmp[n+9+2*i]=hex[random[i]&15];
        }
        tmp[n+32]=0;
        h=CreateFileW(tmp,GENERIC_WRITE,0,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
        if(h!=INVALID_HANDLE_VALUE) break;
        DWORD e=GetLastError();
        if(e!=ERROR_FILE_EXISTS&&e!=ERROR_ALREADY_EXISTS) {result=file_error(e);break;}
    }
    if(h!=INVALID_HANDLE_VALUE) {
        result=1;
        size_t offset=0;
        while(offset<length) {
            DWORD chunk=(DWORD)(length-offset>1048576?1048576:length-offset),got=0;
            if(!WriteFile(h,bytes+offset,chunk,&got,NULL)) {result=file_error(GetLastError());break;}
            if(!got) {result=0;break;}
            offset+=got;
        }
        if(result==1&&!FlushFileBuffers(h)) result=file_error(GetLastError());
        if(!CloseHandle(h)&&result==1) result=0;
        if(result==1&&!MoveFileExW(tmp,p,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH))
            result=file_error(GetLastError());
        if(result!=1) DeleteFileW(tmp);
    }
    free(tmp); free(p); return result;
}
/* Hidden input: switch console echo off for one line (unverified: no Windows build available). */
static int read_secret(void *context,unsigned char **line,size_t *length) {
    HANDLE in=GetStdHandle(STD_INPUT_HANDLE); DWORD mode; int echo_off=GetConsoleMode(in,&mode);
    if(echo_off && !SetConsoleMode(in,mode&~(DWORD)ENABLE_ECHO_INPUT)) return -1;
    int r=read_line(context,line,length);
    if(echo_off) {
        if(!SetConsoleMode(in,mode)) { if(r==1) { free(*line); *line=NULL; *length=0; } return -1; }
        fputs("\n",stdout); fflush(stdout);
    }
    return r;
}
/* One line of input as UTF-8 (unverified: no Windows build available). Console: ReadConsoleW,
   redirected input: bytes as given. */
static int read_line(void *context,unsigned char **line,size_t *length) {
    (void)context;
    HANDLE in=GetStdHandle(STD_INPUT_HANDLE); DWORD mode;
    fflush(stdout);
    if(GetConsoleMode(in,&mode)) {
        wchar_t w[4096]; DWORD got=0;
        if(!ReadConsoleW(in,w,4095,&got,NULL)) return -1;
        if(got==0) return 0;
        while(got && (w[got-1]==L'\n'||w[got-1]==L'\r')) --got;
        int n=WideCharToMultiByte(CP_UTF8,0,w,(int)got,NULL,0,NULL,NULL);
        *line=malloc((size_t)n+1); if(!*line) return -1;
        WideCharToMultiByte(CP_UTF8,0,w,(int)got,(char*)*line,n,NULL,NULL); *length=(size_t)n; return 1;
    }
    size_t cap=256,n=0; int c; unsigned char *b=malloc(cap); if(!b) return -1;
    while((c=fgetc(stdin))!=EOF && c!='\n') { if(n+1==cap) { unsigned char *m=realloc(b,cap*=2); if(!m){free(b);return -1;} b=m; } b[n++]=(unsigned char)c; }
    if(c==EOF && n==0) { free(b); return 0; }
    if(n && b[n-1]=='\r') --n;
    *line=b; *length=n; return 1;
}
#else
#include <signal.h>
#include <dlfcn.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <time.h>
#include <unistd.h>
static int clock_ms(void *context,uint64_t *ms) {
    (void)context; struct timespec ts;
    if(clock_gettime(CLOCK_MONOTONIC,&ts)!=0) return 0;
    *ms=(uint64_t)ts.tv_sec*1000u+(uint64_t)ts.tv_nsec/1000000u; return 1;
}
static int entropy(void *context,unsigned char *buffer,size_t length) {
    (void)context;
    size_t got=0;
    while(got<length) {
        ssize_t n=getrandom(buffer+got,length-got,0);
        if(n<0) { if(errno==EINTR) continue; return 0; }
        got+=(size_t)n;
    }
    return 1;
}
/* One line of input, without its line ending; output so far is flushed first so prompts appear. */
static int read_line(void *context,unsigned char **line,size_t *length) {
    (void)context;
    fflush(stdout);
    char *buf=NULL; size_t cap=0;
    ssize_t n=getline(&buf,&cap,stdin);
    if(n<0) { free(buf); return ferror(stdin) ? -1 : 0; }
    while(n>0 && (buf[n-1]=='\n'||buf[n-1]=='\r')) --n;
    *line=(unsigned char*)buf; *length=(size_t)n; return 1;
}
/* Exclusive sibling staging; publish only after the complete payload is flushed. */
static int file_errno(int e) { return e==EACCES||e==EPERM||e==EROFS ? -1 : 0; }
static int write_file(void *context,const char *path,const unsigned char *bytes,size_t length) {
    (void)context;
    size_t n=strlen(path); char *tmp=malloc(n+15); if(!tmp) return 0;
    memcpy(tmp,path,n); memcpy(tmp+n,".ax-tmp-XXXXXX",15);
    int fd=mkstemp(tmp);
    if(fd<0) {int r=file_errno(errno);free(tmp);return r;}
    int result=1;
    size_t offset=0;
    while(offset<length) {
        size_t chunk=length-offset>1048576?1048576:length-offset;
        ssize_t got=write(fd,bytes+offset,chunk);
        if(got<0&&errno==EINTR) continue;
        if(got<0) {result=file_errno(errno);break;}
        if(!got) {result=0;break;}
        offset+=(size_t)got;
    }
    if(result==1&&fsync(fd)!=0) result=file_errno(errno);
    if(close(fd)!=0&&result==1) result=file_errno(errno);
    if(result==1&&rename(tmp,path)!=0) result=file_errno(errno);
    if(result!=1) unlink(tmp);
    free(tmp); return result;
}
/* Hidden input: terminal echo off for one line, always restored; Enter is then echoed by us. */
#include <termios.h>
#include <unistd.h>
static int read_secret(void *context,unsigned char **line,size_t *length) {
    struct termios old,quiet; int tty = isatty(STDIN_FILENO) && tcgetattr(STDIN_FILENO,&old)==0;
    fflush(stdout);
    if(tty) { quiet=old; quiet.c_lflag&=~(tcflag_t)ECHO; tcsetattr(STDIN_FILENO,TCSAFLUSH,&quiet); }
    int r=read_line(context,line,length);
    if(tty) { tcsetattr(STDIN_FILENO,TCSAFLUSH,&old); fputs("\n",stdout); fflush(stdout); }
    return r;
}
#ifdef AX_X11
/* X11 screen observation. The server is grabbed for the whole observation, so dimensions and
   pixels come from one consistent state. No display (e.g. pure Wayland) means denied. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
static Display *x_display;
static unsigned channel(unsigned long pixel,unsigned long mask) {
    if(!mask) return 0;
    unsigned shift=0,bits=0;
    while(!(mask&1ul)) { mask>>=1; ++shift; }
    while(mask&1ul) { mask>>=1; ++bits; }
    unsigned long v=(pixel>>shift)&((1ul<<bits)-1);
    return bits>=8 ? (unsigned)(v>>(bits-8)) : (unsigned)(v*255/((1ul<<bits)-1));
}
static int screen_begin(void *context,size_t *w,size_t *h) {
    (void)context;
    if(!x_display && !(x_display=XOpenDisplay(NULL))) return 0;
    XWindowAttributes a;
    XGrabServer(x_display);
    if(!XGetWindowAttributes(x_display,DefaultRootWindow(x_display),&a)) { XUngrabServer(x_display); return 0; }
    *w=(size_t)a.width; *h=(size_t)a.height; return 1;
}
static int screen_read(void *context,size_t x,size_t y,size_t w,size_t h,unsigned char *rgb) {
    (void)context;
    XImage *img=XGetImage(x_display,DefaultRootWindow(x_display),(int)x,(int)y,(unsigned)w,(unsigned)h,AllPlanes,ZPixmap);
    if(!img) return 0;
    for(size_t j=0;j<h;j++) for(size_t i=0;i<w;i++) {
        unsigned long p=XGetPixel(img,(int)i,(int)j);
        unsigned char *o=rgb+3*(j*w+i);
        o[0]=(unsigned char)channel(p,img->red_mask); o[1]=(unsigned char)channel(p,img->green_mask); o[2]=(unsigned char)channel(p,img->blue_mask);
    }
    XDestroyImage(img); return 1;
}
static void screen_end(void *context) { (void)context; XUngrabServer(x_display); XFlush(x_display); }
#endif
static int write_text(void *context,const unsigned char *bytes,size_t length) {
    (void)context;
    return fwrite(bytes,1,length,stdout)==length && fflush(stdout)==0;
}
#endif

static int net_send(void *context,unsigned port,const unsigned char *data,size_t n) {
    (void)context; return ax_net_send(port,data,n);
}
static int net_recv(void *context,unsigned port,unsigned char **data,size_t *n) {
    (void)context; return ax_net_recv(port,data,n);
}
typedef struct {
    AxDhmpSession *session;
    uint32_t next, active;
    size_t size;
    AxDhmpSessionConfig config;
} DhmpHost;
static int env_one(const char *name) {
    const char *v=getenv(name); return v && strcmp(v,"1")==0;
}
/* DHMP is native raw IPv6 by default. UDP is an explicitly selected compatibility
   carrier, never a hidden downgrade on permission, negotiation or receive failure.
   The host configures the peer; AXIOM bytecode cannot choose another address. */
static int dhmp_config(AxDhmpSessionConfig *c) {
    memset(c,0,sizeof *c);
    int loopback=env_one("AXIOM_DHMP_LOOPBACK");
    if((!env_one("AXIOM_DHMP_ENABLE") && !loopback) ||
       !env_one("AXIOM_DHMP_ALLOW_PLAINTEXT")) return 0;
    const char *transport=getenv("AXIOM_DHMP_TRANSPORT");
    if(!transport || strcmp(transport,"raw6")==0) {
#ifdef __linux__
        if(!env_one("AXIOM_DHMP_ALLOW_EXPERIMENTAL")) return 0;
        c->mode=AX_DHMP_RAW6; c->allow_experimental=1;
#else
        return 0;                    /* unsupported is not permission to switch to UDP */
#endif
    } else if(strcmp(transport,"udp")==0) c->mode=AX_DHMP_UDP;
    else return 0;
    c->local=getenv("AXIOM_DHMP_LOCAL"); c->remote=getenv("AXIOM_DHMP_REMOTE");
    if(loopback && c->mode==AX_DHMP_UDP && !c->local && !c->remote)
        c->local=c->remote="::1";
    if(!ax_dhmp_endpoints_valid(c->local,c->remote,c->mode==AX_DHMP_RAW6)) return 0;
    c->allow_plaintext=1;
    return 1;
}
static int dh_result(int r) {
    return r==AX_DHMP_OK?1:r==AX_DHMP_TIMEOUT?-3:(r==AX_DHMP_INCOMPATIBLE||r==AX_DHMP_BAD_RECORD)?-4:
        r==AX_DHMP_INVALID?-2:0;
}
static int dh_open(void *context,const uint32_t a[8],const unsigned char schema[16],uint32_t *handle) {
    DhmpHost *h=context;
    if(h->session||h->next==UINT32_MAX||a[0]<1||a[0]>2||!a[5]||a[7]>60000||!a[7]) return -2;
    AxDhmpSessionConfig c=h->config;
    unsigned limit=c.mode==AX_DHMP_RAW6?1240u:1232u;
    if(a[5]>limit) return -2;
    c.local_data_port=a[1]; c.remote_data_port=a[2];
    c.local_control_port=a[3]; c.remote_control_port=a[4];
    c.record_size=(uint16_t)a[5]; memcpy(c.schema,schema,16); c.allow_plaintext=1;
    unsigned reason=0;
    int r=ax_dhmp_session_open(&h->session,&c,(int)a[0],a[6],a[7],&reason);
    if(r!=AX_DHMP_OK) return dh_result(r);
    h->active=++h->next; h->size=c.record_size; *handle=h->active; return 1;
}
static int dh_send(void *context,uint32_t handle,const unsigned char *p,size_t n) {
    DhmpHost *h=context;
    if(!h->session||handle!=h->active||n!=h->size) return -2;
    return dh_result(ax_dhmp_session_send(h->session,p,n));
}
static int dh_recv(void *context,uint32_t handle,unsigned ms,unsigned char *p,size_t cap,size_t *n) {
    DhmpHost *h=context;
    if(!h->session||handle!=h->active||cap<h->size) return -2;
    int r=ax_dhmp_session_recv(h->session,p,h->size,ms);
    if(r==AX_DHMP_OK) *n=h->size;
    return dh_result(r);
}
static int dh_close(void *context,uint32_t handle) {
    DhmpHost *h=context;
    if(!h->session||handle!=h->active) return -2;
    ax_dhmp_session_close(h->session); h->session=NULL; h->active=0; return 1;
}
/* Relay mailbox authority: AXIOM_DHMP_MAILBOX=<root>, AXIOM_DHMP_ME, AXIOM_DHMP_PEER (lowercase labels).
   The program never names a path: out is <root>/<me>, in is <root>/<peer>. */
#define MB_MAX 8
typedef struct { char out[1024], in[1024]; AxMboxRelay relay[MB_MAX]; uint32_t n; } RelayHost;
static RelayHost relay_host;
static int label_ok(const char *s) {
    if(!s||!*s||strlen(s)>32||*s<'a'||*s>'z') return 0;
    for(;*s;s++) if(!((*s>='a'&&*s<='z')||(*s>='0'&&*s<='9')||*s=='-')) return 0;
    return 1;
}
static int mb_result(int r) {
    return r==AX_MBOX_OK?1:r==AX_MBOX_RANGE?-2:r==AX_MBOX_BAD?-4:r==AX_MBOX_PENDING?-5:0;
}
static int mb_open(void *context,uint32_t role,uint32_t size,const unsigned char schema[16],uint32_t corr,uint32_t *handle) {
    (void)context; RelayHost *h=&relay_host;
    if(h->n>=MB_MAX) return -2;
    int r=ax_mbox_open(&h->relay[h->n],h->out,h->in,(int)role,size,schema,corr);
    if(r!=AX_MBOX_OK) return mb_result(r);
    *handle=++h->n; return 1;
}
static AxMboxRelay *mb_get(uint32_t handle) {
    return handle>=1&&handle<=relay_host.n ? &relay_host.relay[handle-1] : NULL;
}
static int mb_send(void *context,uint32_t handle,const unsigned char *p,size_t n) {
    (void)context; AxMboxRelay *r=mb_get(handle);
    return r ? mb_result(ax_mbox_send(r,p,n)) : -2;
}
static int mb_recv(void *context,uint32_t handle,unsigned char *p,size_t cap,size_t *n) {
    (void)context; AxMboxRelay *r=mb_get(handle);
    return r ? mb_result(ax_mbox_recv(r,p,cap,n)) : -2;
}
/* This is a configuration probe only: it does not create a directory or packet. */
static void configure_relay(AxHost *host) {
    char root[1024];
#ifdef _WIN32
    const wchar_t *wroot=_wgetenv(L"AXIOM_DHMP_MAILBOX");
    if (!wroot || !WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,wroot,-1,
                                       root,(int)sizeof root,NULL,NULL)) return;
#else
    const char *mroot=getenv("AXIOM_DHMP_MAILBOX");
    if (!mroot || strlen(mroot)>=sizeof root) return;
    strcpy(root,mroot);
#endif
    const char *me=getenv("AXIOM_DHMP_ME"), *peer=getenv("AXIOM_DHMP_PEER");
    if (*root && label_ok(me) && label_ok(peer) && strcmp(me,peer)!=0 && strlen(root)<900) {
        memset(&relay_host,0,sizeof relay_host);
        int no=snprintf(relay_host.out,sizeof relay_host.out,"%s/%s",root,me);
        int ni=snprintf(relay_host.in,sizeof relay_host.in,"%s/%s",root,peer);
        if (no<0 || (size_t)no>=sizeof relay_host.out || ni<0 || (size_t)ni>=sizeof relay_host.in) return;   /* never a truncated path */
        host->mb_open=mb_open; host->mb_send=mb_send; host->mb_recv=mb_recv;
    }
}
static int report(const char *issue,size_t instruction) {
    if(!issue) issue="F_SEMANTIC_FAILURE";
    fprintf(stderr,"{\"status\":\"failed\",\"issue\":\"%s\",\"instruction\":%zu}\n",issue,instruction);
    return 1;
}
static AxHost console_host(void);
/* Trace options: record_to / replay_from are open files or NULL (see TRACE.md). */
typedef struct { FILE *record_to; FILE *replay_from; int keep_secrets; } TraceOptions;
static int trace_report(const char *issue,size_t event,const char *detail) {
    fprintf(stderr,"{\"status\":\"failed\",\"issue\":\"%s\",\"event\":%zu,\"detail\":\"%s\"}\n",issue,event,detail);
    return 1;
}
static unsigned char *read_all(FILE *file,size_t limit,size_t *n,const char **issue) {
    if(fseek(file,0,SEEK_END)!=0) {*issue="F_PROGRAM_READ";return NULL;}
    long end=ftell(file);
    if(end<0||(unsigned long)end>limit) {*issue="F_RESOURCE_LIMIT";return NULL;}
    if(fseek(file,0,SEEK_SET)!=0) {*issue="F_PROGRAM_READ";return NULL;}
    *n=(size_t)end;
    unsigned char *bytes=malloc(*n?*n:1);
    if(!bytes) {*issue="F_MEMORY_UNAVAILABLE";return NULL;}
    if(fread(bytes,1,*n,file)!=*n) {free(bytes);*issue="F_PROGRAM_READ";return NULL;}
    return bytes;
}
/* --native lib: a library made by compiler/axnative.py from exactly this program (docs/NATIVE.md). */
static const AxNatModule *native_module;
#ifdef _WIN32
static int load_native(const wchar_t *path) {
    HMODULE h=LoadLibraryW(path);
    FARPROC f=h?GetProcAddress(h,AXN_SYMBOL):NULL;
    AxNatModuleFn get=NULL; if(f) memcpy(&get,&f,sizeof get);
    native_module=f?get():NULL;
    return native_module!=NULL;
}
#else
static int load_native(const char *path) {
    void *h=dlopen(path,RTLD_NOW|RTLD_LOCAL);
    void *f=h?dlsym(h,AXN_SYMBOL):NULL;
    AxNatModuleFn get=NULL; if(f) memcpy(&get,&f,sizeof get);   /* object to function pointer, without a cast ISO C forbids */
    native_module=f?get():NULL;
    return native_module!=NULL;
}
#endif
static int run_file(FILE *file,TraceOptions trace) {
    if(!file) return report("F_PROGRAM_OPEN",0);
    size_t n; const char *issue;
    unsigned char *bytes=read_all(file,4*1024*1024ul,&n,&issue);
    fclose(file);
    if(!bytes) return report(issue,0);
    if(native_module && !ax_native_matches(native_module,bytes,n)) {
        free(bytes);
        fputs("{\"status\":\"failed\",\"issue\":\"F_NATIVE_MISMATCH\",\"detail\":\"the native library was generated from other program bytes or another ABI\"}\n",stderr);
        return 1;
    }
    ax_native_attach(native_module);
    AxHost host=console_host();
    DhmpHost dhmp={0};
    host.context=&dhmp;              /* DHMP services keep their state here; the others ignore context */

    (void)dhmp_config(&dhmp.config);
    AxTrace *t=NULL;
    if(trace.record_to) {
        t=ax_trace_record(trace.record_to,host,bytes,n,trace.keep_secrets);
        if(!t) {free(bytes);return report("F_MEMORY_UNAVAILABLE",0);}
    } else if(trace.replay_from) {
        size_t tn; unsigned char *tb=read_all(trace.replay_from,256*1024*1024ul,&tn,&issue);
        if(!tb) {free(bytes);return trace_report(strcmp(issue,"F_PROGRAM_READ")?issue:"F_TRACE_READ",0,"cannot read the recording");}
        int same=1;
        AxHost display={0}; display.write_text=write_text;   /* replay shows output and touches nothing else */
        t=ax_trace_replay(tb,tn,display,bytes,n,&same,&issue); free(tb);
        if(!t) {free(bytes);return trace_report(issue,0,"bad recording header");}
        if(!same) fputs("{\"note\":\"program bytes differ from the recorded program; replaying its effects anyway\"}\n",stderr);
    }
    AxRunResult result=ax_run(bytes,n,t?ax_trace_host(t):host);
    ax_web_shutdown();
    if(native_module && getenv("AXIOM_NATIVE_STATS")) {
        uint64_t entries,bails,outs; ax_native_stats(&entries,&bails); ax_native_budget_stats(&outs);
        fprintf(stderr,"{\"native\":{\"functions\":%zu,\"entries\":%llu,\"bails\":%llu,\"steps_out\":%llu}}\n",
                native_module->nfn,(unsigned long long)entries,(unsigned long long)bails,(unsigned long long)outs);
    }
    ax_dhmp_session_close(dhmp.session);
    free(bytes);
    if(t) {
        size_t event=0; const char *detail="";
        const char *bad=ax_trace_finish(t,result,&event,&detail);
        ax_trace_free(t);
        if(bad) return trace_report(bad,event,detail);
    }
    if(result.status==AX_RUN_FAILURE) {
        if(!result.failure_site) return report(result.failure,result.instruction);
        fprintf(stderr,"{\"status\":\"failed\",\"issue\":\"%s\",\"instruction\":%zu,\"function\":%zu,\"at\":%zu}\n",
                result.failure,result.instruction,result.failure_function,result.failure_offset);
        return 1;
    }
    return result.status==AX_RUN_OK?0:report(ax_run_issue(result.status),result.instruction);
}
/* Whole-file import. Only regular disk files; the limit is a host policy,
   not an AXIOM value-width restriction. */
#define READ_FILE_LIMIT (256ul*1024*1024)
static int read_file(void *context,const char *path,unsigned char **bytes,size_t *length) {
    (void)context; *bytes=NULL; *length=0;
#ifdef _WIN32
    wchar_t *p=file_path(path);
    if(!p) return 0;
    HANDLE h=CreateFileW(p,GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,
                         NULL,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,NULL);
    DWORD e=h==INVALID_HANDLE_VALUE?GetLastError():0;
    free(p);
    if(h==INVALID_HANDLE_VALUE) return file_error(e);
    BY_HANDLE_FILE_INFORMATION info;
    if(GetFileType(h)!=FILE_TYPE_DISK||!GetFileInformationByHandle(h,&info)||
       (info.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY)) {CloseHandle(h);return 0;}
#else
    int h=open(path,O_RDONLY|O_NONBLOCK|O_CLOEXEC);
    if(h<0) return file_errno(errno);
    struct stat st;
    if(fstat(h,&st)!=0||!S_ISREG(st.st_mode)) {close(h);return 0;}
#endif
    size_t cap=4096,n=0;
    unsigned char *buf=malloc(cap);
    int result=buf?1:0;
    while(result==1) {
        unsigned char extra;
        unsigned char *dest=n==READ_FILE_LIMIT?&extra:buf+n;
        size_t room=n==READ_FILE_LIMIT?1:cap-n;
#ifdef _WIN32
        DWORD got=0;
        if(!ReadFile(h,dest,(DWORD)room,&got,NULL)) {result=file_error(GetLastError());break;}
#else
        ssize_t got=read(h,dest,room);
        if(got<0&&errno==EINTR) continue;
        if(got<0) {result=file_errno(errno);break;}
#endif
        if(!got) break;
        if(n==READ_FILE_LIMIT) {result=0;break;}
        n+=(size_t)got;
        if(n==cap&&cap<READ_FILE_LIMIT) {
            size_t next=cap*2;
            unsigned char *m=realloc(buf,next);
            if(!m) {result=0;break;}
            buf=m;cap=next;
        }
    }
#ifdef _WIN32
    CloseHandle(h);
#else
    close(h);
#endif
    if(result!=1) {free(buf);return result;}
    *bytes=buf; *length=n; return 1;
}
/* offers(): refine "callbacks present" with side-effect-free probes. */
static int offers(void *context,unsigned service) {
    (void)context;
    if(service==AX_SERVICE_RND) { unsigned char probe[1]; return entropy(NULL,probe,1); }
#if defined(AX_X11) && !defined(_WIN32)
    if(service==AX_SERVICE_SCR) {
        if(x_display) return 1;
        Display *d=XOpenDisplay(NULL); if(!d) return 0;
        XCloseDisplay(d); return 1;
    }
#endif
    return 1;
}
static AxHost console_host(void) {
    AxHost host={write_text,NULL,entropy,NULL,NULL,NULL,read_line,read_secret,write_file,clock_ms,offers,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,read_file,NULL,NULL,NULL,NULL,NULL,NULL,NULL};
    const char *net=getenv("AXIOM_LOOPBACK");
    if(net && strcmp(net,"1")==0) { host.net_send=net_send; host.net_recv=net_recv; }
    if(ax_web_configured()) {   /* AXIOM_NET: the person's allowlist for http and tcp (axiom_web.h) */
        host.http=ax_web_http; host.tcp_open=ax_web_tcp_open; host.tcp_send=ax_web_tcp_send;
        host.tcp_recv=ax_web_tcp_recv; host.tcp_close=ax_web_tcp_close;
    }
    if(ax_web_serve_configured()) { host.serve=ax_web_serve; host.answer=ax_web_answer; }   /* AXIOM_DHMP_SERVE */
#if defined(AX_X11) && !defined(_WIN32)
    host.screen_begin=screen_begin; host.screen_read=screen_read; host.screen_end=screen_end;
#endif
    configure_relay(&host);
    AxDhmpSessionConfig config;
    if(dhmp_config(&config)) {
        host.dh_open=dh_open; host.dh_send=dh_send; host.dh_recv=dh_recv; host.dh_close=dh_close;
    }
    return host;
}
static const char *json_bool(int v) { return v>0 ? "true" : "false"; }
/* --describe: what this host offers, as one JSON object, without running a program.
   The same probes answer offers() inside a program. */
static int describe(void) {
    AxHost host=console_host();
    AxDhmpSessionConfig dhmp; int dhmp_ready=dhmp_config(&dhmp);
    int named_peers=0, learned_peers=0; ax_web_dhmp_known(&named_peers,&learned_peers);
    int serving=ax_web_serve_configured();
#ifdef __linux__
    int raw_built=1;
#else
    int raw_built=0;
#endif
#ifdef _WIN32
    DWORD mode; int tty=GetConsoleMode(GetStdHandle(STD_INPUT_HANDLE),&mode)!=0;
    const char *os="windows";
#else
    int tty=isatty(STDIN_FILENO);
    const char *os="linux";
#endif
#if defined(AX_X11) && !defined(_WIN32)
    int scr_built=1;
#else
    int scr_built=0;
#endif
    printf("{\"host\":\"axiom-host\",\"os\":\"%s\",\"formats\":[1,2],\"format2_opcodes\":{\"min\":1,\"max\":%u},"
           "\"limits\":{\"program_bytes\":%lu,\"trace_bytes\":%lu},"
           "\"services\":{"
           "\"Out\":{\"offered\":%s},"
           "\"Rnd\":{\"offered\":%s},"
           "\"In\":{\"offered\":%s,\"terminal\":%s},"
           "\"In.secret\":{\"offered\":%s,\"hidden\":%s},"
           "\"File\":{\"offered\":%s,\"write\":true,\"read\":true},"
           "\"Scr\":{\"offered\":%s,\"built\":%s},"
           "\"Clock\":{\"offered\":true,\"monotonic\":true,\"unit\":\"ms\"},"
           "\"Relay\":{\"offered\":%s,\"transport\":\"mailbox\"},"
           "\"Net\":{\"offered\":%s,\"http\":true,\"https\":%s,\"tls\":\"%s\",\"tcp\":true,\"dhmp\":{\"profile\":\"DHMP-M1\",\"named_peers\":%d,\"serve\":%s%s%s,\"protected\":%s,\"crypto\":\"%s\"}}},"
           "\"dhmp\":{\"configured\":%s,\"transport\":\"%s\",\"raw_ipv6_built\":%s,"
           "\"data_protocol\":%u,\"control_protocol\":%u,\"record_limit\":%u},"
           "\"trace\":{\"format\":1,\"record\":true,\"replay\":true}}\n",
           os,ax_run2_opcode_limit()-1,4ul*1024*1024,256ul*1024*1024,
           json_bool(ax_host_offers(&host,AX_SERVICE_OUT)),json_bool(ax_host_offers(&host,AX_SERVICE_RND)),
           json_bool(ax_host_offers(&host,AX_SERVICE_IN)),json_bool(tty),
           json_bool(ax_host_offers(&host,AX_SERVICE_IN_SECRET)),json_bool(tty),
           json_bool(ax_host_offers(&host,AX_SERVICE_FILE)),
           json_bool(ax_host_offers(&host,AX_SERVICE_SCR)),json_bool(scr_built),
           json_bool(ax_host_offers(&host,AX_SERVICE_RELAY)),
           json_bool(ax_host_offers(&host,AX_SERVICE_NET)),json_bool(strcmp(ax_web_tls(),"none")!=0),ax_web_tls(),
           named_peers,serving?"\"":"",serving?getenv("AXIOM_DHMP_SERVE"):"false",serving?"\"":"",
           json_bool(ax_web_dhmp_protection()),ax_crypto_provider(),
           json_bool(dhmp_ready),!dhmp_ready?"none":dhmp.mode==AX_DHMP_RAW6?"raw6":"udp",
           json_bool(raw_built),dhmp_ready&&dhmp.mode==AX_DHMP_RAW6?253u:0u,
           dhmp_ready&&dhmp.mode==AX_DHMP_RAW6?254u:0u,
           !dhmp_ready?0u:dhmp.mode==AX_DHMP_RAW6?1240u:1232u);
    return fflush(stdout)==0 ? 0 : 1;
}
#define USAGE " [--native lib] [--record trace.axtrace [--record-secrets] | --replay trace.axtrace] program.axiom\n       or: --describe\n"
#ifdef _WIN32
int wmain(int argc,wchar_t **argv) {
    TraceOptions trace={NULL,NULL,0}; int i=1;
    if(argc==2 && !wcscmp(argv[1],L"--describe")) return describe();
    for(;i<argc-1;i++) {
        if(!wcscmp(argv[i],L"--record-secrets")) trace.keep_secrets=1;
        else if(!wcscmp(argv[i],L"--record") && i+1<argc-1 && !trace.record_to && !trace.replay_from) {
            if(!(trace.record_to=_wfopen(argv[++i],L"wb"))) return trace_report("F_TRACE_OPEN",0,"cannot create the recording");
        } else if(!wcscmp(argv[i],L"--replay") && i+1<argc-1 && !trace.record_to && !trace.replay_from) {
            if(!(trace.replay_from=_wfopen(argv[++i],L"rb"))) return trace_report("F_TRACE_OPEN",0,"cannot open the recording");
        } else if(!wcscmp(argv[i],L"--native") && i+1<argc-1 && !native_module) {
            if(!load_native(argv[++i])) return trace_report("F_NATIVE_OPEN",0,"cannot load the native library");
        } else break;
    }
    if(i!=argc-1 || (trace.keep_secrets && !trace.record_to)) {fputs("Usage: WindowsAdapter.exe" USAGE,stderr);return 2;}
    int r=run_file(_wfopen(argv[i],L"rb"),trace);
    if(trace.replay_from) fclose(trace.replay_from);
    if(trace.record_to && fclose(trace.record_to)!=0 && !r) r=trace_report("F_TRACE_WRITE",0,"the trace file could not be closed");
    return r;
}
#else
int main(int argc,char **argv) {
    signal(SIGPIPE,SIG_IGN);
    TraceOptions trace={NULL,NULL,0}; int i=1;
    if(argc==2 && !strcmp(argv[1],"--describe")) return describe();
    for(;i<argc-1;i++) {
        if(!strcmp(argv[i],"--record-secrets")) trace.keep_secrets=1;
        else if(!strcmp(argv[i],"--record") && i+1<argc-1 && !trace.record_to && !trace.replay_from) {
            if(!(trace.record_to=fopen(argv[++i],"wb"))) return trace_report("F_TRACE_OPEN",0,"cannot create the recording");
        } else if(!strcmp(argv[i],"--replay") && i+1<argc-1 && !trace.record_to && !trace.replay_from) {
            if(!(trace.replay_from=fopen(argv[++i],"rb"))) return trace_report("F_TRACE_OPEN",0,"cannot open the recording");
        } else if(!strcmp(argv[i],"--native") && i+1<argc-1 && !native_module) {
            if(!load_native(argv[++i])) return trace_report("F_NATIVE_OPEN",0,"cannot load the native library");
        } else break;
    }
    if(i!=argc-1 || (trace.keep_secrets && !trace.record_to)) {fputs("Usage: axiom-host" USAGE,stderr);return 2;}
    int r=run_file(fopen(argv[i],"rb"),trace);
    if(trace.replay_from) fclose(trace.replay_from);
    if(trace.record_to && fclose(trace.record_to)!=0 && !r) r=trace_report("F_TRACE_WRITE",0,"the trace file could not be closed");
    return r;
}
#endif
