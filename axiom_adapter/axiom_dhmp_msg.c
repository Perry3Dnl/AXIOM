/* DHMP Message Profile 1: see axiom_dhmp_msg.h and docs/DHMP_MESSAGES.md.

   Every datagram is one record of exactly AX_DM_RECORD bytes (DHMP's fixed-record rule):
     0  'D' 'M'        profile mark          2  version (1)       3  kind
     4  flags (bit 0: sent by the opener)     5  0                 6  payload length (u16)
     8  session (u64, chosen by the opener)  16  message number    20  piece index / map base
    24  piece count    28  message length    32  stamp (sender's µs clock) or echoed stamp
    36  CRC-32 of the whole record with these four bytes zero     40  payload (1192 bytes)
   All numbers big-endian. Kinds: OPEN, OPENED, PIECE, MAP, CLOSE, REFUSE.

   A MAP is the receiver's picture of one message: every piece below base has arrived, and bit j
   of the payload says whether piece base+j has. The sender resends what the picture shows missing.
   This is not a byte stream with acknowledgements: messages are whole, pieces may arrive in any
   order, and one record can describe up to 9536 pieces (about 11 MB) at once. */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "axiom_dhmp_msg.h"
#include "axiom_crypto.h"
#include "axiom_dhmp_handshake.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
typedef SOCKET Sock;
typedef int AddrLen;
#define BAD_SOCK INVALID_SOCKET
#define close_sock closesocket
static int sock_init(void) { static int done; if (!done) { WSADATA w; if (WSAStartup(MAKEWORD(2,2),&w)!=0) return 0; done=1; } return 1; }
static int set_nonblock(Sock s) { u_long v=1; return ioctlsocket(s,FIONBIO,&v)==0; }
static int transient(void) { int e=WSAGetLastError(); return e==WSAEWOULDBLOCK||e==WSAEINTR||e==WSAECONNRESET||e==WSAEMSGSIZE||e==WSAENETRESET; }
static uint64_t now_us(void) {
    static LARGE_INTEGER f; LARGE_INTEGER c;
    if (!f.QuadPart) QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&c);
    return (uint64_t)((double)c.QuadPart * 1e6 / (double)f.QuadPart);
}
static uint64_t pid_bits(void) { return (uint64_t)GetCurrentProcessId(); }
#else
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/select.h>
#include <netinet/in.h>
#include <netdb.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <time.h>
typedef int Sock;
typedef socklen_t AddrLen;
#define BAD_SOCK (-1)
#define close_sock close
static int sock_init(void) { return 1; }
static int set_nonblock(Sock s) {
    int f=fcntl(s,F_GETFL), d=fcntl(s,F_GETFD);
    return f>=0 && d>=0 && fcntl(s,F_SETFL,f|O_NONBLOCK)==0 && fcntl(s,F_SETFD,d|FD_CLOEXEC)==0;
}
static int transient(void) { return errno==EAGAIN||errno==EWOULDBLOCK||errno==EINTR||errno==ECONNREFUSED||errno==EMSGSIZE; }
static uint64_t now_us(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return (uint64_t)t.tv_sec*1000000u+(uint64_t)t.tv_nsec/1000u; }
static uint64_t pid_bits(void) { return (uint64_t)getpid(); }
#endif

enum { K_OPEN=1, K_OPENED=2, K_PIECE=3, K_MAP=4, K_CLOSE=5, K_REFUSE=6, K_SETUP=7, K_SEALED=8 };
enum { F_OPENER=1 };
enum { REC=AX_DM_RECORD, HEAD=AX_DM_HEAD, PAY=AX_DM_PAYLOAD };
/* Sealed: 16 clear bytes, an 8-byte counter, the first 1192 bytes of the inner record encrypted, a 16-byte tag. */
enum { OUTER=16, CTR=8, TAG=16, INNER=REC-OUTER-CTR-TAG, SPAY=INNER-HEAD, WINDOW=1024 };
enum { MAX_CLIENT=8, MAX_SERVER=16, MIN_WINDOW=16 };
enum { S_UNSENT=0, S_FLIGHT=1, S_LOST=2, S_ACKED=3 };
static const char PROFILE[8]="DHMP-M1";

/* ------------------------------------------------------------------ records */
static uint32_t crc_table[256];
uint32_t ax_dm_crc32(const unsigned char *p, size_t n) {
    if (!crc_table[1]) for (uint32_t i=0;i<256;i++) { uint32_t c=i; for (int k=0;k<8;k++) c = c&1 ? 0xEDB88320u^(c>>1) : c>>1; crc_table[i]=c; }
    uint32_t c=0xFFFFFFFFu;
    for (size_t i=0;i<n;i++) c=crc_table[(c^p[i])&0xFF]^(c>>8);
    return c^0xFFFFFFFFu;
}
static void put16(unsigned char *p, unsigned v) { p[0]=(unsigned char)(v>>8); p[1]=(unsigned char)v; }
static void put32(unsigned char *p, uint32_t v) { p[0]=(unsigned char)(v>>24); p[1]=(unsigned char)(v>>16); p[2]=(unsigned char)(v>>8); p[3]=(unsigned char)v; }
static void put64(unsigned char *p, uint64_t v) { put32(p,(uint32_t)(v>>32)); put32(p+4,(uint32_t)v); }
static unsigned get16(const unsigned char *p) { return (unsigned)p[0]<<8|p[1]; }
static uint32_t get32(const unsigned char *p) { return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3]; }
static uint64_t get64(const unsigned char *p) { return (uint64_t)get32(p)<<32|get32(p+4); }

typedef struct { unsigned kind, flags, len; uint64_t sid; uint32_t msg, index, count, total, stamp; const unsigned char *pay; } Rec;

static void seal(unsigned char *b, unsigned kind, unsigned flags, uint64_t sid, uint32_t msg, uint32_t index,
                 uint32_t count, uint32_t total, unsigned len, uint32_t stamp) {
    b[0]='D'; b[1]='M'; b[2]=1; b[3]=(unsigned char)kind; b[4]=(unsigned char)flags; b[5]=0; put16(b+6,len);
    put64(b+8,sid); put32(b+16,msg); put32(b+20,index); put32(b+24,count); put32(b+28,total); put32(b+32,stamp);
    put32(b+36,0); put32(b+36,ax_dm_crc32(b,REC));
}
static int unseal(unsigned char *b, Rec *r) {
    if (b[0]!='D' || b[1]!='M' || b[2]!=1 || b[3]<K_OPEN || b[3]>K_SETUP || b[5]) return 0;
    uint32_t crc=get32(b+36); put32(b+36,0);
    if (ax_dm_crc32(b,REC)!=crc) return 0;
    r->kind=b[3]; r->flags=b[4]; r->len=get16(b+6); r->sid=get64(b+8); r->msg=get32(b+16); r->index=get32(b+20);
    r->count=get32(b+24); r->total=get32(b+28); r->stamp=get32(b+32); r->pay=b+HEAD;
    return r->len<=PAY;
}
static uint32_t pieces_of(uint32_t total, uint32_t cap) { return total ? (uint32_t)((total+cap-1)/cap) : 1; }

/* ------------------------------------------------------------------ sessions */
typedef struct {
    unsigned char *data; uint32_t total, num, count, base, next_new, acked, lost, inflight, lost_from;
    uint8_t *st; uint64_t *sent; int active; uint64_t progress; unsigned backoff;
} Out;
typedef struct {
    unsigned char *data; uint32_t total, num, count, base, have; uint8_t *bits; int active;
    unsigned pending; uint64_t pending_since; uint32_t echo; int urgent;
} In;
typedef struct {
    int used, opener, opened, refused, mode;
    Sock s;                               /* the client's own socket, or the server's listening one */
    struct sockaddr_storage peer; AddrLen plen;
    uint64_t sid; AxDmPeer key;
    Out out; In in;
    uint32_t done_num, done_count;        /* last complete incoming message */
    unsigned char *ready; uint32_t ready_n, ready_num; int has_ready;
    uint32_t serve_id, serve_num;         /* server: handed to the program, not answered yet */
    uint32_t want;                        /* client: the answer it waits for (its request's number) */
    double cwnd, ssthresh; uint64_t srtt, rttvar, last_loss, next_send, heard; int have_rtt;
    uint32_t cap;                         /* payload bytes per piece: 1192, or 1152 when sealed */
    /* protection (PSK setup V2, then ChaCha20-Poly1305 records) */
    int protect, sealed; AxDhmpHandshake hs; uint8_t last_setup[64], offer[64]; int have_last, have_offer;
    uint8_t id16[16], skey[32], rkey[32], sprefix[4], rprefix[4]; uint64_t sctr, rhigh; uint8_t rwin[WINDOW/8];
} Sess;

static Sess clients[MAX_CLIENT], servers[MAX_SERVER];
static Sock listen_sock=BAD_SOCK; static int listen_mode; static char listen_spec[300];
static uint8_t psk[32]; static uint32_t psk_id; static int psk_set;
static uint32_t next_serve_id;

static void out_clear(Out *o) { free(o->data); free(o->st); free(o->sent); memset(o,0,sizeof *o); }
static void in_clear(In *i) { free(i->data); free(i->bits); memset(i,0,sizeof *i); }
static void sess_free(Sess *s, int close_socket) {
    out_clear(&s->out); in_clear(&s->in); free(s->ready);
    if (close_socket && s->s!=BAD_SOCK) close_sock(s->s);
    ax_wipe(s,sizeof *s); s->s=BAD_SOCK;
}
static void sess_init(Sess *s, Sock sock, int mode, int opener) {
    memset(s,0,sizeof *s);
    s->used=1; s->s=sock; s->mode=mode; s->opener=opener;
    s->cwnd=16; s->ssthresh=1e9; s->srtt=50000; s->rttvar=25000; s->heard=now_us(); s->cap=PAY;
    s->protect=psk_set;
}
static uint64_t rto(const Sess *s) {
    uint64_t r=s->srtt+4*s->rttvar; if (r<20000) r=20000;
    for (unsigned i=0;i<s->out.backoff && r<2000000;i++) r*=2;
    return r>2000000 ? 2000000 : r;
}
static int send_raw(Sess *s, const unsigned char *b) {   /* 1 sent, 0 try later, -1 failed */
#ifdef _WIN32
    int k=sendto(s->s,(const char*)b,REC,0,(const struct sockaddr*)&s->peer,s->plen);
#else
    ssize_t k=sendto(s->s,b,REC,0,(const struct sockaddr*)&s->peer,s->plen);
#endif
    if (k==REC) return 1;
    return k<0 && transient() ? 0 : -1;
}
static void nonce_of(uint8_t n[12], const uint8_t prefix[4], uint64_t ctr) { memcpy(n,prefix,4); put64(n+4,ctr); }
static void ad_of(uint8_t ad[16+OUTER], const Sess *s, const unsigned char *outer) { memcpy(ad,s->id16,16); memcpy(ad+16,outer,OUTER); }
static int send_rec(Sess *s, const unsigned char *b) {
    if (!s->sealed) return send_raw(s,b);
    unsigned char o[REC]; uint8_t nonce[12], ad[16+OUTER];
    if (s->sctr==UINT64_MAX) return -1;                 /* counter exhausted: never reuse a nonce */
    memset(o,0,OUTER); o[0]='D'; o[1]='M'; o[2]=1; o[3]=K_SEALED; o[4]=(unsigned char)(s->opener ? F_OPENER : 0); put64(o+8,s->sid);
    put64(o+OUTER,++s->sctr);
    nonce_of(nonce,s->sprefix,s->sctr); ad_of(ad,s,o);
    if (!ax_aead_seal(s->skey,nonce,ad,sizeof ad,b,INNER,o+OUTER+CTR,o+OUTER+CTR+INNER)) return -1;
    return send_raw(s,o);
}
/* A sealed record for session s into the inner record b (REC bytes, zero past INNER). 1 ok. */
static int open_rec(Sess *s, const unsigned char *o, unsigned char *b) {
    uint64_t ctr=get64(o+OUTER); uint8_t nonce[12], ad[16+OUTER];
    if (!s->sealed || !ctr) return 0;
    if (ctr+WINDOW<=s->rhigh) return 0;                                    /* too old */
    if (ctr<=s->rhigh && (s->rwin[(ctr%WINDOW)>>3]&(1u<<(ctr%8)))) return 0;  /* seen */
    nonce_of(nonce,s->rprefix,ctr); ad_of(ad,s,o);
    memset(b+INNER,0,REC-INNER);
    if (!ax_aead_open(s->rkey,nonce,ad,sizeof ad,o+OUTER+CTR,INNER,o+OUTER+CTR+INNER,b)) return 0;
    /* only an authentic record moves the replay window */
    if (ctr>s->rhigh) {
        uint64_t step=ctr-s->rhigh; if (step>WINDOW) step=WINDOW;
        for (uint64_t k=1;k<=step;k++) { uint64_t c=s->rhigh+k; s->rwin[(c%WINDOW)>>3]&=(uint8_t)~(1u<<(c%8)); }
        s->rhigh=ctr;
    }
    s->rwin[(ctr%WINDOW)>>3]|=(uint8_t)(1u<<(ctr%8));
    return 1;
}
/* After setup: the session id from the transcript, then directional keys as DHMP's PSK profile does. */
static int derive(Sess *s) {
    uint8_t i2r[36], r2i[36];
    if (!ax_dhmp_hs_session_id(&s->hs,s->id16)) return 0;
    int ok = ax_hkdf_sha256(psk,32,s->id16,16,(const uint8_t*)"DHMP-S1-I2R",11,i2r,36)
          && ax_hkdf_sha256(psk,32,s->id16,16,(const uint8_t*)"DHMP-S1-R2I",11,r2i,36);
    if (ok) {
        const uint8_t *snd = s->opener ? i2r : r2i, *rcv = s->opener ? r2i : i2r;
        memcpy(s->skey,snd,32); memcpy(s->sprefix,snd+32,4); memcpy(s->rkey,rcv,32); memcpy(s->rprefix,rcv+32,4);
        s->sealed=1; s->cap=SPAY; s->sctr=0; s->rhigh=0; memset(s->rwin,0,sizeof s->rwin);
    }
    ax_wipe(i2r,sizeof i2r); ax_wipe(r2i,sizeof r2i); ax_dhmp_hs_clear(&s->hs);
    return ok;
}
static unsigned my_flags(const Sess *s) { return s->opener ? F_OPENER : 0; }
static int send_simple(Sess *s, unsigned kind) {
    unsigned char b[REC]; memset(b,0,sizeof b);
    memcpy(b+HEAD,PROFILE,8); put32(b+HEAD+8,s->opener ? AX_DM_MAX_MESSAGE : AX_DM_MAX_REQUEST);
    seal(b,kind,my_flags(s),s->sid,0,0,0,0,12,(uint32_t)now_us());
    return send_rec(s,b);
}

/* --- receiving side */
static int send_map(Sess *s, uint32_t num, uint32_t base, uint32_t count, const uint8_t *bits) {
    unsigned char b[REC]; memset(b,0,sizeof b);
    unsigned len=0;
    if (bits) for (uint32_t j=0; j<s->cap*8 && base+j<count; j++) {
        uint32_t i=base+j;
        if (bits[i>>3]&(1u<<(i&7))) { b[HEAD+(j>>3)]|=(unsigned char)(1u<<(j&7)); len=(j>>3)+1; }
    }
    seal(b,K_MAP,my_flags(s),s->sid,num,base,count,0,len,s->in.echo);
    s->in.pending=0; s->in.pending_since=0; s->in.urgent=0;
    return send_rec(s,b);
}
static void out_finish(Sess *s) { if (s->out.active) out_clear(&s->out); }
static void on_piece(Sess *s, const Rec *r, uint64_t now) {
    In *in=&s->in;
    if (r->msg<=s->done_num) {      /* a piece of a message we already have: say so again */
        if (r->msg==s->done_num) { s->in.echo=r->stamp; send_map(s,s->done_num,s->done_count,s->done_count,NULL); }
        return;
    }
    if (s->opener && r->msg!=s->want) return;   /* a client takes only the answer it waits for */
    if (!in->active || in->num!=r->msg) {
        if (in->active && r->msg<in->num) return;
        if (!s->opener && (s->has_ready || s->serve_id)) return;      /* one request at a time per session */
        uint32_t limit = s->opener ? AX_DM_MAX_MESSAGE : AX_DM_MAX_REQUEST;
        if (r->total>limit || r->count!=pieces_of(r->total,s->cap)) return;
        in_clear(in);
        in->data=malloc(r->total ? r->total : 1); in->bits=calloc((r->count+7)/8,1);
        if (!in->data || !in->bits) { in_clear(in); return; }
        in->active=1; in->num=r->msg; in->total=r->total; in->count=r->count;
        if (!s->opener && s->out.active && r->msg>s->out.num) out_finish(s);   /* a new request: the last answer arrived */
    }
    if (r->total!=in->total || r->count!=in->count || r->index>=in->count) return;
    uint32_t off=r->index*s->cap, want=in->total-off; if (want>s->cap) want=s->cap;
    if (r->len!=want) return;
    in->echo=r->stamp;
    if (in->bits[r->index>>3]&(1u<<(r->index&7))) in->urgent=1;      /* a resend we did not need: our map was lost */
    else {
        if (r->index>in->base) in->urgent |= 2;                        /* a gap below this piece */
        in->bits[r->index>>3]|=(unsigned char)(1u<<(r->index&7)); in->have++;
        memcpy(in->data+off,r->pay,want);
        while (in->base<in->count && (in->bits[in->base>>3]&(1u<<(in->base&7)))) in->base++;
    }
    if (!in->pending++) in->pending_since=now;
    if (in->have==in->count) {
        s->done_num=in->num; s->done_count=in->count;
        free(s->ready); s->ready=in->data; s->ready_n=in->total; s->ready_num=in->num; s->has_ready=1;
        in->data=NULL; in_clear(in);
        s->in.echo=r->stamp;
        send_map(s,s->done_num,s->done_count,s->done_count,NULL);
        send_map(s,s->done_num,s->done_count,s->done_count,NULL);   /* twice: the last word is the one most worth keeping */
        if (s->opener) out_finish(s);                                  /* the answer implies the request arrived */
    }
}
static void in_tick(Sess *s, uint64_t now) {
    In *in=&s->in;
    if (in->active && in->pending && (in->pending>=8 || (in->urgent&1) || ((in->urgent&2) && now-in->pending_since>=300) || now-in->pending_since>=2000))
        send_map(s,in->num,in->base,in->count,in->bits);
}

/* --- sending side */
static int out_start(Sess *s, uint32_t num, const unsigned char *p, size_t n) {
    Out *o=&s->out; out_clear(o);
    o->total=(uint32_t)n; o->count=pieces_of(o->total,s->cap); o->num=num;
    o->data=malloc(n?n:1); o->st=calloc(o->count,1); o->sent=calloc(o->count,sizeof *o->sent);
    if (!o->data || !o->st || !o->sent) { out_clear(o); return 0; }
    if (n) memcpy(o->data,p,n);
    o->active=1; o->progress=now_us(); return 1;
}
static int send_piece(Sess *s, uint32_t i, uint64_t now) {
    Out *o=&s->out; unsigned char b[REC];
    uint32_t off=i*s->cap, len=o->total-off; if (len>s->cap) len=s->cap;
    if (len) memcpy(b+HEAD,o->data+off,len);
    memset(b+HEAD+len,0,PAY-len);
    seal(b,K_PIECE,my_flags(s),s->sid,o->num,i,o->count,o->total,len,(uint32_t)now);
    return send_rec(s,b);
}
static int out_tick(Sess *s, uint64_t now) {   /* -1 on a socket failure */
    Out *o=&s->out;
    if (!o->active) return 0;
    if (o->inflight && now-o->progress>rto(s)) {      /* nothing heard for a while: everything in flight is lost */
        for (uint32_t i=o->base;i<o->next_new;i++) if (o->st[i]==S_FLIGHT) { o->st[i]=S_LOST; o->inflight--; o->lost++; if (i<o->lost_from || o->lost==1) o->lost_from=i; }
        s->ssthresh = s->cwnd/2 > MIN_WINDOW ? s->cwnd/2 : MIN_WINDOW; s->cwnd=s->ssthresh; o->backoff++; o->progress=now;
    }
    while (o->inflight<(uint32_t)s->cwnd && now>=s->next_send) {
        uint32_t i;
        if (o->lost) {
            i = o->lost_from>o->base ? o->lost_from : o->base;
            while (i<o->next_new && o->st[i]!=S_LOST) i++;
            if (i>=o->next_new) { for (i=o->base;i<o->next_new && o->st[i]!=S_LOST;i++) {} }
            if (i>=o->next_new) { o->lost=0; continue; }   /* (cannot happen; keeps the count honest) */
        } else if (o->next_new<o->count && o->next_new<o->base+s->cap*8) i=o->next_new;
        else break;
        int k=send_piece(s,i,now);
        if (k<0) return -1;
        if (!k) break;
        if (o->st[i]==S_LOST) { o->lost--; o->lost_from=i+1; }
        if (o->st[i]==S_UNSENT) o->next_new++;
        o->st[i]=S_FLIGHT; o->inflight++; o->sent[i]=now;
        uint64_t pace=(uint64_t)((double)s->srtt/s->cwnd);
        uint64_t from = s->next_send+2000>now ? s->next_send : now-2000;   /* a short burst after a pause */
        s->next_send=from+pace;
    }
    return 0;
}
static void on_map(Sess *s, const Rec *r, uint64_t now) {
    Out *o=&s->out;
    if (!o->active || r->msg!=o->num || r->count!=o->count || r->index>o->count) return;
    uint32_t newly=0, hi=r->index, lostnow=0;
#define ACK(i) do { uint32_t k_=(i); if (o->st[k_]!=S_ACKED) { if (o->st[k_]==S_FLIGHT) o->inflight--; else if (o->st[k_]==S_LOST) o->lost--; o->st[k_]=S_ACKED; o->acked++; newly++; } } while (0)
    for (uint32_t i=o->base;i<r->index;i++) ACK(i);
    for (uint32_t j=0;j<r->len*8u && r->index+j<o->count;j++)
        if (r->pay[j>>3]&(1u<<(j&7))) { ACK(r->index+j); hi=r->index+j+1; }
#undef ACK
    while (o->base<o->count && o->st[o->base]==S_ACKED) o->base++;
    if (r->stamp) {           /* the receiver echoes the stamp of the piece it saw last: one round trip */
        uint32_t sample=(uint32_t)now-r->stamp;
        if (sample<10000000u) {
            if (!s->have_rtt) { s->srtt=sample; s->rttvar=sample/2; s->have_rtt=1; }
            else { uint64_t d = s->srtt>sample ? s->srtt-sample : sample-s->srtt; s->rttvar=(3*s->rttvar+d)/4; s->srtt=(7*s->srtt+sample)/8; }
        }
    }
    uint64_t late=s->srtt+s->srtt/4+500;   /* sent this long ago, not in the picture, while later pieces are */
    for (uint32_t i=o->base;i<hi;i++)
        if (o->st[i]==S_FLIGHT && now-o->sent[i]>late) { o->st[i]=S_LOST; o->inflight--; if (!o->lost++ || i<o->lost_from) o->lost_from=i; lostnow++; }
    /* A loss is a hint, not proof, of a full path (radio and long links lose pieces at random): one round
       with losses takes the window down by a sixth, a silent path (above) by half. */
    if (lostnow && now-s->last_loss>s->srtt) { s->cwnd*=5.0/6.0; if (s->cwnd<MIN_WINDOW) s->cwnd=MIN_WINDOW; s->ssthresh=s->cwnd; s->last_loss=now; }
    else if (newly) { s->cwnd += s->cwnd<s->ssthresh ? newly : (double)newly/s->cwnd; if (s->cwnd>4096) s->cwnd=4096; }
    if (newly) { o->progress=now; o->backoff=0; }
    if (o->acked==o->count) out_finish(s);
}

/* ------------------------------------------------------------------ addresses and sockets */
static int resolve(const AxDmPeer *p, struct sockaddr_storage *a, AddrLen *len) {
    memset(a,0,sizeof *a);
    if (p->mode==AX_DM_RAW6) {
        struct sockaddr_in6 *v=(struct sockaddr_in6*)a; v->sin6_family=AF_INET6;
        if (inet_pton(AF_INET6,p->host,&v->sin6_addr)!=1) return 0;
        *len=(AddrLen)sizeof *v; return 1;
    }
    struct addrinfo hints, *res=NULL; char port[8];
    memset(&hints,0,sizeof hints); hints.ai_family=AF_UNSPEC; hints.ai_socktype=SOCK_DGRAM;
    snprintf(port,sizeof port,"%u",p->port);
    if (getaddrinfo(p->host,port,&hints,&res)!=0 || !res) return 0;
    memcpy(a,res->ai_addr,res->ai_addrlen); *len=(AddrLen)res->ai_addrlen; freeaddrinfo(res);
    return 1;
}
static int same_addr(int mode, const struct sockaddr_storage *a, const struct sockaddr_storage *b) {
    if (a->ss_family!=b->ss_family) return 0;
    if (a->ss_family==AF_INET6) {
        const struct sockaddr_in6 *x=(const struct sockaddr_in6*)a, *y=(const struct sockaddr_in6*)b;
        return !memcmp(&x->sin6_addr,&y->sin6_addr,16) && (mode==AX_DM_RAW6 || x->sin6_port==y->sin6_port);
    }
    const struct sockaddr_in *x=(const struct sockaddr_in*)a, *y=(const struct sockaddr_in*)b;
    return x->sin_addr.s_addr==y->sin_addr.s_addr && x->sin_port==y->sin_port;
}
static Sock open_sock(int mode, int family, const struct sockaddr_storage *bind_to, AddrLen blen) {
    if (!sock_init()) return BAD_SOCK;
#ifndef __linux__
    if (mode==AX_DM_RAW6) return BAD_SOCK;
#endif
    Sock s = mode==AX_DM_RAW6 ? socket(AF_INET6,SOCK_RAW,253) : socket(family,SOCK_DGRAM,IPPROTO_UDP);
    if (s==BAD_SOCK) return BAD_SOCK;
    int big=4*1024*1024;
    setsockopt(s,SOL_SOCKET,SO_RCVBUF,(const char*)&big,sizeof big);
    setsockopt(s,SOL_SOCKET,SO_SNDBUF,(const char*)&big,sizeof big);
#ifdef __linux__
    if (mode==AX_DM_RAW6) { int pmtu=IPV6_PMTUDISC_DO; if (setsockopt(s,IPPROTO_IPV6,IPV6_MTU_DISCOVER,&pmtu,sizeof pmtu)!=0) { close_sock(s); return BAD_SOCK; } }
#endif
#ifdef _WIN32
    { DWORD off=FALSE, got=0; WSAIoctl(s,_WSAIOW(IOC_VENDOR,12),&off,sizeof off,NULL,0,&got,NULL,NULL); }   /* SIO_UDP_CONNRESET */
#endif
    if ((bind_to && bind(s,(const struct sockaddr*)bind_to,blen)!=0) || !set_nonblock(s)) { close_sock(s); return BAD_SOCK; }
#ifndef _WIN32
    if (s>=FD_SETSIZE) { close_sock(s); return BAD_SOCK; }
#endif
    return s;
}
static uint64_t fresh_sid(void) {
    static uint64_t x; static unsigned n;
    x ^= now_us() ^ (pid_bits()<<32) ^ ((uint64_t)(uintptr_t)&x) ^ ((uint64_t)++n<<48);
    uint64_t z=(x+=0x9E3779B97F4A7C15ull);
    z=(z^(z>>30))*0xBF58476D1CE4E5B9ull; z=(z^(z>>27))*0x94D049BB133111EBull; z^=z>>31;
    return z ? z : 1;
}

/* ------------------------------------------------------------------ the loop */
static int send_setup(Sess *s, const uint8_t pkt[64]) {   /* a DHMS packet (PSK setup V2) in a SETUP record */
    unsigned char b[REC]; memset(b,0,sizeof b); memcpy(b+HEAD,pkt,64);
    seal(b,K_SETUP,my_flags(s),s->sid,0,0,0,0,64,(uint32_t)now_us());
    if (pkt!=s->last_setup) { memcpy(s->last_setup,pkt,64); s->have_last=1; }
    return send_raw(s,b);
}
/* One step of the four-message setup. Duplicates (our answer was lost) get the same answer again;
   anything else that does not verify ends the attempt, as the reference state machine does. */
static void on_setup(Sess *s, const Rec *r, int server) {
    if (r->len!=64 || !s->protect) return;
    const uint8_t *in=r->pay; uint8_t out[64]; size_t ol=0;
    if (s->sealed) { if (s->have_last && in[5]==(server?3:2)) send_setup(s,s->last_setup); return; }
    if (server) {
        if (in[5]==1 && s->have_offer) { if (!memcmp(in,s->offer,64) && s->have_last) send_setup(s,s->last_setup); return; }
        if (!ax_dhmp_hs_receive(&s->hs,in,64,out,&ol)) { s->refused=1; return; }
        if (in[5]==1) { memcpy(s->offer,in,64); s->have_offer=1; }
        if (ol && send_setup(s,out)<0) { s->refused=1; return; }
        if (in[5]==3) { if (!ax_dhmp_hs_accept_sent(&s->hs) || !derive(s)) { s->refused=1; return; } s->opened=1; }
        return;
    }
    if (in[5]==2 && s->have_offer) { if (s->have_last) send_setup(s,s->last_setup); return; }   /* we confirmed already */
    if (in[5]!=2 && in[5]!=4) return;
    if (!ax_dhmp_hs_receive(&s->hs,in,64,out,&ol)) { s->refused=1; return; }
    if (in[5]==2) { s->have_offer=1; if (ol) send_setup(s,out); return; }
    if (!derive(s)) { s->refused=1; return; }
    s->opened=1;
}
static void handle(Sess *list, int n, int server, unsigned char *b, const struct sockaddr_storage *from, AddrLen flen, uint64_t now) {
    Rec r; int mode = server ? listen_mode : list[0].mode; Sess *s=NULL;
    if (b[0]=='D' && b[1]=='M' && b[2]==1 && b[3]==K_SEALED) {         /* protected: find the session, then open */
        int theirs_opener=(b[4]&F_OPENER)!=0; uint64_t sid=get64(b+8);
        if (theirs_opener==!server) return;
        for (int i=0;i<n;i++) if (list[i].used && list[i].sid==sid && same_addr(mode,&list[i].peer,from)) { s=&list[i]; break; }
        if (!s) {
            if (server) { Sess tmp; memset(&tmp,0,sizeof tmp); tmp.s=listen_sock; tmp.sid=sid; memcpy(&tmp.peer,from,(size_t)flen); tmp.plen=flen; send_simple(&tmp,K_REFUSE); }
            return;
        }
        unsigned char inner[REC];
        if (!open_rec(s,b,inner) || !unseal(inner,&r) || r.sid!=sid || (r.flags&F_OPENER)!=(unsigned)(b[4]&F_OPENER)) return;
        s->heard=now;
        switch (r.kind) {
        case K_CLOSE: if (server) sess_free(s,0); else s->refused=1; break;
        case K_PIECE: on_piece(s,&r,now); break;
        case K_MAP: on_map(s,&r,now); break;
        }
        return;
    }
    if (!unseal(b,&r)) return;
    int theirs_opener = (r.flags&F_OPENER)!=0;
    if (theirs_opener==!server) return;                   /* our own records (raw IPv6 sees them) or a confused peer */
    for (int i=0;i<n;i++) if (list[i].used && list[i].sid==r.sid && same_addr(mode,&list[i].peer,from)) { s=&list[i]; break; }
    if (server && !s) {
        if (r.kind!=K_OPEN && r.kind!=K_PIECE && r.kind!=K_SETUP) return;
        Sess tmp; memset(&tmp,0,sizeof tmp); tmp.s=listen_sock; tmp.sid=r.sid; memcpy(&tmp.peer,from,(size_t)flen); tmp.plen=flen;
        int ok = r.kind==K_SETUP ? psk_set && r.len==64 && r.pay[5]==1
                                 : r.kind==K_OPEN && !psk_set && r.len>=8 && !memcmp(r.pay,PROFILE,8);
        if (!ok) { send_simple(&tmp,K_REFUSE); return; }   /* a protected server takes no plaintext session */
        for (int i=0;i<n && !s;i++) if (!list[i].used) s=&list[i];
        if (!s) {   /* full: let the oldest quiet session go, or refuse */
            for (int i=0;i<n;i++) if (!list[i].serve_id && !list[i].has_ready && !list[i].out.active && now-list[i].heard>5000000) { sess_free(&list[i],0); s=&list[i]; break; }
            if (!s) { send_simple(&tmp,K_REFUSE); return; }
        }
        sess_init(s,listen_sock,listen_mode,0); s->sid=r.sid; memcpy(&s->peer,from,(size_t)flen); s->plen=flen;
        if (r.kind==K_OPEN) s->opened=1;
        else if (!ax_dhmp_hs_start(&s->hs,0,psk,psk_id,NULL)) { sess_free(s,0); return; }
    }
    if (!s) return;
    s->heard=now;
    if (s->protect && r.kind!=K_SETUP && r.kind!=K_REFUSE) return;   /* protected sessions speak only sealed records */
    switch (r.kind) {
    case K_SETUP: on_setup(s,&r,server); if (server && s->refused) sess_free(s,0); break;
    case K_OPEN: if (server) send_simple(s,K_OPENED); break;
    case K_OPENED: if (!server && r.len>=8 && !memcmp(r.pay,PROFILE,8)) s->opened=1; break;
    case K_REFUSE: if (!server) s->refused=1; break;
    case K_CLOSE: if (server) sess_free(s,0); else s->refused=1; break;
    case K_PIECE: on_piece(s,&r,now); break;
    case K_MAP: on_map(s,&r,now); break;
    }
}
typedef int (*DoneFn)(void *);
/* Run the sessions in list (sharing socket sock) until done() or until (µs). 1 done, -3 timeout, 0 I/O. */
static int pump(Sock sock, Sess *list, int n, int server, uint64_t until, DoneFn done, void *arg) {
    unsigned char b[REC+1];
    for (;;) {
        uint64_t now=now_us(); int busy=0;
        for (int i=0;i<n;i++) if (list[i].used) {
            if (out_tick(&list[i],now)<0) return 0;
            in_tick(&list[i],now);
            if (list[i].out.active || list[i].in.pending) busy=1;
        }
        if (done(arg)) return 1;
        if (now>=until) return -3;
        uint64_t wait=until-now; if (busy && wait>1000) wait=1000;
        fd_set rs; FD_ZERO(&rs); FD_SET(sock,&rs);
        struct timeval tv; tv.tv_sec=(long)(wait/1000000u); tv.tv_usec=(long)(wait%1000000u);
#ifdef _WIN32
        int k=select(0,&rs,NULL,NULL,&tv);
#else
        int k=select(sock+1,&rs,NULL,NULL,&tv);
#endif
        if (k<0) {
#ifndef _WIN32
            if (errno==EINTR) continue;
#endif
            return 0;
        }
        if (!k) continue;
        for (int m=0;m<4096;m++) {       /* drain what has arrived */
            struct sockaddr_storage from; AddrLen flen=(AddrLen)sizeof from;
#ifdef _WIN32
            int got=recvfrom(sock,(char*)b,(int)sizeof b,0,(struct sockaddr*)&from,&flen);
#else
            ssize_t got=recvfrom(sock,b,sizeof b,0,(struct sockaddr*)&from,&flen);
#endif
            if (got<0) { if (transient()) break; return 0; }
            if (got!=REC) continue;            /* not a DHMP-M1 record: dropped whole, as native DHMP does */
            handle(list,n,server,b,&from,flen,now_us());
        }
    }
}

/* ------------------------------------------------------------------ client */
static int opened_or_refused(void *a) { Sess *s=a; return s->opened || s->refused; }
static int answered(void *a) { Sess *s=a; return s->refused || (s->has_ready && s->ready_num==s->want); }
int ax_dm_set_psk(const uint8_t key[32], uint32_t keyid) {
    if (!key || !keyid || !ax_crypto_available()) return 0;
    memcpy(psk,key,32); psk_id=keyid; psk_set=1; return 1;
}
int ax_dm_protected(void) { return psk_set; }
int ax_dm_peer_parse(const char *spec, AxDmPeer *out) {
    memset(out,0,sizeof *out);
    const char *p;
    if (!strncmp(spec,"udp:",4)) { out->mode=AX_DM_UDP; p=spec+4; }
    else if (!strncmp(spec,"raw6:",5)) { out->mode=AX_DM_RAW6; p=spec+5; }
    else return 0;
    const char *hs=p, *he, *port=NULL;
    if (*p=='[') { he=strchr(p,']'); if (!he) return 0; hs=p+1; if (he[1]==':') port=he+2; else if (he[1]) return 0; }
    else if (out->mode==AX_DM_RAW6) { he=p+strlen(p); }
    else { he=strrchr(p,':'); if (!he) return 0; port=he+1; }
    size_t n=(size_t)(he-hs); if (!n || n>=sizeof out->host) return 0;
    memcpy(out->host,hs,n); out->host[n]=0;
    for (size_t i=0;i<n;i++) { char c=out->host[i]; if (!((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||c=='-'||c=='.'||c==':'||c=='_')) return 0; }
    if (out->mode==AX_DM_RAW6) { struct in6_addr a; return !port && inet_pton(AF_INET6,out->host,&a)==1; }
    if (!port || !*port || strlen(port)>5) return 0;
    unsigned long v=0; for (const char *q=port;*q;q++) { if (*q<'0'||*q>'9') return 0; v=v*10+(unsigned long)(*q-'0'); }
    if (!v || v>65535) return 0;
    out->port=(unsigned)v; return 1;
}
static Sess *client_for(const AxDmPeer *p) {
    for (int i=0;i<MAX_CLIENT;i++) if (clients[i].used && clients[i].key.mode==p->mode && clients[i].key.port==p->port && !strcmp(clients[i].key.host,p->host)) {
        if (!clients[i].refused) return &clients[i];
        sess_free(&clients[i],1);
    }
    return NULL;
}
int ax_dm_call(const AxDmPeer *p, const unsigned char *msg, size_t n, unsigned char **answer, size_t *answer_n, unsigned open_ms, unsigned timeout_ms) {
    *answer=NULL; *answer_n=0;
    if (n>AX_DM_MAX_REQUEST || !timeout_ms) return AX_DM_RANGE;
    uint64_t start=now_us(), until=start+(uint64_t)timeout_ms*1000u;
    Sess *s=client_for(p);
    if (!s) {
        int slot=-1;
        for (int i=0;i<MAX_CLIENT && slot<0;i++) if (!clients[i].used) slot=i;
        if (slot<0) { sess_free(&clients[0],1); slot=0; }
        struct sockaddr_storage a; AddrLen alen;
        if (!sock_init() || !resolve(p,&a,&alen)) return AX_DM_NO_PEER;
        Sock sock=open_sock(p->mode,a.ss_family,NULL,0);
        if (sock==BAD_SOCK) return AX_DM_IO;
        s=&clients[slot]; sess_init(s,sock,p->mode,1); s->key=*p; s->sid=fresh_sid(); s->peer=a; s->plen=alen;
        if (psk_set) open_ms*=2;          /* four setup messages instead of two */
        uint64_t open_until=start+(uint64_t)(open_ms<timeout_ms?open_ms:timeout_ms)*1000u, gap=100000, t=start;
        uint8_t offer[64];
        if (psk_set && !ax_dhmp_hs_start(&s->hs,1,psk,psk_id,offer)) { sess_free(s,1); return AX_DM_IO; }
        while (!s->opened && !s->refused) {   /* OPEN (or the last setup message) again after 100, 200, 400 ms ... */
            int sent = !psk_set ? send_simple(s,K_OPEN) : send_setup(s, s->have_last ? s->last_setup : offer);
            if (sent<0) break;
            t+=gap; gap*=2; if (t>open_until) t=open_until;
            int k=pump(sock,s,1,0,t,opened_or_refused,s);
            if (k==0) break;
            if (now_us()>=open_until) break;
        }
        if (!s->opened || s->refused) { sess_free(s,1); return AX_DM_NO_PEER; }
    }
    s->want=(s->want>s->done_num ? s->want : s->done_num)+1;
    if (!out_start(s,s->want,msg,n)) return AX_DM_IO;
    int k=pump(s->s,s,1,0,until,answered,s);
    if (k==1 && s->refused) { sess_free(s,1); return AX_DM_IO; }   /* the peer forgot us mid-call */
    if (k!=1) { sess_free(s,1); return k==-3 ? AX_DM_TIMEOUT : AX_DM_IO; }   /* start afresh next time */
    *answer=s->ready; *answer_n=s->ready_n; s->ready=NULL; s->has_ready=0;
    return AX_DM_OK;
}

/* ------------------------------------------------------------------ server */
int ax_dm_listen(const AxDmPeer *where) {
    if (listen_sock!=BAD_SOCK) return 1;
    struct sockaddr_storage a; AddrLen alen;
    if (!sock_init() || !resolve(where,&a,&alen)) return 0;
    if (where->mode==AX_DM_UDP) {
        Sock s=open_sock(AX_DM_UDP,a.ss_family,&a,alen);
        if (s==BAD_SOCK) return 0;
        listen_sock=s;
    } else {
        Sock s=open_sock(AX_DM_RAW6,AF_INET6,&a,alen);
        if (s==BAD_SOCK) return 0;
        listen_sock=s;
    }
    listen_mode=where->mode;
    for (int i=0;i<MAX_SERVER;i++) servers[i].s=BAD_SOCK;
    snprintf(listen_spec,sizeof listen_spec,"%s:%s%s%s%s", where->mode==AX_DM_UDP?"udp":"raw6",
             strchr(where->host,':')?"[":"", where->host, strchr(where->host,':')?"]":"", "");
    if (where->mode==AX_DM_UDP) { size_t k=strlen(listen_spec); snprintf(listen_spec+k,sizeof listen_spec-k,":%u",where->port); }
    return 1;
}
int ax_dm_listening(void) { return listen_sock!=BAD_SOCK; }
const char *ax_dm_listen_spec(void) { return listen_spec; }
static int request_waiting(void *a) {
    (void)a; uint64_t now=now_us();
    for (int i=0;i<MAX_SERVER;i++) {
        Sess *s=&servers[i];
        if (s->used && !s->serve_id && !s->has_ready && !s->out.active && !s->in.active && now-s->heard>120000000u) sess_free(s,0);
        if (s->used && s->has_ready && !s->serve_id) return 1;
    }
    return 0;
}
int ax_dm_serve(unsigned timeout_ms, uint32_t *id, unsigned char **msg, size_t *n) {
    *msg=NULL; *n=0;
    if (listen_sock==BAD_SOCK) return AX_DM_DENY;
    int k=pump(listen_sock,servers,MAX_SERVER,1,now_us()+(uint64_t)timeout_ms*1000u,request_waiting,NULL);
    if (k!=1) return k==-3 ? AX_DM_TIMEOUT : AX_DM_IO;
    for (int i=0;i<MAX_SERVER;i++) {
        Sess *s=&servers[i];
        if (s->used && s->has_ready && !s->serve_id) {
            if (!++next_serve_id) next_serve_id=1;
            s->serve_id=next_serve_id; s->serve_num=s->ready_num;
            *id=s->serve_id; *msg=s->ready; *n=s->ready_n; s->ready=NULL; s->has_ready=0;
            return AX_DM_OK;
        }
    }
    return AX_DM_IO;
}
static int all_sent(void *a) { Sess *s=a; return !s->used || !s->out.active || (s->out.next_new==s->out.count && !s->out.lost); }
int ax_dm_answer(uint32_t id, const unsigned char *msg, size_t n, unsigned timeout_ms) {
    Sess *s=NULL;
    for (int i=0;i<MAX_SERVER;i++) if (servers[i].used && servers[i].serve_id==id && id) s=&servers[i];
    if (!s) return AX_DM_RANGE;
    if (n>AX_DM_MAX_MESSAGE) return AX_DM_RANGE;
    s->serve_id=0;
    if (!out_start(s,s->serve_num,msg,n)) return AX_DM_IO;
    int k=pump(listen_sock,servers,MAX_SERVER,1,now_us()+(uint64_t)timeout_ms*1000u,all_sent,s);
    if (k!=1) return k==-3 ? AX_DM_TIMEOUT : AX_DM_IO;
    return s->used ? AX_DM_OK : AX_DM_IO;
}
static int nothing_in_flight(void *a) {
    (void)a;
    for (int i=0;i<MAX_SERVER;i++) if (servers[i].used && servers[i].out.active) return 0;
    return 1;
}
void ax_dm_shutdown(unsigned linger_ms) {
    if (listen_sock!=BAD_SOCK) {
        pump(listen_sock,servers,MAX_SERVER,1,now_us()+(uint64_t)linger_ms*1000u,nothing_in_flight,NULL);
        for (int i=0;i<MAX_SERVER;i++) if (servers[i].used) sess_free(&servers[i],0);
        close_sock(listen_sock); listen_sock=BAD_SOCK;
    }
    for (int i=0;i<MAX_CLIENT;i++) if (clients[i].used) {
        /* answers we already have may still be resent to us if our last map was lost: say goodbye */
        if (clients[i].opened && !clients[i].refused) { send_simple(&clients[i],K_CLOSE); send_simple(&clients[i],K_CLOSE); }
        sess_free(&clients[i],1);
    }
}
