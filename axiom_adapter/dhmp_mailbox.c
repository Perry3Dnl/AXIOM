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
#include "axiom_dhmp_mailbox.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CONTROL AX_MBOX_CONTROL
#define DATA AX_MBOX_DATA
#define CHANNEL ax_mbox_channel
#define MAX_RECORD AX_MBOX_MAX_RECORD
typedef AxMboxList List;
typedef AxMboxSession Session;
static int bad_files;
static void json_text(const char *s) {
    putchar('"');
    for (;*s;s++) {
        unsigned char c=(unsigned char)*s;
        if (c=='"' || c=='\\') { putchar('\\'); putchar(c); }
        else if (c<32) printf("\\u%04x",(unsigned)c);
        else putchar(c);
    }
    putchar('"');
}
static void invalid(const char *path, const char *why) {
    printf("{\"invalid\":"); json_text(path); printf(",\"why\":"); json_text(why); puts("}"); bad_files++;
}
static int write_packet(const char *box, int ch, const uint8_t *b, size_t n) {
    unsigned seq=ax_mbox_write(box,ch,b,n);
    if (seq) { char path[8192]; snprintf(path,sizeof path,"%s/%s/%08u.hex",box,CHANNEL[ch],seq);
        printf("{\"wrote\":"); json_text(path); printf(",\"bytes\":%zu}\n",n); }
    return seq!=0;
}
static void said(uint32_t corr, unsigned reason) {
    printf("{\"answer\":\"%s\",\"correlation\":%lu,\"reason\":%u}\n",reason?"REJECT":"ACCEPT",(unsigned long)corr,reason);
}
#define load ax_mbox_load
#define put_hex ax_mbox_put_hex
#define parse_hex ax_mbox_parse_hex
#define parse_u ax_mbox_parse_u
#define local_config ax_mbox_local_config
#define session ax_mbox_session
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
static int mailbox_main(int argc, char **argv) {
    ax_mbox_report=invalid;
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
        rc = ax_mbox_answer(out,in,&local,said) ? 0 : 1;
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

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>
int wmain(int argc, wchar_t **wide) {
    char **args=calloc((size_t)argc+1,sizeof *args);
    if (!args) return 2;
    int rc=2, made=0;
    for (int i=0;i<argc;i++) {
        int n=WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,wide[i],-1,NULL,0,NULL,NULL);
        if (!n || !(args[i]=malloc((size_t)n))) goto done;
        made++;
        if (!WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,wide[i],-1,args[i],n,NULL,NULL)) goto done;
    }
    rc=mailbox_main(argc,args);
done:
    for (int i=0;i<made;i++) free(args[i]);
    free(args); return rc;
}
#else
int main(int argc, char **argv) { return mailbox_main(argc,argv); }
#endif
