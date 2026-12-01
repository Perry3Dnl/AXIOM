#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include <stdio.h>
#include "axiom_dhmp_mailbox.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <io.h>
#include <wchar.h>
/* The shared layer's paths are UTF-8. Never use the active ANSI code page. */
static int wide_path(const char *s, wchar_t *out, int cap) {
    return MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,s,-1,out,cap)>0;
}
static FILE *box_fopen(const char *path, const char *mode) {
    wchar_t p[8192], m[8];
    if (!wide_path(path,p,8192) || !wide_path(mode,m,8)) { errno=EINVAL; return NULL; }
    return _wfopen(p,m);
}
static int box_remove(const char *path) {
    wchar_t p[8192]; return wide_path(path,p,8192) && DeleteFileW(p);
}
static int box_move(const char *from, const char *to, int replace) {
    wchar_t a[8192], b[8192];
    return wide_path(from,a,8192) && wide_path(to,b,8192) &&
        MoveFileExW(a,b,MOVEFILE_WRITE_THROUGH | (replace?MOVEFILE_REPLACE_EXISTING:0));
}
static int box_mkdir(const char *path) {
    wchar_t p[8192]; if (!wide_path(path,p,8192)) return 0;
    if (CreateDirectoryW(p,NULL)) return 1;
    DWORD attrs=GetFileAttributesW(p);
    return attrs!=INVALID_FILE_ATTRIBUTES && (attrs&FILE_ATTRIBUTE_DIRECTORY)!=0;
}
typedef struct { HANDLE h; WIN32_FIND_DATAW entry; int first; } BoxDir;
static int box_opendir(const char *path, BoxDir *d) {
    char glob[8192]; wchar_t p[8192];
    int n=snprintf(glob,sizeof glob,"%s/*",path);
    if (n<0 || (size_t)n>=sizeof glob || !wide_path(glob,p,8192)) return -1;
    d->h=FindFirstFileW(p,&d->entry); d->first=1;
    if (d->h!=INVALID_HANDLE_VALUE) return 1;
    DWORD err=GetLastError();
    return err==ERROR_FILE_NOT_FOUND || err==ERROR_PATH_NOT_FOUND ? 0 : -1;
}
static int box_next(BoxDir *d, char *name, size_t cap) {
    if (!d->first && !FindNextFileW(d->h,&d->entry))
        return GetLastError()==ERROR_NO_MORE_FILES ? 0 : -1;
    d->first=0;
    return WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,d->entry.cFileName,-1,
                               name,(int)cap,NULL,NULL)>0 ? 1 : -1;
}
static void box_closedir(BoxDir *d) { FindClose(d->h); }
#else
#include <dirent.h>
#include <sys/stat.h>
#include <unistd.h>
#define box_fopen fopen
#define box_remove remove
static int box_move(const char *from, const char *to, int replace) {
    (void)replace; return rename(from,to)==0;
}
static int box_mkdir(const char *path) {
    if (mkdir(path,0777)==0) return 1;
    struct stat s;
    return errno==EEXIST && stat(path,&s)==0 && S_ISDIR(s.st_mode);
}
typedef struct { DIR *handle; } BoxDir;
static int box_opendir(const char *path, BoxDir *d) {
    d->handle=opendir(path); return d->handle ? 1 : errno==ENOENT ? 0 : -1;
}
static int box_next(BoxDir *d, char *name, size_t cap) {
    errno=0; struct dirent *e=readdir(d->handle);
    if (!e) return errno ? -1 : 0;
    size_t n=strlen(e->d_name); if (n>=cap) return -1;
    memcpy(name,e->d_name,n+1); return 1;
}
static void box_closedir(BoxDir *d) { closedir(d->handle); }
#endif
/* Flush the cursor contents before replacing the previous cursor.
   This does not claim crash-transactional delivery across a power failure. */
static int box_close_write(FILE *f, int ok) {
    ok=fflush(f)==0 && ok;
#ifdef _WIN32
    if (ok) ok=_commit(_fileno(f))==0;
#else
    if (ok) ok=fsync(fileno(f))==0;
#endif
    return fclose(f)==0 && ok;
}
#define MAX_RECORD AX_MBOX_MAX_RECORD
#define MAX_PACKETS 100000u
#define CONTROL AX_MBOX_CONTROL
#define DATA AX_MBOX_DATA
const char *const ax_mbox_channel[2] = {"control","data"};
#define CHANNEL ax_mbox_channel
void (*ax_mbox_report)(const char *path, const char *why);
typedef AxMboxPacket Packet;
typedef AxMboxList List;
typedef AxMboxSession Session;

static int hexval(int c) { return c>='0'&&c<='9' ? c-'0' : c>='a'&&c<='f' ? c-'a'+10 : -1; }
int ax_mbox_parse_hex(const char *s, uint8_t *out, size_t cap, size_t *n) {
    size_t k=strlen(s);
    if (k==0 || k%2 || k/2>cap) return 0;
    for (size_t i=0;i<k/2;i++) {
        int hi=hexval((unsigned char)s[2*i]), lo=hexval((unsigned char)s[2*i+1]);
        if (hi<0||lo<0) return 0;
        out[i]=(uint8_t)(hi<<4|lo);
    }
    *n=k/2; return 1;
}
void ax_mbox_put_hex(FILE *f, const uint8_t *b, size_t n) { for (size_t i=0;i<n;i++) fprintf(f,"%02x",b[i]); }
static int cmp_seq(const void *a, const void *b) {
    unsigned x=((const Packet*)a)->seq, y=((const Packet*)b)->seq; return x<y ? -1 : x>y;
}
static void invalid(const char *path, const char *why) { if (ax_mbox_report) ax_mbox_report(path,why); }
/* Read every packet of a channel, sorted by seq. Malformed files are reported and skipped. */
int ax_mbox_load(const char *box, int ch, List *out) {
    char dir[4096]; snprintf(dir,sizeof dir,"%s/%s",box,CHANNEL[ch]);
    out->p=NULL; out->n=0;
    BoxDir d; int opened=box_opendir(dir,&d);
    if (opened<=0) return opened==0;            /* no packets yet, or I/O error */
    size_t cap=0; char nm[4096]; int entry;
    while ((entry=box_next(&d,nm,sizeof nm))>0) {
        if (nm[0]=='.') continue;
        char path[8192]; snprintf(path,sizeof path,"%s/%s",dir,nm);
        unsigned seq=0; int ok=strlen(nm)==12 && !strcmp(nm+8,".hex");
        for (int i=0; ok && i<8; i++) { if (nm[i]<'0'||nm[i]>'9') ok=0; else seq=seq*10+(unsigned)(nm[i]-'0'); }
        if (!ok || !seq) { invalid(path,"file name is not <8 digits>.hex"); continue; }
        FILE *f=box_fopen(path,"rb"); char text[2*MAX_RECORD+3]; size_t k=0;
        if (!f) { invalid(path,"cannot read"); continue; }
        k=fread(text,1,sizeof text-1,f); int more=fgetc(f)!=EOF; fclose(f);
        text[k]=0;
        if (more || k==0 || text[k-1]!='\n') { invalid(path,"not one hex line"); continue; }
        text[k-1]=0;
        if (cap==out->n) {
            if (out->n>=MAX_PACKETS) { invalid(path,"too many packets"); break; }
            cap=cap?cap*2:16; Packet *np=realloc(out->p,cap*sizeof *np);
            if (!np) { box_closedir(&d); free(out->p); out->p=NULL; out->n=0; return 0; }
            out->p=np;
        }
        Packet *p=&out->p[out->n];
        if (!ax_mbox_parse_hex(text,p->b,sizeof p->b,&p->n)) { invalid(path,"bad hex or too long"); continue; }
        if (ch==CONTROL && p->n!=AX_DHMP_CONTROL_SIZE) { invalid(path,"control packet is not 32 bytes"); continue; }
        p->seq=seq; out->n++;
    }
    box_closedir(&d);
    if (entry<0) { free(out->p); out->p=NULL; out->n=0; return 0; }
    if (out->n) qsort(out->p,out->n,sizeof *out->p,cmp_seq);   /* qsort(NULL,0) is undefined */
    return 1;
}
static int path_sep(char c) {
#ifdef _WIN32
    return c=='/' || c=='\\';
#else
    return c=='/';
#endif
}
int ax_mbox_mkdirs(const char *path) {
    char p[4096]; size_t n=strlen(path), start=1;
    if (!n || n>=sizeof p) return 0;
    memcpy(p,path,n+1);
#ifdef _WIN32
    if (n>=2 && p[1]==':') start=2;   /* never create "C:" */
    else if (n>=2 && path_sep(p[0]) && path_sep(p[1])) {
        /* Skip a UNC server and share; only create directories within it. */
        start=2;
        while (start<n && !path_sep(p[start])) start++;
        if (start==n) return box_mkdir(p);
        start++;
        while (start<n && !path_sep(p[start])) start++;
    }
#endif
    for (size_t i=start;i<=n;i++) if (path_sep(p[i]) || p[i]==0) {
        char c=p[i]; p[i]=0;
        if (*p && !box_mkdir(p)) return 0;
        p[i]=c;
    }
    return 1;
}
unsigned ax_mbox_write(const char *box, int ch, const uint8_t *b, size_t n) {
    char dir[4096]; snprintf(dir,sizeof dir,"%s/%s",box,CHANNEL[ch]);
    if (!ax_mbox_mkdirs(dir)) return 0;
    List l; if (!ax_mbox_load(box,ch,&l)) return 0;
    unsigned seq = l.n ? l.p[l.n-1].seq+1 : 1; free(l.p);
    if (seq>99999999u) return 0;
    char tmp[8192], path[8192];
    snprintf(path,sizeof path,"%s/%08u.hex",dir,seq); snprintf(tmp,sizeof tmp,"%s/.%08u.tmp",dir,seq);
    FILE *f=box_fopen(tmp,"wb"); if (!f) return 0;
    ax_mbox_put_hex(f,b,n); int ok=fputc('\n',f)!=EOF; ok=box_close_write(f,ok);
    if (!ok || !box_move(tmp,path,0)) { box_remove(tmp); return 0; }   /* readers never see half a packet */
    return seq;
}
int ax_mbox_parse_u(const char *s, unsigned long max, unsigned long *v) {
    char *end; errno=0; unsigned long x=strtoul(s,&end,10);
    if (!*s || *end || errno || x>max || s[0]=='-') return 0;
    *v=x; return 1;
}
int ax_mbox_local_config(const char *size, const char *schema, AxDhmpControl *c) {
    unsigned long n; size_t k;
    memset(c,0,sizeof *c);
    if (!ax_mbox_parse_u(size,MAX_RECORD,&n) || !ax_dhmp_record_valid(n,n,MAX_RECORD)) { fputs("bad SIZE\n",stderr); return 0; }
    if (!ax_mbox_parse_hex(schema,c->schema,16,&k) || k!=16) { fputs("SCHEMA must be 32 hex digits\n",stderr); return 0; }
    c->version=AX_DHMP_VERSION; c->record_size=(uint16_t)n; c->receive_limit=(uint16_t)n;
    return 1;
}
static void decode_all(const List *l, AxDhmpControl *out, int *ok) {
    for (size_t i=0;i<l->n;i++) ok[i]=ax_dhmp_decode(&out[i],l->p[i].b,l->p[i].n);
}
Session ax_mbox_session(const List *oc, const List *ic) {
    Session s={0};
    AxDhmpControl *o=calloc(oc->n+1,sizeof *o), *in=calloc(ic->n+1,sizeof *in);
    int *ook=calloc(oc->n+1,sizeof(int)), *iok=calloc(ic->n+1,sizeof(int));
    if (!o||!in||!ook||!iok) goto done;
    decode_all(oc,o,ook); decode_all(ic,in,iok);
    for (int side=0; side<2; side++) {                 /* HELLO from us (side 0) or from the peer (side 1) */
        const List *hl = side ? ic : oc; AxDhmpControl *h = side ? in : o; int *hok = side ? iok : ook;
        const List *al = side ? oc : ic; AxDhmpControl *a = side ? o : in; int *aok = side ? ook : iok;
        for (size_t i=0;i<hl->n;i++) if (hok[i] && h[i].type==AX_DHMP_HELLO) {
            Session t={1,h[i].correlation,!side,0,0,0,h[i].record_size};
            for (size_t j=0;j<al->n;j++) if (aok[j] && a[j].correlation==t.corr && a[j].type!=AX_DHMP_HELLO) {
                t.answered=1; t.accepted=a[j].type==AX_DHMP_ACCEPT; t.reason=a[j].reason;
                if (t.accepted && side==0) {          /* initiator re-checks the peer's ACCEPT, as the socket session does */
                    AxDhmpControl x=a[j]; x.type=AX_DHMP_HELLO; x.reason=0;
                    t.reason=ax_dhmp_evaluate(&h[i],&x); t.accepted=t.reason==0;
                }
                break;
            }
            if (!s.have || (t.accepted && !s.accepted) || (t.accepted==s.accepted && t.answered>=s.answered)) s=t;
        }
    }
done:
    free(o); free(in); free(ook); free(iok);
    return s;
}

/* ACCEPT or REJECT every HELLO in IN that OUT has not answered yet. Stateless and idempotent.
   on_answer (may be NULL) hears each decision. Returns 1, or 0 on I/O failure. */
int ax_mbox_answer(const char *out, const char *in, const AxDhmpControl *local,
                   void (*on_answer)(uint32_t corr, unsigned reason)) {
    List oc, ic; uint8_t bytes[AX_DHMP_CONTROL_SIZE]; int ok=1;
    if (!ax_mbox_load(out,CONTROL,&oc)) return 0;
    if (!ax_mbox_load(in,CONTROL,&ic)) { free(oc.p); return 0; }
    for (size_t i=0;i<ic.n && ok;i++) {
        AxDhmpControl h; if (!ax_dhmp_decode(&h,ic.p[i].b,ic.p[i].n) || h.type!=AX_DHMP_HELLO) continue;
        int done=0;
        for (size_t j=0;j<oc.n && !done;j++) { AxDhmpControl a;
            done=ax_dhmp_decode(&a,oc.p[j].b,oc.p[j].n) && a.type!=AX_DHMP_HELLO && a.correlation==h.correlation; }
        if (done) continue;
        unsigned reason=ax_dhmp_evaluate(local,&h);
        AxDhmpControl a=*local; a.correlation=h.correlation;
        a.type = reason ? AX_DHMP_REJECT : AX_DHMP_ACCEPT; a.reason=(uint8_t)reason;
        if (on_answer) on_answer(h.correlation,reason);
        ok = ax_dhmp_encode(bytes,&a) && ax_mbox_write(out,CONTROL,bytes,sizeof bytes);
        free(oc.p); if (ok && !ax_mbox_load(out,CONTROL,&oc)) { ok=0; oc.p=NULL; }
    }
    free(oc.p); free(ic.p); return ok;
}

int ax_mbox_open(AxMboxRelay *r, const char *out, const char *in, int role,
                 unsigned size, const uint8_t schema[16], uint32_t corr) {
    memset(r,0,sizeof *r);
    if ((role!=1 && role!=2) || (role==1 && !corr) || !ax_dhmp_record_valid(size,size,MAX_RECORD)
        || strlen(out)>=sizeof r->out || strlen(in)>=sizeof r->in) return AX_MBOX_RANGE;
    strcpy(r->out,out); strcpy(r->in,in); r->role=role;
    r->local.version=AX_DHMP_VERSION; r->local.record_size=(uint16_t)size; r->local.receive_limit=(uint16_t)size;
    memcpy(r->local.schema,schema,16); r->local.correlation=corr;
    if (role==2) return ax_mbox_answer(out,in,&r->local,NULL) ? AX_MBOX_OK : AX_MBOX_IO;
    List oc; if (!ax_mbox_load(out,CONTROL,&oc)) return AX_MBOX_IO;
    int have=0, clash=0;
    for (size_t i=0;i<oc.n;i++) { AxDhmpControl h;
        if (ax_dhmp_decode(&h,oc.p[i].b,oc.p[i].n) && h.type==AX_DHMP_HELLO && h.correlation==corr) {
            have=1; clash |= h.record_size!=size || memcmp(h.schema,schema,16)!=0; } }
    free(oc.p);
    if (clash) return AX_MBOX_RANGE;                 /* same correlation, other terms: refuse */
    if (have) return AX_MBOX_OK;                     /* rerun: the HELLO is already out */
    AxDhmpControl hello=r->local; hello.type=AX_DHMP_HELLO; uint8_t b[AX_DHMP_CONTROL_SIZE];
    return ax_dhmp_encode(b,&hello) && ax_mbox_write(out,CONTROL,b,sizeof b) ? AX_MBOX_OK : AX_MBOX_IO;
}
/* 1 when this relay's session is established, 0 not yet, -1 I/O. The acceptor first answers new HELLOs. */
static int established(AxMboxRelay *r, Session *s) {
    if (r->role==2 && !ax_mbox_answer(r->out,r->in,&r->local,NULL)) return -1;
    List oc, ic;
    if (!ax_mbox_load(r->out,CONTROL,&oc)) return -1;
    if (!ax_mbox_load(r->in,CONTROL,&ic)) { free(oc.p); return -1; }
    *s=ax_mbox_session(&oc,&ic); free(oc.p); free(ic.p);
    if (!s->have || !s->accepted || s->size!=r->local.record_size) return 0;
    if (r->role==1) return s->initiator && s->corr==r->local.correlation;
    return !s->initiator;
}
int ax_mbox_send(AxMboxRelay *r, const uint8_t *record, size_t n) {
    Session s; int e=established(r,&s);
    if (e<0) return AX_MBOX_IO;
    if (!e) return AX_MBOX_PENDING;
    if (n!=s.size) return AX_MBOX_RANGE;
    return ax_mbox_write(r->out,DATA,record,n) ? AX_MBOX_OK : AX_MBOX_IO;
}
static int read_cursor(const char *path, unsigned *seq) {
    FILE *f=box_fopen(path,"rb"); *seq=0;
    if (!f) return errno==ENOENT;
    char t[16]={0}; size_t k=fread(t,1,sizeof t-1,f); fclose(f);
    unsigned long v; if (k<2 || t[k-1]!='\n') return 0;
    t[k-1]=0; if (!ax_mbox_parse_u(t,99999999ul,&v)) return 0;
    *seq=(unsigned)v; return 1;
}
static int write_cursor(const char *dir, const char *path, unsigned seq) {
    char tmp[1300]; snprintf(tmp,sizeof tmp,"%s.tmp",path);
    if (!ax_mbox_mkdirs(dir)) return 0;
    FILE *f=box_fopen(tmp,"wb"); if (!f) return 0;
    int ok=fprintf(f,"%u\n",seq)>0; ok=box_close_write(f,ok);
    if (!ok || !box_move(tmp,path,1)) { box_remove(tmp); return 0; }
    return 1;
}
int ax_mbox_recv(AxMboxRelay *r, uint8_t *record, size_t cap, size_t *n) {
    Session s; int e=established(r,&s);
    if (e<0) return AX_MBOX_IO;
    if (!e) return AX_MBOX_PENDING;
    char dir[1100], path[1200]; unsigned cur;
    snprintf(dir,sizeof dir,"%s/.state",r->out); snprintf(path,sizeof path,"%s/recv-cursor",dir);
    if (!read_cursor(path,&cur)) return AX_MBOX_IO;
    List id; if (!ax_mbox_load(r->in,DATA,&id)) return AX_MBOX_IO;
    size_t i=0; while (i<id.n && id.p[i].seq<=cur) i++;
    if (i==id.n) { free(id.p); return AX_MBOX_PENDING; }
    AxMboxPacket *p=&id.p[i]; int res;
    if (!write_cursor(dir,path,p->seq)) res=AX_MBOX_IO;            /* at most once: advance first */
    else if (p->n!=s.size || p->n>cap) res=AX_MBOX_BAD;            /* malformed record: skipped */
    else { memcpy(record,p->b,p->n); *n=p->n; res=AX_MBOX_OK; }
    free(id.p); return res;
}
