#ifndef AXIOM_DHMP_MSG_H
#define AXIOM_DHMP_MSG_H
/* DHMP Message Profile 1 (DHMP-M1): whole messages of any size up to 34 MB over DHMP's fixed-size
   records, with pieces, a receive map instead of byte acknowledgements, resending, and pacing.
   See docs/DHMP_MESSAGES.md. Carriers: UDP (IPv4 or IPv6) and, on Linux, raw IPv6 Next Header 253.

   A client calls a peer (one message out, one message back). A server listens, takes complete
   messages one by one and answers each. Plaintext: no authentication, as DHMP V1. */
#include <stddef.h>
#include <stdint.h>

enum { AX_DM_RECORD = 1232, AX_DM_HEAD = 40, AX_DM_PAYLOAD = AX_DM_RECORD - AX_DM_HEAD };
enum { AX_DM_MAX_MESSAGE = 34*1024*1024, AX_DM_MAX_REQUEST = 17*1024*1024 };
enum { AX_DM_UDP = 1, AX_DM_RAW6 = 2 };
/* Results: as AxHost (1 ok, 0 I/O, -1 denied, -2 range, -3 timeout, -4 malformed), plus
   AX_DM_NO_PEER: nobody at that address speaks DHMP-M1 (no answer to OPEN, or refused). */
enum { AX_DM_OK = 1, AX_DM_IO = 0, AX_DM_DENY = -1, AX_DM_RANGE = -2, AX_DM_TIMEOUT = -3,
       AX_DM_MALFORMED = -4, AX_DM_NO_PEER = -5 };

typedef struct { int mode; char host[256]; unsigned port; } AxDmPeer;

/* "udp:host:port", "udp:[v6]:port", "raw6:[v6]" (Linux). 1 ok, 0 malformed. */
int ax_dm_peer_parse(const char *spec, AxDmPeer *out);
/* Send one message to the peer and wait for its answer (malloc'ed into *answer).
   open_ms bounds the first contact; timeout_ms the whole call. Sessions are kept per peer. */
int ax_dm_call(const AxDmPeer *peer, const unsigned char *msg, size_t n,
               unsigned char **answer, size_t *answer_n, unsigned open_ms, unsigned timeout_ms);
/* Server: listen where the person said (AXIOM_DHMP_SERVE). 1 ok, 0 failed. */
int ax_dm_listen(const AxDmPeer *where);
int ax_dm_listening(void);
const char *ax_dm_listen_spec(void);
/* The next complete message (malloc'ed); *id names it for ax_dm_answer. */
int ax_dm_serve(unsigned timeout_ms, uint32_t *id, unsigned char **msg, size_t *n);
/* Answer message id. Returns once every piece has been sent at least once; resending goes on
   during later serve/answer calls and at shutdown. -2 for an unknown id. */
int ax_dm_answer(uint32_t id, const unsigned char *msg, size_t n, unsigned timeout_ms);
/* End of run: finish answers still in flight (at most linger_ms), say goodbye, close sockets. */
void ax_dm_shutdown(unsigned linger_ms);
uint32_t ax_dm_crc32(const unsigned char *p, size_t n);
/* Protection: with a pre-shared key every session (client and server) first runs DHMP's PSK setup V2
   and then sends only sealed records (ChaCha20-Poly1305, HKDF-SHA256 keys per direction). A server
   with a key refuses plaintext sessions. 0 when no cryptographic provider is built in. */
int ax_dm_set_psk(const uint8_t key[32], uint32_t keyid);
int ax_dm_protected(void);
#endif
