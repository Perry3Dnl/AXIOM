/* DHMP V1 store-and-forward mailbox (docs/DHMP_RELAY.md): packets as append-only files.
   Shared by the dhmp_mailbox tool and the console host's Relay capability. Windows and POSIX. */
#ifndef AXIOM_DHMP_MAILBOX_H
#define AXIOM_DHMP_MAILBOX_H
#include "axiom_dhmp.h"
#include <stddef.h>
#include <stdio.h>
#include <stdint.h>
#define AX_MBOX_MAX_RECORD 1232u
enum { AX_MBOX_CONTROL, AX_MBOX_DATA };
extern const char *const ax_mbox_channel[2];
extern void (*ax_mbox_report)(const char *path, const char *why);   /* hears malformed files; NULL = silent */
typedef struct { unsigned seq; size_t n; uint8_t b[AX_MBOX_MAX_RECORD]; } AxMboxPacket;
typedef struct { AxMboxPacket *p; size_t n; } AxMboxList;
/* Session state from both directions: the best HELLO and its answer decide it. */
typedef struct { int have; uint32_t corr; int initiator; int answered; int accepted; unsigned reason; uint16_t size; } AxMboxSession;
int ax_mbox_parse_hex(const char *s, uint8_t *out, size_t cap, size_t *n);
void ax_mbox_put_hex(FILE *f, const uint8_t *b, size_t n);
int ax_mbox_parse_u(const char *s, unsigned long max, unsigned long *v);
int ax_mbox_local_config(const char *size, const char *schema, AxDhmpControl *c);
int ax_mbox_mkdirs(const char *path);
/* Every packet of a channel, sorted by seq; malformed files are reported and skipped. 1 ok, 0 I/O. */
int ax_mbox_load(const char *box, int ch, AxMboxList *out);
/* Append one packet atomically; returns its seq, or 0 on failure. */
unsigned ax_mbox_write(const char *box, int ch, const uint8_t *b, size_t n);
AxMboxSession ax_mbox_session(const AxMboxList *out_control, const AxMboxList *in_control);
int ax_mbox_answer(const char *out, const char *in, const AxDhmpControl *local,
                   void (*on_answer)(uint32_t corr, unsigned reason));
/* Relay capability for AXIOM programs: one session per (out, in) pair, no waiting.
   Results: AX_MBOX_OK, AX_MBOX_IO (I/O), AX_MBOX_RANGE (bad argument), AX_MBOX_BAD (malformed peer
   record, skipped), AX_MBOX_PENDING (not established yet, or nothing new): never a timeout. */
enum { AX_MBOX_OK=1, AX_MBOX_IO=0, AX_MBOX_RANGE=-2, AX_MBOX_BAD=-4, AX_MBOX_PENDING=-5 };
typedef struct { char out[1024], in[1024]; int role; AxDhmpControl local; } AxMboxRelay;
int ax_mbox_open(AxMboxRelay *r, const char *out, const char *in, int role,
                 unsigned size, const uint8_t schema[16], uint32_t corr);
int ax_mbox_send(AxMboxRelay *r, const uint8_t *record, size_t n);
/* Next unread peer record; the cursor (<out>/.state/recv-cursor) advances durably first. */
int ax_mbox_recv(AxMboxRelay *r, uint8_t *record, size_t cap, size_t *n);
#endif
