#ifndef AXIOM_DHMP_CARRIER_H
#define AXIOM_DHMP_CARRIER_H
#include <stddef.h>
#include <stdint.h>

typedef struct AxDhmpCarrier AxDhmpCarrier;
/* Side-effect-free address validation; distinct is required for raw peer ownership. */
int ax_dhmp_endpoints_valid(const char *local,const char *remote,int distinct);
enum { AX_DHMP_UDP=1, AX_DHMP_RAW6=2 };
enum { AX_DHMP_IO=-1, AX_DHMP_TIMEOUT=0, AX_DHMP_OK=1, AX_DHMP_BAD_RECORD=2 };
/* Numeric IPv6 endpoints only. No DNS, wildcard, or multicast.
   UDP ports must be nonzero; raw mode uses ports zero and protocol 253.
   This is a preconfigured plaintext data carrier, NOT a negotiated session.
   allow_plaintext and (for raw mode) allow_experimental must equal 1.
   One owner, no concurrent calls. Record size must fit the conservative path budget. */
AxDhmpCarrier *ax_dhmp_carrier_open(int mode,const char *local,unsigned local_port,
    const char *remote,unsigned remote_port,size_t record_size,
    int allow_plaintext,int allow_experimental);
/* Separate 32-byte control channel: raw protocol 254, or configured UDP control ports. */
AxDhmpCarrier *ax_dhmp_control_open(int mode,const char *local,unsigned local_port,
    const char *remote,unsigned remote_port,int allow_plaintext,int allow_experimental);
int ax_dhmp_carrier_send(AxDhmpCarrier *c,const uint8_t *record,size_t n);
/* Raw V1 data drops wrong-sized packets under one deadline; malformed control aborts. */
int ax_dhmp_carrier_recv(AxDhmpCarrier *c,uint8_t *record,size_t n,unsigned timeout_ms);
/* Private destination: bytes may be overwritten even on failure. Only the
   caller may publish them, and only after AX_DHMP_OK. Raw Linux data can
   receive directly into this unpublished buffer. */
int ax_dhmp_carrier_recv_private(AxDhmpCarrier *c,uint8_t *record,size_t n,unsigned timeout_ms);
void ax_dhmp_carrier_close(AxDhmpCarrier *c);
#endif
