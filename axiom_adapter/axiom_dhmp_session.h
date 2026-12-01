#ifndef AXIOM_DHMP_SESSION_H
#define AXIOM_DHMP_SESSION_H
#include "axiom_dhmp_carrier.h"

typedef struct AxDhmpSession AxDhmpSession;
enum { AX_DHMP_INITIATE=1, AX_DHMP_ACCEPT_PEER=2 };
enum { AX_DHMP_INCOMPATIBLE=3, AX_DHMP_INVALID=4 };
typedef struct {
    int mode;
    const char *local, *remote;
    unsigned local_data_port, remote_data_port;
    unsigned local_control_port, remote_control_port;
    uint16_t record_size;
    uint8_t schema[16];
    int allow_plaintext, allow_experimental;
} AxDhmpSessionConfig;
/* A single bounded HELLO/ACCEPT attempt. The caller supplies a fresh nonzero
   correlation for initiation. Acceptor ignores that parameter.
   On failure *out is NULL; reject_reason is zero unless a rejection occurred.
   Compatibility is not authentication. No implicit retries or Poke resolver. */
int ax_dhmp_session_open(AxDhmpSession **out,const AxDhmpSessionConfig *cfg,
    int role,uint32_t correlation,unsigned timeout_ms,unsigned *reject_reason);
int ax_dhmp_session_send(AxDhmpSession *s,const uint8_t *record,size_t n);
int ax_dhmp_session_recv(AxDhmpSession *s,uint8_t *record,size_t n,unsigned timeout_ms);
/* Unpublished destination; contents are unspecified on failure. */
int ax_dhmp_session_recv_private(AxDhmpSession *s,uint8_t *record,size_t n,unsigned timeout_ms);
void ax_dhmp_session_close(AxDhmpSession *s);
#endif
