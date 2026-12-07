/* See axiom_crypto.h. Thin wrappers over the platform's provider. */
#include "axiom_crypto.h"
#include <string.h>

int ax_equal_ct(const uint8_t *a, const uint8_t *b, size_t n) {
    unsigned v=0; for (size_t i=0;i<n;i++) v|=(unsigned)(a[i]^b[i]);
    return v==0;
}

/* RFC 5869 on top of HMAC-SHA256, the same for every provider. */
int ax_hkdf_sha256(const uint8_t *ikm, size_t ikmlen, const uint8_t *salt, size_t saltlen,
                   const uint8_t *info, size_t infolen, uint8_t *out, size_t outlen) {
    static const uint8_t zero[32]={0};
    uint8_t prk[32], t[32], buf[32+256+1];
    if (outlen>255*32 || infolen>256) return 0;
    if (!salt || !saltlen) { salt=zero; saltlen=32; }
    if (!ax_hmac_sha256(salt,saltlen,ikm,ikmlen,prk)) return 0;
    size_t done=0, tn=0; uint8_t counter=1;
    while (done<outlen) {
        size_t n=0;
        memcpy(buf,t,tn); n+=tn;
        if (infolen) memcpy(buf+n,info,infolen);
        n+=infolen; buf[n++]=counter++;
        if (!ax_hmac_sha256(prk,32,buf,n,t)) { ax_wipe(prk,sizeof prk); ax_wipe(t,sizeof t); return 0; }
        tn=32;
        size_t k = outlen-done<32 ? outlen-done : 32;
        memcpy(out+done,t,k); done+=k;
    }
    ax_wipe(prk,sizeof prk); ax_wipe(t,sizeof t); ax_wipe(buf,sizeof buf);
    return 1;
}

#if defined(_WIN32)
/* ------------------------------------------------------------------ Windows CNG */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#ifndef NT_SUCCESS
#define NT_SUCCESS(s) (((NTSTATUS)(s))>=0)
#endif
static BCRYPT_ALG_HANDLE alg(int which) {   /* 0 SHA-256, 1 HMAC-SHA256, 2 ChaCha20-Poly1305 */
    static BCRYPT_ALG_HANDLE h[3]; static int tried[3];
    if (!tried[which]) {
        tried[which]=1;
        const wchar_t *name = which==2 ? L"CHACHA20_POLY1305" : L"SHA256";
        if (!NT_SUCCESS(BCryptOpenAlgorithmProvider(&h[which],name,NULL,which==1?BCRYPT_ALG_HANDLE_HMAC_FLAG:0))) h[which]=NULL;
    }
    return h[which];
}
int ax_crypto_available(void) { return alg(0) && alg(1) && alg(2); }
const char *ax_crypto_provider(void) { return ax_crypto_available() ? "cng" : "none"; }
void ax_wipe(void *p, size_t n) { if (p && n) SecureZeroMemory(p,n); }
int ax_random(uint8_t *out, size_t n) {
    return n<=0xFFFFFFFFu && NT_SUCCESS(BCryptGenRandom(NULL,out,(ULONG)n,BCRYPT_USE_SYSTEM_PREFERRED_RNG));
}
static int hash(int which, const uint8_t *key, size_t keylen, const uint8_t *msg, size_t n, uint8_t out[32]) {
    BCRYPT_ALG_HANDLE a=alg(which); BCRYPT_HASH_HANDLE h=NULL; int ok=0;
    if (!a || keylen>0xFFFFFFFFu || n>0xFFFFFFFFu) return 0;
    if (NT_SUCCESS(BCryptCreateHash(a,&h,NULL,0,(PUCHAR)key,(ULONG)keylen,0))
        && NT_SUCCESS(BCryptHashData(h,(PUCHAR)msg,(ULONG)n,0))
        && NT_SUCCESS(BCryptFinishHash(h,out,32,0))) ok=1;
    if (h) BCryptDestroyHash(h);
    return ok;
}
int ax_sha256(const uint8_t *msg, size_t n, uint8_t out[32]) { return hash(0,NULL,0,msg,n,out); }
int ax_hmac_sha256(const uint8_t *key, size_t keylen, const uint8_t *msg, size_t n, uint8_t out[32]) {
    return keylen>0 && hash(1,key,keylen,msg,n,out);
}
static int aead(int seal, const uint8_t key[32], const uint8_t nonce[12], const uint8_t *ad, size_t adlen,
                const uint8_t *in, size_t n, uint8_t *out, uint8_t *tag) {
    BCRYPT_ALG_HANDLE a=alg(2); BCRYPT_KEY_HANDLE k=NULL; int ok=0; ULONG got=0;
    if (!a || n>0xFFFFFFFFu || adlen>0xFFFFFFFFu) return 0;
    if (!NT_SUCCESS(BCryptGenerateSymmetricKey(a,&k,NULL,0,(PUCHAR)key,32,0))) return 0;
    BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO info; BCRYPT_INIT_AUTH_MODE_INFO(info);
    info.pbNonce=(PUCHAR)nonce; info.cbNonce=12;
    info.pbAuthData=(PUCHAR)ad; info.cbAuthData=(ULONG)adlen;
    info.pbTag=tag; info.cbTag=16;
    NTSTATUS s = seal ? BCryptEncrypt(k,(PUCHAR)in,(ULONG)n,&info,NULL,0,out,(ULONG)n,&got,0)
                      : BCryptDecrypt(k,(PUCHAR)in,(ULONG)n,&info,NULL,0,out,(ULONG)n,&got,0);
    ok = NT_SUCCESS(s) && got==n;
    BCryptDestroyKey(k);
    if (!ok && !seal && n) SecureZeroMemory(out,n);
    return ok;
}
int ax_aead_seal(const uint8_t key[32], const uint8_t nonce[12], const uint8_t *ad, size_t adlen,
                 const uint8_t *in, size_t n, uint8_t *out, uint8_t tag[16]) {
    return aead(1,key,nonce,ad,adlen,in,n,out,tag);
}
int ax_aead_open(const uint8_t key[32], const uint8_t nonce[12], const uint8_t *ad, size_t adlen,
                 const uint8_t *in, size_t n, const uint8_t tag[16], uint8_t *out) {
    uint8_t t[16]; memcpy(t,tag,16);
    return aead(0,key,nonce,ad,adlen,in,n,out,t);
}

#elif !defined(AX_NO_CRYPTO)
/* ------------------------------------------------------------------ OpenSSL libcrypto */
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/rand.h>
int ax_crypto_available(void) { return 1; }
const char *ax_crypto_provider(void) { return "openssl"; }
void ax_wipe(void *p, size_t n) { if (p && n) OPENSSL_cleanse(p,n); }
int ax_random(uint8_t *out, size_t n) { return n<=0x7FFFFFFF && RAND_bytes(out,(int)n)==1; }
int ax_sha256(const uint8_t *msg, size_t n, uint8_t out[32]) {
    unsigned got=0; return EVP_Digest(msg,n,out,&got,EVP_sha256(),NULL)==1 && got==32;
}
int ax_hmac_sha256(const uint8_t *key, size_t keylen, const uint8_t *msg, size_t n, uint8_t out[32]) {
    size_t got=0;
    return keylen>0 && EVP_Q_mac(NULL,"HMAC",NULL,"SHA256",NULL,key,keylen,msg,n,out,32,&got)!=NULL && got==32;
}
static int aead(int seal, const uint8_t key[32], const uint8_t nonce[12], const uint8_t *ad, size_t adlen,
                const uint8_t *in, size_t n, uint8_t *out, uint8_t *tag) {
    EVP_CIPHER_CTX *c=EVP_CIPHER_CTX_new(); int ok=0, k=0, fin=0;
    if (!c || n>0x7FFFFFFF || adlen>0x7FFFFFFF) { EVP_CIPHER_CTX_free(c); return 0; }
    if (EVP_CipherInit_ex(c,EVP_chacha20_poly1305(),NULL,NULL,NULL,seal)==1
        && EVP_CIPHER_CTX_ctrl(c,EVP_CTRL_AEAD_SET_IVLEN,12,NULL)==1
        && EVP_CipherInit_ex(c,NULL,NULL,key,nonce,seal)==1
        && (seal || EVP_CIPHER_CTX_ctrl(c,EVP_CTRL_AEAD_SET_TAG,16,tag)==1)
        && (!adlen || EVP_CipherUpdate(c,NULL,&k,ad,(int)adlen)==1)
        && (!n || EVP_CipherUpdate(c,out,&k,in,(int)n)==1)
        && EVP_CipherFinal_ex(c,out+(n?k:0),&fin)==1
        && (!seal || EVP_CIPHER_CTX_ctrl(c,EVP_CTRL_AEAD_GET_TAG,16,tag)==1)) ok=1;
    EVP_CIPHER_CTX_free(c);
    if (!ok && !seal && n) OPENSSL_cleanse(out,n);
    return ok;
}
int ax_aead_seal(const uint8_t key[32], const uint8_t nonce[12], const uint8_t *ad, size_t adlen,
                 const uint8_t *in, size_t n, uint8_t *out, uint8_t tag[16]) {
    return aead(1,key,nonce,ad,adlen,in,n,out,tag);
}
int ax_aead_open(const uint8_t key[32], const uint8_t nonce[12], const uint8_t *ad, size_t adlen,
                 const uint8_t *in, size_t n, const uint8_t tag[16], uint8_t *out) {
    uint8_t t[16]; memcpy(t,tag,16);
    return aead(0,key,nonce,ad,adlen,in,n,out,t);
}

#else
/* ------------------------------------------------------------------ none */
int ax_crypto_available(void) { return 0; }
const char *ax_crypto_provider(void) { return "none"; }
void ax_wipe(void *p, size_t n) { volatile unsigned char *q=p; while (n--) *q++=0; }
int ax_random(uint8_t *out, size_t n) { (void)out; (void)n; return 0; }
int ax_sha256(const uint8_t *msg, size_t n, uint8_t out[32]) { (void)msg; (void)n; (void)out; return 0; }
int ax_hmac_sha256(const uint8_t *key, size_t keylen, const uint8_t *msg, size_t n, uint8_t out[32]) { (void)key; (void)keylen; (void)msg; (void)n; (void)out; return 0; }
int ax_aead_seal(const uint8_t key[32], const uint8_t nonce[12], const uint8_t *ad, size_t adlen,
                 const uint8_t *in, size_t n, uint8_t *out, uint8_t tag[16]) { (void)key; (void)nonce; (void)ad; (void)adlen; (void)in; (void)n; (void)out; (void)tag; return 0; }
int ax_aead_open(const uint8_t key[32], const uint8_t nonce[12], const uint8_t *ad, size_t adlen,
                 const uint8_t *in, size_t n, const uint8_t tag[16], uint8_t *out) { (void)key; (void)nonce; (void)ad; (void)adlen; (void)in; (void)n; (void)tag; (void)out; return 0; }
#endif
