#ifndef AXIOM_CRYPTO_H
#define AXIOM_CRYPTO_H
/* The few cryptographic primitives DHMP protection needs, from a vetted provider: OpenSSL libcrypto
   on Linux and other POSIX hosts, Windows CNG (bcrypt) on Windows. Built with -DAX_NO_CRYPTO there is
   none and ax_crypto_available() is 0. No algorithm is implemented here. All return 1 ok, 0 failed. */
#include <stddef.h>
#include <stdint.h>

int ax_crypto_available(void);
const char *ax_crypto_provider(void);            /* "openssl", "cng" or "none" */
int ax_random(uint8_t *out, size_t n);           /* the operating system's cryptographic generator */
int ax_sha256(const uint8_t *msg, size_t n, uint8_t out[32]);
int ax_hmac_sha256(const uint8_t *key, size_t keylen, const uint8_t *msg, size_t n, uint8_t out[32]);
/* RFC 5869 with SHA-256; outlen at most 255*32. */
int ax_hkdf_sha256(const uint8_t *ikm, size_t ikmlen, const uint8_t *salt, size_t saltlen,
                   const uint8_t *info, size_t infolen, uint8_t *out, size_t outlen);
/* ChaCha20-Poly1305 (RFC 8439). open checks the tag before writing any plaintext out. */
int ax_aead_seal(const uint8_t key[32], const uint8_t nonce[12], const uint8_t *ad, size_t adlen,
                 const uint8_t *in, size_t n, uint8_t *out, uint8_t tag[16]);
int ax_aead_open(const uint8_t key[32], const uint8_t nonce[12], const uint8_t *ad, size_t adlen,
                 const uint8_t *in, size_t n, const uint8_t tag[16], uint8_t *out);
int ax_equal_ct(const uint8_t *a, const uint8_t *b, size_t n);   /* constant time */
void ax_wipe(void *p, size_t n);
#endif
