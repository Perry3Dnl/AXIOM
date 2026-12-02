#ifndef AXIOM_NATIVE_H
#define AXIOM_NATIVE_H
/* Native realization of AXIOM functions (docs/NATIVE.md).

   compiler/axnative.py translates the integer/Boolean functions of one validated format-2 program into
   C, which a C compiler turns into a shared library. The engine calls such a function instead of
   interpreting it. This changes cost, never meaning:
   - Native code computes with 64-bit integers. Every operation whose exact result would not fit, and
     every failure (need, !Div0, ...), depth limit, stack limit or step-budget check, "bails": it
     abandons the native call. The engine then interprets the same call from its start, with the step
     count and depth it had before. That is sound because these functions are pure: no effect, no
     allocation, no observable state, so running one twice is indistinguishable from running it once.
   - Native code counts steps exactly as the interpreter does (one per function entry and per backward
     jump), so cost() and step budgets see the same numbers.
   - Running out of steps is the one outcome native code reports itself: longjmp(bail, AXN_STEPS_OUT)
     when a check finds left below zero and nothing failed on the way. The interpreter would run the
     same steps and reach the engine's next check, so the engine takes that step and its budget
     check (!Budget) without interpreting the call again. Only where the wrapper set budget aside
     (more than AXN_LEFT_MAX steps left, so no budget was near) does it interpret the call. An engine
     that predates this treats AXN_STEPS_OUT as any bail.
   - The library embeds the complete program bytes; the engine uses it only for that exact program. */
#include <stddef.h>
#include <stdint.h>
#include <setjmp.h>

#define AXN_ABI 3
enum { AXN_ALLOCATES = 1 };
#define AXN_STEPS_OUT 2                    /* longjmp value: ran out of steps (above) */
#define AXN_LEFT_MAX ((uint64_t)1 << 62)   /* the wrapper sets aside budget above this */

#ifdef _MSC_VER
/* MSVC's jmp_buf has explicit alignment. The ABI intentionally retains its
   required padding; suppress only that layout diagnostic around this struct. */
#pragma warning(push)
#pragma warning(disable:4324)
#endif
typedef struct AxNatCtx {
    uint64_t left;         /* steps native code may take before the engine's next budget check; a step
                              with none left bails, so the interpreter takes that step and checks.
                              The engine's step count afterwards is (its next check - 1 - left). */
    uint32_t max_depth;    /* a call deeper than this bails (the interpreter's MAX_DEPTH) */
    uint32_t depth;        /* engine depth at the native entry */
    uintptr_t stack_limit; /* lowest stack address native frames may use (stacks grow down) */
    jmp_buf bail;          /* longjmp(bail, 1): abandon the native call; AXN_STEPS_OUT: out of steps */
    int64_t out[3];        /* a range result (result kind 'r'): first, step, count */
} AxNatCtx;
#ifdef _MSC_VER
#pragma warning(pop)
#endif

/* A sequence argument (parameter kind 's'), borrowed for the duration of the call: read-only, and
   alive because the caller holds it. Elements are integers in one physical layout:
   AXN_SEQ_U8 bytes, AXN_SEQ_I64 int64, AXN_SEQ_RANGE lo + i*step (no data), AXN_SEQ_BIT bit i of
   byte i/8. Native code indexes it (out of range bails) and takes its length; nothing else. */
enum { AXN_SEQ_U8 = 0, AXN_SEQ_I64 = 1, AXN_SEQ_RANGE = 2, AXN_SEQ_BIT = 3 };
typedef struct AxNatSeq {
    const void *data;
    uint64_t n;
    int64_t lo, step;
    uint32_t layout;
} AxNatSeq;

/* One native function: engine function index, parameter kinds and result kind. Parameter kinds:
   'i' integer that fits int64, 'b' Boolean as 0/1, 's' sequence of integers in a packed layout
   (args[i] is a const AxNatSeq *), 'x' any value (the parameter is never read; args[i] is 0).
   Result kinds: 'i', 'b', or 'r' an integer range a..b by k, returned in ctx->out as (first, step,
   count) with count <= 2^28. The engine calls entry only when every argument has the listed kind. */
typedef struct AxNatFn {
    uint32_t func, nparams;
    const char *params;    /* nparams characters */
    char result;
    unsigned flags;        /* AXN_ALLOCATES: the interpreter would allocate (records, closures, ranges) */
    int64_t (*entry)(AxNatCtx *ctx, const int64_t *args);
} AxNatFn;

typedef struct AxNatModule {
    uint32_t abi;                   /* AXN_ABI */
    size_t program_length;
    const unsigned char *program;   /* the exact program this library was generated from */
    size_t nfn;
    const AxNatFn *fns;
} AxNatModule;

/* The symbol a native library exports. */
typedef const AxNatModule *(*AxNatModuleFn)(void);
#define AXN_SYMBOL "axiom_native_module"

/* Engine side. Attach a module for the following ax_run/ax_run2 calls (NULL detaches). A module whose
   program differs from the running program, or whose ABI differs, is ignored. */
void ax_native_attach(const AxNatModule *module);
/* 1 if module was generated from exactly these program bytes and this ABI. */
int ax_native_matches(const AxNatModule *module, const unsigned char *program, size_t length);
/* Counters of the last run: native entries from the interpreter, of which bailed. */
void ax_native_stats(uint64_t *entries, uint64_t *bails);
/* Of the last run's entries, how many ran out of steps (a budget then failed without a rerun). */
void ax_native_budget_stats(uint64_t *outs);
#endif
