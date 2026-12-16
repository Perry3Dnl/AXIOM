#ifndef AXIOM_RUNTIME_H
#define AXIOM_RUNTIME_H
#include <stddef.h>
#include <stdint.h>

/* Prototype issue names, not final AXIOM numeric F-code assignments. */
typedef enum {
    AX_RUN_OK, AX_RUN_FORMAT, AX_RUN_CAPABILITY, AX_RUN_TYPE,
    AX_RUN_MEMORY, AX_RUN_OUTPUT, AX_RUN_LIMIT,
    AX_RUN_FAILURE,  /* format 2: unhandled semantic failure; name in AxRunResult.failure */
    AX_RUN_HOST      /* environmental !Host: a host service failed after it had worked (e.g. the clock) */
} AxRunStatus;
typedef struct {
    AxRunStatus status;
    size_t instruction;
    const char *failure;   /* e.g. "!Div0", "!Overdraft"; valid until the next ax_run call */
    /* AX_RUN_FAILURE only, for diagnostics: when failure_site is 1, the failure was raised by the
       instruction covering byte failure_offset of function failure_function (the innermost interpreted
       call). axc --where=FUNCTION:OFFSET names the source check. Never affects execution. */
    int failure_site;
    size_t failure_function, failure_offset;
} AxRunResult;
/* One HTTP/1.1 exchange (AxHost.http). Strings are UTF-8 and NUL-terminated; header names are
   HTTP tokens and values contain no CR, LF or NUL (the engine checks before calling). */
typedef struct AxHttpRequest {
    const char *method, *url;
    size_t header_count; const char *const *names; const char *const *values;
    const unsigned char *body; size_t body_length;
    unsigned timeout_ms;
} AxHttpRequest;
/* head: the header lines after the status line, "Name: value\r\n" each (folded lines not allowed). */
typedef struct AxHttpResponse {
    unsigned status;
    unsigned char *head; size_t head_length;
    unsigned char *body; size_t body_length;
} AxHttpResponse;
typedef int (*AxWriteText)(void *context, const unsigned char *utf8, size_t length);
/* Optional host services (NULL = not offered; using them then fails !Deny).
   entropy: fill n unpredictable bytes (n may be 0: authorization check); return 1, or 0 if denied.
   screen_begin: start one atomic observation and report its dimensions; return 1, or 0 if denied.
   screen_read: copy the region (x, y, w, h) of that same observation as RGB byte triples, row-major.
   screen_end: finish the observation. */
typedef int (*AxEntropy)(void *context, unsigned char *buffer, size_t length);
typedef int (*AxScreenBegin)(void *context, size_t *width, size_t *height);
typedef int (*AxScreenRead)(void *context, size_t x, size_t y, size_t w, size_t h, unsigned char *rgb);
typedef void (*AxScreenEnd)(void *context);
/* read_line: read one line of user input (without its line ending) into a malloc'ed buffer.
   Return 1 with the line, 0 at end of input, -1 if input is not available. Output written so far
   must be visible before the host waits (flush). */
typedef int (*AxReadLine)(void *context, unsigned char **line, size_t *length);
/* A request taken by dhmp_serve. method and url are NUL-terminated; head is "name: value\r\n" lines. */
typedef struct AxServed {
    uint32_t id;
    char *method, *url;
    unsigned char *head; size_t head_length;
    unsigned char *body; size_t body_length;
} AxServed;
/* An answer given by dhmp_answer (same checks on names and values as AxHttpRequest). */
typedef struct AxAnswer {
    uint32_t id; unsigned status;
    size_t header_count; const char *const *names; const char *const *values;
    const unsigned char *body; size_t body_length;
    unsigned timeout_ms;
} AxAnswer;
typedef struct {
    AxWriteText write_text; void *context;
    AxEntropy entropy;
    AxScreenBegin screen_begin; AxScreenRead screen_read; AxScreenEnd screen_end;
    AxReadLine read_line;
    AxReadLine read_secret;   /* like read_line, but typing is not shown */
    /* write_file: replace the whole file at path (UTF-8, NUL-free) with the bytes; 1 ok, 0 I/O failure, -1 denied */
    int (*write_file)(void *context, const char *path, const unsigned char *bytes, size_t length);
    /* clock_ms: a monotonic clock in milliseconds from an arbitrary origin; 1 ok, 0 not offered/denied.
       Read only by time budgets (budget with ms), at deterministic step counts (see BUDGETS.md). */
    int (*clock_ms)(void *context, uint64_t *ms);
    /* offers: optional refinement of offers("Service"): can the service be used right now (1) or not (0)?
       Asked only for a service whose callbacks are present; must have no visible effect. */
    int (*offers)(void *context, unsigned service);
    /* Optional loopback message services: 1 success, 0 I/O failure, -1 denied. */
    int (*net_send)(void *context, unsigned port, const unsigned char *data, size_t n);
    int (*net_recv)(void *context, unsigned port, unsigned char **data, size_t *n);
    /* Optional DHMP host services. 1 success, 0 I/O, -1 denied, -2 range,
       -3 timeout, -4 incompatible/malformed. Handles are host-local logical IDs.
       Receive writes at most capacity bytes and returns the actual size. */
    int (*dh_open)(void *, const uint32_t args[8], const unsigned char schema[16], uint32_t *handle);
    int (*dh_send)(void *, uint32_t handle, const unsigned char *, size_t);
    int (*dh_recv)(void *, uint32_t handle, unsigned timeout, unsigned char *, size_t capacity, size_t *n);
    int (*dh_close)(void *, uint32_t handle);
    /* Relay mailbox (docs/DHMP_RELAY.md): 1 ok, -1 denied, -2 range, -4 malformed peer record,
       -5 pending (not established / nothing new; never a timeout), 0 I/O. No call waits. */
    int (*mb_open)(void *, uint32_t role, uint32_t size, const unsigned char schema[16], uint32_t corr, uint32_t *handle);
    int (*mb_send)(void *, uint32_t handle, const unsigned char *, size_t);
    int (*mb_recv)(void *, uint32_t handle, unsigned char *, size_t capacity, size_t *n);
    /* read_file: the whole file at path (UTF-8, NUL-free) into a malloc'ed buffer, as one atomic read.
       1 ok, 0 I/O failure (missing, a directory, unreadable), -1 denied. Kept last so positional
       initializers of older hosts stay valid (missing = NULL = !Deny). */
    int (*read_file)(void *context, const char *path, unsigned char **bytes, size_t *length);
    /* Ordinary internet (@Net, docs/INTERNET.md). Appended after read_file for the same reason.
       Status: 1 ok, 0 I/O (connect, TLS, reset, timeout), -1 denied (not allowed by the host's
       configured authority), -2 range (bad URL, header or size), -3 nothing arrived in time (tcp_recv),
       -4 malformed peer data (not HTTP). The host must own its own allowlist: the program has none.
       http: one request; on 1 the host fills *response (head and body malloc'ed, freed by the engine). */
    int (*http)(void *context, const struct AxHttpRequest *request, struct AxHttpResponse *response);
    /* tcp_open: plain TCP to host:port; *handle is a program-local id > 0.
       tcp_recv: 1 .. capacity bytes, or *n = 0 when the peer has closed. */
    int (*tcp_open)(void *context, const char *host, unsigned port, unsigned timeout_ms, uint32_t *handle);
    int (*tcp_send)(void *context, uint32_t handle, const unsigned char *bytes, size_t n);
    int (*tcp_recv)(void *context, uint32_t handle, unsigned timeout_ms, unsigned char *buffer, size_t capacity, size_t *n);
    int (*tcp_close)(void *context, uint32_t handle);
    /* Serving DHMP requests (dhmp_serve / dhmp_answer, docs/DHMP_MESSAGES.md). Appended last.
       serve: the next complete request; on 1 the host fills *request (all malloc'ed, freed by the engine).
       answer: the answer to request id; 1 once every piece has been sent, -2 for an unknown id. */
    int (*serve)(void *context, unsigned timeout_ms, struct AxServed *request);
    int (*answer)(void *context, const struct AxAnswer *answer);
    /* list_dir (@Dir[path], docs/FILES.md): the names in the folder at path (UTF-8, NUL-free), each
       ended by a NUL, a folder's name with a final '/', without "." and "..", in any order (the
       engine sorts). Into a malloc'ed buffer; 1 ok, 0 I/O failure (missing, not a folder), -1 denied.
       Appended last; missing = NULL = !Deny. */
    int (*list_dir)(void *context, const char *path, unsigned char **bytes, size_t *length);
    /* file_op (docs/FILES.md): op 1 make folder a, 2 remove file a, 3 remove empty folder a,
       4 rename a to b (b is a for the others). Paths UTF-8, NUL-free. 1 ok, 0 I/O failure, -1 denied.
       Appended last; missing = NULL = !Deny. */
    int (*file_op)(void *context, unsigned op, const char *a, const char *b);
} AxHost;
/* Service ids for offers (format-2 opcode 57). Net (7): http or tcp. */
enum { AX_SERVICE_OUT=1, AX_SERVICE_RND=2, AX_SERVICE_SCR=3, AX_SERVICE_IN=4, AX_SERVICE_IN_SECRET=5, AX_SERVICE_FILE=6, AX_SERVICE_NET=7, AX_SERVICE_CLOCK=8, AX_SERVICE_RELAY=9 };

/* Same AXIOM bytes and semantics on every host. No generated source code. */
AxRunResult ax_run(const unsigned char *program, size_t length, AxHost host);
/* Format 2 (functions, control flow, structured values); ax_run dispatches to it. */
AxRunResult ax_run2(const unsigned char *program, size_t length, AxHost host);
const char *ax_run_issue(AxRunStatus status);
/* Format-2 opcodes this engine accepts are 1 .. ax_run2_opcode_limit()-1. */
unsigned ax_run2_opcode_limit(void);
/* What offers(service) answers on this host: 1 yes, 0 no, -1 unknown service id. */
int ax_host_offers(const AxHost *host, unsigned service);
#endif
