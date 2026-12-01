#ifndef AXIOM_DHMP_PSK_H
#define AXIOM_DHMP_PSK_H
#include <stddef.h>
#include <stdint.h>
/* Experimental reference V2 codec. Return 1 on success, 0 otherwise. */
int ax_dhmp_psk_sign(uint8_t packet[64], const uint8_t *key, size_t keylen);
int ax_dhmp_psk_verify(const uint8_t *packet, size_t len, const uint8_t *key, size_t keylen, uint32_t keyid);
int ax_dhmp_psk_id(const uint8_t packet[64], const uint8_t *key, size_t keylen, uint32_t keyid, uint8_t id[16]);
#endif
