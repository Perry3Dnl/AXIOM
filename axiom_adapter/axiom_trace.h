#ifndef AXIOM_TRACE_H
#define AXIOM_TRACE_H
/* Record and replay of effects (trace format 1, see TRACE.md).

   Recording wraps a real AxHost: every call still reaches the real device, and the call plus what
   the device answered (status, bytes, dimensions) is appended to the trace. Replay serves those
   answers back from the trace in the same order and touches no device except stdout (shown, not
   authoritative). Replay never seeds or derives entropy: Rnd bytes come only from the recording.

   Any difference between what the program asks for during replay and what the recording holds
   (another effect, other output bytes, another file path, another screen region, another final
   result) is a divergence: the run is reported as F_REPLAY_DIVERGED at that event. */
#include "axiom_runtime.h"
#include <stdio.h>

typedef struct AxTrace AxTrace;

/* keep_secrets: 0 records @In.secret lines as their length only (such a run cannot be replayed). */
AxTrace *ax_trace_record(FILE *out, AxHost real, const unsigned char *program, size_t length, int keep_secrets);
/* trace is copied. display receives output during replay (may be NULL write_text: output not shown).
   Returns NULL with *issue set when the trace header is malformed or memory is unavailable.
   *same_program is 0 when the program bytes differ from the recorded ones (replay still runs). */
AxTrace *ax_trace_replay(const unsigned char *trace, size_t trace_length, AxHost display,
                         const unsigned char *program, size_t length, int *same_program, const char **issue);
/* The host to pass to ax_run. */
AxHost ax_trace_host(AxTrace *t);
/* Call once after ax_run. Recording: appends the end event. Replay: checks the run's result and
   that the whole recording was used. Returns NULL when fine, otherwise an issue name
   (F_REPLAY_DIVERGED, F_REPLAY_REDACTED, F_TRACE_FORMAT, F_TRACE_WRITE); *event is the 1-based
   event number and *detail a short static description. */
const char *ax_trace_finish(AxTrace *t, AxRunResult result, size_t *event, const char **detail);
void ax_trace_free(AxTrace *t);
#endif
