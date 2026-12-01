#ifndef AXIOM_RUNTIME_H
#define AXIOM_RUNTIME_H
#include <stddef.h>

/* Prototype issue names, not final AXIOM numeric F-code assignments. */
typedef enum {
    AX_RUN_OK, AX_RUN_FORMAT, AX_RUN_CAPABILITY, AX_RUN_TYPE,
    AX_RUN_MEMORY, AX_RUN_OUTPUT, AX_RUN_LIMIT,
    AX_RUN_FAILURE   /* format 2: unhandled semantic failure; name in AxRunResult.failure */
} AxRunStatus;
typedef struct {
    AxRunStatus status;
    size_t instruction;
    const char *failure;   /* e.g. "!Div0", "!Overdraft"; valid until the next ax_run call */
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
typedef struct {
    AxWriteText write_text; void *context;
    AxEntropy entropy;
    AxScreenBegin screen_begin; AxScreenRead screen_read; AxScreenEnd screen_end;
} AxHost;

/* Same AXIOM bytes and semantics on every host. No generated source code. */
AxRunResult ax_run(const unsigned char *program, size_t length, AxHost host);
/* Format 2 (functions, control flow, structured values); ax_run dispatches to it. */
AxRunResult ax_run2(const unsigned char *program, size_t length, AxHost host);
const char *ax_run_issue(AxRunStatus status);
#endif
