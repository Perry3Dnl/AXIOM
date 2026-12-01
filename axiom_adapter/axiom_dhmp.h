#ifndef AX_DHMP_H
#define AX_DHMP_H
#include <stddef.h>
#include <stdint.h>
/* Native DHMP V1 wire subset. No network authority or security is implied. */
enum { AX_DHMP_CONTROL_SIZE=32, AX_DHMP_VERSION=1 };
enum { AX_DHMP_HELLO=1, AX_DHMP_ACCEPT=2, AX_DHMP_REJECT=3 };
typedef struct {
    uint8_t type, version, reason;
    uint16_t record_size, receive_limit;
    uint8_t schema[16]; /* UUID bytes in network order */
    uint32_t correlation;
} AxDhmpControl;
int ax_dhmp_record_valid(size_t expected, size_t actual, size_t path_limit);
int ax_dhmp_encode(uint8_t out[AX_DHMP_CONTROL_SIZE], const AxDhmpControl *c);
int ax_dhmp_decode(AxDhmpControl *out, const uint8_t *bytes, size_t n);
/* Evaluate a HELLO against local version/schema/size. 0 = compatible;
   1..5 are DHMP V1 rejection reasons. */
unsigned ax_dhmp_evaluate(const AxDhmpControl *local, const AxDhmpControl *hello);
#endif
