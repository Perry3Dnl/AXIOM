/* AXIOM engine, binary format 2: functions, internal control flow, structured values.
   Control flow (jumps, calls) exists only at this execution layer; AXIOM-C source has none.
   Model: the file is validated completely once (structure, operand ranges, jump targets, call arity);
   execution then decodes with unchecked readers. Value kinds are checked by tag at run time, because
   static type verification across control flow is not implemented (a cheap tag comparison). */
#include "axiom_runtime.h"
#include "axiom_num.h"
#include "axiom_native.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <stdio.h>

enum { MAX_PROGRAM2 = 16*1024*1024, MAX_DEPTH = 20000, MAX_REGS = 65535, MAX_SEQ = 1u<<28 };
/* Recursion is bounded by measured C stack use, not only by depth: frame sizes differ between builds
   (sanitizers enlarge them). Default thread stacks: 8 MB on Linux, 1 MB on Windows; the budget leaves
   room for the host's own frames. Exceeding it is the environmental limit F_RESOURCE_LIMIT. */
#if defined(_WIN32) || defined(__ANDROID__)
#define STACK_BUDGET ((uintptr_t)512*1024)
#else
/* 4 MB of the 8 MB default: an interpreted call frame is about 2 KB at -O2 (gcc 13), so 2 MB stopped
   just short of 1,000 nested calls on GitHub's runner (run_tests.py "deep recursion"). */
#define STACK_BUDGET ((uintptr_t)4*1024*1024)
#endif

/* ---------------------------------------------------------------- values */
typedef enum { K_UNIT, K_INT, K_BIG, K_RAT, K_BOOL, K_CH, K_SEQ, K_REC, K_FN, K_DEV } Kind;
/* cls: the object pool's size class (0: not pooled; see new_obj). It sits in the padding: no size change. */
typedef struct Obj { uint32_t rc; uint8_t kind, cls; uint32_t cells; } Obj;

/* ---------------------------------------------------------------- object pool
   Every structured value (sequence, record, closure, big number) has a small fixed-size header object
   that was allocated with calloc and released with free each time. Freed headers up to POOL_MAX bytes
   are kept on per-size free lists (16-byte classes) and reused, zeroed, by the next allocation of the
   same class. Representation only: cells, budgets and every result are unchanged. The lists belong to
   the thread that runs the engine and are emptied at the end of each run. Off under AddressSanitizer
   (so use-after-free stays detectable) and with AXIOM_VM_NO_POOL=1 (the A/B switch). */
#ifndef __has_feature
#define __has_feature(x) 0
#endif
#if defined(__SANITIZE_ADDRESS__) || __has_feature(address_sanitizer)
#define AX_POOL_DEFAULT false
#else
#define AX_POOL_DEFAULT true
#endif
#if defined(_MSC_VER)
#define AX_TLS __declspec(thread)
#else
#define AX_TLS _Thread_local
#endif
#include "axiom_vm_stats.h"

enum { POOL_GRAIN = 16, POOL_MAX = 256, POOL_CLASSES = POOL_MAX/POOL_GRAIN + 1, POOL_KEEP = 4096 };
static AX_TLS bool pool_on;
static AX_TLS void *pool_head[POOL_CLASSES];
static AX_TLS uint32_t pool_count[POOL_CLASSES];
static void obj_free(Obj *o) {
    unsigned c=o->cls;
    if (c && pool_on && pool_count[c]<POOL_KEEP) { *(void**)o=pool_head[c]; pool_head[c]=o; pool_count[c]++; return; }
    free(o);
}
static void pool_drain(void) {
    for (unsigned c=1;c<POOL_CLASSES;c++) {
        while (pool_head[c]) { void *o=pool_head[c]; pool_head[c]=*(void**)o; free(o); }
        pool_count[c]=0;
    }
}

/* Cells: the abstract memory unit of a cells budget (BUDGETS.md). One per object, plus one per
   sequence slot (capacity), record field, closure capture and 32-bit limb of a stored big number.
   live_cells counts the cells of all objects alive now; it is deterministic for a given program
   (reference counting, single thread). cell_cap is the tightest active cells budget. */
static int64_t live_cells, cell_cap=INT64_MAX;
/* cell_trip: an allocation was refused; cell_want is the live count it would have reached (saturated),
   recorded at the refusal, because a partly built object is released before the failure is reported. */
static bool cell_trip; static int64_t cell_want;
static bool cells_fit(uint64_t k) {
    if (cell_cap==INT64_MAX) return true;
    if (k > (uint64_t)INT64_MAX || live_cells > cell_cap-(int64_t)k) {
        cell_trip=true;
        cell_want = k > (uint64_t)(INT64_MAX-live_cells) ? INT64_MAX : live_cells+(int64_t)k;
        return false;
    }
    return true;
}
/* cost(): while one is measuring (track_depth > 0), live_peak is the highest live_cells reached. */
static int track_depth; static int64_t live_peak;
#define NOTE_PEAK() do { if (track_depth && live_cells>live_peak) live_peak=live_cells; MEM_PEAK(live_cells); } while (0)
static bool charge(Obj *o, uint64_t k) {      /* false: a cells budget would be exceeded */
    if (!cells_fit(k)) return false;
    live_cells+=(int64_t)k; o->cells+=(uint32_t)k; NOTE_PEAK(); return true;
}
static void obj_free(Obj *o);
static void drop_new(void *p) { Obj *o=p; live_cells-=o->cells; obj_free(o); }   /* object never published */
typedef struct { uint8_t k; union { int64_t i; uint32_t ch; bool b; uint32_t dev; Obj *o; } u; } Val;
typedef struct { Obj h; AxBig v; } BigObj;
typedef struct { Obj h; AxBig num, den; } RatObj;          /* reduced, den > 1 */
typedef enum { SEQ_VAL, SEQ_U8, SEQ_I64, SEQ_RANGE, SEQ_BIT } SeqStorage;
typedef struct {
    Obj h; size_t n, cap; Val *items;
    SeqStorage storage;
    void *packed;
    int64_t lo, step;
} SeqObj;
/* Representation only; logical slots/capacity and object charges stay identical. */
static bool compact_sequences;
static size_t seq_bytes(SeqStorage storage, size_t cap);
static void seq_free_bytes(void *p, size_t bytes);
/* 1-bit slots for 0/1 tables made by a constant fill (docs/COMPACT_SEQUENCES.md); off: AXIOM_VM_NO_BITS=1. */
static bool bit_sequences;
typedef struct { const unsigned char *p; size_t n; } Name;
typedef struct { Obj h; size_t n; Name *names; Val *vals; } RecObj;
typedef struct { Obj h; uint32_t func; size_t n; Val *caps; } FnObj;

static void release(Val v);
static void free_obj(Obj *o) {
    switch (o->kind) {
    case K_BIG: axb_free(&((BigObj*)o)->v); break;
    case K_RAT: axb_free(&((RatObj*)o)->num); axb_free(&((RatObj*)o)->den); break;
    case K_SEQ: { SeqObj *s=(SeqObj*)o;
        if (s->storage==SEQ_VAL) for (size_t i=0;i<s->n;i++) release(s->items[i]);
        seq_free_bytes(s->items,seq_bytes(s->storage,s->cap));
        seq_free_bytes(s->packed,seq_bytes(s->storage,s->cap)); break; }
    case K_REC: { RecObj *r=(RecObj*)o; for (size_t i=0;i<r->n;i++) release(r->vals[i]); break; }   /* fields: same block */
    case K_FN:  { FnObj *f=(FnObj*)o; for (size_t i=0;i<f->n;i++) release(f->caps[i]); break; }     /* captures: same block */
    }
    live_cells-=o->cells;
    obj_free(o);
}
/* One test instead of five: the kinds that point to a reference-counted object, as a bit mask. */
enum { BOXED_KINDS = 1u<<K_BIG | 1u<<K_RAT | 1u<<K_SEQ | 1u<<K_REC | 1u<<K_FN };
static bool boxed(Val v) { return v.k<32 && (BOXED_KINDS>>v.k&1u); }
static void release(Val v) { if (boxed(v)) { MEM_ADD(releases,1); if (--v.u.o->rc == 0) free_obj(v.u.o); } }
static Val retain(Val v) { if (boxed(v)) { MEM_ADD(retains,1); ++v.u.o->rc; } return v; }
static Val unit(void) { Val v; memset(&v,0,sizeof v); return v; }
static Val mk_int(int64_t i) { Val v=unit(); v.k=K_INT; v.u.i=i; return v; }
static Val mk_bool(bool b) { Val v=unit(); v.k=K_BOOL; v.u.b=b; return v; }
static Val mk_ch(uint32_t c) { Val v=unit(); v.k=K_CH; v.u.ch=c; return v; }
static void *new_obj(size_t size, Kind k) {
    if (!cells_fit(1)) return NULL;
    unsigned c = size<=POOL_MAX ? (unsigned)((size+POOL_GRAIN-1)/POOL_GRAIN) : 0;
    Obj *o;
    if (c && pool_head[c]) { o=pool_head[c]; pool_head[c]=*(void**)o; pool_count[c]--; memset(o,0,(size_t)c*POOL_GRAIN); MEM_ADD(pool_hits,1); }
    else { o=calloc(1, c ? (size_t)c*POOL_GRAIN : size); if (o) MEM_ADD(header_allocations,1); }
    if (o) { MEM_ADD(objects,1); o->rc=1; o->kind=(uint8_t)k; o->cls=(uint8_t)c; o->cells=1; live_cells++; NOTE_PEAK(); }
    return o;
}
/* A record or closure is one block: the header, then its values, then (records) its field names. */
static RecObj *new_rec(size_t n) {
    if (n>MAX_REGS) return NULL;
    RecObj *r=new_obj(sizeof(RecObj)+n*(sizeof(Val)+sizeof(Name)),K_REC);
    if (!r) return NULL;
    if (!charge(&r->h,n)) { drop_new(r); return NULL; }
    r->vals=(Val*)(r+1); r->names=(Name*)(r->vals+n);
    return r;
}
static FnObj *new_fn(size_t n) {
    if (n>MAX_REGS) return NULL;
    FnObj *f=new_obj(sizeof(FnObj)+n*sizeof(Val),K_FN);
    if (!f) return NULL;
    if (!charge(&f->h,n)) { drop_new(f); return NULL; }
    f->caps=(Val*)(f+1);
    return f;
}

/* ---------------------------------------------------------------- VM state */
/* X_BUDGET: budget vm->budget_owner ran out; it unwinds (no handler inside can catch it) to that
   budget's BUDGET instruction, which turns it into the semantic failure !Budget. */
typedef enum { X_OK, X_FAIL, X_ENV, X_BUDGET } Exit;
/* After a native call bails, the next 2^b entries of that function are interpreted (b = its bails so
   far, at most 30), then native code is tried again. A function whose calls keep bailing costs one
   wasted attempt per doubling; one whose large calls bail (a result beyond int64) while its smaller
   calls fit keeps running those natively, also inside the interpreted large call. */
typedef struct { uint32_t skip; uint8_t bails; } NatGate;   /* semantic failure (vm->failure) / environmental (vm->env) */
enum { F_DIV0=1, F_OOB, F_PARSE, F_RANGE, F_EMPTY, F_BOUND, F_DENY, F_IO, F_PENDING, F_BUDGET };
/* Budgets (BUDGETS.md). Steps are counted at every function entry and every backward jump; the clock
   is read only when a time budget is active and the global step count is a multiple of CLOCK_EVERY,
   so the clock readings (and their recording in a trace) happen at deterministic points. */
enum { MAX_BUDGETS = 256, CLOCK_EVERY = 1024, B_STEPS = 1, B_CELLS = 2, B_MS = 4 };
typedef struct { unsigned mask; uint64_t step_end; int64_t cell_end; uint64_t t0, ms; } Budget;
/* Optional plans for exact, validated bytecode loop shapes. No bytecode or ABI changes. */
typedef enum { LEAF_NONE, LEAF_INT, LEAF_ADD } LeafKind;
typedef enum { LOOP_SCATTER, LOOP_SUM, LOOP_FILL } LoopKind;
typedef struct FastLoop {
    struct FastLoop *next;
    const unsigned char *top, *end;
    LoopKind kind;
    uint32_t cond, index, limit, item, seq, one, fn, acc, old, value, element;
    int64_t literal;
} FastLoop;
typedef struct {
    uint32_t nparams, nregs;
    const unsigned char *code, *end;
    FastLoop *loops;
    LeafKind leaf;
    int64_t literal;
} Func;
/* Register frames: one block of Vals per interpreted call, taken from a stack of chunks the VM owns
   (calls nest strictly, so a frame is always the top of the current chunk). This replaces a calloc and
   a free per call; the chunks are kept for reuse until the end of the run. */
typedef struct RegChunk { struct RegChunk *prev, *next; size_t cap, used; Val *v; } RegChunk;   /* v: right after it */
enum { REG_CHUNK = 16384 };
typedef struct {
    size_t nconst; Name *consts; Val *texts;
    size_t nfunc; Func *funcs;
    size_t nfail; uint32_t *fail_code; uint32_t *fail_name;
    AxHost host; int depth;
    uint32_t failure; AxRunStatus env;
    bool screen_open; int screen_depth; size_t scr_w, scr_h;   /* dimensions of the open observation */
    uintptr_t stack_base;
    Budget bud[MAX_BUDGETS]; int nbud, ntime, budget_owner;
    uint64_t steps, step_cap, next_check;   /* step_cap: tightest active step budget */
    const AxNatFn **natfn; NatGate *natgate;   /* native realization per function (axiom_native.h) */
    AxNatCtx nat;
    bool fuse, fill;
    RegChunk *frames;
    char **jdesc;   /* dec(Json[T]): NUL-terminated copies of descriptor constants, made on first use */
    bool fail_set; uint32_t fail_fn; size_t fail_at;   /* where the pending semantic failure was raised */
} VM;
static Val *frame_alloc(VM *vm, size_t n) {
    MEM_ADD(frame_calls,1);
    RegChunk *c=vm->frames;
    if (!c || c->cap-c->used<n) {
        RegChunk *next = c ? c->next : NULL;
        if (next && next->cap>=n) c=next;                    /* reuse: an unused chunk above */
        else {
            size_t cap = n>REG_CHUNK ? n : REG_CHUNK;
            RegChunk *k=malloc(sizeof *k+cap*sizeof(Val));
            if (!k) return NULL;
            MEM_ADD(frame_chunks,1); MEM_ADD(frame_reserved_bytes,sizeof *k+cap*sizeof(Val));
            k->v=(Val*)(k+1); k->cap=cap; k->used=0; k->prev=c; k->next=next;
            if (next) next->prev=k;
            if (c) c->next=k;
            c=k;
        }
        vm->frames=c;
    }
    Val *p=c->v+c->used; c->used+=n;
    memset(p,0,n*sizeof(Val)); MEM_ADD(frame_zeroed_bytes,n*sizeof(Val));
    return p;
}
static void frame_free(VM *vm, size_t n) {
    RegChunk *c=vm->frames;
    c->used-=n;
    if (!c->used && c->prev) vm->frames=c->prev;
}
static void frames_drop(VM *vm) {
    RegChunk *c=vm->frames;
    while (c && c->prev) c=c->prev;
    while (c) { RegChunk *next=c->next; free(c); c=next; }
    vm->frames=NULL;
}

static Exit env(VM *vm, AxRunStatus s) { vm->env=s; return X_ENV; }
static Exit fail(VM *vm, uint32_t code) { vm->failure=code; return X_FAIL; }
static bool app_call(uint64_t code, const int64_t *a, size_t n, int64_t *out);   /* opcode APP, below */
static Exit out_of_budget(VM *vm, int owner) { vm->budget_owner=owner; return X_BUDGET; }
/* An allocation was refused: by a cells budget (the innermost one it would exceed), else host memory. */
static Exit oom(VM *vm) {
    if (cell_trip) {
        cell_trip=false;
        for (int i=vm->nbud-1;i>=0;i--)
            if ((vm->bud[i].mask&B_CELLS) && cell_want>vm->bud[i].cell_end)
                return out_of_budget(vm,i);
    }
    return env(vm, AX_RUN_MEMORY);
}
/* A size above an engine limit: !Budget if an active cells budget is smaller anyway, else the limit. */
static Exit too_big(VM *vm, uint64_t cells) { return cells_fit(cells) ? env(vm,AX_RUN_LIMIT) : oom(vm); }
static void budget_caps(VM *vm) {
    vm->step_cap=UINT64_MAX; cell_cap=INT64_MAX; vm->ntime=0;
    for (int i=0;i<vm->nbud;i++) {
        Budget *b=&vm->bud[i];
        if ((b->mask&B_STEPS) && b->step_end<vm->step_cap) vm->step_cap=b->step_end;
        if ((b->mask&B_CELLS) && b->cell_end<cell_cap) cell_cap=b->cell_end;
        if (b->mask&B_MS) vm->ntime++;
    }
    uint64_t next = vm->step_cap==UINT64_MAX ? UINT64_MAX : vm->step_cap+1;
    if (vm->ntime) { uint64_t c=(vm->steps/CLOCK_EVERY+1)*CLOCK_EVERY; if (c<next) next=c; }
    vm->next_check=next;
}
/* Slow path of a step: some budget may have run out. Innermost exhausted budget first. */
static Exit tick(VM *vm) {
    bool have_clock=false; uint64_t now=0;
    if (vm->ntime && vm->steps%CLOCK_EVERY==0) {
        have_clock = vm->host.clock_ms && vm->host.clock_ms(vm->host.context,&now);
        if (!have_clock) return env(vm,AX_RUN_HOST);    /* the clock worked at budget entry, then failed */
    }
    for (int i=vm->nbud-1;i>=0;i--) {
        Budget *b=&vm->bud[i];
        if ((b->mask&B_STEPS) && vm->steps>b->step_end) return out_of_budget(vm,i);
        if ((b->mask&B_MS) && have_clock && now>=b->t0 && now-b->t0>b->ms) return out_of_budget(vm,i);
    }
    budget_caps(vm);
    return X_OK;
}
#define STEP(vm) ((++(vm)->steps >= (vm)->next_check) ? tick(vm) : X_OK)
static Exit bad_type(VM *vm) { return env(vm, AX_RUN_TYPE); }

/* ---------------------------------------------------------------- sequences */
/* Range endpoints are int64 and the validated index is below the logical length.
   Compute in unsigned arithmetic, then convert without signed overflow or implementation-defined casts. */
static int64_t range_at(const SeqObj *s, size_t i) {
    uint64_t u=(uint64_t)s->lo+(uint64_t)i*(uint64_t)s->step;
    return u<=INT64_MAX ? (int64_t)u : -1-(int64_t)(UINT64_MAX-u);
}
static Val seq_get(const SeqObj *s, size_t i) {
    switch (s->storage) {
    case SEQ_U8: return mk_int(((const unsigned char*)s->packed)[i]);
    case SEQ_I64: return mk_int(((const int64_t*)s->packed)[i]);
    case SEQ_RANGE: return mk_int(range_at(s,i));
    case SEQ_BIT: return mk_int((((const unsigned char*)s->packed)[i>>3]>>(i&7))&1);
    default: return s->items[i];
    }
}
static size_t seq_width(SeqStorage storage) {
    return storage==SEQ_U8 ? 1 : storage==SEQ_I64 ? sizeof(int64_t) : sizeof(Val);
}
/* Bytes of physical storage for cap slots (0 if it would overflow). Bit slots: 8 per byte. */
static size_t seq_bytes(SeqStorage storage, size_t cap) {
    if (storage==SEQ_BIT) return cap/8+1;
    return cap>SIZE_MAX/seq_width(storage) ? 0 : cap*seq_width(storage);
}
static void bit_put(unsigned char *p, size_t i, bool v) {
    if (v) p[i>>3]=(unsigned char)(p[i>>3]|(1u<<(i&7)));
    else p[i>>3]=(unsigned char)(p[i>>3]&~(1u<<(i&7)));
}
/* Set bits [a, b) to v. */
static void bit_fill(unsigned char *p, size_t a, size_t b, bool v) {
    for (;a<b && (a&7);a++) bit_put(p,a,v);
    if (b-a>=8) { memset(p+a/8,v?0xFF:0,(b-a)/8); a+=(b-a)/8*8; }
    for (;a<b;a++) bit_put(p,a,v);
}
static unsigned popc64(uint64_t w) {
#if defined(__GNUC__) || defined(__clang__)
    return (unsigned)__builtin_popcountll(w);
#else
    w=w-((w>>1)&UINT64_C(0x5555555555555555));
    w=(w&UINT64_C(0x3333333333333333))+((w>>2)&UINT64_C(0x3333333333333333));
    return (unsigned)((((w+(w>>4))&UINT64_C(0x0F0F0F0F0F0F0F0F))*UINT64_C(0x0101010101010101))>>56);
#endif
}
/* Number of 1 bits in [a, b). Bits at or past the length may be stale and are never counted. */
static uint64_t bit_count(const unsigned char *p, size_t a, size_t b) {
    uint64_t c=0;
    for (;a<b && (a&7);a++) c+=(p[a>>3]>>(a&7))&1;
    for (;b-a>=64;a+=64) { uint64_t w; memcpy(&w,p+a/8,8); c+=popc64(w); }
    for (;b-a>=8;a+=8) c+=popc64(p[a/8]);
    for (;a<b;a++) c+=(p[a>>3]>>(a&7))&1;
    return c;
}
static void *seq_alloc_bytes(size_t bytes, bool zero) {
    void *p=zero ? calloc(bytes,1) : malloc(bytes);
    if (p) { MEM_ADD(backing_allocations,1); MEM_ADD(backing_requested_bytes,bytes); MEM_RESIZE(0,bytes); }
    return p;
}
static void seq_free_bytes(void *p, size_t bytes) {
    (void)bytes;
    if (p) { MEM_RESIZE(bytes,0); free(p); }
}
static void *seq_realloc_bytes(void *old, size_t old_bytes, size_t bytes) {
    (void)old_bytes;
    void *p=realloc(old,bytes);
    if (p) { MEM_ADD(backing_reallocations,1); MEM_ADD(backing_requested_bytes,bytes); MEM_RESIZE(old_bytes,bytes); }
    return p;
}
static SeqObj *seq_new_kind(size_t cap, SeqStorage storage) {
    SeqObj *s=new_obj(sizeof(SeqObj),K_SEQ);
    if (!s) return NULL;
    if (!charge(&s->h,cap?cap:1)) { drop_new(s); return NULL; }
    s->cap=cap?cap:1; s->storage=storage;
    if (storage==SEQ_RANGE) return s;
    size_t bytes=seq_bytes(storage,s->cap);
    void *mem=bytes?seq_alloc_bytes(bytes,true):NULL;
    if (!mem) { drop_new(s); return NULL; }
    if (storage==SEQ_VAL) s->items=mem; else s->packed=mem;
    return s;
}
static SeqObj *seq_new(size_t cap) { return seq_new_kind(cap,SEQ_VAL); }
static bool byte_value(Val v) { return v.k==K_INT && v.u.i>=0 && v.u.i<=255; }
static SeqStorage seq_copy_kind(const SeqObj *s) {
    return s->storage==SEQ_RANGE ? SEQ_I64 : s->storage;
}
/* A concatenation owns a fresh backing store. Preserve packed scalar storage without
   borrowing either input; logical capacity and cell charges are those of the old CAT. */
static SeqStorage seq_concat_kind(const SeqObj *a, const SeqObj *b) {
    if (!compact_sequences || a->storage==SEQ_VAL || b->storage==SEQ_VAL) return SEQ_VAL;
    if (a->storage==SEQ_I64 || a->storage==SEQ_RANGE ||
        b->storage==SEQ_I64 || b->storage==SEQ_RANGE) return SEQ_I64;
    if (a->storage==SEQ_U8 || b->storage==SEQ_U8) return SEQ_U8;
    return SEQ_BIT;
}
static void seq_concat_part(SeqObj *out, const SeqObj *in) {
    if (out->storage==in->storage && (out->storage==SEQ_U8 || out->storage==SEQ_I64)) {
        size_t width=seq_width(out->storage);
        memcpy((unsigned char*)out->packed+out->n*width,in->packed,in->n*width);
        out->n+=in->n;
        return;
    }
    for (size_t i=0;i<in->n;i++) {
        Val v=seq_get(in,i); size_t j=out->n++;
        if (out->storage==SEQ_VAL) out->items[j]=retain(v);
        else if (out->storage==SEQ_I64) ((int64_t*)out->packed)[j]=v.u.i;
        else if (out->storage==SEQ_U8) ((unsigned char*)out->packed)[j]=(unsigned char)v.u.i;
        else bit_put(out->packed,j,v.u.i!=0);
    }
}
/* Promotion never changes logical capacity or cells. It is monotone: bit -> byte -> int64 -> Val;
   a virtual range materializes only when written. Allocation failure leaves the old value intact. */
static bool seq_prepare(SeqObj *s, Val v) {
    if (s->storage==SEQ_VAL || (s->storage==SEQ_U8 && byte_value(v)) ||
        (s->storage==SEQ_BIT && v.k==K_INT && (v.u.i==0 || v.u.i==1)) ||
        (s->storage==SEQ_I64 && v.k==K_INT)) return true;
    SeqStorage kind=v.k!=K_INT ? SEQ_VAL : s->storage==SEQ_BIT && byte_value(v) ? SEQ_U8 : SEQ_I64;
    size_t bytes=seq_bytes(kind,s->cap);
    void *mem=bytes?seq_alloc_bytes(bytes,false):NULL;
    if (!mem) return false;
    for (size_t i=0;i<s->n;i++) {
        Val x=seq_get(s,i);
        if (kind==SEQ_VAL) ((Val*)mem)[i]=x;
        else if (kind==SEQ_U8) ((unsigned char*)mem)[i]=(unsigned char)x.u.i;
        else ((int64_t*)mem)[i]=x.u.i;
    }
    seq_free_bytes(s->packed,s->storage==SEQ_RANGE ? 0 : seq_bytes(s->storage,s->cap)); s->packed=NULL;
    if (kind==SEQ_VAL) s->items=mem; else s->packed=mem;
    s->storage=kind; return true;
}
/* Caller transfers ownership only on success. */
static bool seq_push(SeqObj *s, Val v) {
    if (!seq_prepare(s,v)) return false;
    if (s->n==s->cap) {
        if (s->cap>SIZE_MAX/2) return false;
        size_t cap=s->cap*2, bytes=seq_bytes(s->storage,cap);
        if (!bytes || !cells_fit(s->cap)) return false;
        void *bigger=seq_realloc_bytes(s->storage==SEQ_VAL?(void*)s->items:s->packed,seq_bytes(s->storage,s->cap),bytes);
        if (!bigger) return false;
        charge(&s->h,s->cap);
        if (s->storage==SEQ_VAL) s->items=bigger; else s->packed=bigger;
        s->cap=cap;
    }
    size_t i=s->n++;
    if (s->storage==SEQ_BIT) bit_put(s->packed,i,v.u.i!=0);
    else if (s->storage==SEQ_U8) ((unsigned char*)s->packed)[i]=(unsigned char)v.u.i;
    else if (s->storage==SEQ_I64) ((int64_t*)s->packed)[i]=v.u.i;
    else s->items[i]=v;
    return true;
}
static bool seq_push_copy(SeqObj *s, Val v) {
    v=retain(v);
    if (seq_push(s,v)) return true;
    release(v); return false;
}
static bool seq_replace(SeqObj *s, size_t i, Val v) {
    if (!seq_prepare(s,v)) return false;
    if (s->storage==SEQ_BIT) bit_put(s->packed,i,v.u.i!=0);
    else if (s->storage==SEQ_U8) ((unsigned char*)s->packed)[i]=(unsigned char)v.u.i;
    else if (s->storage==SEQ_I64) ((int64_t*)s->packed)[i]=v.u.i;
    else { release(s->items[i]); s->items[i]=v; }
    return true;
}
static Val seq_val(SeqObj *s) { Val v=unit(); v.k=K_SEQ; v.u.o=&s->h; return v; }
static SeqObj *as_seq(Val v) { return v.k==K_SEQ ? (SeqObj*)v.u.o : NULL; }

/* UTF-8 text <-> Seq[Ch] */
static SeqObj *text_from_utf8(const unsigned char *p, size_t n) {
    SeqObj *s=seq_new(n);
    if (!s) return NULL;
    size_t i=0;
    while (i<n) {
        uint32_t b=p[i++], c, count=0;
        if (b<0x80) c=b; else if (b<0xe0) { c=b&31; count=1; } else if (b<0xf0) { c=b&15; count=2; } else { c=b&7; count=3; }
        while (count--) c=(c<<6)|(p[i++]&63u);
        s->items[s->n++]=mk_ch(c);
    }
    return s;
}
static bool utf8_ok(const unsigned char *p, size_t n) {
    size_t i=0;
    while (i<n) {
        unsigned b=p[i++]; if (b<128) continue;
        unsigned count, value, minimum;
        if (b>=0xc2&&b<=0xdf) {count=1;value=b&31;minimum=0x80;}
        else if (b>=0xe0&&b<=0xef) {count=2;value=b&15;minimum=0x800;}
        else if (b>=0xf0&&b<=0xf4) {count=3;value=b&7;minimum=0x10000;}
        else return false;
        if (count>n-i) return false;
        for (unsigned j=0;j<count;j++) { b=p[i++]; if ((b&0xc0)!=0x80) return false; value=(value<<6)|(b&63); }
        if (value<minimum||value>0x10ffff||(value>=0xd800&&value<=0xdfff)) return false;
    }
    return true;
}
/* Encode a Seq[Ch] as UTF-8 (malloc'ed). Returns false on memory or non-text content (*typeerr). */
static bool text_to_utf8(Val v, unsigned char **out, size_t *len, bool *typeerr) {
    SeqObj *s=as_seq(v); *typeerr=false;
    if (!s) { *typeerr=true; return false; }
    unsigned char *b=malloc(s->n*4+1); size_t k=0;
    if (!b) return false;
    for (size_t i=0;i<s->n;i++) {
        if (seq_get(s,i).k!=K_CH) { free(b); *typeerr=true; return false; }
        uint32_t c=seq_get(s,i).u.ch;
        if (c<0x80) b[k++]=(unsigned char)c;
        else if (c<0x800) { b[k++]=(unsigned char)(0xc0|(c>>6)); b[k++]=(unsigned char)(0x80|(c&63)); }
        else if (c<0x10000) { b[k++]=(unsigned char)(0xe0|(c>>12)); b[k++]=(unsigned char)(0x80|((c>>6)&63)); b[k++]=(unsigned char)(0x80|(c&63)); }
        else { b[k++]=(unsigned char)(0xf0|(c>>18)); b[k++]=(unsigned char)(0x80|((c>>12)&63)); b[k++]=(unsigned char)(0x80|((c>>6)&63)); b[k++]=(unsigned char)(0x80|(c&63)); }
    }
    *out=b; *len=k; return true;
}
/* What >Out and >File write: Text as UTF-8, or Bytes (Seq[U8]) as the raw bytes themselves. */
static bool out_bytes(Val v, unsigned char **out, size_t *len, bool *typeerr) {
    SeqObj *s=as_seq(v); *typeerr=false;
    if (!s) { *typeerr=true; return false; }
    if (s->n==0 || seq_get(s,0).k==K_CH) return text_to_utf8(v,out,len,typeerr);
    unsigned char *b=malloc(s->n+1);
    if (!b) return false;
    for (size_t i=0;i<s->n;i++) {
        Val x=seq_get(s,i);
        if (x.k!=K_INT || x.u.i<0 || x.u.i>255) { free(b); *typeerr=true; return false; }
        b[i]=(unsigned char)x.u.i;
    }
    *out=b; *len=s->n; return true;
}
static Val text_val(const char *ascii, size_t n, bool *ok) {
    SeqObj *s=text_from_utf8((const unsigned char*)ascii,n);
    *ok = s!=NULL; return s ? seq_val(s) : unit();
}

/* ---------------------------------------------------------------- numbers */
static bool is_num(Val v) { return v.k==K_INT||v.k==K_BIG||v.k==K_RAT; }
static bool is_intv(Val v) { return v.k==K_INT||v.k==K_BIG; }
static bool big_of(Val v, AxBig *r) { return v.k==K_INT ? axb_from_i64(r,v.u.i) : axb_copy(r,&((BigObj*)v.u.o)->v); }
/* Integer result from a big value (consumed). */
static bool int_result(AxBig *b, Val *out) {
    int64_t i;
    if (axb_to_i64(b,&i)) { axb_free(b); *out=mk_int(i); return true; }
    BigObj *o=new_obj(sizeof(BigObj),K_BIG);
    if (o && !charge(&o->h,b->n)) { drop_new(o); o=NULL; }
    if (!o) { axb_free(b); return false; }
    o->v=*b; out->k=K_BIG; out->u.o=&o->h; return true;
}
static bool rat_of(Val v, AxBig *num, AxBig *den) {
    if (v.k==K_RAT) {
        RatObj *r=(RatObj*)v.u.o;
        if (!axb_copy(num,&r->num)) return false;
        if (!axb_copy(den,&r->den)) { axb_free(num); return false; }
        return true;
    }
    if (!big_of(v,num)) return false;
    if (!axb_from_i64(den,1)) { axb_free(num); return false; }
    return true;
}
/* A short-lived read-only view. Never free or transfer its borrowed limbs. */
typedef struct {
    AxBig small, one;
    uint32_t limbs[2], unit;
    const AxBig *num,*den;
} NumView;
static void num_view(Val v, NumView *w) {
    if (v.k==K_RAT) {
        RatObj *r=(RatObj*)v.u.o;
        w->num=&r->num; w->den=&r->den; return;
    }
    w->unit=1; w->one=(AxBig){1,&w->unit,false}; w->den=&w->one;
    if (v.k==K_BIG) { w->num=&((BigObj*)v.u.o)->v; return; }
    uint64_t m=v.u.i<0 ? (uint64_t)0-(uint64_t)v.u.i : (uint64_t)v.u.i;
    w->limbs[0]=(uint32_t)m; w->limbs[1]=(uint32_t)(m>>32);
    w->small=(AxBig){w->limbs[1] ? 2u : (m ? 1u : 0u),w->limbs,v.u.i<0};
    w->num=&w->small;
}
/* Inputs are owned, normalized and have a positive denominator. */
static bool rat_normalized(AxBig *num, AxBig *den, Val *out) {
    if (den->n==1 && den->d[0]==1) {
        axb_free(den); return int_result(num,out);
    }
    RatObj *o=new_obj(sizeof(RatObj),K_RAT);
    if (o && !charge(&o->h,num->n+den->n)) { drop_new(o); o=NULL; }
    if (!o) { axb_free(num); axb_free(den); return false; }
    o->num=*num; o->den=*den; out->k=K_RAT; out->u.o=&o->h; return true;
}
/* Normalized rational result (num, den consumed; den != 0). */
static bool rat_result(AxBig *num, AxBig *den, Val *out) {
    AxBig g, q1, r1, q2, r2;
    if (den->neg) { den->neg=false; num->neg = num->n ? !num->neg : false; }
    if (!num->n) {
        axb_free(num); axb_free(den); *out=mk_int(0); return true;
    }
    if (den->n==1 && den->d[0]==1) return rat_normalized(num,den,out);
    if (!axb_gcd(&g,num,den)) { axb_free(num); axb_free(den); return false; }
    /* Already coprime: transfer the original buffers without dividing by one. */
    if (g.n==1 && g.d[0]==1) {
        axb_free(&g); return rat_normalized(num,den,out);
    }
    bool ok = axb_divmod_trunc(&q1,&r1,num,&g);
    if (ok && !axb_divmod_trunc(&q2,&r2,den,&g)) { axb_free(&q1); axb_free(&r1); ok=false; }
    axb_free(&g); axb_free(num); axb_free(den);
    if (!ok) return false;
    axb_free(&r1); axb_free(&r2);
    return rat_normalized(&q1,&q2,out);
}
/* Cancel a common factor without copying the inputs when they are coprime.
   The returned views remain valid until the caller releases the owned outputs. */
static bool cancel_pair(const AxBig **a, const AxBig **b, AxBig *aa, AxBig *bb) {
    if (((*a)->n==1 && (*a)->d[0]==1) || ((*b)->n==1 && (*b)->d[0]==1)) return true;
    AxBig g={0}, ra={0}, rb={0};
    if (!axb_gcd(&g,*a,*b)) return false;
    if (g.n==1 && g.d[0]==1) { axb_free(&g); return true; }
    bool first=axb_divmod_trunc(aa,&ra,*a,&g);
    bool ok=first && axb_divmod_trunc(bb,&rb,*b,&g);
    axb_free(&g);
    if (!ok) {
        if (first) { axb_free(aa); axb_free(&ra); }
        return false;
    }
    axb_free(&ra); axb_free(&rb);
    *a=aa; *b=bb; return true;
}
/* Inputs are canonical fractions; cross cancellation makes the final products
   coprime. Select this path only for wider products to avoid extra small GCDs.
   The cutoff is provisional and must be benchmarked. */
static bool wide_ratio_product(const AxBig *an,const AxBig *ad,
                               const AxBig *bn,const AxBig *bd,Val *out) {
    if (!an->n || !bn->n) { *out=mk_int(0); return true; }
    AxBig a={0},b={0},c={0},d={0},n={0},den={0};
    if (!cancel_pair(&an,&bd,&a,&d)) return false;
    if (!cancel_pair(&bn,&ad,&b,&c)) {
        axb_free(&a); axb_free(&d); return false;
    }
    bool ok=axb_mul(&n,an,bn) && axb_mul(&den,ad,bd);
    axb_free(&a); axb_free(&b); axb_free(&c); axb_free(&d);
    if (!ok) { axb_free(&n); axb_free(&den); return false; }
    if (den.neg) { den.neg=false; n.neg=!n.neg; }
    return rat_normalized(&n,&den,out);
}
static bool wide_ratio(const AxBig *a,const AxBig *b,const AxBig *c,const AxBig *d) {
    return a->n>2 || b->n>2 || c->n>2 || d->n>2;
}
typedef enum { OP_ADD, OP_SUB, OP_MUL } ArOp;
static Exit arith(VM *vm, ArOp op, Val a, Val b, Val *out) {
    if (!is_num(a)||!is_num(b)) return bad_type(vm);
    if (a.k==K_INT && b.k==K_INT) {
        int64_t x=a.u.i, y=b.u.i;
        if (op==OP_ADD && !((y>0&&x>INT64_MAX-y)||(y<0&&x<INT64_MIN-y))) { *out=mk_int(x+y); return X_OK; }
        if (op==OP_SUB && !((y<0&&x>INT64_MAX+y)||(y>0&&x<INT64_MIN+y))) { *out=mk_int(x-y); return X_OK; }
        if (op==OP_MUL) {
            /* The inline range is an execution choice, not a numerical limit.
               Only promote when the mathematical product cannot fit int64. */
            int64_t product;
#if defined(__GNUC__) || defined(__clang__)
            if (!__builtin_mul_overflow(x,y,&product)) { *out=mk_int(product); return X_OK; }
#else
            /* Unsigned magnitudes avoid signed overflow, including INT64_MIN. */
            uint64_t ax=x<0 ? (uint64_t)0-(uint64_t)x : (uint64_t)x;
            uint64_t ay=y<0 ? (uint64_t)0-(uint64_t)y : (uint64_t)y;
            bool neg=(x<0)!=(y<0);
            uint64_t limit=(uint64_t)INT64_MAX+(neg ? 1u : 0u);
            if (!ay || ax<=limit/ay) {
                uint64_t mag=ax*ay;
                product=neg ? (mag==(uint64_t)INT64_MAX+1u ? INT64_MIN : -(int64_t)mag) : (int64_t)mag;
                *out=mk_int(product); return X_OK;
            }
#endif
        }
    }
    if (a.k!=K_RAT && b.k!=K_RAT) {
        NumView av,bv;
        num_view(a,&av); num_view(b,&bv);
        AxBig r;
        bool ok = op==OP_ADD ? axb_add(&r,av.num,bv.num) : op==OP_SUB ? axb_sub(&r,av.num,bv.num) : axb_mul(&r,av.num,bv.num);
        if (!ok || !int_result(&r,out)) return oom(vm);
        return X_OK;
    }
    /* Borrow immutable operands; inline values use stack-backed limb views.
       Only the output and necessary intermediates own allocated storage. */
    AxBig n={0},d={0},t1={0},t2={0};
    NumView av,bv;
    num_view(a,&av); num_view(b,&bv);
    const AxBig *an=av.num,*ad=av.den,*bn=bv.num,*bd=bv.den;
    bool ok;
    if (op==OP_MUL && wide_ratio(an,ad,bn,bd))
        return wide_ratio_product(an,ad,bn,bd,out) ? X_OK : oom(vm);
    if (op==OP_MUL) ok=axb_mul(&n,an,bn) && axb_mul(&d,ad,bd);
    else if (axb_cmp(ad,bd)==0) {
        /* Same denominator: one numerator operation, no cross products. */
        ok=(op==OP_ADD ? axb_add(&n,an,bn) : axb_sub(&n,an,bn)) && axb_copy(&d,ad);
    } else {
        ok=axb_mul(&t1,an,bd) && axb_mul(&t2,bn,ad) && axb_mul(&d,ad,bd);
        if (ok) ok=op==OP_ADD ? axb_add(&n,&t1,&t2) : axb_sub(&n,&t1,&t2);
        axb_free(&t1); axb_free(&t2);
    }
    if (!ok) { axb_free(&n); axb_free(&d); return oom(vm); }
    return rat_result(&n,&d,out) ? X_OK : oom(vm);
}
static Exit divide(VM *vm, Val a, Val b, Val *out) {      /* exact: Q */
    if (!is_num(a)||!is_num(b)) return bad_type(vm);
    if (b.k==K_INT && b.u.i==0) return fail(vm,F_DIV0);
    NumView av,bv;
    num_view(a,&av); num_view(b,&bv);
    if (wide_ratio(av.num,av.den,bv.num,bv.den))
        return wide_ratio_product(av.num,av.den,bv.den,bv.num,out) ? X_OK : oom(vm);
    AxBig n={0},d={0};
    bool ok=axb_mul(&n,av.num,bv.den) && axb_mul(&d,av.den,bv.num);
    if (!ok) { axb_free(&n); axb_free(&d); return oom(vm); }
    return rat_result(&n,&d,out) ? X_OK : oom(vm);
}
/* a*b mod m for a, b < m (m >= 1): 128-bit product where the compiler has it, else shift-and-add. */
static uint64_t mulmod_u64(uint64_t a, uint64_t b, uint64_t m) {
#if defined(__SIZEOF_INT128__)
    __extension__ typedef unsigned __int128 u128;
    return (uint64_t)(((u128)a * b) % m);
#else
    uint64_t r = 0;
    while (b) {
        if (b & 1) r = r >= m - a ? r - (m - a) : r + a;   /* (r + a) mod m without overflow */
        b >>= 1;
        a = a >= m - a ? a - (m - a) : a + a;
    }
    return r;
#endif
}
static Exit powmod(VM *vm, Val b, Val e, Val m, Val *out) {   /* b^e mod |m| in 0..|m|-1, never building b^e */
    if (!is_intv(b)||!is_intv(e)||!is_intv(m)) return bad_type(vm);
    bool eneg = e.k==K_INT ? e.u.i<0 : ((BigObj*)e.u.o)->v.neg;
    if (eneg) return bad_type(vm);                         /* the checker requires e : N */
    if (m.k==K_INT && m.u.i==0) return fail(vm,F_DIV0);
    if (b.k==K_INT && e.k==K_INT && m.k==K_INT) {
        uint64_t M = m.u.i<0 ? (uint64_t)0-(uint64_t)m.u.i : (uint64_t)m.u.i;
        uint64_t x = b.u.i<0 ? (uint64_t)0-(uint64_t)b.u.i : (uint64_t)b.u.i;
        x %= M; if (b.u.i<0 && x) x = M - x;               /* Euclidean: b mod M in 0..M-1 */
        uint64_t r = 1 % M, k = (uint64_t)e.u.i;
        for (; k; k >>= 1) { if (k & 1) r = mulmod_u64(r, x, M); x = mulmod_u64(x, x, M); }
        *out = mk_int((int64_t)r);                         /* r < M <= 2^63: a nonnegative int64 */
        return X_OK;
    }
    AxBig p,q,n,r; bool ok;
    if (!big_of(b,&p)) return oom(vm);
    if (!big_of(e,&q)) { axb_free(&p); return oom(vm); }
    if (!big_of(m,&n)) { axb_free(&p); axb_free(&q); return oom(vm); }
    ok = axb_powmod(&r,&p,&q,&n);
    axb_free(&p); axb_free(&q); axb_free(&n);
    if (!ok || !int_result(&r,out)) return oom(vm);
    return X_OK;
}
static Exit euclid(VM *vm, bool want_mod, Val a, Val b, Val *out) {   /* 0 <= r < |b| */
    if (!is_intv(a)||!is_intv(b)) return bad_type(vm);
    if (b.k==K_INT && b.u.i==0) return fail(vm,F_DIV0);
    if (a.k==K_INT && b.k==K_INT && !(a.u.i==INT64_MIN && b.u.i==-1)) {
        int64_t q=a.u.i/b.u.i, r=a.u.i%b.u.i;
        if (r<0) { if (b.u.i>0) { q-=1; r+=b.u.i; } else { q+=1; r-=b.u.i; } }
        *out=mk_int(want_mod ? r : q); return X_OK;
    }
    AxBig x,y,q,r,one,t;
    if (!big_of(a,&x)) return oom(vm);
    if (!big_of(b,&y)) { axb_free(&x); return oom(vm); }
    bool ok=axb_divmod_trunc(&q,&r,&x,&y);
    if (ok && r.neg) {
        ok=axb_from_i64(&one,1);
        if (ok) {
            if (!y.neg) { ok=axb_sub(&t,&q,&one); axb_free(&q); q=t; if (ok) { ok=axb_add(&t,&r,&y); axb_free(&r); r=t; } }
            else        { ok=axb_add(&t,&q,&one); axb_free(&q); q=t; if (ok) { ok=axb_sub(&t,&r,&y); axb_free(&r); r=t; } }
            axb_free(&one);
        }
    }
    axb_free(&x); axb_free(&y);
    if (!ok) { axb_free(&q); axb_free(&r); return oom(vm); }
    if (want_mod) { axb_free(&q); ok=int_result(&r,out); } else { axb_free(&r); ok=int_result(&q,out); }
    return ok ? X_OK : oom(vm);
}
static int num_cmp(Val a, Val b, bool *ok) {
    *ok=true;
    if (a.k==K_INT && b.k==K_INT) return (a.u.i>b.u.i)-(a.u.i<b.u.i);
    NumView av,bv;
    num_view(a,&av); num_view(b,&bv);
    if (axb_cmp(av.den,bv.den)==0) return axb_cmp(av.num,bv.num);
    AxBig l={0},r={0};
    *ok=axb_mul(&l,av.num,bv.den) && axb_mul(&r,bv.num,av.den);
    int c=*ok ? axb_cmp(&l,&r) : 0;
    axb_free(&l); axb_free(&r);
    return c;
}
/* Structural equality; *err set on memory failure. */
static bool equal(Val a, Val b, bool *err) {
    if (is_num(a) && is_num(b)) {
        if (a.k!=b.k) return false;           /* normalized: different kinds are different values */
        if (a.k==K_INT) return a.u.i==b.u.i;
        bool ok; int c=num_cmp(a,b,&ok); if (!ok) *err=true; return ok && c==0;
    }
    if (a.k!=b.k) return false;
    switch (a.k) {
    case K_UNIT: return true;
    case K_BOOL: return a.u.b==b.u.b;
    case K_CH: return a.u.ch==b.u.ch;
    case K_DEV: return a.u.dev==b.u.dev;
    case K_SEQ: {
        SeqObj *x=(SeqObj*)a.u.o, *y=(SeqObj*)b.u.o;
        if (x->n!=y->n) return false;
        for (size_t i=0;i<x->n;i++) if (!equal(seq_get(x,i),seq_get(y,i),err)) return false;
        return true;
    }
    case K_REC: {
        RecObj *x=(RecObj*)a.u.o, *y=(RecObj*)b.u.o;
        if (x->n!=y->n) return false;
        for (size_t i=0;i<x->n;i++) {
            size_t j=0;
            while (j<y->n && !(y->names[j].n==x->names[i].n && !memcmp(y->names[j].p,x->names[i].p,x->names[i].n))) j++;
            if (j==y->n || !equal(x->vals[i],y->vals[j],err)) return false;
        }
        return true;
    }
    default: return false;
    }
}
/* Total order for numbers, characters, Booleans and sequences (lexicographic). */
static int order(Val a, Val b, bool *ok) {
    if (is_num(a) && is_num(b)) return num_cmp(a,b,ok);
    *ok=true;
    if (a.k!=b.k) { *ok=false; return 0; }
    if (a.k==K_CH) return (a.u.ch>b.u.ch)-(a.u.ch<b.u.ch);
    if (a.k==K_BOOL) return (int)a.u.b-(int)b.u.b;
    if (a.k==K_SEQ) {
        SeqObj *x=(SeqObj*)a.u.o, *y=(SeqObj*)b.u.o;
        for (size_t i=0;i<x->n && i<y->n;i++) { int c=order(seq_get(x,i),seq_get(y,i),ok); if (!*ok||c) return c; }
        return (x->n>y->n)-(x->n<y->n);
    }
    *ok=false; return 0;
}
static bool small_index(Val v, size_t limit, size_t *out) {   /* 0 <= v < limit */
    if (v.k!=K_INT || v.u.i<0 || (uint64_t)v.u.i>=limit) return false;
    *out=(size_t)v.u.i; return true;
}

/* ---------------------------------------------------------------- representations */
enum { R_DEC=1, R_HEX2, R_UTF8, R_BOOLTEXT };
static Exit encode(VM *vm, unsigned rep, Val v, Val *out) {
    bool ok=true;
    if (rep==R_BOOLTEXT) { if (v.k!=K_BOOL) return bad_type(vm); *out=v.u.b?text_val("true",4,&ok):text_val("false",5,&ok); return ok?X_OK:oom(vm); }
    if (rep==R_HEX2) {
        if (v.k!=K_INT) return bad_type(vm);
        if (v.u.i<0||v.u.i>255) return fail(vm,F_RANGE);
        const char *hex="0123456789ABCDEF"; char b[2]={hex[v.u.i>>4],hex[v.u.i&15]};
        *out=text_val(b,2,&ok); return ok?X_OK:oom(vm);
    }
    if (rep==R_UTF8) {
        unsigned char *bytes; size_t n; bool typeerr;
        if (!text_to_utf8(v,&bytes,&n,&typeerr)) return typeerr?bad_type(vm):oom(vm);
        SeqObj *s=seq_new(n);
        if (!s) { free(bytes); return oom(vm); }
        for (size_t i=0;i<n;i++) s->items[s->n++]=mk_int(bytes[i]);
        free(bytes); *out=seq_val(s); return X_OK;
    }
    if (rep==R_DEC) {
        if (!is_num(v)) return bad_type(vm);
        AxBig num, den; char *a=NULL,*b=NULL; size_t an=0,bn=0;
        if (!rat_of(v,&num,&den)) return oom(vm);
        ok = axb_to_decimal(&num,&a,&an);
        bool frac = v.k==K_RAT;
        if (ok && frac) ok=axb_to_decimal(&den,&b,&bn);
        axb_free(&num); axb_free(&den);
        if (!ok) { free(a); return oom(vm); }
        char *joined=malloc(an+bn+2); size_t k=0;
        if (!joined) { free(a); free(b); return oom(vm); }
        memcpy(joined,a,an); k=an;
        if (frac) { joined[k++]='/'; memcpy(joined+k,b,bn); k+=bn; }       /* default: exact "n/d" */
        free(a); free(b);
        *out=text_val(joined,k,&ok); free(joined); return ok?X_OK:oom(vm);
    }
    return bad_type(vm);
}
static Exit decode(VM *vm, unsigned rep, Val v, Val *out) {
    SeqObj *s=as_seq(v);
    if (!s) return bad_type(vm);
    if (rep==R_UTF8) {
        unsigned char *b=malloc(s->n?s->n:1);
        if (!b) return oom(vm);
        for (size_t i=0;i<s->n;i++) {
            if (seq_get(s,i).k!=K_INT) { free(b); return bad_type(vm); }
            if (seq_get(s,i).u.i<0||seq_get(s,i).u.i>255) { free(b); return fail(vm,F_PARSE); }
            b[i]=(unsigned char)seq_get(s,i).u.i;
        }
        if (!utf8_ok(b,s->n)) { free(b); return fail(vm,F_PARSE); }
        SeqObj *t=text_from_utf8(b,s->n); free(b);
        if (!t) return oom(vm);
        *out=seq_val(t); return X_OK;
    }
    for (size_t i=0;i<s->n;i++) if (seq_get(s,i).k!=K_CH) return bad_type(vm);
    #define CH(i) (seq_get(s,(i)).u.ch)
    if (rep==R_BOOLTEXT) {
        if (s->n==4 && CH(0)=='t'&&CH(1)=='r'&&CH(2)=='u'&&CH(3)=='e') { *out=mk_bool(true); return X_OK; }
        if (s->n==5 && CH(0)=='f'&&CH(1)=='a'&&CH(2)=='l'&&CH(3)=='s'&&CH(4)=='e') { *out=mk_bool(false); return X_OK; }
        return fail(vm,F_PARSE);
    }
    if (rep==R_HEX2) {
        if (s->n!=2) return fail(vm,F_PARSE);
        int v2=0;
        for (int i=0;i<2;i++) {
            uint32_t c=CH(i); int d;
            if (c>='0'&&c<='9') d=(int)(c-'0'); else if (c>='a'&&c<='f') d=(int)(c-'a'+10); else if (c>='A'&&c<='F') d=(int)(c-'A'+10); else return fail(vm,F_PARSE);
            v2=v2*16+d;
        }
        *out=mk_int(v2); return X_OK;
    }
    if (rep==R_DEC) {
        size_t start = s->n && CH(0)=='-' ? 1 : 0;
        if (start==s->n) return fail(vm,F_PARSE);
        char *digits=malloc(s->n);
        if (!digits) return oom(vm);
        for (size_t i=0;i<s->n;i++) {
            if (i>=start && (CH(i)<'0'||CH(i)>'9')) { free(digits); return fail(vm,F_PARSE); }
            digits[i]=(char)CH(i);
        }
        AxBig b; bool ok=axb_from_decimal(&b,digits,s->n); free(digits);
        if (!ok || !int_result(&b,out)) return oom(vm);
        return X_OK;
    }
    #undef CH
    return bad_type(vm);
}

/* ---------------------------------------------------------------- JSON
   The compiler passes the value's static shape as a descriptor, because an empty Text and an empty
   list look the same at run time:  n integer | q rational | b Boolean | c character | t Text |
   a unknown (only for elements of an empty list) | [X] list of X | {name:X,name:X} record. */
typedef struct { unsigned char *p; size_t n, cap; bool ok; } Buf;
static void put(Buf *b, const void *s, size_t n) {
    if (!b->ok) return;
    if (b->n+n > b->cap) {
        size_t cap=b->cap?b->cap:256; while (cap<b->n+n) cap*=2;
        unsigned char *m=realloc(b->p,cap); if (!m) { b->ok=false; return; }
        b->p=m; b->cap=cap;
    }
    memcpy(b->p+b->n,s,n); b->n+=n;
}
static void puts_(Buf *b, const char *s) { put(b,s,strlen(s)); }
static void indent(Buf *b, int d) { put(b,"\n",1); for (int i=0;i<d;i++) put(b,"  ",2); }
static void json_char(Buf *b, uint32_t c) {
    char tmp[8]; unsigned char u[4]; size_t k=0;
    if (c=='"') puts_(b,"\\\""); else if (c=='\\') puts_(b,"\\\\");
    else if (c=='\n') puts_(b,"\\n"); else if (c=='\r') puts_(b,"\\r"); else if (c=='\t') puts_(b,"\\t");
    else if (c<0x20) { snprintf(tmp,sizeof tmp,"\\u%04x",(unsigned)c); puts_(b,tmp); }
    else {
        if (c<0x80) u[k++]=(unsigned char)c;
        else if (c<0x800) { u[k++]=(unsigned char)(0xc0|(c>>6)); u[k++]=(unsigned char)(0x80|(c&63)); }
        else if (c<0x10000) { u[k++]=(unsigned char)(0xe0|(c>>12)); u[k++]=(unsigned char)(0x80|((c>>6)&63)); u[k++]=(unsigned char)(0x80|(c&63)); }
        else { u[k++]=(unsigned char)(0xf0|(c>>18)); u[k++]=(unsigned char)(0x80|((c>>12)&63)); u[k++]=(unsigned char)(0x80|((c>>6)&63)); u[k++]=(unsigned char)(0x80|(c&63)); }
        put(b,u,k);
    }
}
static const char *desc_skip(const char *d) {          /* end of one descriptor */
    int depth=0;
    do { if (*d=='['||*d=='{') depth++; else if (*d==']'||*d=='}') depth--; d++; } while (depth>0 && *d);
    return d;
}
static bool json_value(VM *vm, Buf *b, Val v, const char *d, int depth) {
    switch (*d) {
    case 'n': case 'q': {
        if (!is_num(v)) return false;
        Val t=unit(); if (encode(vm,R_DEC,v,&t)!=X_OK) return false;
        bool quote = v.k==K_RAT;                        /* exact non-integral rational: "n/d" string */
        if (quote) put(b,"\"",1);
        SeqObj *s=(SeqObj*)t.u.o; for (size_t i=0;i<s->n;i++) { char c=(char)seq_get(s,i).u.ch; put(b,&c,1); }
        if (quote) put(b,"\"",1);
        release(t); return true; }
    case 'b': if (v.k!=K_BOOL) return false; puts_(b, v.u.b ? "true" : "false"); return true;
    case 'c': if (v.k!=K_CH) return false; put(b,"\"",1); json_char(b,v.u.ch); put(b,"\"",1); return true;
    case 't': { SeqObj *s=as_seq(v); if (!s) return false;
        put(b,"\"",1); for (size_t i=0;i<s->n;i++) { if (seq_get(s,i).k!=K_CH) return false; json_char(b,seq_get(s,i).u.ch); } put(b,"\"",1); return true; }
    case '[': { SeqObj *s=as_seq(v); if (!s) return false;
        if (!s->n) { puts_(b,"[]"); return true; }
        put(b,"[",1);
        for (size_t i=0;i<s->n;i++) { if (i) put(b,",",1); indent(b,depth+1); if (!json_value(vm,b,seq_get(s,i),d+1,depth+1)) return false; }
        indent(b,depth); put(b,"]",1); return true; }
    case '{': { if (v.k!=K_REC) return false; RecObj *r=(RecObj*)v.u.o;
        const char *p=d+1; bool first=true; put(b,"{",1);
        while (*p && *p!='}') {
            const char *colon=strchr(p,':'); if (!colon) return false;
            size_t nl=(size_t)(colon-p); size_t i=0;
            while (i<r->n && !(r->names[i].n==nl && !memcmp(r->names[i].p,p,nl))) i++;
            if (i==r->n) return false;
            if (!first) put(b,",",1);
            first=false; indent(b,depth+1);
            put(b,"\"",1); for (size_t k=0;k<nl;k++) json_char(b,(unsigned char)p[k]); puts_(b,"\": ");
            if (!json_value(vm,b,r->vals[i],colon+1,depth+1)) return false;
            p=desc_skip(colon+1); if (*p==',') p++;
        }
        indent(b,depth); put(b,"}",1); return true; }
    case 'a': return false;
    default: return false;
    }
}

/* ---------------------------------------------------------------- JSON reading (dec(Json[T], t))
   The compiler passes the target domain as a descriptor (as for enc): i I | N N | u U8 | q Q | b B |
   c Ch (a one-character string) | t Text | [X] list | {name:X,...} record. Record fields that the
   domain does not name are skipped (an API answer has more fields than a program reads); a field the
   domain names must be present exactly once. A number is read exactly: for an integer domain it must
   have an integral value (2.0 and 2e3 are fine, 2.5 is not); Q also takes the "n/d" text that
   enc(Json, …) writes. null fits no domain, except J: any value, kept as its JSON text (the name Json
   inside T), for parts whose shape varies. Anything else is !Parse. RFC 8259 syntax, UTF-8 input. */
enum { JSON_DEPTH = 256, JSON_DIGITS = 100000 };
typedef struct { VM *vm; const unsigned char *p, *end; int depth; bool oom; } JRead;
static void jws(JRead *j) { while (j->p<j->end && (*j->p==' '||*j->p=='\t'||*j->p=='\n'||*j->p=='\r')) j->p++; }
static bool jlit(JRead *j, const char *w) {
    size_t n=strlen(w);
    if ((size_t)(j->end-j->p)<n || memcmp(j->p,w,n)) return false;
    j->p+=n; return true;
}
static int jhex4(JRead *j) {
    if (j->end-j->p<4) return -1;
    int v=0;
    for (int i=0;i<4;i++) { int c=*j->p++, d=c>='0'&&c<='9'?c-'0':c>='a'&&c<='f'?c-'a'+10:c>='A'&&c<='F'?c-'A'+10:-1; if (d<0) return -1; v=v*16+d; }
    return v;
}
/* A string (opening quote already at p) as UTF-8 into b (b may be NULL: skip). */
static bool jstr(JRead *j, Buf *b) {
    if (j->p>=j->end || *j->p!='"') return false;
    j->p++;
    while (j->p<j->end) {
        unsigned char c=*j->p;
        if (c=='"') { j->p++; return true; }
        if (c<0x20) return false;
        if (c!='\\') {
            const unsigned char *s=j->p;
            while (j->p<j->end && *j->p!='"' && *j->p!='\\' && *j->p>=0x20) j->p++;
            if (b) put(b,s,(size_t)(j->p-s));
            continue;
        }
        j->p++; if (j->p>=j->end) return false;
        c=*j->p++; uint32_t u; unsigned char e;
        switch (c) {
        case '"': case '\\': case '/': e=c; if (b) put(b,&e,1); continue;
        case 'b': e='\b'; if (b) put(b,&e,1); continue;
        case 'f': e='\f'; if (b) put(b,&e,1); continue;
        case 'n': e='\n'; if (b) put(b,&e,1); continue;
        case 'r': e='\r'; if (b) put(b,&e,1); continue;
        case 't': e='\t'; if (b) put(b,&e,1); continue;
        case 'u': {
            int h=jhex4(j); if (h<0) return false;
            u=(uint32_t)h;
            if (u>=0xdc00 && u<=0xdfff) return false;               /* lone low surrogate */
            if (u>=0xd800 && u<=0xdbff) {                            /* must pair with a low one */
                if (!jlit(j,"\\u")) return false;
                int l=jhex4(j); if (l<0xdc00 || l>0xdfff) return false;
                u=0x10000+((u-0xd800)<<10)+((uint32_t)l-0xdc00);
            }
            if (b) {
                unsigned char t[4]; size_t k=0;
                if (u<0x80) t[k++]=(unsigned char)u;
                else if (u<0x800) { t[k++]=(unsigned char)(0xc0|(u>>6)); t[k++]=(unsigned char)(0x80|(u&63)); }
                else if (u<0x10000) { t[k++]=(unsigned char)(0xe0|(u>>12)); t[k++]=(unsigned char)(0x80|((u>>6)&63)); t[k++]=(unsigned char)(0x80|(u&63)); }
                else { t[k++]=(unsigned char)(0xf0|(u>>18)); t[k++]=(unsigned char)(0x80|((u>>12)&63)); t[k++]=(unsigned char)(0x80|((u>>6)&63)); t[k++]=(unsigned char)(0x80|(u&63)); }
                put(b,t,k);
            }
            continue; }
        default: return false;
        }
    }
    return false;
}
/* A number's parts: sign, all significant digits (integer then fraction) and the decimal exponent. */
typedef struct { bool neg; const unsigned char *ip, *fp; size_t in, fn; int64_t exp; } JNum;
static bool jnum(JRead *j, JNum *n) {
    memset(n,0,sizeof *n);
    if (j->p<j->end && *j->p=='-') { n->neg=true; j->p++; }
    if (j->p>=j->end || *j->p<'0' || *j->p>'9') return false;
    n->ip=j->p;
    if (*j->p=='0') j->p++; else while (j->p<j->end && *j->p>='0' && *j->p<='9') j->p++;
    n->in=(size_t)(j->p-n->ip);
    if (j->p<j->end && *j->p=='.') {
        j->p++; n->fp=j->p;
        while (j->p<j->end && *j->p>='0' && *j->p<='9') j->p++;
        n->fn=(size_t)(j->p-n->fp); if (!n->fn) return false;
    }
    if (j->p<j->end && (*j->p=='e'||*j->p=='E')) {
        j->p++; bool en=false;
        if (j->p<j->end && (*j->p=='+'||*j->p=='-')) en=*j->p++=='-';
        if (j->p>=j->end || *j->p<'0' || *j->p>'9') return false;
        int64_t e=0;
        while (j->p<j->end && *j->p>='0' && *j->p<='9') { if (e<1000000000) e=e*10+(*j->p-'0'); j->p++; }
        n->exp=en?-e:e;
    }
    return true;
}
/* The number as an exact value: integral (den 1) or a fraction num/10^k. Returns 0 parse, 1 ok, -1 memory. */
static int jnum_value(const JNum *n, bool integral, Val *out) {
    int64_t scale=n->exp-(int64_t)n->fn;                 /* value = digits * 10^scale */
    size_t nd=n->in+n->fn;
    char *d=malloc(nd+1); if (!d) return -1;
    memcpy(d,n->ip,n->in); if (n->fn) memcpy(d+n->in,n->fp,n->fn);
    size_t lead=0; while (lead<nd && d[lead]=='0') lead++;
    if (lead==nd) { free(d); *out=mk_int(0); return 1; }  /* zero, whatever the exponent */
    while (scale<0 && d[nd-1]=='0') { nd--; scale++; }    /* trailing zeros of a fraction */
    size_t sig=nd-lead;
    if (scale>JSON_DIGITS || -scale>JSON_DIGITS || sig+(size_t)(scale>0?scale:0)>JSON_DIGITS) { free(d); return 0; }
    if (scale<0 && integral) { free(d); return 0; }
    size_t total=sig+(size_t)(scale>0?scale:0);
    char *s=malloc(total+2); if (!s) { free(d); return -1; }
    size_t k=0; if (n->neg) s[k++]='-';
    memcpy(s+k,d+lead,sig); k+=sig;
    for (int64_t i=0;i<scale;i++) s[k++]='0';
    free(d);
    AxBig num; bool ok=axb_from_decimal(&num,s,k); free(s);
    if (!ok) return -1;
    if (scale>=0) return int_result(&num,out) ? 1 : -1;
    char *p=malloc((size_t)(-scale)+2); if (!p) { axb_free(&num); return -1; }
    p[0]='1'; for (int64_t i=0;i<-scale;i++) p[1+i]='0';
    AxBig den; ok=axb_from_decimal(&den,p,(size_t)(-scale)+1); free(p);
    if (!ok) { axb_free(&num); return -1; }
    return rat_result(&num,&den,out) ? 1 : -1;
}
static bool jskip(JRead *j) {
    jws(j); if (j->p>=j->end) return false;
    if (++j->depth>JSON_DEPTH) return false;
    bool ok=false; unsigned char c=*j->p;
    if (c=='"') ok=jstr(j,NULL);
    else if (c=='{'||c=='[') {
        unsigned char close = c=='{' ? '}' : ']'; j->p++; jws(j);
        if (j->p<j->end && *j->p==close) { j->p++; ok=true; }
        else for (;;) {
            if (c=='{') { jws(j); if (!jstr(j,NULL)) break; jws(j); if (j->p>=j->end || *j->p++!=':') break; }
            if (!jskip(j)) break;
            jws(j); if (j->p>=j->end) break;
            if (*j->p==',') { j->p++; continue; }
            if (*j->p==close) { j->p++; ok=true; }
            break;
        }
    }
    else if (c=='t') ok=jlit(j,"true"); else if (c=='f') ok=jlit(j,"false"); else if (c=='n') ok=jlit(j,"null");
    else { JNum n; ok=jnum(j,&n); }
    j->depth--; return ok;
}
/* 1 ok (*out owned), 0 not a JSON form of the domain, -1 memory or cells budget. */
static int jval(JRead *j, const char *d, Val *out) {
    jws(j); if (j->p>=j->end) return 0;
    if (++j->depth>JSON_DEPTH) return 0;
    int r=0; unsigned char c=*j->p;
    switch (*d) {
    case 'i': case 'N': case 'u': case 'q': {
        if (*d=='q' && c=='"') {                          /* "n/d", as enc(Json, …) writes a fraction */
            Buf b={NULL,0,0,true};
            if (!jstr(j,&b)) { free(b.p); break; }
            if (!b.ok) { free(b.p); r=-1; break; }
            size_t s=0, n=b.n; const unsigned char *p=b.p;
            if (s<n && p[s]=='-') s++;
            size_t slash=s; while (slash<n && p[slash]>='0' && p[slash]<='9') slash++;
            bool shape = slash>s && slash<n && p[slash]=='/' && slash+1<n;
            for (size_t i=slash+1;shape && i<n;i++) if (p[i]<'0'||p[i]>'9') shape=false;
            if (!shape || n>JSON_DIGITS) { free(b.p); break; }
            AxBig num, den;
            if (!axb_from_decimal(&num,(const char*)p,slash)) { free(b.p); r=-1; break; }
            if (!axb_from_decimal(&den,(const char*)p+slash+1,n-slash-1)) { axb_free(&num); free(b.p); r=-1; break; }
            free(b.p);
            if (axb_is_zero(&den)) { axb_free(&num); axb_free(&den); break; }
            r = rat_result(&num,&den,out) ? 1 : -1; break;
        }
        JNum n; if (!jnum(j,&n)) break;
        r=jnum_value(&n,*d!='q',out);
        if (r==1 && *d!='q' && *d!='i') {
            bool okv = out->k==K_INT ? out->u.i>=0 && (*d=='N' || out->u.i<=255) : (*d=='N' && !((BigObj*)out->u.o)->v.neg);
            if (!okv) { release(*out); *out=unit(); r=0; }
        }
        break; }
    case 'J': {                                           /* any value, kept as its JSON text */
        const unsigned char *s=j->p;
        if (!jskip(j)) break;
        SeqObj *t=text_from_utf8(s,(size_t)(j->p-s));
        if (!t) { r=-1; break; }
        *out=seq_val(t); r=1; break; }
    case 'b': if (jlit(j,"true")) { *out=mk_bool(true); r=1; } else if (jlit(j,"false")) { *out=mk_bool(false); r=1; } break;
    case 'c': case 't': {
        Buf b={NULL,0,0,true};
        if (!jstr(j,&b)) { free(b.p); break; }
        if (!b.ok) { free(b.p); r=-1; break; }
        SeqObj *t=text_from_utf8(b.p,b.n); free(b.p);       /* input was UTF-8 and escapes are valid */
        if (!t) { r=-1; break; }
        if (*d=='c') {
            if (t->n!=1) { release(seq_val(t)); break; }
            *out=retain(seq_get(t,0)); release(seq_val(t)); r=1; break;
        }
        *out=seq_val(t); r=1; break; }
    case '[': {
        if (c!='[') break;
        j->p++;
        SeqObj *s=seq_new(0); if (!s) { r=-1; break; }
        Val sv=seq_val(s); jws(j);
        if (j->p<j->end && *j->p==']') { j->p++; *out=sv; r=1; break; }
        for (;;) {
            Val v=unit(); int k=jval(j,d+1,&v);
            if (k!=1) { r=k; break; }
            if (s->n==s->cap) {
                size_t cap=s->cap?s->cap*2:8;
                if (cap>MAX_SEQ || !cells_fit(cap-s->cap)) { release(v); r=-1; break; }
                Val *m=seq_realloc_bytes(s->items,s->cap*sizeof(Val),cap*sizeof(Val)); if (!m) { release(v); r=-1; break; }
                live_cells+=(int64_t)(cap-s->cap); s->h.cells+=(uint32_t)(cap-s->cap); NOTE_PEAK();
                s->items=m; s->cap=cap;
            }
            s->items[s->n++]=v;
            jws(j); if (j->p>=j->end) break;
            if (*j->p==',') { j->p++; continue; }
            if (*j->p==']') { j->p++; r=1; }
            break;
        }
        if (r==1) *out=sv; else release(sv);
        break; }
    case '{': {
        if (c!='{') break;
        j->p++;
        size_t nf=0; for (const char *p=d+1; *p && *p!='}'; ) { const char *colon=strchr(p,':'); if (!colon) return 0; nf++; p=desc_skip(colon+1); if (*p==',') p++; }
        RecObj *rec=new_rec(nf); if (!rec) { r=-1; break; }
        const char **descs=malloc((nf?nf:1)*sizeof *descs); bool *seen=calloc(nf?nf:1,sizeof *seen);
        if (!descs || !seen) { free(descs); free(seen); release((Val){.k=K_REC,.u.o=&rec->h}); r=-1; break; }
        const char *p=d+1;
        for (size_t i=0;i<nf;i++) {                          /* names in the domain's (sorted) order */
            const char *colon=strchr(p,':');
            rec->names[i].p=(const unsigned char*)p; rec->names[i].n=(size_t)(colon-p);
            rec->vals[i]=unit(); descs[i]=colon+1;
            p=desc_skip(colon+1); if (*p==',') p++;
        }
        rec->n=nf;
        Val rv=unit(); rv.k=K_REC; rv.u.o=&rec->h;
        jws(j);
        bool done = j->p<j->end && *j->p=='}';
        if (done) j->p++;
        while (!done) {
            jws(j);
            Buf key={NULL,0,0,true};
            if (!jstr(j,&key)) { free(key.p); break; }
            if (!key.ok) { free(key.p); r=-1; break; }
            jws(j); if (j->p>=j->end || *j->p++!=':') { free(key.p); break; }
            size_t i=0; while (i<nf && !(rec->names[i].n==key.n && (!key.n || !memcmp(rec->names[i].p,key.p,key.n)))) i++;
            free(key.p);
            if (i<nf) {
                if (seen[i]) break;                            /* the same field twice */
                int k=jval(j,descs[i],&rec->vals[i]);
                if (k!=1) { r=k; break; }
                seen[i]=true;
            } else if (!jskip(j)) break;
            jws(j); if (j->p>=j->end) break;
            if (*j->p==',') { j->p++; continue; }
            if (*j->p=='}') { j->p++; done=true; }
            break;
        }
        if (done) { r=1; for (size_t i=0;i<nf;i++) if (!seen[i]) r=0; }
        free(descs); free(seen);
        if (r==1) *out=rv; else release(rv);
        break; }
    default: break;
    }
    j->depth--;
    return r;
}

static const char *json_desc_of(VM *vm, uint64_t c) {
    if (!vm->jdesc && !(vm->jdesc=calloc(vm->nconst?vm->nconst:1,sizeof *vm->jdesc))) return NULL;
    if (!vm->jdesc[c]) {
        Name dn=vm->consts[c]; char *s=malloc(dn.n+1); if (!s) return NULL;
        memcpy(s,dn.p,dn.n); s[dn.n]=0; vm->jdesc[c]=s;
    }
    return vm->jdesc[c];
}

/* ---------------------------------------------------------------- ordinary internet (@Net, docs/INTERNET.md)
   The engine checks every argument before the host sees it, so a host only ever gets a well-formed
   request: a token method, an http:// or https:// URL without spaces or control characters, header
   names that are HTTP tokens (not ones the host itself must control) and values without CR or LF. */
enum { NET_MAX_MS = 600000, NET_MAX_BYTES = 16*1024*1024, NET_MAX_HEADERS = 100 };
/* Handles of streams (dhmp_connect) start here; DHMP sessions number theirs from 1. */
#define NET_STREAM_BASE 0x40000000u
static bool http_token(const unsigned char *p, size_t n) {
    if (!n || n>256) return false;
    for (size_t i=0;i<n;i++) { unsigned char c=p[i];
        if (!((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||strchr("!#$%&'*+-.^_`|~",c))) return false; }
    return true;
}
static bool ascii_ieq(const unsigned char *p, size_t n, const char *w) {
    if (strlen(w)!=n) return false;
    for (size_t i=0;i<n;i++) { unsigned char c=p[i]; if (c>='A'&&c<='Z') c=(unsigned char)(c+32); if (c!=(unsigned char)w[i]) return false; }
    return true;
}
static bool rec_field(Val r, const char *name, Val *out) {
    if (r.k!=K_REC) return false;
    RecObj *o=(RecObj*)r.u.o; size_t n=strlen(name);
    for (size_t i=0;i<o->n;i++) if (o->names[i].n==n && !memcmp(o->names[i].p,name,n)) { *out=o->vals[i]; return true; }
    return false;
}
/* Text to a fresh NUL-terminated UTF-8 string; 0 ok, 1 type error, 2 memory. */
static int text_cstr(Val v, char **out, size_t *len) {
    unsigned char *b; size_t n; bool te;
    if (!text_to_utf8(v,&b,&n,&te)) return te ? 1 : 2;
    char *s=realloc(b,n+1); if (!s) { free(b); return 2; }
    s[n]=0; *out=s; if (len) *len=n; return 0;
}
static RecObj *name_value(const unsigned char *name, size_t nn, const unsigned char *value, size_t vn) {
    SeqObj *a=text_from_utf8(name,nn); if (!a) return NULL;
    SeqObj *b=text_from_utf8(value,vn); if (!b) { release(seq_val(a)); return NULL; }
    RecObj *r=new_rec(2); if (!r) { release(seq_val(a)); release(seq_val(b)); return NULL; }
    r->names[0]=(Name){(const unsigned char*)"name",4}; r->vals[0]=seq_val(a);
    r->names[1]=(Name){(const unsigned char*)"value",5}; r->vals[1]=seq_val(b); r->n=2;
    return r;
}
/* The response as {body, headers, status}: header names lower-cased, values without surrounding blanks. */
/* "Name: value\r\n" lines as Seq[{name, value}]: names lower-cased, values without surrounding blanks. */
static Exit head_seq(VM *vm, const unsigned char *head, size_t head_length, Val *out) {
    if (!utf8_ok(head,head_length)) return fail(vm,F_PARSE);
    SeqObj *hs=seq_new(0); if (!hs) return oom(vm);
    Val hv=seq_val(hs); const unsigned char *p=head, *end=head+head_length;
    while (p<end) {
        const unsigned char *nl=memchr(p,'\n',(size_t)(end-p)); const unsigned char *le = nl ? nl : end;
        const unsigned char *line_end = le>p && le[-1]=='\r' ? le-1 : le;
        if (line_end>p) {
            const unsigned char *colon=memchr(p,':',(size_t)(line_end-p));
            if (!colon || !http_token(p,(size_t)(colon-p))) { release(hv); return fail(vm,F_PARSE); }
            unsigned char lower[256]; size_t nn=(size_t)(colon-p);
            for (size_t i=0;i<nn;i++) lower[i]=(unsigned char)(p[i]>='A'&&p[i]<='Z' ? p[i]+32 : p[i]);
            const unsigned char *v=colon+1, *ve=line_end;
            while (v<ve && (*v==' '||*v=='\t')) v++;
            while (ve>v && (ve[-1]==' '||ve[-1]=='\t')) ve--;
            RecObj *r=name_value(lower,nn,v,(size_t)(ve-v));
            if (!r) { release(hv); return oom(vm); }
            Val rv=unit(); rv.k=K_REC; rv.u.o=&r->h;
            if (hs->n==hs->cap) {
                size_t cap=hs->cap*2;
                if (!cells_fit(cap-hs->cap)) { release(rv); release(hv); return oom(vm); }
                Val *m=seq_realloc_bytes(hs->items,hs->cap*sizeof(Val),cap*sizeof(Val)); if (!m) { release(rv); release(hv); return oom(vm); }
                live_cells+=(int64_t)(cap-hs->cap); hs->h.cells+=(uint32_t)(cap-hs->cap); NOTE_PEAK();
                hs->items=m; hs->cap=cap;
            }
            hs->items[hs->n++]=rv;
        }
        p = nl ? nl+1 : end;
    }
    *out=hv; return X_OK;
}
static Exit http_result(VM *vm, AxHttpResponse *rs, Val *out) {
    if (rs->status<100 || rs->status>999 || !utf8_ok(rs->body,rs->body_length)) return fail(vm,F_PARSE);
    Val hv; Exit hx=head_seq(vm,rs->head,rs->head_length,&hv); if (hx!=X_OK) return hx;
    SeqObj *body=text_from_utf8(rs->body,rs->body_length); if (!body) { release(hv); return oom(vm); }
    RecObj *r=new_rec(3); if (!r) { release(hv); release(seq_val(body)); return oom(vm); }
    r->names[0]=(Name){(const unsigned char*)"body",4}; r->vals[0]=seq_val(body);
    r->names[1]=(Name){(const unsigned char*)"headers",7}; r->vals[1]=hv;
    r->names[2]=(Name){(const unsigned char*)"status",6}; r->vals[2]=mk_int((int64_t)rs->status); r->n=3;
    Val rv=unit(); rv.k=K_REC; rv.u.o=&r->h; *out=rv; return X_OK;
}
/* Seq[{name, value}] to C strings: names are HTTP tokens other than the four the carrier controls,
   values at most 16 KB without CR, LF, NUL or other controls. On failure what was made is freed. */
static Exit net_headers(VM *vm, SeqObj *hs, char ***pn, char ***pv, size_t *count) {
    char **names=calloc(hs->n?hs->n:1,sizeof *names), **values=calloc(hs->n?hs->n:1,sizeof *values);
    size_t nh=0; Exit x=X_OK; int e;
    if (!names || !values) { free(names); free(values); return oom(vm); }
    for (; nh<hs->n; nh++) {
        Val h=seq_get(hs,nh), nv, vv; size_t nl, vl;
        if (!rec_field(h,"name",&nv) || !rec_field(h,"value",&vv)) { x=bad_type(vm); break; }
        if ((e=text_cstr(nv,&names[nh],&nl))) { x = e==1 ? bad_type(vm) : oom(vm); break; }
        if ((e=text_cstr(vv,&values[nh],&vl))) { free(names[nh]); names[nh]=NULL; x = e==1 ? bad_type(vm) : oom(vm); break; }
        const unsigned char *np=(unsigned char*)names[nh];
        bool bad = !http_token(np,nl) || vl>16384 || ascii_ieq(np,nl,"host") || ascii_ieq(np,nl,"content-length")
                || ascii_ieq(np,nl,"transfer-encoding") || ascii_ieq(np,nl,"connection");
        for (size_t i=0;!bad && i<vl;i++) { unsigned char c=(unsigned char)values[nh][i]; if (c=='\r'||c=='\n'||c==0||(c<0x20&&c!='\t')||c==0x7f) bad=true; }
        if (bad) { nh++; x=fail(vm,F_RANGE); break; }
    }
    if (x!=X_OK) {
        for (size_t i=0;i<nh;i++) { free(names[i]); free(values[i]); }
        free(names); free(values); return x;
    }
    *pn=names; *pv=values; *count=nh; return X_OK;
}
static void free_headers(char **names, char **values, size_t n) {
    for (size_t i=0;i<n;i++) { if (names) free(names[i]); if (values) free(values[i]); }
    free(names); free(values);
}
/* dhmp_serve(timeoutMs) : {body, headers, id, method, url} */
static Exit net_serve(VM *vm, Val tv, Val *out) {
    size_t ms;
    if (!is_intv(tv)) return bad_type(vm);
    if (!small_index(tv,NET_MAX_MS+1,&ms) || !ms) return fail(vm,F_RANGE);
    AxServed rq; memset(&rq,0,sizeof rq);
    int status = vm->host.serve ? vm->host.serve(vm->host.context,(unsigned)ms,&rq) : -1;
    Exit x=X_OK; Val hv=unit(); SeqObj *m=NULL, *u=NULL, *b=NULL;
    if (status!=1) { x=fail(vm,status==-1?F_DENY:status==-2?F_RANGE:status==-3?F_EMPTY:status==-4?F_PARSE:F_IO); goto done; }
    if (!rq.method || !rq.url || !rq.id || !utf8_ok((unsigned char*)rq.url,strlen(rq.url)) || !utf8_ok(rq.body,rq.body_length)
        || !http_token((unsigned char*)rq.method,strlen(rq.method))) { x=fail(vm,F_PARSE); goto done; }
    if ((x=head_seq(vm,rq.head,rq.head_length,&hv))!=X_OK) goto done;
    m=text_from_utf8((unsigned char*)rq.method,strlen(rq.method)); u=text_from_utf8((unsigned char*)rq.url,strlen(rq.url));
    b=text_from_utf8(rq.body,rq.body_length);
    RecObj *r = m && u && b ? new_rec(5) : NULL;
    if (!r) { if (m) release(seq_val(m)); if (u) release(seq_val(u)); if (b) release(seq_val(b)); release(hv); x=oom(vm); goto done; }
    r->names[0]=(Name){(const unsigned char*)"body",4}; r->vals[0]=seq_val(b);
    r->names[1]=(Name){(const unsigned char*)"headers",7}; r->vals[1]=hv;
    r->names[2]=(Name){(const unsigned char*)"id",2}; r->vals[2]=mk_int((int64_t)rq.id);
    r->names[3]=(Name){(const unsigned char*)"method",6}; r->vals[3]=seq_val(m);
    r->names[4]=(Name){(const unsigned char*)"url",3}; r->vals[4]=seq_val(u); r->n=5;
    { Val rv=unit(); rv.k=K_REC; rv.u.o=&r->h; *out=rv; }
done:
    free(rq.method); free(rq.url); free(rq.head); free(rq.body);
    return x;
}
/* dhmp_answer(id, status, headers, body, timeoutMs) : B */
static Exit net_answer(VM *vm, Val iv, Val sv, Val hv, Val bv, Val tv, Val *out) {
    SeqObj *hs=as_seq(hv); size_t st, ms, bn=0, nh=0; char **names=NULL, **values=NULL; unsigned char *body=NULL; bool te;
    if (!hs || !is_intv(iv) || !is_intv(sv) || !is_intv(tv)) return bad_type(vm);
    if (iv.k!=K_INT || iv.u.i<=0 || iv.u.i>(int64_t)UINT32_MAX || !small_index(sv,1000,&st) || st<100
        || !small_index(tv,NET_MAX_MS+1,&ms) || !ms || hs->n>NET_MAX_HEADERS) return fail(vm,F_RANGE);
    if (!text_to_utf8(bv,&body,&bn,&te)) return te ? bad_type(vm) : oom(vm);
    if (bn>2*NET_MAX_BYTES) { free(body); return fail(vm,F_RANGE); }
    Exit x=net_headers(vm,hs,&names,&values,&nh);
    if (x==X_OK) {
        AxAnswer a={(uint32_t)iv.u.i,(unsigned)st,nh,(const char*const*)names,(const char*const*)values,body,bn,(unsigned)ms};
        int status = vm->host.answer ? vm->host.answer(vm->host.context,&a) : -1;
        if (status==1) *out=mk_bool(true);
        else x=fail(vm,status==-1?F_DENY:status==-2?F_RANGE:status==-3?F_EMPTY:status==-4?F_PARSE:F_IO);
        free_headers(names,values,nh);
    }
    free(body); return x;
}
static Exit net_http(VM *vm, Val mv, Val uv, Val hv, Val bv, Val tv, Val *out) {
    char *method=NULL, *url=NULL, **names=NULL, **values=NULL; unsigned char *body=NULL;
    size_t mn=0, un=0, bn=0, nh=0, ms; Exit x=X_OK; bool te; int e;
    SeqObj *hs=as_seq(hv);
    if (!hs || !is_intv(tv)) return bad_type(vm);
    if ((e=text_cstr(mv,&method,&mn))) return e==1 ? bad_type(vm) : oom(vm);
    if ((e=text_cstr(uv,&url,&un))) { free(method); return e==1 ? bad_type(vm) : oom(vm); }
    if (!text_to_utf8(bv,&body,&bn,&te)) { x = te ? bad_type(vm) : oom(vm); goto done; }
    if (!http_token((unsigned char*)method,mn) || mn>32 || bn>NET_MAX_BYTES || hs->n>NET_MAX_HEADERS
        || !small_index(tv,NET_MAX_MS+1,&ms) || !ms) { x=fail(vm,F_RANGE); goto done; }
    {   /* the URL: scheme http or https, then no blanks, controls or NUL */
        bool https = un>=8 && ascii_ieq((unsigned char*)url,8,"https://");
        bool http = un>=7 && ascii_ieq((unsigned char*)url,7,"http://");
        if ((!http && !https) || un>8192) { x=fail(vm,F_RANGE); goto done; }
        for (size_t i=0;i<un;i++) if ((unsigned char)url[i]<=0x20 || url[i]==0x7f) { x=fail(vm,F_RANGE); goto done; }
    }
    if ((x=net_headers(vm,hs,&names,&values,&nh))!=X_OK) goto done;
    {
        AxHttpRequest rq={method,url,nh,(const char*const*)names,(const char*const*)values,body,bn,(unsigned)ms};
        AxHttpResponse rs; memset(&rs,0,sizeof rs);
        int status = vm->host.http ? vm->host.http(vm->host.context,&rq,&rs) : -1;
        if (status==1) x=http_result(vm,&rs,out);
        else x=fail(vm,status==-1?F_DENY:status==-2?F_RANGE:status==-4?F_PARSE:F_IO);
        free(rs.head); free(rs.body);
    }
done:
    free_headers(names,values,nh); free(method); free(url); free(body);
    return x;
}

/* ---------------------------------------------------------------- entropy */
static bool uniform_below(VM *vm, uint32_t n, uint32_t *out) {   /* exact uniform in [0, n): rejection */
    uint32_t limit = (uint32_t)(((uint64_t)1<<32) - (((uint64_t)1<<32) % n));
    for (;;) {
        unsigned char b[4];
        if (!vm->host.entropy(vm->host.context,b,4)) return false;
        uint32_t v=(uint32_t)b[0]|(uint32_t)b[1]<<8|(uint32_t)b[2]<<16|(uint32_t)b[3]<<24;
        if (limit==0 || v<limit) { *out=v%n; return true; }
    }
}

/* ---------------------------------------------------------------- screen */
static const unsigned char NAME_R[]="r", NAME_G[]="g", NAME_B[]="b";
static Val rgb_record(const unsigned char *px, bool *ok) {
    RecObj *r=new_rec(3); Val v=unit();
    *ok=false;
    if (!r) return v;
    r->n=3;
    r->names[0]=(Name){NAME_R,1}; r->names[1]=(Name){NAME_G,1}; r->names[2]=(Name){NAME_B,1};
    for (int i=0;i<3;i++) r->vals[i]=mk_int(px[i]);
    v.k=K_REC; v.u.o=&r->h; *ok=true; return v;
}
static Exit screen_read(VM *vm, size_t x, size_t y, size_t w, size_t h, unsigned char **rgb) {
    if (w && h > SIZE_MAX/w/3) return oom(vm);
    size_t bytes=w*h*3; *rgb=malloc(bytes ? bytes : 1);
    if (!*rgb) return oom(vm);
    if (!vm->host.screen_read || !vm->host.screen_read(vm->host.context,x,y,w,h,*rgb)) { free(*rgb); return fail(vm,F_DENY); }
    return X_OK;
}
static void screen_close(VM *vm) {
    if (vm->screen_open) { if (vm->host.screen_end) vm->host.screen_end(vm->host.context); vm->screen_open=false; }
}

/* ---------------------------------------------------------------- unchecked decoding */
static uint64_t rd(const unsigned char **p) {
    uint64_t v=0; unsigned sh=0;
    for (;;) { unsigned char b=*(*p)++; v|=(uint64_t)(b&127u)<<sh; if (!(b&128)) return v; sh+=7; }
}
static void skip_varint(const unsigned char **p) { while (*(*p)++&128) {} }

static Exit exec(VM *vm, uint32_t fi, Val *args, size_t nargs, Val *ret);
/* A child run (opcode 84 RUN): limits that hold for the whole child, and the parent's C stack base so
   that parent and child share one stack budget. NULL for an ordinary top-level run. */
typedef struct { uint64_t steps; int64_t cells; uintptr_t stack_base; uint64_t steps_used; bool out_steps, out_cells; } ChildLimits;
static uint64_t nat_entries, nat_bails, nat_budget_outs;   /* defined with the native gate below */
static AxRunResult run2(const unsigned char *program, size_t length, AxHost host, ChildLimits *child);
/* The child's whole world: its stdin is the given text, its stdout a bounded buffer. Every other host
   service is absent, so the child has no File, Net, Clock, Rnd, Scr or relay authority, and offers()
   says so. Nothing it does reaches the parent except the returned record. */
enum { RUN_MAX_OUT = 16*1024*1024 };
typedef struct { unsigned char *out; size_t n, cap; bool over; const unsigned char *in; size_t in_n, pos; } ChildIO;
static int child_write(void *context, const unsigned char *utf8, size_t length) {
    ChildIO *c=context;
    if (length>RUN_MAX_OUT-c->n) { c->over=true; return 0; }
    if (c->n+length>c->cap) {
        size_t cap=c->cap?c->cap:4096; while (cap<c->n+length) cap*=2;
        unsigned char *m=realloc(c->out,cap); if (!m) return 0;
        c->out=m; c->cap=cap;
    }
    memcpy(c->out+c->n,utf8,length); c->n+=length; return 1;
}
static int child_read(void *context, unsigned char **line, size_t *length) {
    ChildIO *c=context;
    if (c->pos>=c->in_n) return 0;
    const unsigned char *p=c->in+c->pos, *nl=memchr(p,'\n',c->in_n-c->pos);
    size_t n = nl ? (size_t)(nl-p) : c->in_n-c->pos;
    c->pos += n + (nl?1:0);
    if (n && p[n-1]=='\r') n--;
    unsigned char *b=malloc(n?n:1); if (!b) return -1;
    memcpy(b,p,n); *line=b; *length=n; return 1;
}
/* run_program(path, input, steps, cells): run the AXIOM program in the file at path with input as its stdin,
   at most `steps` steps and `cells` net live cells (BUDGETS.md), isolated from this program.
   Result {out, status, steps}: status "ok", the child's unhandled failure name ("!Oob", "!Budget", ...)
   or the host issue that ended it ("F_RESOURCE_LIMIT" when a limit or the shared stack ran out,
   "F_HOST_OUTPUT" past 16 MB of output, "F_PROGRAM_FORMAT", ...). Reading the file is this program's
   @File observation (traced and replayed like @File[path]); the child itself is deterministic given
   its bytes and input, so a replay reruns it without touching the disk. The child's limits are capped
   by what this program's active step and cell budgets have left, and its steps then count for every
   budget active here, as if this program had taken them: a caller budget the child exhausts fails as
   the caller's !Budget (the innermost exhausted one), whatever the child asked for. */
static Exit run_child(VM *vm, Val pv, Val iv, Val sv, Val cv, Val *out) {
    unsigned char *path=NULL, *input=NULL, *prog=NULL; size_t pn, in_n, bn=0; bool te; Exit x=X_OK;
    size_t steps, cells;
    if (!is_intv(sv) || !is_intv(cv)) return bad_type(vm);
    if (!small_index(sv,(size_t)1<<50,&steps) || !small_index(cv,(size_t)1<<50,&cells)) return fail(vm,F_RANGE);
    if (!text_to_utf8(pv,&path,&pn,&te)) return te ? bad_type(vm) : oom(vm);
    if (!text_to_utf8(iv,&input,&in_n,&te)) { free(path); return te ? bad_type(vm) : oom(vm); }
    char *cpath=malloc(pn+1); int r=-1;
    if (!cpath) { x=oom(vm); goto done; }
    if (pn && !memchr(path,0,pn)) { memcpy(cpath,path,pn); cpath[pn]=0;
        r = vm->host.read_file ? vm->host.read_file(vm->host.context,cpath,&prog,&bn) : -1; }
    else r=0;
    free(cpath);
    if (r!=1) { x=fail(vm,r<0?F_DENY:F_IO); goto done; }
    {
        ChildIO io; memset(&io,0,sizeof io); io.in=input; io.in_n=in_n;
        AxHost h; memset(&h,0,sizeof h); h.write_text=child_write; h.read_line=child_read; h.context=&io;
        /* The child never gets more than the caller's tightest active budgets have left: at most one
           step past the remaining steps (so the caller's own budget is the one that runs out), and at
           most the remaining cells (child objects are live while it runs). Time budgets are not
           sampled while the child runs; its step limit is what bounds it. */
        uint64_t step_room = vm->step_cap==UINT64_MAX ? UINT64_MAX : vm->step_cap>vm->steps ? vm->step_cap-vm->steps : 0;
        int64_t cell_room = cell_cap==INT64_MAX ? INT64_MAX : cell_cap>live_cells ? cell_cap-live_cells : 0;
        /* Tie rule: when the request is at least the caller's room, the caller's budget is the one the
           child runs into (caller !Budget), the same as for steps. */
        bool cells_bind = (int64_t)cells >= cell_room;
        ChildLimits lim={(uint64_t)steps<step_room?(uint64_t)steps:step_room, cells_bind?cell_room:(int64_t)cells, vm->stack_base,0,false,false};
        if (!lim.stack_base) { char here; lim.stack_base=(uintptr_t)&here; }
        /* The engine's per-run globals belong to this (parent) run: keep them across the child. */
        int64_t s_live=live_cells, s_cap=cell_cap, s_want=cell_want, s_peak=live_peak; bool s_trip=cell_trip;
        int s_track=track_depth; bool s_compact=compact_sequences, s_bits=bit_sequences, s_pool=pool_on;
        uint64_t s_ne=nat_entries, s_nb=nat_bails, s_no=nat_budget_outs;
        AxRunResult rr=run2(prog,bn,h,&lim);
        char status[256];
        if (rr.status==AX_RUN_OK) snprintf(status,sizeof status,"ok");
        else if (rr.status==AX_RUN_FAILURE && rr.failure) snprintf(status,sizeof status,"%s",rr.failure);
        else snprintf(status,sizeof status,"%s",(rr.status==AX_RUN_OUTPUT||(io.over&&rr.status!=AX_RUN_OK))?"F_HOST_OUTPUT":ax_run_issue(rr.status));
        live_cells=s_live; cell_cap=s_cap; cell_want=s_want; live_peak=s_peak; cell_trip=s_trip;
        track_depth=s_track; compact_sequences=s_compact; bit_sequences=s_bits; pool_on=s_pool;
        nat_entries=s_ne; nat_bails=s_nb; nat_budget_outs=s_no;
        /* Charge the child's work before anything else can fail: its steps count for every budget
           active here, and a caller budget it ran out is the caller's !Budget, not a child status. */
        uint64_t used = lim.steps_used>(uint64_t)INT64_MAX ? (uint64_t)INT64_MAX : lim.steps_used;
        vm->steps = used > UINT64_MAX-1-vm->steps ? UINT64_MAX-1 : vm->steps+used;
        if (lim.out_cells && cells_bind) {
            cell_trip=true; cell_want = cell_room>=INT64_MAX-live_cells ? INT64_MAX : live_cells+cell_room+1;
            free(io.out); x=oom(vm); goto done;
        }
        if (vm->steps>=vm->next_check && (x=tick(vm))!=X_OK) { free(io.out); goto done; }
        if (!utf8_ok(io.out,io.n)) { free(io.out); x=fail(vm,F_PARSE); goto done; }
        SeqObj *ot=text_from_utf8(io.out,io.n); free(io.out);
        SeqObj *st=ot ? text_from_utf8((const unsigned char*)status,strlen(status)) : NULL;
        RecObj *rec=st ? new_rec(3) : NULL;
        if (!rec) { if (ot) release(seq_val(ot)); if (st) release(seq_val(st)); x=oom(vm); goto done; }
        rec->names[0]=(Name){(const unsigned char*)"out",3}; rec->vals[0]=seq_val(ot);
        rec->names[1]=(Name){(const unsigned char*)"status",6}; rec->vals[1]=seq_val(st);
        rec->names[2]=(Name){(const unsigned char*)"steps",5}; rec->vals[2]=mk_int((int64_t)used); rec->n=3;
        Val rv=unit(); rv.k=K_REC; rv.u.o=&rec->h; *out=rv;
    }
done:
    free(path); free(input); free(prog);
    return x;
}

static Exit call_fn(VM *vm, Val fn, Val *args, size_t nargs, Val *ret) {
    if (fn.k!=K_FN) return bad_type(vm);
    FnObj *f=(FnObj*)fn.u.o;
    if (f->n+nargs!=vm->funcs[f->func].nparams) return bad_type(vm);
    Val stack_args[16], *all = f->n+nargs<=16 ? stack_args : malloc((f->n+nargs)*sizeof(Val));
    if (!all) return oom(vm);
    for (size_t i=0;i<f->n;i++) all[i]=f->caps[i];
    for (size_t i=0;i<nargs;i++) all[f->n+i]=args[i];
    Exit x=exec(vm,f->func,all,f->n+nargs,ret);
    if (all!=stack_args) free(all);
    return x;
}

/* Stable merge sort of (key, item) pairs by key order. */
typedef struct { Val key, item; } Pair;
static bool merge_sort(Pair *a, Pair *tmp, size_t n, bool *ok) {
    if (n<2) return true;
    size_t m=n/2;
    if (!merge_sort(a,tmp,m,ok) || !merge_sort(a+m,tmp,n-m,ok)) return false;
    size_t i=0,j=m,k=0;
    while (i<m && j<n) {
        int c=order(a[j].key,a[i].key,ok); if (!*ok) return false;
        tmp[k++] = c<0 ? a[j++] : a[i++];          /* take right only if strictly smaller: stable */
    }
    while (i<m) tmp[k++]=a[i++];
    while (j<n) tmp[k++]=a[j++];
    memcpy(a,tmp,n*sizeof(Pair)); return true;
}

#define R(x) (regs[(x)])
#define SET(d, v) do { Val nv__=(v); release(R(d)); R(d)=nv__; } while (0)
/* ---------------------------------------------------------------- native realization */
/* A native function runs instead of the interpreter when its arguments have the kinds it was compiled
   for. If it bails (a result beyond int64, a failure, a limit), nothing it did is kept: steps and depth
   are as before, and the interpreter runs the same call from its start, which yields the exact outcome.
   After a bail the function's next entries are interpreted for a while (NatGate). Running out of steps
   is not a bail: see NAT_STEPS_OUT. */
static const AxNatModule *g_native;
static uint64_t nat_entries, nat_bails, nat_budget_outs;
void ax_native_attach(const AxNatModule *module) { g_native=module; }
int ax_native_matches(const AxNatModule *m, const unsigned char *program, size_t length) {
    return m && m->abi==AXN_ABI && m->program_length==length && !memcmp(m->program,program,length);
}
void ax_native_stats(uint64_t *entries, uint64_t *bails) { *entries=nat_entries; *bails=nat_bails; }
void ax_native_budget_stats(uint64_t *outs) { *outs=nat_budget_outs; }
enum { NAT_MAX_PARAMS = 64 };
static SeqObj *range_seq(int64_t lo, int64_t step, uint64_t count);
/* NAT_INTERPRET: run the call in the interpreter; NAT_DONE: *ret holds the result; NAT_STEPS_OUT: the
   call takes more steps than the engine allows before its next check (see below). */
enum { NAT_INTERPRET, NAT_DONE, NAT_STEPS_OUT };
static int native_call(VM *vm, uint32_t fi, const Val *args, Val *ret) {
    const AxNatFn *nf=vm->natfn[fi];
    /* Native records, closures and ranges allocate nothing; while cells are observed (cost(), a cells
       budget), a function the interpreter would allocate in is interpreted, so the counts agree. */
    if ((nf->flags&AXN_ALLOCATES) && (track_depth || cell_cap!=INT64_MAX)) return NAT_INTERPRET;
    int64_t a[NAT_MAX_PARAMS];
    AxNatSeq sq[NAT_MAX_PARAMS];
    for (uint32_t i=0;i<nf->nparams;i++) {
        char k=nf->params[i];
        if (k=='b') { if (args[i].k!=K_BOOL) return NAT_INTERPRET; a[i]=args[i].u.b; }
        else if (k=='x') a[i]=0;
        else if (k=='s') {
            /* Borrowed for the call: the caller's registers keep the table alive, and native code
               neither writes nor allocates, so it cannot change while native code reads it. */
            const SeqObj *s=as_seq(args[i]);
            if (!s) return NAT_INTERPRET;
            AxNatSeq *d=&sq[i]; memset(d,0,sizeof *d); d->n=s->n;
            switch (s->storage) {
            case SEQ_U8: d->layout=AXN_SEQ_U8; d->data=s->packed; break;
            case SEQ_I64: d->layout=AXN_SEQ_I64; d->data=s->packed; break;
            case SEQ_BIT: d->layout=AXN_SEQ_BIT; d->data=s->packed; break;
            case SEQ_RANGE: d->layout=AXN_SEQ_RANGE; d->lo=s->lo; d->step=s->step; break;
            default: return NAT_INTERPRET;   /* generic slots: interpreted */
            }
            a[i]=(int64_t)(intptr_t)d;
        }
        else { if (args[i].k!=K_INT) return NAT_INTERPRET; a[i]=args[i].u.i; }
    }
    AxNatCtx *c=&vm->nat;
    if (vm->next_check<=vm->steps) return NAT_INTERPRET;
    c->left=vm->next_check-1-vm->steps; c->depth=(uint32_t)vm->depth; c->max_depth=MAX_DEPTH;
    c->stack_limit = vm->stack_base>STACK_BUDGET ? vm->stack_base-STACK_BUDGET : 0;
    nat_entries++;
    /* AXN_STEPS_OUT: native code ran past its last allowed step with no failure on the way, so the
       interpreter would run the same steps and stop at the engine's next check. Unless the wrapper set
       budget aside (more than 2^62 steps left: no real budget is near), that is the check that ends it. */
    uint64_t left0=c->left;
    int how=setjmp(c->bail);
    if (how==AXN_STEPS_OUT && left0<=AXN_LEFT_MAX) return NAT_STEPS_OUT;
    if (how) {
        NatGate *g=&vm->natgate[fi];
        nat_bails++; if (g->bails<30) g->bails++;
        g->skip=(uint32_t)1<<g->bails;
        return NAT_INTERPRET;
    }
    int64_t r=nf->entry(c,a);
    if (nf->result=='r') {
        /* The interpreter would build this same range (RANGE): same storage, same cells. If that
           allocation fails, nothing is kept and the interpreter runs the call (and meets it itself). */
        if (c->out[2]<0 || (uint64_t)c->out[2]>MAX_SEQ) return NAT_INTERPRET;
        SeqObj *s=range_seq(c->out[0],c->out[1],(uint64_t)c->out[2]);
        if (!s) return NAT_INTERPRET;
        *ret=seq_val(s);
    } else *ret = nf->result=='b' ? mk_bool(r!=0) : mk_int(r);
    vm->steps=vm->next_check-1-c->left;
    return NAT_DONE;
}

/* Run a proven scalar loop from a backedge. All register effects are restored, including the
   last index/value and the condition. Stop before an unsupported iteration; the original bytecode
   then handles overflow, types, bounds, sharing and failures in their original order.
   Deliberately use the original path under cost/budget (including time and trace clock events).
   Only two semantic steps per completed iteration: callback entry + backward JMP.
   A first ordinary iteration also performs any required table copy-on-write. */
static void fast_loop(VM *vm, const Func *f, Val *regs, const unsigned char **pc,
                      uintptr_t here) {
    if (!vm->fuse || vm->nbud || track_depth || vm->depth>=MAX_DEPTH) return;
    uintptr_t used=vm->stack_base>here ? vm->stack_base-here : here-vm->stack_base;
    if (used>STACK_BUDGET-65536u) return;
    const FastLoop *l=f->loops;
    while (l && l->top!=*pc) l=l->next;
    if (!l) return;
    Val vi=R(l->index), vn=R(l->limit), one=R(l->one);
    SeqObj *seq=as_seq(R(l->seq));
    if (!seq || vi.k!=K_INT || vn.k!=K_INT || one.k!=K_INT || one.u.i!=1 ||
        vi.u.i<0 || vn.u.i<=vi.u.i || (uint64_t)vn.u.i!=seq->n) return;
    size_t i=(size_t)vi.u.i, n=seq->n, start=i;
    if (vm->steps==UINT64_MAX || n-i>(UINT64_MAX-1-vm->steps)/2) return;
    if (l->kind==LOOP_FILL) {
        /* Constant comprehension over a virtual range. All input elements are scalar;
           reserve exactly the capacity ordinary PUSH doubling would reach. */
        SeqObj *out=as_seq(R(l->acc));
        if (!vm->fill || seq->storage!=SEQ_RANGE || !out || out==seq || out->h.rc!=1 ||
            (out->storage!=SEQ_U8 && out->storage!=SEQ_BIT) || l->literal<0 || l->literal>255 ||
            (out->storage==SEQ_BIT && l->literal>1) || n-i>SIZE_MAX-out->n) return;
        size_t need=out->n+n-i, cap=out->cap;
        while (cap<need) {
            if (cap>SIZE_MAX/2 || cap>UINT32_MAX/2) return;
            cap*=2;
        }
        /* A 0/1 fill of a byte table holding only 0/1 so far becomes a bit table (representation
           only: same slots, same cells). */
        bool to_bits=bit_sequences && out->storage==SEQ_U8 && l->literal<=1;
        for (size_t j=0;to_bits && j<out->n;j++) to_bits=((unsigned char*)out->packed)[j]<=1;
        if (cap>out->cap && (cap-out->cap>UINT32_MAX-out->h.cells || !cells_fit(cap-out->cap))) return;
        if (to_bits) {
            unsigned char *mem=seq_alloc_bytes(seq_bytes(SEQ_BIT,cap),true);
            if (!mem) return;
            for (size_t j=0;j<out->n;j++) bit_put(mem,j,((unsigned char*)out->packed)[j]!=0);
            seq_free_bytes(out->packed,seq_bytes(out->storage,out->cap)); out->packed=mem; out->storage=SEQ_BIT;
            if (cap>out->cap) { charge(&out->h,cap-out->cap); out->cap=cap; }
        } else if (cap>out->cap) {
            void *mem=seq_realloc_bytes(out->packed,seq_bytes(out->storage,out->cap),seq_bytes(out->storage,cap));
            if (!mem) return;
            charge(&out->h,cap-out->cap); out->cap=cap; out->packed=mem;
        }
        if (out->storage==SEQ_BIT) bit_fill(out->packed,out->n,need,l->literal!=0);
        else memset((unsigned char*)out->packed+out->n,(unsigned char)l->literal,n-i);
        out->n=need;
        SET(l->item,seq_get(seq,n-1)); SET(l->value,mk_int(l->literal));
        SET(l->index,mk_int((int64_t)n)); SET(l->cond,mk_bool(false));
        vm->steps+=(uint64_t)(n-i); *pc=l->end; return;
    }
    Val vf=R(l->fn);
    if (vf.k!=K_FN) return;
    FnObj *fn=(FnObj*)vf.u.o;
    const Func *callee=&vm->funcs[fn->func];
    if (fn->n!=0 || callee->nparams!=2) return;
    Val last=unit(), lastold=unit();
    if (l->kind==LOOP_SCATTER) {
        SeqObj *table=as_seq(R(l->acc));
        if (callee->leaf!=LEAF_INT || !table || table==seq || table->h.rc!=1 ||
            table->storage==SEQ_RANGE) return;
        Val value=mk_int(callee->literal);
        if (table->storage==SEQ_U8 && !byte_value(value)) return;
        if (table->storage==SEQ_BIT && value.u.i!=0 && value.u.i!=1) return;
        if (seq->storage==SEQ_RANGE && table->storage==SEQ_BIT) {
            int64_t first=range_at(seq,i), final=range_at(seq,n-1);
            if (first>=0 && final>=first && (uint64_t)final<table->n) {
                unsigned char *p=table->packed;
                last=mk_int(final); lastold=seq_get(table,(size_t)final);
                if (seq->step==1) bit_fill(p,(size_t)first,(size_t)final+1,value.u.i!=0);
                else if (value.u.i) for (size_t j=(size_t)first,e=(size_t)final,st=(size_t)seq->step;j<=e;j+=st) p[j>>3]=(unsigned char)(p[j>>3]|(1u<<(j&7)));
                else for (size_t j=(size_t)first,e=(size_t)final,st=(size_t)seq->step;j<=e;j+=st) p[j>>3]=(unsigned char)(p[j>>3]&~(1u<<(j&7)));
                i=n;
            }
        }
        if (seq->storage==SEQ_RANGE && table->storage==SEQ_U8) {
            /* Monotone positive range; checking both endpoints proves every index in bounds.
               Range indices are unique, so the last old value can be read before the writes. */
            int64_t first=range_at(seq,i), final=range_at(seq,n-1);
            if (first>=0 && final>=first && (uint64_t)final<table->n) {
                unsigned char *p=table->packed;
                last=mk_int(final); lastold=mk_int(p[(size_t)final]);
                if (seq->step==1) memset(p+(size_t)first,(unsigned char)value.u.i,n-i);
                else for (size_t j=i;j<n;j++) p[(size_t)range_at(seq,j)]=(unsigned char)value.u.i;
                i=n;
            }
        }
        for (;i<n;i++) {
            Val k=seq_get(seq,i);
            if (k.k!=K_INT || k.u.i<0 || (uint64_t)k.u.i>=table->n) break;
            Val old=seq_get(table,(size_t)k.u.i);
            if (old.k!=K_INT) break;
            if (table->storage==SEQ_U8) ((unsigned char*)table->packed)[(size_t)k.u.i]=(unsigned char)value.u.i;
            else if (table->storage==SEQ_BIT) bit_put(table->packed,(size_t)k.u.i,value.u.i!=0);
            else if (table->storage==SEQ_I64) ((int64_t*)table->packed)[(size_t)k.u.i]=value.u.i;
            else table->items[(size_t)k.u.i]=value;
            last=k; lastold=old;
        }
        if (i==start) return;
        SET(l->item,last); SET(l->old,lastold); SET(l->value,value);
    } else {
        Val a=R(l->acc);
        if (callee->leaf!=LEAF_ADD || a.k!=K_INT) return;
        int64_t total=a.u.i;
        if (seq->storage==SEQ_U8 && n-i<=(uint64_t)INT64_MAX/255 &&
            total<=INT64_MAX-(int64_t)((n-i)*UINT64_C(255))) {
            const unsigned char *p=seq->packed;
            uint64_t sum=0;
            for (size_t j=i;j<n;j++) sum+=p[j];
            total+=(int64_t)sum; last=mk_int(p[n-1]); i=n;
        }
        if (seq->storage==SEQ_BIT && total<=INT64_MAX-(int64_t)(n-i)) {
            total+=(int64_t)bit_count(seq->packed,i,n); last=seq_get(seq,n-1); i=n;
        }
        for (;i<n;i++) {
            Val x=seq_get(seq,i);
            if (x.k!=K_INT) break;
            int64_t b=x.u.i;
            if ((b>0 && total>INT64_MAX-b) || (b<0 && total<INT64_MIN-b)) break;
            total+=b; last=x;
        }
        if (i==start) return;
        SET(l->acc,mk_int(total)); SET(l->item,last);
    }
    vm->steps+=2*(uint64_t)(i-start);
    SET(l->index,mk_int((int64_t)i));
    SET(l->cond,mk_bool(i<n));
    if (i==n) *pc=l->end;
}

/* lo, lo+step, ... (count items): the RANGE instruction's sequence. */
static SeqObj *range_seq(int64_t lo, int64_t step, uint64_t count) {
    SeqObj *s=seq_new_kind((size_t)count,compact_sequences?SEQ_RANGE:SEQ_VAL);
    if (!s) return NULL;
    s->lo=lo; s->step=step;
    if (s->storage==SEQ_RANGE) s->n=(size_t)count;
    else for (uint64_t i=0;i<count;i++) s->items[s->n++]=mk_int(range_at(s,(size_t)i));
    return s;
}
static Exit exec(VM *vm, uint32_t fi, Val *args, size_t nargs, Val *ret) {
    const Func *f=&vm->funcs[fi];
    if (nargs!=f->nparams) return bad_type(vm);
    /* Time budgets read the clock every CLOCK_EVERY steps, which native code would keep bailing on. */
    if (vm->natfn && vm->natfn[fi] && !vm->ntime && vm->stack_base
        && (!vm->natgate[fi].skip || (vm->natgate[fi].skip--, false))) {
        uint64_t steps0=vm->steps;
        int nr=native_call(vm,fi,args,ret);
        if (nr==NAT_DONE) return X_OK;
        if (nr==NAT_STEPS_OUT) {
            /* the step that reaches the next check, as STEP takes it; tick finds the budget that ran out */
            vm->steps=vm->next_check;
            Exit x=tick(vm);
            if (x!=X_OK) { nat_budget_outs++; return x; }
            vm->steps=steps0; budget_caps(vm);     /* not expected: interpret the call instead */
        }
    }
    char marker; uintptr_t here=(uintptr_t)&marker;
    if (!vm->stack_base) vm->stack_base=here;
    if ((vm->stack_base>here ? vm->stack_base-here : here-vm->stack_base) > STACK_BUDGET) return env(vm,AX_RUN_LIMIT);
    if (++vm->depth > MAX_DEPTH) { --vm->depth; return env(vm,AX_RUN_LIMIT); }
    { Exit sx=STEP(vm); if (sx!=X_OK) { --vm->depth; return sx; } }
    size_t nframe=f->nregs?f->nregs:1;
    Val *regs=frame_alloc(vm,nframe);
    if (!regs) { --vm->depth; return oom(vm); }
    for (size_t i=0;i<nargs;i++) regs[i]=retain(args[i]);
    const unsigned char *pc=f->code;
    Exit x=X_OK;
    *ret=unit();
    for (;;) {
        unsigned op=(unsigned)rd(&pc);
        switch (op) {
        case 1: { uint64_t d=rd(&pc); const unsigned char *s=pc; skip_varint(&pc);
                  AxBig b; Val v;
                  if (pc-s<=9) { uint64_t z=0; for (const unsigned char *q=pc;q>s;) { --q; z=(z<<7)|(*q&127u); }
                                 v=mk_int((z&1)? -(int64_t)(z>>1)-1 : (int64_t)(z>>1)); }
                  else if (!axb_from_zigzag(&b,s,(size_t)(pc-s)) || !int_result(&b,&v)) { x=oom(vm); goto out; }
                  SET(d,v); break; }
        case 2: { uint64_t d=rd(&pc), c=rd(&pc); SET(d,retain(vm->texts[c])); break; }
        case 3: { uint64_t d=rd(&pc), b=rd(&pc); SET(d,mk_bool(b!=0)); break; }
        case 4: { uint64_t d=rd(&pc), s=rd(&pc); SET(d,retain(R(s))); break; }
        case 5: case 6: case 7: case 8: case 9: case 10: {
            uint64_t d=rd(&pc), a=rd(&pc), b=rd(&pc); Val v=unit();
            if (op<=7) x=arith(vm,op==5?OP_ADD:op==6?OP_SUB:OP_MUL,R(a),R(b),&v);
            else if (op==8) x=divide(vm,R(a),R(b),&v);
            else x=euclid(vm,op==10,R(a),R(b),&v);
            if (x!=X_OK) goto out;
            SET(d,v); break; }
        case 11: { uint64_t d=rd(&pc), a=rd(&pc); Val v=unit();
                   x=arith(vm,OP_SUB,mk_int(0),R(a),&v); if (x!=X_OK) goto out; SET(d,v); break; }
        case 12: { uint64_t d=rd(&pc), a=rd(&pc), b=rd(&pc); bool err=false; bool e=equal(R(a),R(b),&err);
                   if (err) { x=oom(vm); goto out; } SET(d,mk_bool(e)); break; }
        case 13: case 14: {
                   /* A planned loop's test, reached by falling into the loop (its first iteration):
                      run the fused loop from here rather than after one interpreted iteration. */
                   if (op==13 && f->loops) {
                       const unsigned char *at=pc-1, *to=at;
                       fast_loop(vm,f,regs,&to,here);
                       if (to!=at) { pc=to; break; }
                   }
                   uint64_t d=rd(&pc), a=rd(&pc), b=rd(&pc); bool ok;
                   int c=order(R(a),R(b),&ok); if (!ok) { x=bad_type(vm); goto out; }
                   SET(d,mk_bool(op==13 ? c<0 : c<=0)); break; }
        case 15: { uint64_t d=rd(&pc), a=rd(&pc); if (R(a).k!=K_BOOL) { x=bad_type(vm); goto out; } SET(d,mk_bool(!R(a).u.b)); break; }
        case 16: { uint64_t t=rd(&pc); bool back=f->code+t<pc; pc=f->code+t;
                   if (back && (x=STEP(vm))!=X_OK) goto out;       /* a loop iteration is a step */
                   if (back && f->loops) fast_loop(vm,f,regs,&pc,here);
                   break; }
        case 17: case 18: { uint64_t c=rd(&pc), t=rd(&pc);
                   if (R(c).k!=K_BOOL) { x=bad_type(vm); goto out; }
                   if (R(c).u.b==(op==18)) { bool back=f->code+t<pc; pc=f->code+t;
                       if (back && (x=STEP(vm))!=X_OK) goto out; }
                   break; }
        case 19: { uint64_t d=rd(&pc), n=rd(&pc); SeqObj *s=seq_new_kind((size_t)n,compact_sequences?SEQ_U8:SEQ_VAL);
                   if (!s) { x=oom(vm); goto out; }
                   for (uint64_t i=0;i<n;i++) {
                       if (!seq_push_copy(s,R(rd(&pc)))) { release(seq_val(s)); x=oom(vm); goto out; }
                   }
                   SET(d,seq_val(s)); break; }
        case 20: { uint64_t d=rd(&pc), a=rd(&pc); SeqObj *s=as_seq(R(a));
                   if (!s) { x=bad_type(vm); goto out; } SET(d,mk_int((int64_t)s->n)); break; }
        case 21: { uint64_t d=rd(&pc), a=rd(&pc), i=rd(&pc); SeqObj *s=as_seq(R(a)); size_t k;
                   if (!s||!is_intv(R(i))) { x=bad_type(vm); goto out; }
                   if (!small_index(R(i),s->n,&k)) { x=fail(vm,F_OOB); goto out; }
                   SET(d,retain(seq_get(s,k))); break; }
        case 22: { uint64_t d=rd(&pc), a=rd(&pc), b=rd(&pc); SeqObj *p=as_seq(R(a)), *q=as_seq(R(b));
                   if (!p||!q) { x=bad_type(vm); goto out; }
                   SeqObj *s=seq_new_kind(p->n+q->n,seq_concat_kind(p,q)); if (!s) { x=oom(vm); goto out; }
                   MEM_ADD(concats,1); MEM_ADD(concat_elements,p->n+q->n);
                   MEM_ADD(concat_backing_bytes,seq_bytes(s->storage,s->cap));
                   MEM_ADD(copy_elements_requested,p->n+q->n);
                   seq_concat_part(s,p); seq_concat_part(s,q);
                   SET(d,seq_val(s)); break; }
        case 23: { uint64_t d=rd(&pc), a=rd(&pc), v=rd(&pc); SeqObj *p=as_seq(R(a));
                   if (!p) { x=bad_type(vm); goto out; }
                   if (d==a && p->h.rc==1) {                 /* sole owner: append in place */
                       MEM_ADD(push_in_place,1);
                       if (!seq_push_copy(p,R(v))) { x=oom(vm); goto out; }
                   } else {
                       MEM_ADD(push_copies,1); MEM_ADD(copy_elements_requested,p->n);
                       SeqObj *s=seq_new_kind(p->n+1,seq_copy_kind(p)); if (!s) { x=oom(vm); goto out; }
                       bool ok=true;
                       for (size_t i=0;ok && i<p->n;i++) ok=seq_push_copy(s,seq_get(p,i));
                       if (!ok || !seq_push_copy(s,R(v))) { release(seq_val(s)); x=oom(vm); goto out; }
                       SET(d,seq_val(s));
                   }
                   break; }
        case 24: { uint64_t d=rd(&pc), a=rd(&pc), b=rd(&pc), k=rd(&pc);
                   if (!is_intv(R(a))||!is_intv(R(b))||!is_intv(R(k))) { x=bad_type(vm); goto out; }
                   if (R(k).k!=K_INT || R(k).u.i<=0) { x=fail(vm,F_RANGE); goto out; }
                   if (R(a).k!=K_INT||R(b).k!=K_INT) { x=env(vm,AX_RUN_LIMIT); goto out; }
                   int64_t lo=R(a).u.i, hi=R(b).u.i, step=R(k).u.i;
                   uint64_t count=0;
                   if (lo<=hi) {
                       uint64_t q=((uint64_t)hi-(uint64_t)lo)/(uint64_t)step;
                       if (q>=MAX_SEQ) { x=too_big(vm,q==UINT64_MAX?UINT64_MAX:q+1); goto out; }
                       count=q+1;
                   }
                   SeqObj *s=range_seq(lo,step,count);
                   if (!s) { x=oom(vm); goto out; }
                   SET(d,seq_val(s)); break; }
        case 25: { uint64_t d=rd(&pc), n=rd(&pc); RecObj *r=new_rec((size_t)n);
                   if (!r) { x=oom(vm); goto out; }
                   for (uint64_t i=0;i<n;i++) { uint64_t c=rd(&pc), v=rd(&pc); r->names[i]=vm->consts[c]; r->vals[i]=retain(R(v)); r->n++; }
                   Val rv=unit(); rv.k=K_REC; rv.u.o=&r->h; SET(d,rv); break; }
        case 26: { uint64_t d=rd(&pc), a=rd(&pc), c=rd(&pc);
                   if (R(a).k!=K_REC) { x=bad_type(vm); goto out; }
                   RecObj *r=(RecObj*)R(a).u.o; Name nm=vm->consts[c]; size_t i=0;
                   while (i<r->n && !(r->names[i].n==nm.n && !memcmp(r->names[i].p,nm.p,nm.n))) i++;
                   if (i==r->n) { x=bad_type(vm); goto out; }
                   SET(d,retain(r->vals[i])); break; }
        case 27: { uint64_t d=rd(&pc), fn=rd(&pc), n=rd(&pc); FnObj *o=new_fn((size_t)n);
                   if (!o) { x=oom(vm); goto out; }
                   o->func=(uint32_t)fn;
                   for (uint64_t i=0;i<n;i++) o->caps[o->n++]=retain(R(rd(&pc)));
                   Val v=unit(); v.k=K_FN; v.u.o=&o->h; SET(d,v); break; }
        case 28: case 29: case 33: {
            uint64_t d=rd(&pc), ok_reg=0, target;
            if (op==33) ok_reg=rd(&pc);
            target=rd(&pc);
            uint64_t n=rd(&pc); Val argv[16], *av = n<=16 ? argv : malloc(n*sizeof(Val));
            if (!av) { x=oom(vm); goto out; }
            for (uint64_t i=0;i<n;i++) av[i]=R(rd(&pc));
            Val result=unit();
            Exit cx = op==28 ? call_fn(vm,R(target),av,(size_t)n,&result) : exec(vm,(uint32_t)target,av,(size_t)n,&result);
            if (av!=argv) free(av);
            if (op==33 && cx==X_FAIL) { vm->fail_set=false; SET(d,mk_int(vm->failure)); SET(ok_reg,mk_bool(false)); break; }
            if (cx!=X_OK) { x=cx; goto out; }
            SET(d,result);
            if (op==33) SET(ok_reg,mk_bool(true));
            break; }
        case 30: { uint64_t a=rd(&pc); *ret=retain(R(a)); goto out; }
        case 31: { x=fail(vm,(uint32_t)rd(&pc)); goto out; }
        case 32: { uint64_t a=rd(&pc); if (R(a).k!=K_INT) { x=bad_type(vm); goto out; } x=fail(vm,(uint32_t)R(a).u.i); goto out; }
        case 34: case 35: case 36: { uint64_t d=rd(&pc), a=rd(&pc); Val v=R(a);
            if (!is_num(v)) { x=bad_type(vm); goto out; }
            if (op==36) { if (v.k==K_RAT) { x=fail(vm,F_RANGE); goto out; } SET(d,retain(v)); break; }
            if (v.k==K_RAT || (v.k==K_BIG && ((BigObj*)v.u.o)->v.neg) || (v.k==K_INT && v.u.i<0)) { x=fail(vm,F_RANGE); goto out; }
            if (op==35 && (v.k!=K_INT || v.u.i>255)) { x=fail(vm,F_RANGE); goto out; }
            SET(d,retain(v)); break; }
        case 37: case 38: { uint64_t d=rd(&pc), rep=rd(&pc), a=rd(&pc); Val v=unit();
            x = op==37 ? encode(vm,(unsigned)rep,R(a),&v) : decode(vm,(unsigned)rep,R(a),&v);
            if (x!=X_OK) goto out;
            SET(d,v); break; }
        case 39: { uint64_t a=rd(&pc); unsigned char *b; size_t n; bool typeerr;
            if (!out_bytes(R(a),&b,&n,&typeerr)) { x = typeerr ? bad_type(vm) : oom(vm); goto out; }
            int ok = n==0 || vm->host.write_text(vm->host.context,b,n); free(b);
            if (!ok) { x=fail(vm,F_IO); goto out; } break; }
        case 40: { uint64_t d=rd(&pc), a=rd(&pc); size_t n;
            if (!is_intv(R(a))) { x=bad_type(vm); goto out; }
            if (!small_index(R(a),MAX_SEQ,&n)) { x=too_big(vm,R(a).k==K_INT?(uint64_t)R(a).u.i:UINT64_MAX); goto out; }
            unsigned char *b=malloc(n?n:1); if (!b) { x=oom(vm); goto out; }
            if (!vm->host.entropy || !vm->host.entropy(vm->host.context,b,n)) { free(b); x=fail(vm,F_DENY); goto out; }
            SeqObj *s=seq_new(n); if (!s) { free(b); x=oom(vm); goto out; }
            for (size_t i=0;i<n;i++) s->items[s->n++]=mk_int(b[i]);
            free(b); SET(d,seq_val(s)); break; }
        case 41: { uint64_t wd=rd(&pc), hd=rd(&pc); size_t w=0,h=0;
            screen_close(vm);
            if (!vm->host.screen_begin || !vm->host.screen_begin(vm->host.context,&w,&h)) { x=fail(vm,F_DENY); goto out; }
            vm->screen_open=true; vm->screen_depth=vm->depth; vm->scr_w=w; vm->scr_h=h;
            SET(wd,mk_int((int64_t)w)); SET(hd,mk_int((int64_t)h)); break; }
        case 42: { uint64_t d=rd(&pc), x0=rd(&pc), x1=rd(&pc), y0=rd(&pc), y1=rd(&pc);
            if (!vm->screen_open) { x=bad_type(vm); goto out; }
            Val a=R(x0), b=R(x1), c=R(y0), e=R(y1);
            if (a.k!=K_INT||b.k!=K_INT||c.k!=K_INT||e.k!=K_INT) { x=bad_type(vm); goto out; }
            SeqObj *s;
            if (a.u.i>b.u.i || c.u.i>e.u.i) { s=seq_new(0); if (!s) { x=oom(vm); goto out; } SET(d,seq_val(s)); break; }
            size_t W=vm->scr_w, H=vm->scr_h;
            if (a.u.i<0||c.u.i<0||(uint64_t)b.u.i>=W||(uint64_t)e.u.i>=H) { x=fail(vm,F_OOB); goto out; }
            size_t w=(size_t)(b.u.i-a.u.i+1), h=(size_t)(e.u.i-c.u.i+1); unsigned char *rgb;
            if ((x=screen_read(vm,(size_t)a.u.i,(size_t)c.u.i,w,h,&rgb))!=X_OK) goto out;
            s=seq_new(w*h); if (!s) { free(rgb); x=oom(vm); goto out; }
            for (size_t i=0;i<w*h;i++) { bool ok; Val px=rgb_record(rgb+3*i,&ok); if (!ok) { free(rgb); release(seq_val(s)); x=oom(vm); goto out; } s->items[s->n++]=px; }
            free(rgb); SET(d,seq_val(s)); break; }
        case 43: { uint64_t d=rd(&pc), a=rd(&pc); SeqObj *ix=as_seq(R(a));
            if (!vm->screen_open || !ix) { x=bad_type(vm); goto out; }
            size_t W=vm->scr_w, H=vm->scr_h;
            SeqObj *s=seq_new(ix->n); if (!s) { x=oom(vm); goto out; }
            if (ix->n) {
                size_t lo=SIZE_MAX, hi=0, k;
                for (size_t i=0;i<ix->n;i++) {
                    if (!is_intv(seq_get(ix,i))) { release(seq_val(s)); x=bad_type(vm); goto out; }
                    if (!W || !small_index(seq_get(ix,i),W*H,&k)) { release(seq_val(s)); x=fail(vm,F_OOB); goto out; }
                    if (k<lo) lo=k;
                    if (k>hi) hi=k;
                }
                size_t y0=lo/W, y1=hi/W; unsigned char *rgb;     /* read the rows covering the selection */
                if ((x=screen_read(vm,0,y0,W,y1-y0+1,&rgb))!=X_OK) { release(seq_val(s)); goto out; }
                for (size_t i=0;i<ix->n;i++) {
                    bool ok; Val px=rgb_record(rgb+3*((size_t)seq_get(ix,i).u.i-y0*W),&ok);
                    if (!ok) { free(rgb); release(seq_val(s)); x=oom(vm); goto out; }
                    s->items[s->n++]=px;
                }
                free(rgb);
            }
            SET(d,seq_val(s)); break; }
        case 44: screen_close(vm); break;
        case 45: { uint64_t d=rd(&pc), kf=rd(&pc), a=rd(&pc); SeqObj *s=as_seq(R(a));
            if (!s) { x=bad_type(vm); goto out; }
            size_t n=s->n; Pair *p=calloc(n?n:1,sizeof(Pair)), *tmp=calloc(n?n:1,sizeof(Pair));
            if (!p||!tmp) { free(p); free(tmp); x=oom(vm); goto out; }
            size_t got=0; bool ok=true;
            for (; got<n; got++) {
                Val k=unit(), item=seq_get(s,got);
                if ((x=call_fn(vm,R(kf),&item,1,&k))!=X_OK) break;
                p[got].key=k; p[got].item=item;
            }
            if (x==X_OK && !merge_sort(p,tmp,n,&ok)) x=bad_type(vm);
            SeqObj *r = x==X_OK ? seq_new(n) : NULL;
            if (x==X_OK && !r) x=oom(vm);
            for (size_t i=0;i<got;i++) { if (r) r->items[r->n++]=retain(p[i].item); release(p[i].key); }
            free(p); free(tmp);
            if (x!=X_OK) goto out;
            SET(d,seq_val(r)); break; }
        case 46: case 47: { uint64_t d=rd(&pc), a=rd(&pc), nreg = op==46 ? rd(&pc) : 0;
            SeqObj *s=as_seq(R(a)); size_t n;
            if (!s) { x=bad_type(vm); goto out; }
            if (op==46) {
                if (!is_intv(R(nreg))) { x=bad_type(vm); goto out; }
                if (!small_index(R(nreg),MAX_SEQ,&n)) { x=too_big(vm,R(nreg).k==K_INT?(uint64_t)R(nreg).u.i:UINT64_MAX); goto out; }
                if (n>0 && s->n==0) { x=fail(vm,F_EMPTY); goto out; }
            } else n=s->n;
            if (s->n > UINT32_MAX) { x=env(vm,AX_RUN_LIMIT); goto out; }
            if (!vm->host.entropy || !vm->host.entropy(vm->host.context,NULL,0)) { x=fail(vm,F_DENY); goto out; }
            SeqObj *r=seq_new(n); if (!r) { x=oom(vm); goto out; }
            if (op==46) {
                for (size_t i=0;i<n;i++) { uint32_t j; if (!uniform_below(vm,(uint32_t)s->n,&j)) { release(seq_val(r)); x=fail(vm,F_DENY); goto out; } r->items[r->n++]=retain(seq_get(s,j)); }
            } else {
                for (size_t i=0;i<n;i++) r->items[r->n++]=retain(seq_get(s,i));
                for (size_t i=n; i>1; i--) {                       /* Fisher-Yates, exact uniform */
                    uint32_t j; if (!uniform_below(vm,(uint32_t)i,&j)) { release(seq_val(r)); x=fail(vm,F_DENY); goto out; }
                    Val t=r->items[i-1]; r->items[i-1]=r->items[j]; r->items[j]=t;
                }
            }
            SET(d,seq_val(r)); break; }
        case 48: { uint64_t d=rd(&pc), a=rd(&pc); Val v=R(a);
            if (v.k==K_INT) SET(d,mk_bool(!(v.u.i&1)));
            else if (v.k==K_BIG) SET(d,mk_bool(!axb_is_odd(&((BigObj*)v.u.o)->v)));
            else { x=bad_type(vm); goto out; }
            break; }
        case 49: { uint64_t d=rd(&pc), id=rd(&pc); Val v=unit(); v.k=K_DEV; v.u.dev=(uint32_t)id; SET(d,v); break; }
        case 50: { uint64_t d=rd(&pc), c=rd(&pc); SET(d,mk_ch((uint32_t)c)); break; }
        case 57: { uint64_t d=rd(&pc), id=rd(&pc);   /* offers("Service"): can it be used now? */
            int a=ax_host_offers(&vm->host,(unsigned)(id>UINT32_MAX?0:id));
            if (a<0) { x=bad_type(vm); goto out; }
            SET(d,mk_bool(a>0)); break; }
        case 53: { uint64_t pr=rd(&pc), cr=rd(&pc); unsigned char *path,*bytes; size_t pn,bn; bool te;   /* >File[path] text or bytes */
            if (!text_to_utf8(R(pr),&path,&pn,&te)) { x = te ? bad_type(vm) : oom(vm); goto out; }
            if (!out_bytes(R(cr),&bytes,&bn,&te)) { free(path); x = te ? bad_type(vm) : oom(vm); goto out; }
            char *cpath=malloc(pn+1); int w=-1;
            if (cpath && pn && !memchr(path,0,pn)) { memcpy(cpath,path,pn); cpath[pn]=0;
                w = vm->host.write_file ? vm->host.write_file(vm->host.context,cpath,bytes,bn) : -1; }
            else if (cpath) w=0;                       /* empty path or NUL inside: cannot be a file name */
            free(cpath); free(path); free(bytes);
            if (w<0) { x=fail(vm,F_DENY); goto out; }
            if (w==0) { x=fail(vm,F_IO); goto out; }
            break; }
        case 75: { uint64_t d=rd(&pc), b=rd(&pc), e=rd(&pc), m=rd(&pc); Val v=unit();   /* POWMOD */
                   x=powmod(vm,R(b),R(e),R(m),&v); if (x!=X_OK) goto out;
                   SET(d,v); break; }
        case 76: { uint64_t d=rd(&pc), a=rd(&pc); Val va=R(a);   /* BITLEN: binary digits of n >= 0, bitlen(0) = 0 */
                   if (!is_intv(va)) { x=bad_type(vm); goto out; }
                   bool aneg = va.k==K_INT ? va.u.i<0 : ((BigObj*)va.u.o)->v.neg;
                   if (aneg) { x=bad_type(vm); goto out; }               /* the checker requires n : N */
                   int64_t r=0;
                   if (va.k==K_INT) { uint64_t u=(uint64_t)va.u.i; while (u) { ++r; u>>=1; } }
                   else r=(int64_t)axb_bit_length(&((BigObj*)va.u.o)->v);   /* below 2^32 * 32: fits */
                   SET(d,mk_int(r)); break; }
        case 84: { uint64_t d=rd(&pc), pr=rd(&pc), ir=rd(&pc), sr=rd(&pc), cr=rd(&pc);   /* run_program(path, input, steps, cells) */
            Val v=unit(); x=run_child(vm,R(pr),R(ir),R(sr),R(cr),&v);   /* charges the child's steps */
            if (x!=X_OK) goto out;
            SET(d,v); break; }
        case 85: { uint64_t d=rd(&pc), code=rd(&pc), n=rd(&pc); int64_t av[8], r=0;   /* APP: an app's call (app_calls) */
            if (n>8) { x=bad_type(vm); goto out; }
            bool range=false;
            for (uint64_t i=0;i<n;i++) { Val v=R(rd(&pc));
                if (!is_intv(v)) { x=bad_type(vm); goto out; }
                if (v.k==K_INT) av[i]=v.u.i; else range=true; }     /* beyond int64: outside every call's range */
            if (range || !app_call(code,av,(size_t)n,&r)) { x=fail(vm,F_RANGE); goto out; }
            SET(d,mk_int(r)); break; }
        case 83: { uint64_t d=rd(&pc), a=rd(&pc); Val va=R(a);   /* ISQRT: floor(sqrt(n)) for n >= 0 */
                   if (!is_intv(va)) { x=bad_type(vm); goto out; }
                   bool aneg = va.k==K_INT ? va.u.i<0 : ((BigObj*)va.u.o)->v.neg;
                   if (aneg) { x=bad_type(vm); goto out; }               /* the checker requires n : N */
                   if (va.k==K_INT) { SET(d,mk_int((int64_t)ax_isqrt64((uint64_t)va.u.i))); break; }
                   AxBig rb; Val v=unit();
                   if (!axb_isqrt(&rb,&((BigObj*)va.u.o)->v) || !int_result(&rb,&v)) { x=oom(vm); goto out; }
                   SET(d,v); break; }
        case 74: { uint64_t d=rd(&pc), a=rd(&pc), lo=rd(&pc), hi=rd(&pc); SeqObj *p=as_seq(R(a));   /* slice(xs, a, b) */
                   Val vl=R(lo), vh=R(hi);
                   if (!p || !is_intv(vl) || !is_intv(vh)) { x=bad_type(vm); goto out; }
                   size_t ends[2]; Val vs[2]={vl,vh};
                   for (int k=0;k<2;k++) {             /* clamp to 0 .. len: total, never !Oob */
                       Val v=vs[k];
                       bool neg = v.k==K_INT ? v.u.i<0 : ((BigObj*)v.u.o)->v.neg;
                       ends[k] = neg ? 0 : (v.k==K_INT && (uint64_t)v.u.i<p->n) ? (size_t)v.u.i : p->n;
                   }
                   size_t i0=ends[0], i1=ends[1]>ends[0]?ends[1]:ends[0];
                   if (i0==0 && i1==p->n) { SET(d,retain(R(a))); break; }   /* the whole sequence: share it */
                   SeqObj *s=seq_new(i1-i0); if (!s) { x=oom(vm); goto out; }
                   for (size_t i=i0;i<i1;i++) s->items[s->n++]=retain(seq_get(p,i));
                   SET(d,seq_val(s)); break; }
        case 86: case 73: { uint64_t d=rd(&pc), pr=rd(&pc); unsigned char *path,*bytes=NULL; size_t pn,bn=0; bool te;   /* @File[path] */
            if (!text_to_utf8(R(pr),&path,&pn,&te)) { x = te ? bad_type(vm) : oom(vm); goto out; }
            char *cpath=malloc(pn+1); int r=-1;
            if (!cpath) { free(path); x=oom(vm); goto out; }
            if (pn && !memchr(path,0,pn)) { memcpy(cpath,path,pn); cpath[pn]=0;
                r = vm->host.read_file ? vm->host.read_file(vm->host.context,cpath,&bytes,&bn) : -1; }
            else r=0;                                  /* empty path or NUL inside: cannot be a file name */
            free(cpath); free(path);
            if (r!=1) { free(bytes); x=fail(vm,r<0?F_DENY:F_IO); goto out; }
            if (op==86) {
                if (bn>MAX_SEQ) { free(bytes); x=too_big(vm,bn); goto out; }
                SeqObj *s=seq_new_kind(bn,compact_sequences?SEQ_U8:SEQ_VAL);
                if (!s) { free(bytes); x=oom(vm); goto out; }
                if (s->storage==SEQ_U8) { if (bn) memcpy(s->packed,bytes,bn); s->n=bn; }
                else for (size_t i=0;i<bn;i++) s->items[s->n++]=mk_int(bytes[i]);
                free(bytes); SET(d,seq_val(s)); break;
            }
            if (!utf8_ok(bytes,bn)) { free(bytes); x=fail(vm,F_PARSE); goto out; }
            SeqObj *t=text_from_utf8(bytes,bn); free(bytes);
            if (!t) { x=oom(vm); goto out; }
            SET(d,seq_val(t)); break; }
        case 55: case 56: {
            uint64_t d=rd(&pc), pr=rd(&pc), ar=0; size_t port;
            if(op==55) ar=rd(&pc);
            if(!is_intv(R(pr))) { x=bad_type(vm); goto out; }
            if(!small_index(R(pr),65536,&port)||!port) { x=fail(vm,F_RANGE); goto out; }
            if(op==55) {
                unsigned char *b; size_t n; bool te;
                if(!vm->host.net_send) { x=fail(vm,F_DENY); goto out; }
                if(!text_to_utf8(R(ar),&b,&n,&te)) { x=te?bad_type(vm):oom(vm); goto out; }
                if(n>65536) { free(b); x=fail(vm,F_RANGE); goto out; }
                int got=vm->host.net_send(vm->host.context,(unsigned)port,b,n); free(b);
                if(got<=0) { x=fail(vm,got<0?F_DENY:F_IO); goto out; }
                SET(d,mk_bool(true));
            } else {
                unsigned char *b=NULL; size_t n=0;
                if(!vm->host.net_recv) { x=fail(vm,F_DENY); goto out; }
                int got=vm->host.net_recv(vm->host.context,(unsigned)port,&b,&n);
                if(got<=0) { free(b); x=fail(vm,got<0?F_DENY:F_IO); goto out; }
                if(n>65536||(!b&&n)) { free(b); x=fail(vm,F_RANGE); goto out; }
                if(!utf8_ok(b,n)) { free(b); x=fail(vm,F_PARSE); goto out; }
                SeqObj *t=text_from_utf8(b,n); free(b);
                if(!t) { x=oom(vm); goto out; }
                SET(d,seq_val(t));
            }
            break; }
        case 62: case 63: case 64: {   /* relay mailbox: mbox_open / mbox_send / mbox_recv */
            uint64_t d=rd(&pc); unsigned char bytes[1232]; size_t n=0; int status=-1; uint32_t handle=0;
            if(op==62) {
                uint32_t a[3]; Val v[4];
                for(int i=0;i<4;i++) v[i]=R(rd(&pc));
                for(int i=0,k=0;i<4;i++) {
                    if(i==2) continue;
                    if(!is_intv(v[i])) {x=bad_type(vm); goto out;}
                    if(v[i].k!=K_INT||v[i].u.i<0||(uint64_t)v[i].u.i>UINT32_MAX) {x=fail(vm,F_RANGE); goto out;}
                    a[k++]=(uint32_t)v[i].u.i;
                }
                SeqObj *schema=as_seq(v[2]);
                if(!schema) {x=bad_type(vm); goto out;}
                if(schema->n!=16) {x=fail(vm,F_RANGE); goto out;}
                for(size_t i=0;i<16;i++) { size_t b;
                    if(!small_index(seq_get(schema,i),256,&b)) {x=fail(vm,F_RANGE); goto out;}
                    bytes[i]=(unsigned char)b; }
                if(vm->host.mb_open) status=vm->host.mb_open(vm->host.context,a[0],a[1],bytes,a[2],&handle);
                if(status==1) SET(d,mk_int(handle));
            } else {
                Val h=R(rd(&pc));
                if(!is_intv(h)) {x=bad_type(vm); goto out;}
                if(h.k!=K_INT||h.u.i<=0||(uint64_t)h.u.i>UINT32_MAX) {x=fail(vm,F_RANGE); goto out;}
                handle=(uint32_t)h.u.i;
                if(op==63) {
                    SeqObj *seq=as_seq(R(rd(&pc)));
                    if(!seq) {x=bad_type(vm); goto out;}
                    if(seq->n>sizeof bytes) {x=fail(vm,F_RANGE); goto out;}
                    for(size_t i=0;i<seq->n;i++) { size_t b;
                        if(!small_index(seq_get(seq,i),256,&b)) {x=fail(vm,F_RANGE); goto out;}
                        bytes[i]=(unsigned char)b; }
                    if(vm->host.mb_send) status=vm->host.mb_send(vm->host.context,handle,bytes,seq->n);
                    if(status==1) SET(d,mk_bool(true));
                } else {
                    if(vm->host.mb_recv) status=vm->host.mb_recv(vm->host.context,handle,bytes,sizeof bytes,&n);
                    if(status==1) {
                        if(n>sizeof bytes) {x=fail(vm,F_RANGE); goto out;}
                        SeqObj *seq=seq_new(n); if(!seq) {x=oom(vm); goto out;}
                        for(size_t i=0;i<n;i++) seq->items[seq->n++]=mk_int(bytes[i]);
                        SET(d,seq_val(seq));
                    }
                }
            }
            if(status!=1) {x=fail(vm,status==-1?F_DENY:status==-2?F_RANGE:status==-4?F_PARSE:status==-5?F_PENDING:F_IO); goto out;}
            break; }
        case 58: case 59: case 60: case 61: {
            uint64_t d=rd(&pc);
            unsigned char bytes[1240]; size_t n=0; int status=-1;
            uint32_t handle=0;
            if(op==58) {
                uint32_t open_args[8];
                for(size_t i=0;i<6;i++) {
                    Val a=R(rd(&pc));
                    if(!is_intv(a)) {x=bad_type(vm); goto out;}
                    if(a.k!=K_INT||a.u.i<0||(uint64_t)a.u.i>UINT32_MAX) {x=fail(vm,F_RANGE); goto out;}
                    open_args[i]=(uint32_t)a.u.i;
                }
                SeqObj *schema=as_seq(R(rd(&pc)));
                if(!schema) {x=bad_type(vm); goto out;}
                if(schema->n!=16) {x=fail(vm,F_RANGE); goto out;}
                for(size_t i=0;i<16;i++) {
                    size_t b;
                    if(!small_index(seq_get(schema,i),256,&b)) {x=fail(vm,F_RANGE); goto out;}
                    bytes[i]=(unsigned char)b;
                }
                for(size_t i=6;i<8;i++) {
                    Val a=R(rd(&pc));
                    if(!is_intv(a)) {x=bad_type(vm); goto out;}
                    if(a.k!=K_INT||a.u.i<0||(uint64_t)a.u.i>UINT32_MAX) {x=fail(vm,F_RANGE); goto out;}
                    open_args[i]=(uint32_t)a.u.i;
                }
                if(vm->host.dh_open) status=vm->host.dh_open(vm->host.context,open_args,bytes,&handle);
                if(status==1) SET(d,mk_int(handle));
            } else {
                Val h=R(rd(&pc));
                if(!is_intv(h)) {x=bad_type(vm); goto out;}
                if(h.k!=K_INT||h.u.i<=0||(uint64_t)h.u.i>UINT32_MAX) {x=fail(vm,F_RANGE); goto out;}
                handle=(uint32_t)h.u.i;
                if(op==59) {
                    SeqObj *seq=as_seq(R(rd(&pc)));
                    if(!seq) {x=bad_type(vm); goto out;}
                    if(seq->n>sizeof bytes) {x=fail(vm,F_RANGE); goto out;}
                    for(size_t i=0;i<seq->n;i++) {
                        size_t b;
                        if(!small_index(seq_get(seq,i),256,&b)) {x=fail(vm,F_RANGE); goto out;}
                        bytes[i]=(unsigned char)b;
                    }
                    if(handle>=NET_STREAM_BASE) { if(vm->host.tcp_send) status=vm->host.tcp_send(vm->host.context,handle,bytes,seq->n); }
                    else if(vm->host.dh_send) status=vm->host.dh_send(vm->host.context,handle,bytes,seq->n);
                    if(status==1) SET(d,mk_bool(true));
                } else if(op==60) {
                    size_t ms;
                    if(!small_index(R(rd(&pc)),60001,&ms)) {x=fail(vm,F_RANGE); goto out;}
                    if(handle>=NET_STREAM_BASE) { if(vm->host.tcp_recv) status=vm->host.tcp_recv(vm->host.context,handle,(unsigned)ms,bytes,sizeof bytes,&n); }
                    else if(vm->host.dh_recv) status=vm->host.dh_recv(vm->host.context,handle,(unsigned)ms,bytes,sizeof bytes,&n);
                    if(status==1) {
                        if(n>sizeof bytes) {x=fail(vm,F_RANGE); goto out;}
                        SeqObj *seq=seq_new(n); if(!seq) {x=oom(vm); goto out;}
                        for(size_t i=0;i<n;i++) seq->items[seq->n++]=mk_int(bytes[i]);
                        SET(d,seq_val(seq));
                    }
                } else {
                    if(handle>=NET_STREAM_BASE) { if(vm->host.tcp_close) status=vm->host.tcp_close(vm->host.context,handle); }
                    else if(vm->host.dh_close) status=vm->host.dh_close(vm->host.context,handle);
                    if(status==1) SET(d,mk_bool(true));
                }
            }
            if(status!=1) {x=fail(vm,status==-1?F_DENY:status==-2?F_RANGE:status==-3?F_EMPTY:status==-4?F_PARSE:F_IO); goto out;}
            break; }
        case 77: { uint64_t d=rd(&pc), a=rd(&pc), c=rd(&pc);   /* dec(Json[T], t) */
            unsigned char *b; size_t n; bool te;
            const char *desc=json_desc_of(vm,c); if (!desc) { x=oom(vm); goto out; }
            if (!text_to_utf8(R(a),&b,&n,&te)) { x = te ? bad_type(vm) : oom(vm); goto out; }
            JRead j={vm,b,b+n,0,false}; Val v=unit();
            int r=jval(&j,desc,&v);
            if (r==1) { jws(&j); if (j.p!=j.end) { release(v); r=0; } }
            free(b);
            if (r<0) { x=oom(vm); goto out; }
            if (r==0) { x=fail(vm,F_PARSE); goto out; }
            SET(d,v); break; }
        case 78: { uint64_t d=rd(&pc), mr=rd(&pc), ur=rd(&pc), hr=rd(&pc), br=rd(&pc), tr=rd(&pc);   /* http */
            Val v=unit(); x=net_http(vm,R(mr),R(ur),R(hr),R(br),R(tr),&v);
            if (x!=X_OK) goto out;
            SET(d,v); break; }
        case 79: {   /* dhmp_connect(address, timeoutMs): a stream handle for dhmp_send / dhmp_recv / dhmp_close */
            uint64_t d=rd(&pc); int status=-1;
            Val av=R(rd(&pc)), tv=R(rd(&pc)); size_t ms, port=0;
            unsigned char *h; size_t hn; bool te;
            if (!is_intv(tv)) { x=bad_type(vm); goto out; }
            if (!text_to_utf8(av,&h,&hn,&te)) { x = te ? bad_type(vm) : oom(vm); goto out; }
            /* host:port or [v6]:port; the port is required */
            size_t colon=hn; for (size_t i=hn;i>0;i--) if (h[i-1]==':') { colon=i-1; break; }
            bool okp = colon<hn && colon+1<hn && hn-colon-1<=5;
            for (size_t i=colon+1;okp && i<hn;i++) { if (h[i]<'0'||h[i]>'9') okp=false; else port=port*10+(size_t)(h[i]-'0'); }
            size_t hs=0, he=colon;
            if (okp && he>0 && h[0]=='[') { if (h[he-1]!=']') okp=false; else { hs=1; he--; } }
            if (!okp || he<=hs || he-hs>253 || memchr(h,0,hn) || !port || port>65535 || !small_index(tv,NET_MAX_MS+1,&ms) || !ms) {
                free(h); x=fail(vm,F_RANGE); goto out; }
            char *host=malloc(he-hs+1); if (!host) { free(h); x=oom(vm); goto out; }
            memcpy(host,h+hs,he-hs); host[he-hs]=0; free(h);
            uint32_t handle=0;
            if (vm->host.tcp_open) status=vm->host.tcp_open(vm->host.context,host,(unsigned)port,(unsigned)ms,&handle);
            free(host);
            if (status==1 && (handle<NET_STREAM_BASE || handle>INT32_MAX)) status=0;   /* stream handles have their own range */
            if (status!=1) { x=fail(vm,status==-1?F_DENY:status==-2?F_RANGE:F_IO); goto out; }
            SET(d,mk_int(handle)); break; }
        case 80: { uint64_t d=rd(&pc), tr=rd(&pc);   /* dhmp_serve(timeoutMs) */
            Val v=unit(); x=net_serve(vm,R(tr),&v);
            if (x!=X_OK) goto out;
            SET(d,v); break; }
        case 81: { uint64_t d=rd(&pc), ir=rd(&pc), sr=rd(&pc), hr=rd(&pc), br=rd(&pc), tr=rd(&pc);   /* dhmp_answer */
            Val v=unit(); x=net_answer(vm,R(ir),R(sr),R(hr),R(br),R(tr),&v);
            if (x!=X_OK) goto out;
            SET(d,v); break; }
        case 54: { uint64_t d=rd(&pc), a=rd(&pc), c=rd(&pc); Name dn=vm->consts[c];   /* enc(Json, v) */
            char *desc=malloc(dn.n+1); if (!desc) { x=oom(vm); goto out; }
            memcpy(desc,dn.p,dn.n); desc[dn.n]=0;
            Buf b={NULL,0,0,true}; bool ok=json_value(vm,&b,R(a),desc,0); free(desc);
            if (!b.ok) { free(b.p); x=oom(vm); goto out; }
            if (!ok) { free(b.p); x=bad_type(vm); goto out; }
            SeqObj *t=text_from_utf8(b.p,b.n); free(b.p);
            if (!t) { x=oom(vm); goto out; }
            SET(d,seq_val(t)); break; }
        case 51: case 52: { uint64_t d=rd(&pc); unsigned char *line=NULL; size_t n=0;   /* @In.line, @In.secret */
            AxReadLine reader = op==51 ? vm->host.read_line : vm->host.read_secret;
            int got = reader ? reader(vm->host.context,&line,&n) : -1;
            if (got<0) { free(line); x=fail(vm,F_DENY); goto out; }
            if (got==0) { free(line); x=fail(vm,F_EMPTY); goto out; }
            if (!utf8_ok(line,n)) { free(line); x=fail(vm,F_PARSE); goto out; }
            SeqObj *t=text_from_utf8(line,n); free(line);
            if (!t) { x=oom(vm); goto out; }
            SET(d,seq_val(t)); break; }
        case 68: case 69: case 70: { uint64_t d=rd(&pc), a=rd(&pc), b=rd(&pc);   /* BAND BOR BXOR: two's complement */
                   Val va=R(a), vb=R(b), v=unit();
                   if (!is_intv(va)||!is_intv(vb)) { x=bad_type(vm); goto out; }
                   if (va.k==K_INT && vb.k==K_INT)   /* int64 is two's complement: exact, always fits */
                       v=mk_int(op==68 ? (va.u.i&vb.u.i) : op==69 ? (va.u.i|vb.u.i) : (va.u.i^vb.u.i));
                   else {
                       AxBig p,q,r; bool ok;
                       if (!big_of(va,&p)) { x=oom(vm); goto out; }
                       if (!big_of(vb,&q)) { axb_free(&p); x=oom(vm); goto out; }
                       ok=axb_bitop(&r,&p,&q,op==68?AXB_AND:op==69?AXB_OR:AXB_XOR);
                       axb_free(&p); axb_free(&q);
                       if (!ok || !int_result(&r,&v)) { x=oom(vm); goto out; }
                   }
                   SET(d,v); break; }
        case 71: case 72: { uint64_t d=rd(&pc), a=rd(&pc), b=rd(&pc);   /* SHL a*2^k, SHR floor(a/2^k); k >= 0 */
                   Val va=R(a), vk=R(b), v=unit();
                   if (!is_intv(va)||!is_intv(vk)) { x=bad_type(vm); goto out; }
                   bool kneg = vk.k==K_INT ? vk.u.i<0 : ((BigObj*)vk.u.o)->v.neg;
                   if (kneg) { x=bad_type(vm); goto out; }           /* the checker requires k : N */
                   bool zero = va.k==K_INT && va.u.i==0;
                   bool aneg = va.k==K_INT ? va.u.i<0 : ((BigObj*)va.u.o)->v.neg;
                   uint64_t k = vk.k==K_INT ? (uint64_t)vk.u.i : UINT64_MAX;   /* a big k is beyond any value */
                   if (zero) v=mk_int(0);
                   else if (op==72 && va.k==K_INT) v=mk_int(k>=63 ? (aneg?-1:0) : va.u.i>>k);   /* arithmetic: floor */
                   else if (op==72 && k==UINT64_MAX) v=mk_int(aneg?-1:0);
                   else if (op==71 && va.k==K_INT && k<62 && va.u.i>=-(INT64_C(1)<<(62-k)) && va.u.i<(INT64_C(1)<<(62-k)))
                       v=mk_int((int64_t)((uint64_t)va.u.i<<k));
                   else {
                       /* a result of 2^32 bits or more, or past a cells budget, is resource exhaustion like a huge '*' */
                       if (op==71 && (k>=(UINT64_C(1)<<32) || !cells_fit(k/32))) { x=oom(vm); goto out; }
                       AxBig p,r; bool ok;
                       if (!big_of(va,&p)) { x=oom(vm); goto out; }
                       ok = op==71 ? axb_shl(&r,&p,k) : axb_shr(&r,&p,k);
                       axb_free(&p);
                       if (!ok || !int_result(&r,&v)) { x=oom(vm); goto out; }
                   }
                   SET(d,v); break; }
        case 67: { uint64_t d=rd(&pc), a=rd(&pc), i=rd(&pc), v=rd(&pc);   /* SETX: d = a with a[i] = v */
                   SeqObj *p=as_seq(R(a)); size_t k;
                   if (!p||!is_intv(R(i))) { x=bad_type(vm); goto out; }
                   if (!small_index(R(i),p->n,&k)) { x=fail(vm,F_OOB); goto out; }
                   Val nv=retain(R(v));
                   /* sole owner: replace in place (never store a list inside itself) */
                   if (d==a && p->h.rc==1 && !(boxed(nv) && nv.u.o==&p->h)) {
                       MEM_ADD(set_in_place,1);
                       if (!seq_replace(p,k,nv)) { release(nv); x=oom(vm); goto out; }
                       break;
                   }
                   MEM_ADD(set_copies,1); MEM_ADD(copy_elements_requested,p->n);
                   SeqObj *s=seq_new_kind(p->n,seq_copy_kind(p));
                   if (!s) { release(nv); x=oom(vm); goto out; }
                   bool ok=true;
                   /* Copy packed scalars directly when the replacement fits. Keep the
                      original promotion path otherwise: its allocation/cell behavior
                      and boxed-value ownership remain observable. Never borrow p. */
                   if ((p->storage==SEQ_U8 && byte_value(nv)) ||
                       (p->storage==SEQ_I64 && nv.k==K_INT) ||
                       (p->storage==SEQ_BIT && nv.k==K_INT && (nv.u.i==0 || nv.u.i==1))) {
                       size_t bytes=p->storage==SEQ_BIT ? (p->n+7)/8 : p->n*seq_width(p->storage);
                       memcpy(s->packed,p->packed,bytes);
                       s->n=p->n;
                       ok=seq_replace(s,k,nv); /* fitting scalar: no allocation or retain */
                   } else {
                       for (size_t j=0;ok && j<p->n;j++) ok=seq_push_copy(s,j==k?nv:seq_get(p,j));
                   }
                   release(nv);
                   if (!ok) { release(seq_val(s)); x=oom(vm); goto out; }
                   SET(d,seq_val(s)); break; }
        case 66: { uint64_t dv=rd(&pc), ds=rd(&pc), dc=rd(&pc), fn=rd(&pc);   /* cost(() -> e) */
            /* Same counting as budget: budget({steps: n}, f) succeeds iff steps <= n, and
               budget({cells: n}, f) iff cells (peak growth of live cells) <= n. */
            int64_t saved_peak=live_peak, base=live_cells; uint64_t steps0=vm->steps;
            live_peak=live_cells; track_depth++;
            Val result=unit();
            Exit cx=call_fn(vm,R(fn),NULL,0,&result);
            track_depth--;
            int64_t peak=live_peak-base; uint64_t used=vm->steps-steps0;
            live_peak = saved_peak>live_peak ? saved_peak : live_peak;
            if (cx!=X_OK) { x=cx; goto out; }
            if (used>(uint64_t)INT64_MAX) used=(uint64_t)INT64_MAX;
            SET(dv,result); SET(ds,mk_int((int64_t)used)); SET(dc,mk_int(peak>0?peak:0));
            break; }
        case 65: { uint64_t d=rd(&pc), fn=rd(&pc), sr=rd(&pc), cr=rd(&pc), mr=rd(&pc), mask=rd(&pc);   /* budget */
            if (mask==0 || mask>7) { x=bad_type(vm); goto out; }
            if (vm->nbud==MAX_BUDGETS) { x=env(vm,AX_RUN_LIMIT); goto out; }
            uint64_t lim[3]={0,0,0}; uint64_t regs3[3]={sr,cr,mr};
            for (int k=0;k<3;k++) if (mask&(UINT64_C(1)<<k)) {
                Val v=R(regs3[k]);
                if (v.k==K_INT && v.u.i>=0) lim[k]=(uint64_t)v.u.i;
                else if (v.k==K_BIG && !((BigObj*)v.u.o)->v.neg) lim[k]=UINT64_MAX;   /* beyond any machine: unlimited */
                else { x=bad_type(vm); goto out; }
            }
            Budget b; memset(&b,0,sizeof b); b.mask=(unsigned)mask;
            if (mask&B_MS) {
                if (!vm->host.clock_ms || !vm->host.clock_ms(vm->host.context,&b.t0)) { x=fail(vm,F_DENY); goto out; }
                b.ms=lim[2];
            }
            b.step_end = lim[0] > UINT64_MAX-vm->steps ? UINT64_MAX : vm->steps+lim[0];
            b.cell_end = lim[1] > (uint64_t)(INT64_MAX-live_cells) ? INT64_MAX : live_cells+(int64_t)lim[1];
            int me=vm->nbud; vm->bud[vm->nbud++]=b; budget_caps(vm); cell_trip=false;
            Val result=unit();
            Exit cx=call_fn(vm,R(fn),NULL,0,&result);
            vm->nbud=me; budget_caps(vm); cell_trip=false;
            if (cx==X_BUDGET && vm->budget_owner==me) cx=fail(vm,F_BUDGET);
            if (cx!=X_OK) { x=cx; goto out; }
            SET(d,result); break; }
        default: x=bad_type(vm); goto out;
        }
    }
out:
    /* The innermost interpreted frame names the failure's site: the last byte read belongs to the
       instruction that failed (diagnostics only; tools map it to source with axc --where). */
    if (x==X_FAIL && !vm->fail_set) { vm->fail_set=true; vm->fail_fn=fi; vm->fail_at=pc>f->code?(size_t)(pc-f->code)-1:0; }
    for (uint32_t i=0;i<f->nregs;i++) release(regs[i]);
    frame_free(vm,nframe);
    if (x!=X_OK && vm->screen_open && vm->depth<=vm->screen_depth) screen_close(vm);
    --vm->depth;
    return x;
}
#undef R
#undef SET

/* ---------------------------------------------------------------- validation */
/* SPEC[]: operand spec per opcode, generated from registry/registry.json. */
#include "axiom_registry.h"

/* ---------------------------------------------------------------- headless app host (opcode APP)
   What an app (ui_init / ui_frame / ui_touch, registry app_calls) sees when the engine runs it: 32 state
   slots, a word buffer, one W x H RGBA frame, a clock and a device with no sensors, files or location.
   The same calls on a phone go to the platform (core/native/android/direct.py); this host is the oracle
   that native app code is compared with. Settings (environment): AXIOM_APP_FRAME=WxH (default 160x128),
   AXIOM_APP_BUFFER=words (default 0: no buffer), AXIOM_APP_CLOCK_US=microseconds (the clock's first
   reading, default 0), AXIOM_APP_CLOCK_STEP_US (added after every reading, default 0), AXIOM_APP_DUMP=path (at exit: the slots, the buffer and the frame, little-endian). */
static struct { bool on; int64_t slot[32]; int64_t *buf; uint64_t words; uint32_t *frame; int64_t w, h, us, step; } app;

static void app_dump(void) {
    const char *path=getenv("AXIOM_APP_DUMP"); FILE *f;
    if (!path || !(f=fopen(path,"wb"))) return;
    fwrite(app.slot,8,32,f);
    if (app.words) fwrite(app.buf,8,(size_t)app.words,f);
    fwrite(app.frame,4,(size_t)(app.w*app.h),f);
    fclose(f);
}

static bool app_start(void) {
    if (app.on) return app.frame!=NULL;
    app.on=true; app.w=160; app.h=128;
    const char *fr=getenv("AXIOM_APP_FRAME"), *bw=getenv("AXIOM_APP_BUFFER"), *us=getenv("AXIOM_APP_CLOCK_US");
    if (fr) { long w=0,h=0; if (sscanf(fr,"%ldx%ld",&w,&h)==2 && w>=4 && h>=4 && w<=4096 && h<=4096) { app.w=w; app.h=h; } }
    if (bw) { unsigned long long n=strtoull(bw,NULL,10); if (n<=(1ull<<26)) app.words=n; }
    if (us) app.us=strtoll(us,NULL,10);
    const char *st=getenv("AXIOM_APP_CLOCK_STEP_US"); if (st) app.step=strtoll(st,NULL,10);
    app.buf=app.words?calloc((size_t)app.words,8):NULL;
    app.frame=calloc((size_t)(app.w*app.h),4);
    if (!app.frame || (app.words && !app.buf)) { free(app.frame); app.frame=NULL; return false; }
    atexit(app_dump);
    return true;
}

static bool app_call(uint64_t code, const int64_t *a, size_t n, int64_t *out) {
    (void)n;
    if (!app_start()) return false;
    *out=0;
    switch (code) {
    case AX_APP_NATIVE_GET: if ((uint64_t)a[0]>=32) { return false; } *out=app.slot[a[0]]; return true;
    case AX_APP_NATIVE_SET: if ((uint64_t)a[0]>=32) { return false; } app.slot[a[0]]=a[1]; return true;
    case AX_APP_NATIVE_LOAD: if ((uint64_t)a[0]>=app.words) { return false; } *out=app.buf[a[0]]; return true;
    case AX_APP_NATIVE_STORE: if ((uint64_t)a[0]>=app.words) { return false; } app.buf[a[0]]=a[1]; return true;
    case AX_APP_NATIVE_CLEAR: case AX_APP_NATIVE_FILL: {
        int64_t x=0,y=0,w=app.w,h=app.h; uint32_t c=(uint32_t)a[0];
        if (code==AX_APP_NATIVE_FILL) { x=a[0]; y=a[1]; w=a[2]; h=a[3]; c=(uint32_t)a[4];
            if (x<0||y<0||w<0||h<0||x>app.w||w>app.w||y>app.h||h>app.h||x+w>app.w||y+h>app.h) return false; }
        for (int64_t j=y;j<y+h;j++) for (int64_t i=x;i<x+w;i++) app.frame[j*app.w+i]=c;
        return true; }
    case AX_APP_NATIVE_FRAME: return true;                          /* one frame: always 0 */
    case AX_APP_NATIVE_MS: *out=app.us/1000; app.us+=app.step; return true;
    case AX_APP_NATIVE_US: *out=app.us; app.us+=app.step; return true;
    /* the device: nothing there (core/native/device/INTERFACE.md); arguments are still checked */
    case AX_APP_DEVICE_SENSOR_ON: if (a[0]<1||a[0]>12||a[1]<0||a[1]>200) { return false; } return true;
    case AX_APP_DEVICE_SENSOR: if (a[0]<1||a[0]>12||a[1]<0||a[1]>5) { return false; } return true;
    case AX_APP_DEVICE_SENSOR_STATE: if (a[0]<1||a[0]>12||a[1]<0||a[1]>2) { return false; } *out = a[1]==0 ? 2 : 0; return true;
    case AX_APP_DEVICE_SCREEN_STATE: case AX_APP_DEVICE_FILE_STATE: case AX_APP_DEVICE_PLACE_STATE:
        if (a[0]<0||a[0]>2) { return false; } *out = a[0]==0 ? 2 : 0; return true;
    case AX_APP_DEVICE_SCREEN: if (a[0]<0||a[0]>4) { return false; } return true;
    case AX_APP_DEVICE_FILE_SIZE: case AX_APP_DEVICE_FILE_NEXT:
        if (code==AX_APP_DEVICE_FILE_SIZE ? (a[0]<0||a[0]>999999999) : (a[0]<-1||a[0]>999999999)) { return false; }
        *out=-1; return true;
    case AX_APP_DEVICE_FILE_READ: return false;                     /* no file: a missing word faults */
    case AX_APP_DEVICE_FILE_WRITE: if (a[0]<0||a[0]>999999999||a[1]<0||a[1]>=(1<<20)) { return false; } return true;
    case AX_APP_DEVICE_FILE_DELETE: if (a[0]<0||a[0]>999999999) { return false; } return true;
    case AX_APP_DEVICE_PLACE_ON: if (a[0]<0||a[0]>1) { return false; } return true;
    case AX_APP_DEVICE_PLACE: if (a[0]<0||a[0]>5) { return false; } return true;
    }
    return false;
}
enum { NOPS = (int)(sizeof(SPEC)/sizeof(SPEC[0])) };
typedef struct { const unsigned char *p, *end; } Rd;
static bool vu(Rd *r, uint64_t *v) {           /* canonical unsigned varint, fits 63 bits */
    const unsigned char *s=r->p; *v=0; unsigned sh=0;
    while (r->p<r->end) {
        unsigned char b=*r->p++;
        if (sh>=63) return false;
        *v|=(uint64_t)(b&127u)<<sh; sh+=7;
        if (!(b&128)) return r->p-s==1 || b!=0;
    }
    return false;
}
static bool vspan(Rd *r) {                     /* canonical varint of any length */
    const unsigned char *s=r->p;
    while (r->p<r->end) { unsigned char b=*r->p++; if (!(b&128)) return r->p-s==1 || b!=0; }
    return false;
}
/* Read only already validated instructions, with exact opcode and register relationships.
   Requiring distinct roles makes the peephole safe for arbitrary well-formed bytecode,
   not only bytecode emitted by the current compiler. */
static bool fast_op(const Func *f, const unsigned char **p, uint64_t op) {
    return *p<f->end && rd(p)==op;
}
static bool distinct_regs(const uint32_t *r, size_t n) {
    for (size_t i=0;i<n;i++) for (size_t j=0;j<i;j++) if (r[i]==r[j]) return false;
    return true;
}
static void plan_loop(Func *f, const unsigned char *top) {
    FastLoop l; memset(&l,0,sizeof l); l.top=top;
    const unsigned char *p=top;
    if (!fast_op(f,&p,13)) return;
    l.cond=(uint32_t)rd(&p); l.index=(uint32_t)rd(&p); l.limit=(uint32_t)rd(&p);
    if (!fast_op(f,&p,17) || rd(&p)!=l.cond) return;
    l.end=f->code+rd(&p);
    if (!fast_op(f,&p,21)) return;
    l.item=(uint32_t)rd(&p); l.seq=(uint32_t)rd(&p);
    if (rd(&p)!=l.index || p>=f->end) return;
    if (*p==21) {
        l.kind=LOOP_SCATTER; rd(&p);
        l.old=(uint32_t)rd(&p); l.acc=(uint32_t)rd(&p);
        if (rd(&p)!=l.item || !fast_op(f,&p,28)) return;
        l.value=(uint32_t)rd(&p); l.fn=(uint32_t)rd(&p);
        if (rd(&p)!=2 || rd(&p)!=l.old) return;
        l.element=(uint32_t)rd(&p);
        if (!fast_op(f,&p,67) || rd(&p)!=l.acc || rd(&p)!=l.acc ||
            rd(&p)!=l.item || rd(&p)!=l.value) return;
    } else if (*p==1) {
        l.kind=LOOP_FILL; rd(&p);
        l.value=(uint32_t)rd(&p); const unsigned char *lit=p; skip_varint(&p);
        if (p-lit>2) return;
        uint64_t z=0;
        for (const unsigned char *q=p;q>lit;) { --q; z=(z<<7)|(*q&127u); }
        if ((z&1) || z>510) return;
        l.literal=(int64_t)(z>>1);
        if (!fast_op(f,&p,23)) return;
        l.acc=(uint32_t)rd(&p);
        if (rd(&p)!=l.acc || rd(&p)!=l.value) return;
    } else {
        l.kind=LOOP_SUM;
        if (!fast_op(f,&p,28)) return;
        l.acc=(uint32_t)rd(&p); l.fn=(uint32_t)rd(&p);
        if (rd(&p)!=2 || rd(&p)!=l.acc || rd(&p)!=l.item) return;
    }
    if (!fast_op(f,&p,5) || rd(&p)!=l.index || rd(&p)!=l.index) return;
    l.one=(uint32_t)rd(&p);
    if (!fast_op(f,&p,16) || f->code+rd(&p)!=top || p!=l.end) return;
    uint32_t r[]={l.cond,l.index,l.limit,l.item,l.seq,l.one,
                  l.kind==LOOP_FILL?l.value:l.fn,l.acc,l.old,l.value,l.element};
    if (!distinct_regs(r,l.kind==LOOP_SCATTER?11:8)) return;
    FastLoop *node=malloc(sizeof *node);
    if (node) { *node=l; node->next=f->loops; f->loops=node; }
}
static void plan_leaf(Func *f) {
    if (f->nparams!=2) return;
    const unsigned char *p=f->code;
    uint64_t op=rd(&p), dest;
    if (op==1) {
        dest=rd(&p); const unsigned char *s=p; skip_varint(&p);
        if (p-s>9) return;
        uint64_t z=0;
        for (const unsigned char *q=p;q>s;) { --q; z=(z<<7)|(*q&127u); }
        if (!fast_op(f,&p,30) || rd(&p)!=dest || p!=f->end) return;
        f->literal=(z&1)? -(int64_t)(z>>1)-1 : (int64_t)(z>>1);
        f->leaf=LEAF_INT;
    } else if (op==5) {
        dest=rd(&p); uint64_t a=rd(&p), b=rd(&p);
        if (!((a==0 && b==1)||(a==1 && b==0))) return;
        if (fast_op(f,&p,30) && rd(&p)==dest && p==f->end) f->leaf=LEAF_ADD;
    }
}
static bool validate_func(const VM *vm, Func *f) {
    size_t len=(size_t)(f->end-f->code);
    unsigned char *start=calloc(len+1,1), *target=calloc(len+1,1);
    if (!start||!target) { free(start); free(target); return false; }
    Rd r={f->code,f->end}; bool ok=true; unsigned last=0;
    while (ok && r.p<r.end) {
        start[r.p-f->code]=1;
        uint64_t op; if (!vu(&r,&op) || op==0 || op>=NOPS || !SPEC[op]) { ok=false; break; }
        last=(unsigned)op;
        uint64_t fidx=UINT64_MAX, listn=0;
        for (const char *s=SPEC[op]; ok && *s; s++) {
            uint64_t v;
            switch (*s) {
            case 'r': ok=vu(&r,&v) && v<f->nregs; break;
            case 'c': ok=vu(&r,&v) && v<vm->nconst; break;
            case 'u': ok=vu(&r,&v); break;
            case 'i': ok=vspan(&r); break;
            case 'f': ok=vu(&r,&v) && v<vm->nfunc; fidx=v; break;
            case 'j': ok=vu(&r,&v) && v<len; if (ok) target[v]=1; break;
            case 'L': ok=vu(&r,&listn) && listn<=MAX_REGS;
                      for (uint64_t i=0; ok && i<listn; i++) ok=vu(&r,&v) && v<f->nregs;
                      break;
            case 'P': ok=vu(&r,&listn) && listn<=MAX_REGS;
                      for (uint64_t i=0; ok && i<listn; i++) ok=vu(&r,&v) && v<vm->nconst && vu(&r,&v) && v<f->nregs;
                      break;
            }
        }
        if (!ok) break;
        /* static call arity: direct calls must match; closures may not capture more than the parameters */
        if ((op==29||op==33) && listn!=vm->funcs[fidx].nparams) ok=false;
        if (op==27 && listn>vm->funcs[fidx].nparams) ok=false;
    }
    if (ok && !(last==30||last==31||last==32||last==16)) ok=false;    /* no falling off the end */
    for (size_t i=0; ok && i<len; i++) if (target[i] && !start[i]) ok=false;
    if (ok && vm->fuse) {
        plan_leaf(f);
        for (size_t i=0;i<len;i++) if (start[i] && f->code[i]==13) plan_loop(f,f->code+i);
    }
    free(start); free(target); return ok;
}

/* ---------------------------------------------------------------- entry */
static char failure_name[256];
unsigned ax_run2_opcode_limit(void) { return (unsigned)NOPS; }

int ax_host_offers(const AxHost *h, unsigned service) {
    int present;
    switch (service) {
    case AX_SERVICE_OUT: present = h->write_text!=NULL; break;
    case AX_SERVICE_RND: present = h->entropy!=NULL; break;
    case AX_SERVICE_SCR: present = h->screen_begin && h->screen_read; break;
    case AX_SERVICE_IN: present = h->read_line!=NULL; break;
    case AX_SERVICE_IN_SECRET: present = h->read_secret!=NULL; break;
    case AX_SERVICE_FILE: present = h->write_file!=NULL || h->read_file!=NULL; break;
    case AX_SERVICE_CLOCK: present = h->clock_ms!=NULL; break;
    case AX_SERVICE_RELAY: present = h->mb_open && h->mb_send && h->mb_recv; break;
    case AX_SERVICE_NET: present = h->http!=NULL || h->tcp_open!=NULL || h->serve!=NULL; break;
    default: return -1;
    }
    if (present && h->offers) present = h->offers(h->context,service)>0;
    return present;
}

AxRunResult ax_run2(const unsigned char *program, size_t length, AxHost host) { return run2(program,length,host,NULL); }
static AxRunResult run2(const unsigned char *program, size_t length, AxHost host, ChildLimits *child) {
    AxRunResult result={AX_RUN_FORMAT,0,NULL,0,0,0};
    VM vm; memset(&vm,0,sizeof vm); vm.host=host;
#ifdef AX_MEMORY_STATS
    VmMemoryStats saved_stats=memory_stats;
    memset(&memory_stats,0,sizeof memory_stats);
#endif
    const char *no_compact=getenv("AXIOM_VM_NO_COMPACT");
    compact_sequences=!(no_compact && !strcmp(no_compact,"1"));
    const char *no_fusion=getenv("AXIOM_VM_NO_FUSION");
    vm.fuse=!(no_fusion && !strcmp(no_fusion,"1"));
    const char *no_fill=getenv("AXIOM_VM_NO_FILL");
    vm.fill=!(no_fill && !strcmp(no_fill,"1"));
    const char *no_pool=getenv("AXIOM_VM_NO_POOL");
    pool_on=AX_POOL_DEFAULT && !(no_pool && !strcmp(no_pool,"1"));
    const char *no_bits=getenv("AXIOM_VM_NO_BITS");
    bit_sequences=!(no_bits && !strcmp(no_bits,"1"));
    live_cells=0; cell_trip=false; track_depth=0; live_peak=0;
    if (child) {   /* the child's own limits: an outer budget no BUDGET instruction inside can catch */
        vm.stack_base=child->stack_base;
        vm.bud[0]=(Budget){B_STEPS|B_CELLS,child->steps,child->cells,0,0}; vm.nbud=1;
    }
    budget_caps(&vm);
    if (length>MAX_PROGRAM2) { result.status=AX_RUN_LIMIT; goto done; }
    Rd r={program+4,program+length}; uint64_t rev, n, entry;
    if (!vu(&r,&rev) || (rev!=2 && rev!=3)) goto done;    /* 3 = 2 plus an annex after entry (FORMAT.md) */
    /* constants: UTF-8 text, also used as record field names and failure names */
    if (!vu(&r,&n) || n>(uint64_t)(r.end-r.p)) goto done;
    vm.nconst=(size_t)n;
    vm.consts=calloc(n?n:1,sizeof(Name)); vm.texts=calloc(n?n:1,sizeof(Val));
    if (!vm.consts||!vm.texts) { result.status=AX_RUN_MEMORY; goto done; }
    for (size_t i=0;i<vm.nconst;i++) {
        uint64_t len;
        if (!vu(&r,&len) || len>(uint64_t)(r.end-r.p) || !utf8_ok(r.p,(size_t)len)) goto done;
        vm.consts[i]=(Name){r.p,(size_t)len};
        SeqObj *t=text_from_utf8(r.p,(size_t)len);
        if (!t) { result.status=AX_RUN_MEMORY; goto done; }
        vm.texts[i]=seq_val(t); r.p+=len;
    }
    if (!vu(&r,&n) || n>(uint64_t)(r.end-r.p)) goto done;
    vm.nfail=(size_t)n; vm.fail_code=calloc(n?n:1,sizeof(uint32_t)); vm.fail_name=calloc(n?n:1,sizeof(uint32_t));
    if (!vm.fail_code||!vm.fail_name) { result.status=AX_RUN_MEMORY; goto done; }
    for (size_t i=0;i<vm.nfail;i++) {
        uint64_t c, nm;
        if (!vu(&r,&c) || c<16 || c>UINT32_MAX || !vu(&r,&nm) || nm>=vm.nconst) goto done;
        vm.fail_code[i]=(uint32_t)c; vm.fail_name[i]=(uint32_t)nm;
    }
    if (!vu(&r,&n) || n==0 || n>(uint64_t)(r.end-r.p)) goto done;
    vm.nfunc=(size_t)n; vm.funcs=calloc(n,sizeof(Func));
    if (!vm.funcs) { result.status=AX_RUN_MEMORY; goto done; }
    for (size_t i=0;i<vm.nfunc;i++) {
        uint64_t np, nr, len;
        if (!vu(&r,&np) || !vu(&r,&nr) || nr>MAX_REGS || np>nr || !vu(&r,&len) || len==0 || len>(uint64_t)(r.end-r.p)) goto done;
        vm.funcs[i]=(Func){(uint32_t)np,(uint32_t)nr,r.p,r.p+len,NULL,LEAF_NONE,0}; r.p+=len;
    }
    if (!vu(&r,&entry) || entry>=vm.nfunc || vm.funcs[entry].nparams!=0) goto done;
    if (rev==3) {      /* annex: (kind > 0, length, bytes) chunks for tools; structure checked, content never read */
        while (r.p<r.end) {
            uint64_t kind, len;
            if (!vu(&r,&kind) || kind==0 || !vu(&r,&len) || len>(uint64_t)(r.end-r.p)) goto done;
            r.p+=len;
        }
    }
    if (r.p!=r.end) goto done;
    for (size_t i=0;i<vm.nfunc;i++) {
        result.instruction=i;
        if (!validate_func(&vm,&vm.funcs[i])) goto done;
    }
    /* Validated: attach the native realization made from exactly these bytes, if any. */
    if (!child) nat_entries=nat_bails=nat_budget_outs=0;
    if (!child && g_native && ax_native_matches(g_native,program,length) && g_native->nfn) {
        vm.natfn=calloc(vm.nfunc,sizeof *vm.natfn); vm.natgate=calloc(vm.nfunc,sizeof *vm.natgate);
        if (!vm.natfn||!vm.natgate) { free(vm.natfn); free(vm.natgate); vm.natfn=NULL; vm.natgate=NULL; }
        else for (size_t i=0;i<g_native->nfn;i++) {
            const AxNatFn *nf=&g_native->fns[i];
            if (nf->func<vm.nfunc && nf->nparams==vm.funcs[nf->func].nparams && nf->nparams<=NAT_MAX_PARAMS)
                vm.natfn[nf->func]=nf;
        }
    }
    /* Validated: execute. */
    Val ret=unit();
    Exit x=exec(&vm,(uint32_t)entry,NULL,0,&ret);
    release(ret);
    if (child) {
        child->steps_used=vm.steps;
        /* Only the inherited limit (bud[0]) can unwind out of exec: a child's own budget() is caught at
           its BUDGET instruction and becomes the child's !Budget. Attribute by owner, then by kind. */
        if (x==X_BUDGET && vm.budget_owner==0) { child->out_steps = vm.steps>child->steps; child->out_cells = !child->out_steps; }
    }
    screen_close(&vm);
    result.instruction=0;
    if (x==X_OK) result.status=AX_RUN_OK;
    else if (x==X_ENV) result.status=vm.env;
    else if (x==X_BUDGET) result.status=AX_RUN_LIMIT;      /* unreachable: the owner is always on the stack */
    else {
        result.status=AX_RUN_FAILURE;
        if (vm.failure>=1 && vm.failure<=AX_REG_FAILURE_COUNT) snprintf(failure_name,sizeof failure_name,"%s",AX_REG_FAILURE_NAME[vm.failure]);
        else {
            snprintf(failure_name,sizeof failure_name,"!F%u",(unsigned)vm.failure);
            for (size_t i=0;i<vm.nfail;i++) if (vm.fail_code[i]==vm.failure) {
                Name nm=vm.consts[vm.fail_name[i]]; size_t k=nm.n<sizeof failure_name-1?nm.n:sizeof failure_name-1;
                memcpy(failure_name,nm.p,k); failure_name[k]=0;
            }
        }
        result.failure=failure_name;
        if (vm.fail_set) { result.failure_site=1; result.failure_function=vm.fail_fn; result.failure_offset=vm.fail_at; }
    }
done:
    for (size_t i=0;i<vm.nconst && vm.texts;i++) release(vm.texts[i]);
    if (vm.funcs) for (size_t i=0;i<vm.nfunc;i++) {
        FastLoop *l=vm.funcs[i].loops;
        while (l) { FastLoop *next=l->next; free(l); l=next; }
    }
    if (vm.jdesc) { for (size_t i=0;i<vm.nconst;i++) free(vm.jdesc[i]); free(vm.jdesc); }
    free(vm.consts); free(vm.texts); free(vm.funcs); free(vm.fail_code); free(vm.fail_name);
    free(vm.natfn); free(vm.natgate);
    frames_drop(&vm);
    pool_drain();
#ifdef AX_MEMORY_STATS
    memory_report(child!=NULL);
    memory_stats=saved_stats;
#endif
    return result;
}
