/* DHMP V1 over a store-and-forward mailbox (docs/DHMP_RELAY.md).

   Two environments that cannot open a socket to each other (sandboxes with no inbound
   connections, no IPv6, outbound HTTPS only) can still exchange byte-exact DHMP V1 packets: each
   side appends packets as files to its own outbox, and a sync step (tools/dhmp_relay_sync.py,
   or a GitHub file commit) copies the peer's outbox into the local inbox. Every packet written or
   read here goes through the native codec in axiom_dhmp.c; nothing is trusted unvalidated.

   Layout: <box>/control/<seq>.hex and <box>/data/<seq>.hex, seq = 8 decimal digits from
   00000001, one lowercase-hex packet per file plus a newline, never rewritten.

   dhmp_mailbox hello  OUT SIZE SCHEMA CORR       write a HELLO (initiator)
   dhmp_mailbox answer OUT IN SIZE SCHEMA         ACCEPT/REJECT every unanswered HELLO in IN
   dhmp_mailbox send   OUT IN HEX                 write one data record (session must be established)
   dhmp_mailbox show   OUT IN                     every packet and the session state, as JSON lines
   SCHEMA is 32 hex digits (16 bytes); SIZE is the fixed record size; CORR is a nonzero 32-bit number. */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "axiom_dhmp.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
int main(void) { fputs("dhmp_mailbox: POSIX only for now\n",stderr); return 2; }
#else
#include <dirent.h>
#include <sys/stat.h>

#define MAX_RECORD 1232u
#define MAX_PACKETS 100000u
enum { CONTROL, DATA };
static const char *CHANNEL[] = {"control","data"};
static int bad_files;

typedef struct { unsigned seq; size_t n; uint8_t b[MAX_RECORD]; } Packet;
typedef struct { Packet *p; size_t n; } List;

static int hexval(int c) { return c>='0'&&c<='9' ? c-'0' : c>='a'&&c<='f' ? c-'a'+10 : -1; }
static int parse_hex(const char *s, uint8_t *out, size_t cap, size_t *n) {
    size_t k=strlen(s);
    if (k==0 || k%2 || k/2>cap) return 0;
    for (size_t i=0;i<k/2;i++) {
        int hi=hexval((unsigned char)s[2*i]), lo=hexval((unsigned char)s[2*i+1]);
        if (hi<0||lo<0) return 0;
        out[i]=(uint8_t)(hi<<4|lo);
    }
    *n=k/2; return 1;
}
static void put_hex(FILE *f, const uint8_t *b, size_t n) { for (size_t i=0;i<n;i++) fprintf(f,"%02x",b[i]); }
static int cmp_seq(const void *a, const void *b) {
    unsigned x=((const Packet*)a)->seq, y=((const Packet*)b)->seq; return x<y ? -1 : x>y;
}
static void invalid(const char *path, const char *why) {
    printf("{\"invalid\":\"%s\",\"why\":\"%s\"}\n",path,why); bad_files++;
}
/* Read every packet of a channel, sorted by seq. Malformed files are reported and skipped. */
static int load(const char *box, int ch, List *out) {
    char dir[4096]; snprintf(dir,sizeof dir,"%s/%s",box,CHANNEL[ch]);
    out->p=NULL; out->n=0;
    DIR *d=opendir(dir);
    if (!d) return errno==ENOENT;               /* no packets yet */
    size_t cap=0; struct dirent *e;
    while ((e=readdir(d))) {
        const char *nm=e->d_name;
        if (nm[0]=='.') continue;
        char path[8192]; snprintf(path,sizeof path,"%s/%s",dir,nm);
        unsigned seq=0; int ok=strlen(nm)==12 && !strcmp(nm+8,".hex");
        for (int i=0; ok && i<8; i++) { if (nm[i]<'0'||nm[i]>'9') ok=0; else seq=seq*10+(unsigned)(nm[i]-'0'); }
        if (!ok || !seq) { invalid(path,"file name is not <8 digits>.hex"); continue; }
        FILE *f=fopen(path,"rb"); char text[2*MAX_RECORD+3]; size_t k=0;
        if (!f) { invalid(path,"cannot read"); continue; }
        k=fread(text,1,sizeof text-1,f); int more=fgetc(f)!=EOF; fclose(f);
        text[k]=0;
        if (more || k==0 || text[k-1]!='\n') { invalid(path,"not one hex line"); continue; }
        text[k-1]=0;
        if (cap==out->n) {
            if (out->n>=MAX_PACKETS) { invalid(path,"too many packets"); break; }
            cap=cap?cap*2:16; Packet *np=realloc(out->p,cap*sizeof *np);
            if (!np) { closedir(d); return 0; }
            out->p=np;
        }
        Packet *p=&out->p[out->n];
        if (!parse_hex(text,p->b,sizeof p->b,&p->n)) { invalid(path,"bad hex or too long"); continue; }
        if (ch==CONTROL && p->n!=AX_DHMP_CONTROL_SIZE) { invalid(path,"control packet is not 32 bytes"); continue; }
        p->seq=seq; out->n++;
    }
    closedir(d);
    qsort(out->p,out->n,sizeof *out->p,cmp_seq);
    return 1;
}
static int mkdirs(const char *path) {               /* mkdir -p */
    char p[4096]; size_t n=strlen(path);
    if (!n || n>=sizeof p) return 0;
    memcpy(p,path,n+1);
    for (size_t i=1;i<=n;i++) if (p[i]=='/' || p[i]==0) {
        char c=p[i]; p[i]=0;
        if (mkdir(p,0777)!=0 && errno!=EEXIST) return 0;
        p[i]=c;
    }
    return 1;
}
static int write_packet(const char *box, int ch, const uint8_t *b, size_t n) {
    char dir[4096]; snprintf(dir,sizeof dir,"%s/%s",box,CHANNEL[ch]);
    if (!mkdirs(dir)) return 0;
    List l; if (!load(box,ch,&l)) return 0;
    unsigned seq = l.n ? l.p[l.n-1].seq+1 : 1; free(l.p);
    if (seq>99999999u) return 0;
    char tmp[8192], path[8192];
    snprintf(path,sizeof path,"%s/%08u.hex",dir,seq); snprintf(tmp,sizeof tmp,"%s/.%08u.tmp",dir,seq);
    FILE *f=fopen(tmp,"wb"); if (!f) return 0;
    put_hex(f,b,n); int ok=fputc('\n',f)!=EOF; ok=fclose(f)==0 && ok;
    if (!ok || rename(tmp,path)!=0) { remove(tmp); return 0; }   /* readers never see half a packet */
    printf("{\"wrote\":\"%s\",\"bytes\":%zu}\n",path,n);
    return 1;
}
static int parse_u(const char *s, unsigned long max, unsigned long *v) {
    char *end; errno=0; unsigned long x=strtoul(s,&end,10);
    if (!*s || *end || errno || x>max || s[0]=='-') return 0;
    *v=x; return 1;
}
static int local_config(const char *size, const char *schema, AxDhmpControl *c) {
    unsigned long n; size_t k;
    memset(c,0,sizeof *c);
    if (!parse_u(size,MAX_RECORD,&n) || !ax_dhmp_record_valid(n,n,MAX_RECORD)) { fputs("bad SIZE\n",stderr); return 0; }
    if (!parse_hex(schema,c->schema,16,&k) || k!=16) { fputs("SCHEMA must be 32 hex digits\n",stderr); return 0; }
    c->version=AX_DHMP_VERSION; c->record_size=(uint16_t)n; c->receive_limit=(uint16_t)n;
    return 1;
}
/* Session state from both outboxes: the newest HELLO and its answer decide it. */
typedef struct { int have; uint32_t corr; int initiator; int answered; int accepted; unsigned reason; uint16_t size; } Session;
static void decode_all(List *l, AxDhmpControl *out, int *ok) {
    for (size_t i=0;i<l->n;i++) ok[i]=ax_dhmp_decode(&out[i],l->p[i].b,l->p[i].n);
}
static Session session(List *oc, List *ic) {
    Session s={0};
    AxDhmpControl *o=calloc(oc->n+1,sizeof *o), *in=calloc(ic->n+1,sizeof *in);
    int *ook=calloc(oc->n+1,sizeof(int)), *iok=calloc(ic->n+1,sizeof(int));
    if (!o||!in||!ook||!iok) goto done;
    decode_all(oc,o,ook); decode_all(ic,in,iok);
    for (int side=0; side<2; side++) {                 /* HELLO from us (side 0) or from the peer (side 1) */
        List *hl = side ? ic : oc; AxDhmpControl *h = side ? in : o; int *hok = side ? iok : ook;
        List *al = side ? oc : ic; AxDhmpControl *a = side ? o : in; int *aok = side ? ook : iok;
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
static void show_list(const char *dir, int ch, List *l) {
    for (size_t i=0;i<l->n;i++) {
        printf("{\"dir\":\"%s\",\"channel\":\"%s\",\"seq\":%u,",dir,CHANNEL[ch],l->p[i].seq);
        AxDhmpControl c;
        if (ch==DATA) { printf("\"bytes\":\""); put_hex(stdout,l->p[i].b,l->p[i].n); printf("\"}\n"); continue; }
        if (!ax_dhmp_decode(&c,l->p[i].b,l->p[i].n)) { printf("\"type\":\"INVALID\"}\n"); bad_files++; continue; }
        static const char *T[]={"?","HELLO","ACCEPT","REJECT"};
        printf("\"type\":\"%s\",\"version\":%u,\"reason\":%u,\"record_size\":%u,\"receive_limit\":%u,\"correlation\":%lu,\"schema\":\"",
               T[c.type],c.version,c.reason,c.record_size,c.receive_limit,(unsigned long)c.correlation);
        put_hex(stdout,c.schema,16); printf("\"}\n");
    }
}
static int usage(void) {
    fputs("usage: dhmp_mailbox hello OUT SIZE SCHEMA CORR | answer OUT IN SIZE SCHEMA | send OUT IN HEX | show OUT IN\n",stderr);
    return 2;
}
int main(int argc, char **argv) {
    if (argc<3) return usage();
    const char *cmd=argv[1], *out=argv[2];
    AxDhmpControl local; uint8_t bytes[AX_DHMP_CONTROL_SIZE];
    if (!strcmp(cmd,"hello") && argc==6) {
        unsigned long corr;
        if (!local_config(argv[3],argv[4],&local)) return 2;
        if (!parse_u(argv[5],0xfffffffful,&corr) || !corr) { fputs("CORR must be 1..4294967295\n",stderr); return 2; }
        local.type=AX_DHMP_HELLO; local.correlation=(uint32_t)corr;
        return ax_dhmp_encode(bytes,&local) && write_packet(out,CONTROL,bytes,sizeof bytes) ? 0 : 1;
    }
    if (argc<4) return usage();
    const char *in=argv[3];
    List oc,ic,od,id;
    if (!load(out,CONTROL,&oc) || !load(in,CONTROL,&ic) || !load(out,DATA,&od) || !load(in,DATA,&id)) { fputs("cannot read mailbox\n",stderr); return 1; }
    int rc=0;
    if (!strcmp(cmd,"answer") && argc==6) {
        if (!local_config(argv[4],argv[5],&local)) return 2;
        for (size_t i=0;i<ic.n;i++) {
            AxDhmpControl h; if (!ax_dhmp_decode(&h,ic.p[i].b,ic.p[i].n) || h.type!=AX_DHMP_HELLO) continue;
            int done=0;
            for (size_t j=0;j<oc.n && !done;j++) { AxDhmpControl a;
                done=ax_dhmp_decode(&a,oc.p[j].b,oc.p[j].n) && a.type!=AX_DHMP_HELLO && a.correlation==h.correlation; }
            if (done) continue;                                   /* already answered: stateless and idempotent */
            unsigned reason=ax_dhmp_evaluate(&local,&h);
            AxDhmpControl a=local; a.correlation=h.correlation;
            a.type = reason ? AX_DHMP_REJECT : AX_DHMP_ACCEPT; a.reason=(uint8_t)reason;
            printf("{\"answer\":\"%s\",\"correlation\":%lu,\"reason\":%u}\n",reason?"REJECT":"ACCEPT",(unsigned long)h.correlation,reason);
            if (!ax_dhmp_encode(bytes,&a) || !write_packet(out,CONTROL,bytes,sizeof bytes)) { rc=1; break; }
            if (!load(out,CONTROL,&oc)) { rc=1; break; }
        }
    } else if (!strcmp(cmd,"send") && argc==5) {
        Session s=session(&oc,&ic); uint8_t rec[MAX_RECORD]; size_t n;
        if (!s.have || !s.accepted) { fputs("{\"error\":\"no established session\"}\n",stderr); rc=1; }
        else if (!parse_hex(argv[4],rec,sizeof rec,&n) || n!=s.size) { fprintf(stderr,"{\"error\":\"record must be exactly %u bytes of hex\"}\n",s.size); rc=1; }
        else rc = write_packet(out,DATA,rec,n) ? 0 : 1;
    } else if (!strcmp(cmd,"show") && argc==4) {
        show_list("out",CONTROL,&oc); show_list("in",CONTROL,&ic);
        Session s=session(&oc,&ic);
        for (int k=0;k<2;k++) { List *l=k?&id:&od;
            for (size_t i=0;i<l->n;i++) if (!s.accepted || l->p[i].n!=s.size) {
                printf("{\"invalid\":\"%s data %u\",\"why\":\"no session or wrong record size\"}\n",k?"in":"out",l->p[i].seq); bad_files++; } }
        show_list("out",DATA,&od); show_list("in",DATA,&id);
        if (!s.have) printf("{\"session\":null}\n");
        else printf("{\"session\":%lu,\"role\":\"%s\",\"state\":\"%s\",\"reason\":%u,\"record_size\":%u}\n",(unsigned long)s.corr,
                    s.initiator?"initiator":"acceptor", !s.answered?"pending":s.accepted?"established":"rejected",s.reason,s.size);
    } else rc=usage();
    free(oc.p); free(ic.p); free(od.p); free(id.p);
    return rc ? rc : bad_files ? 1 : 0;
}
#endif
