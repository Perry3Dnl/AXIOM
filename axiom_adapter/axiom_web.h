#ifndef AXIOM_WEB_H
#define AXIOM_WEB_H
/* Ordinary internet for the console host (@Net: http, tcp_*; docs/INTERNET.md).

   Authority comes only from the person who starts the host, never from the program:
     AXIOM_NET        comma-separated allowlist: "api.anthropic.com", "localhost:8080", "[::1]:9000", "*"
                      (a name without a port allows every port of that name). Unset or empty: all denied.
     AXIOM_NET_CA     extra trusted CA certificates (PEM file) for https, besides the system ones (Linux).
     AXIOM_NET_PROXY  http://host:port: reach every destination through an HTTP CONNECT proxy (Linux).

   Linux: sockets + OpenSSL 3 (certificate and host name verified, TLS 1.2 or newer). Built with
   -DAX_NO_TLS there is no https (it fails !Io). Windows: Winsock for tcp, WinHTTP (Schannel, the
   system certificate store, the system proxy) for http and https. Status codes as in axiom_runtime.h. */
#include "axiom_runtime.h"
#include "axiom_dhmp_msg.h"

/* 1 when AXIOM_NET allows anything (the callbacks are then worth installing). */
int ax_web_configured(void);
/* "openssl", "winhttp" or "none". */
const char *ax_web_tls(void);
int ax_web_http(void *context, const AxHttpRequest *request, AxHttpResponse *response);
int ax_web_tcp_open(void *context, const char *host, unsigned port, unsigned timeout_ms, uint32_t *handle);
int ax_web_tcp_send(void *context, uint32_t handle, const unsigned char *bytes, size_t n);
int ax_web_tcp_recv(void *context, uint32_t handle, unsigned timeout_ms, unsigned char *buffer, size_t capacity, size_t *n);
int ax_web_tcp_close(void *context, uint32_t handle);
/* Closes what the program left open (end of run). */
void ax_web_shutdown(void);
/* For tests and the host: does the allowlist admit host:port? */
int ax_web_allowed(const char *host, unsigned port);
/* DHMP carrier: peers named in AXIOM_DHMP_PEERS and learned from Alt-Svc (docs/DHMP_MESSAGES.md). */
int ax_web_dhmp_known(int *named, int *learned);
/* DHMP protection from AXIOM_DHMP_PSK_FILE / AXIOM_DHMP_PSK_ID: 1 protected, 0 none, -1 named but unusable. */
int ax_web_dhmp_protection(void);
/* Serving DHMP requests where AXIOM_DHMP_SERVE says (with a key, or AXIOM_DHMP_ALLOW_PLAINTEXT=1). */
int ax_web_serve_configured(void);
int ax_web_serve(void *context, unsigned timeout_ms, AxServed *request);
int ax_web_answer(void *context, const AxAnswer *answer);
#endif
