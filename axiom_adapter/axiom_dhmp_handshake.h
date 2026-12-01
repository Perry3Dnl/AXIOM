#ifndef AXIOM_DHMP_HANDSHAKE_H
#define AXIOM_DHMP_HANDSHAKE_H
#include <stddef.h>
#include <stdint.h>
/* One-shot state machine. Caller owns the single monotonic deadline,
 * transport, cancellation and send-completion reporting. Never copy or resume.
 * Zero-initialize before first use; clear when finished. */
typedef struct {
    uint8_t key[32], transcript[64];
    uint32_t keyid;
    unsigned state;
} AxDhmpHandshake;
/* Return 1 on success, 0 on terminal failure. */
int ax_dhmp_hs_start(AxDhmpHandshake *h, int initiator,
                     const uint8_t key[32], uint32_t keyid,
                     uint8_t offer[64]);
/* out_len becomes 64 if a reply must be sent, otherwise zero.
 * Input and output must not alias each other or the state. */
int ax_dhmp_hs_receive(AxDhmpHandshake *h, const uint8_t *in,
                       size_t len, uint8_t out[64], size_t *out_len);
/* Responder must call after successful ACCEPT send and deadline/cancel check. */
int ax_dhmp_hs_accept_sent(AxDhmpHandshake *h);
int ax_dhmp_hs_session_id(const AxDhmpHandshake *h, uint8_t id[16]);
void ax_dhmp_hs_clear(AxDhmpHandshake *h);
#endif
