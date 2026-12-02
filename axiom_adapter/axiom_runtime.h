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
} AxHost;
/* Service ids for offers (format-2 opcode 57). 7 is reserved for Net. */
enum { AX_SERVICE_OUT=1, AX_SERVICE_RND=2, AX_SERVICE_SCR=3, AX_SERVICE_IN=4, AX_SERVICE_IN_SECRET=5, AX_SERVICE_FILE=6, AX_SERVICE_CLOCK=8, AX_SERVICE_RELAY=9 };   /* 7 reserved for Net (#9) */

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
