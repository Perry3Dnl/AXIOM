#ifndef AXIOM_NET_H
#define AXIOM_NET_H
#include <stddef.h>
/* One length-prefixed message over IPv4 loopback; 1 success, 0 I/O or timeout.
   Receive allocates a buffer owned by caller on success. */
#define AX_NET_MAX 65536u
int ax_net_send(unsigned port, const unsigned char *data, size_t n);
int ax_net_recv(unsigned port, unsigned char **data, size_t *n);
#endif
