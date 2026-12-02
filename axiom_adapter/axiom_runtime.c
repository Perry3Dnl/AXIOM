#include "axiom_runtime.h"
#include "axiom_memory.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>

enum { MAX_SLOTS=1024, MAX_CONSTANTS=1024, MAX_PROGRAM=4*1024*1024, MAX_CAP=6, MAX_INPUTS=2 };
typedef enum { V_NONE, V_INT, V_BOOL, V_TEXT, V_NULL } Type;
/* Integer representations, selected by the runtime; the meaning is always the exact integer.
   I_SMALL: native int64, no allocation.  I_LIT: borrowed zigzag varint literal too large for int64.
   I_STORED: pool allocation [sign byte][little-endian magnitude, no trailing zero bytes].
   Text is always a pool allocation. Every pool allocation made by the runtime is written completely
   right after allocation (invariant), so the runtime reads it through ax_read_established. */
typedef enum { I_SMALL, I_LIT, I_STORED } IntForm;
typedef struct {
    Type type;
    IntForm form;
    int64_t small;
    const unsigned char *lit;
    size_t lit_length;
    bool boolean, owned;
    AxRef ref;
    size_t length;
} Value;
typedef struct { const unsigned char *p, *end; } Reader;
typedef struct { unsigned id, inputs, outputs; Type input[MAX_INPUTS]; Type output; } Contract;
static const Contract registry[MAX_CAP] = {
    {1,1,1,{V_INT},V_BOOL},          /* core.even */
    {2,1,1,{V_BOOL},V_TEXT},         /* text.boolean */
    {3,1,0,{V_TEXT},V_NONE},         /* host.write_text */
    {4,0,0,{V_NONE},V_NONE},         /* core.finish */
    {5,2,1,{V_INT,V_INT},V_INT},     /* core.add: exact integer addition */
    {6,1,1,{V_INT},V_TEXT}           /* text.decimal: canonical decimal text */
};
/* Execution model: the program is validated completely once (validate). Execution then decodes the
   same immutable bytes with unchecked readers: every property they would check (canonical lengths,
   bounds, capability availability, slot initialization, operand types) was already established.
   A materialized instruction list was measured to cost 184 bytes per instruction (26x the program
   size) for straight-line programs; it is deferred until instructions can repeat. */

static bool varspan(Reader *r, const unsigned char **start, size_t *length) {
    *start=r->p;
    while(r->p<r->end) {
        unsigned char b=*r->p++;
        if(!(b&128)) {
            *length=(size_t)(r->p-*start);
            return *length==1 || b!=0; /* Reject noncanonical leading zeros. */
        }
    }
    return false;
}
static bool small(Reader *r, size_t *value) {
    const unsigned char *p; size_t n;
    if(!varspan(r,&p,&n)) return false;
    size_t v=0;
    for(size_t i=n;i>0;i--) {
        size_t digit=p[i-1]&127u;
        if(v>(SIZE_MAX-digit)/128) return false;
        v=v*128+digit;
    }
    *value=v; return true;
}
static bool utf8_valid(const unsigned char *p,size_t n) {
    size_t i=0;
    while(i<n) {
        unsigned b=p[i++]; if(b<128) continue;
        unsigned count, value, minimum;
        if(b>=0xc2 && b<=0xdf) {count=1; value=b&31; minimum=0x80;}
        else if(b>=0xe0 && b<=0xef) {count=2;value=b&15;minimum=0x800;}
        else if(b>=0xf0 && b<=0xf4) {count=3;value=b&7;minimum=0x10000;}
        else return false;
        if(count>n-i) return false;
        for(unsigned j=0;j<count;j++) {
            b=p[i++]; if((b&0xc0)!=0x80) return false;
            value=(value<<6)|(b&63);
        }
        if(value<minimum || value>0x10ffff || (value>=0xd800 && value<=0xdfff)) return false;
    }
    return true;
}
static const Contract *contract(size_t id) {
    return id>=1 && id<=MAX_CAP ? &registry[id-1] : NULL;
}
/* Literal integers are resolved once at preparation: up to 9 varint bytes (63 bits) fit int64. */
static void literal_value(const unsigned char *p, size_t n, Value *v) {
    v->type=V_INT;
    if(n<=9) {
        uint64_t z=0;
        for(size_t i=n;i>0;i--) z=(z<<7)|(p[i-1]&127u);
        v->form=I_SMALL;
        v->small=(z&1) ? -(int64_t)(z>>1)-1 : (int64_t)(z>>1);
    } else { v->form=I_LIT; v->lit=p; v->lit_length=n; }
}
/* Validation of one argument: slot arguments are checked against the slot types established so far. */
static bool validate_argument(Reader *r, const Type *types, size_t ns, size_t nc, Type *type) {
    if(r->p==r->end) return false;
    unsigned tag=*r->p++; size_t index; const unsigned char *p; size_t n;
    switch(tag) {
    case 0: if(!small(r,&index)||index>=ns||types[index]==V_NONE) return false; *type=types[index]; return true;
    case 1: if(!varspan(r,&p,&n)) return false; *type=V_INT; return true;
    case 2: if(!small(r,&index)||index>=nc) return false; *type=V_TEXT; return true;
    case 3: case 4: *type=V_BOOL; return true;
    case 5: *type=V_NULL; return true;
    default: return false;
    }
}
static AxRunStatus validate(Reader r, size_t ns, size_t nc, const bool *required, size_t *at) {
    Type *types=calloc(ns?ns:1,sizeof(Type));
    if(!types) return AX_RUN_MEMORY;
    AxRunStatus status=AX_RUN_FORMAT; size_t index=0;
    while(r.p<r.end) {
        *at=index++;
        size_t length,id,destination=0;
        if(!small(&r,&length)||length>(size_t)(r.end-r.p)) goto done;
        Reader record={r.p,r.p+length}; r.p+=length;
        if(!small(&record,&id)) goto done;
        const Contract *c=contract(id);
        if(!c||!required[id]) {status=AX_RUN_CAPABILITY; goto done;}
        if(c->outputs && (!small(&record,&destination)||destination>=ns)) goto done;
        for(unsigned k=0;k<c->inputs;k++) {
            Type t;
            if(!validate_argument(&record,types,ns,nc,&t)) goto done;
            if(t!=c->input[k]) {status=AX_RUN_TYPE; goto done;}
        }
        if(record.p!=record.end) goto done;
        if(id==4) { status = r.p==r.end ? AX_RUN_OK : AX_RUN_FORMAT; goto done; }
        if(c->outputs) types[destination]=c->output;
    }
done:
    free(types); return status;
}
/* Unchecked readers for validated bytes only. */
static size_t fast_uint(const unsigned char **p) {
    size_t v=0; unsigned shift=0;
    for(;;) { unsigned char b=*(*p)++; v|=(size_t)(b&127u)<<shift; if(!(b&128)) return v; shift+=7; }
}
static void fast_argument(const unsigned char **p, const Value *slots, const Value *constants, Value *out) {
    unsigned tag=*(*p)++;
    switch(tag) {
    case 0: *out=slots[fast_uint(p)]; break;
    case 1: {
        const unsigned char *start=*p; while(*(*p)++&128) {}
        memset(out,0,sizeof(*out)); literal_value(start,(size_t)(*p-start),out); return;
    }
    case 2: *out=constants[fast_uint(p)]; break;
    default: memset(out,0,sizeof(*out)); out->type=V_BOOL; out->boolean=(tag==4); return;
    }
    out->owned=false;
}

/* ---------------- exact integers beyond int64: sign + little-endian magnitude bytes ---------------- */
typedef struct { unsigned char *d; size_t n; bool neg; } Big;
static void big_normalize(Big *b) {
    while(b->n && !b->d[b->n-1]) --b->n;
    if(!b->n) b->neg=false;
}
static bool big_alloc(Big *b, size_t n) {
    b->d=calloc(n?n:1,1); b->n=n; b->neg=false; return b->d!=NULL;
}
static bool big_from_small(int64_t x, Big *b) {
    if(!big_alloc(b,8)) return false;
    uint64_t mag = x<0 ? (uint64_t)0-(uint64_t)x : (uint64_t)x;
    for(int i=0;i<8;i++) b->d[i]=(unsigned char)(mag>>(8*i));
    b->neg=x<0; big_normalize(b); return true;
}
/* Decode a zigzag varint literal: z even -> z/2, z odd -> -(z+1)/2. */
static bool big_from_literal(const unsigned char *p, size_t len, Big *b) {
    if(len > (SIZE_MAX-16)/7) return false;
    size_t bytes=(len*7+7)/8+1;
    if(!big_alloc(b,bytes)) return false;
    for(size_t i=0;i<len;i++) {
        unsigned v=p[i]&127u; size_t bit=i*7;
        for(unsigned k=0;k<7;k++) if(v&(1u<<k)) b->d[(bit+k)/8]|=(unsigned char)(1u<<((bit+k)%8));
    }
    bool odd=b->d[0]&1;
    if(odd) { for(size_t i=0;i<bytes;i++) { if(++b->d[i]) break; } }
    for(size_t i=0;i<bytes;i++)
        b->d[i]=(unsigned char)((b->d[i]>>1) | (i+1<bytes ? (b->d[i+1]&1)<<7 : 0));
    b->neg=odd; big_normalize(b); return true;
}
static AxRunStatus big_load(AxMemory *m, const Value *v, Big *b) {
    if(v->form==I_SMALL) return big_from_small(v->small,b) ? AX_RUN_OK : AX_RUN_MEMORY;
    if(v->form==I_LIT) return big_from_literal(v->lit,v->lit_length,b) ? AX_RUN_OK : AX_RUN_MEMORY;
    if(!big_alloc(b,v->length)) return AX_RUN_MEMORY;
    if(ax_read_established(m,v->ref,0,b->d,v->length)!=AX_OK) return AX_RUN_MEMORY;
    b->neg=b->d[0]!=0;
    memmove(b->d,b->d+1,v->length-1); b->n=v->length-1;
    big_normalize(b); return AX_RUN_OK;
}
/* Store a result in the smallest representation that holds it exactly. */
static AxRunStatus big_store(AxMemory *m, const Big *b, Value *out) {
    out->type=V_INT;
    if(b->n<=8) {
        uint64_t mag=0;
        for(size_t i=b->n;i>0;i--) mag=(mag<<8)|b->d[i-1];
        if(!b->neg && mag<=(uint64_t)INT64_MAX) { out->form=I_SMALL; out->small=(int64_t)mag; return AX_RUN_OK; }
        if(b->neg && mag<=(uint64_t)INT64_MAX+1) {
            out->form=I_SMALL; out->small = mag==(uint64_t)INT64_MAX+1 ? INT64_MIN : -(int64_t)mag;
            return AX_RUN_OK;
        }
    }
    out->form=I_STORED; out->length=1+b->n;
    if(ax_allocate(m,out->length,&out->ref)!=AX_OK) return AX_RUN_MEMORY;
    unsigned char sign=b->neg?1:0;
    if(ax_write(m,out->ref,0,&sign,1)!=AX_OK ||
       (b->n && ax_write(m,out->ref,1,b->d,b->n)!=AX_OK)) { ax_release(m,out->ref); return AX_RUN_MEMORY; }
    out->owned=true; return AX_RUN_OK;
}
static int mag_compare(const Big *a, const Big *b) {
    if(a->n!=b->n) return a->n<b->n ? -1 : 1;
    for(size_t i=a->n;i>0;i--) if(a->d[i-1]!=b->d[i-1]) return a->d[i-1]<b->d[i-1] ? -1 : 1;
    return 0;
}
static bool big_add(const Big *a, const Big *b, Big *r) {
    size_t n=(a->n>b->n?a->n:b->n)+1;
    if(!big_alloc(r,n)) return false;
    if(a->neg==b->neg) {
        unsigned carry=0;
        for(size_t i=0;i<n;i++) {
            unsigned s=carry+(i<a->n?a->d[i]:0)+(i<b->n?b->d[i]:0);
            r->d[i]=(unsigned char)s; carry=s>>8;
        }
        r->neg=a->neg;
    } else {
        const Big *big=a,*sm=b;
        if(mag_compare(a,b)<0) { big=b; sm=a; }
        int borrow=0;
        for(size_t i=0;i<n;i++) {
            int s=(i<big->n?big->d[i]:0)-(i<sm->n?sm->d[i]:0)-borrow;
            borrow=s<0; r->d[i]=(unsigned char)(s+(borrow?256:0));
        }
        r->neg=big->neg;
    }
    big_normalize(r); return true;
}
static AxRunStatus text_store(AxMemory *m, const unsigned char *bytes, size_t n, Value *out) {
    out->type=V_TEXT; out->length=n;
    if(ax_allocate(m,n,&out->ref)!=AX_OK) return AX_RUN_MEMORY;
    if(ax_write(m,out->ref,0,bytes,n)!=AX_OK) { ax_release(m,out->ref); return AX_RUN_MEMORY; }
    out->owned=true; return AX_RUN_OK;
}
/* Canonical decimal: optional '-', no leading zeros, "0" for zero. */
static AxRunStatus decimal(AxMemory *m, const Value *v, Value *out) {
    if(v->form==I_SMALL) {
        unsigned char buf[24]; size_t k=sizeof(buf);
        uint64_t mag = v->small<0 ? (uint64_t)0-(uint64_t)v->small : (uint64_t)v->small;
        do { buf[--k]=(unsigned char)('0'+mag%10); mag/=10; } while(mag);
        if(v->small<0) buf[--k]='-';
        return text_store(m,buf+k,sizeof(buf)-k,out);
    }
    Big b={0}; AxRunStatus s=big_load(m,v,&b);
    if(s!=AX_RUN_OK) { free(b.d); return s; }
    unsigned char *digits=malloc(b.n*3+2);
    if(!digits) { free(b.d); return AX_RUN_MEMORY; }
    size_t k=0;
    while(b.n) { /* b is a private copy: divide it by 10 in place */
        unsigned rem=0;
        for(size_t i=b.n;i>0;i--) { unsigned cur=rem*256+b.d[i-1]; b.d[i-1]=(unsigned char)(cur/10); rem=cur%10; }
        digits[k++]=(unsigned char)('0'+rem);
        while(b.n && !b.d[b.n-1]) --b.n;
    }
    if(b.neg) digits[k++]='-';
    for(size_t i=0;i<k/2;i++) { unsigned char t=digits[i]; digits[i]=digits[k-1-i]; digits[k-1-i]=t; }
    s=text_store(m,digits,k,out);
    free(digits); free(b.d); return s;
}
static AxRunStatus int_even(AxMemory *m, const Value *v, bool *even) {
    if(v->form==I_SMALL) { *even=!(v->small&1); return AX_RUN_OK; }
    if(v->form==I_LIT) {
        /* Zigzag encoding: parity is determined by the first byte's two lowest bits. */
        unsigned first=v->lit[0];
        *even=(((first>>1)+(first&1))&1)==0; return AX_RUN_OK;
    }
    unsigned char low; /* stored values are never zero (zero is I_SMALL), so byte 1 exists */
    if(ax_read_established(m,v->ref,1,&low,1)!=AX_OK) return AX_RUN_MEMORY;
    *even=!(low&1); return AX_RUN_OK;
}
static AxRunStatus add(AxMemory *m, const Value *a, const Value *b, Value *out) {
    if(a->form==I_SMALL && b->form==I_SMALL) {
        int64_t x=a->small, y=b->small;
        if(!((y>0 && x>INT64_MAX-y) || (y<0 && x<INT64_MIN-y))) {
            out->type=V_INT; out->form=I_SMALL; out->small=x+y; return AX_RUN_OK;
        }
    }
    Big p={0},q={0},r={0}; AxRunStatus s;
    if((s=big_load(m,a,&p))==AX_RUN_OK && (s=big_load(m,b,&q))==AX_RUN_OK)
        s = big_add(&p,&q,&r) ? big_store(m,&r,out) : AX_RUN_MEMORY;
    free(p.d); free(q.d); free(r.d); return s;
}
static AxRunStatus write_text(AxMemory *m, AxHost host, const Value *t) {
    unsigned char local[512], *text = t->length<=sizeof(local) ? local : malloc(t->length);
    if(!text) return AX_RUN_MEMORY;
    AxRunStatus s=AX_RUN_OK;
    if(ax_read_established(m,t->ref,0,text,t->length)!=AX_OK) s=AX_RUN_MEMORY;
    else if(!host.write_text(host.context,text,t->length)) s=AX_RUN_OUTPUT;
    if(text!=local) free(text);
    return s;
}
static AxRunStatus perform(unsigned id, const Value *in, Value *out, AxMemory *m, AxHost host) {
    switch(id) {
    case 1: out->type=V_BOOL; return int_even(m,&in[0],&out->boolean);
    case 2: return in[0].boolean ? text_store(m,(const unsigned char*)"true",4,out)
                                 : text_store(m,(const unsigned char*)"false",5,out);
    case 3: return write_text(m,host,&in[0]);
    case 5: return add(m,&in[0],&in[1],out);
    case 6: return decimal(m,&in[0],out);
    default: return AX_RUN_OK;
    }
}
/* Execute validated bytes: no format, type, capability or bounds checks. */
static AxRunStatus execute(Reader r, Value *slots, const Value *constants,
                           AxMemory *memory, AxHost host, size_t *at) {
    const unsigned char *p=r.p;
    for(size_t index=0;;index++) {
        fast_uint(&p);                                   /* record length: not needed */
        unsigned id=(unsigned)fast_uint(&p);
        if(id==4) { *at=index; return AX_RUN_OK; }
        const Contract *c=&registry[id-1];
        size_t destination = c->outputs ? fast_uint(&p) : 0;
        Value in[MAX_INPUTS], out;
        memset(&out,0,sizeof(out));
        for(unsigned k=0;k<c->inputs;k++) fast_argument(&p,slots,constants,&in[k]);
        AxRunStatus s=perform(id,in,&out,memory,host);
        if(s!=AX_RUN_OK) { *at=index; return s; }
        if(c->outputs) {
            /* Inputs were fully consumed above, so replacing the destination is safe. */
            if(slots[destination].owned) ax_release(memory,slots[destination].ref);
            slots[destination]=out;
        }
    }
}

AxRunResult ax_run(const unsigned char *program,size_t length,AxHost host) {
    AxRunResult result={AX_RUN_FORMAT,0,NULL,0,0,0};
    AxMemory *memory=NULL;
    Value *slots=NULL,*constants=NULL;
    size_t nc=0,ns=0,allocated_constants=0;
    if(!program||!host.write_text) return result;
    if(length>MAX_PROGRAM) {result.status=AX_RUN_LIMIT;return result;}
    if(length>=4 && !memcmp(program,"AXM\2",4)) return ax_run2(program,length,host);
    if(length<4||memcmp(program,"AXM\1",4)) return result;
    Reader r={program+4,program+length}; size_t abi;
    if(!small(&r,&abi)||abi!=1||!small(&r,&ns)||ns>MAX_SLOTS||
       !small(&r,&nc)||nc>MAX_CONSTANTS) return result;
    slots=calloc(ns?ns:1,sizeof(Value)); constants=calloc(nc?nc:1,sizeof(Value));
    if(!slots||!constants||ax_memory_create(64,4096,2048,&memory)!=AX_OK) {
        result.status=AX_RUN_MEMORY; goto cleanup;
    }
    for(size_t i=0;i<nc;i++) {
        size_t n;
        if(r.p==r.end||*r.p++!=1||!small(&r,&n)||n>(size_t)(r.end-r.p)||
           !utf8_valid(r.p,n)) goto cleanup;
        if(text_store(memory,r.p,n,&constants[i])!=AX_RUN_OK) {result.status=AX_RUN_MEMORY;goto cleanup;}
        ++allocated_constants;
        r.p+=n;
    }
    size_t required_count,previous=0;
    bool required[MAX_CAP+1]={false};
    if(!small(&r,&required_count)) goto cleanup;
    if(required_count>MAX_CAP) {result.status=AX_RUN_CAPABILITY;goto cleanup;}
    for(size_t i=0;i<required_count;i++) {
        size_t id,revision;
        if(!small(&r,&id)||!small(&r,&revision)) goto cleanup;
        if(!contract(id)||id<=previous||revision!=1) {result.status=AX_RUN_CAPABILITY;goto cleanup;}
        required[id]=true; previous=id;
    }
    /* Establish the complete program once, before any external effect. */
    result.status=validate(r,ns,nc,required,&result.instruction);
    if(result.status!=AX_RUN_OK) goto cleanup;
    result.status=execute(r,slots,constants,memory,host,&result.instruction);
cleanup:
    if(memory) {
        for(size_t i=0;i<ns;i++) if(slots&&slots[i].owned) ax_release(memory,slots[i].ref);
        for(size_t i=0;i<allocated_constants;i++) ax_release(memory,constants[i].ref);
    }
    ax_memory_destroy(memory); free(slots); free(constants); return result;
}

const char *ax_run_issue(AxRunStatus status) {
    switch(status) {
    case AX_RUN_OK:return "OK";
    case AX_RUN_FORMAT:return "F_PROGRAM_FORMAT";
    case AX_RUN_CAPABILITY:return "F_CAPABILITY_UNAVAILABLE";
    case AX_RUN_TYPE:return "F_VALUE_TYPE";
    case AX_RUN_MEMORY:return "F_MEMORY_UNAVAILABLE";
    case AX_RUN_OUTPUT:return "F_HOST_OUTPUT";
    case AX_RUN_LIMIT:return "F_RESOURCE_LIMIT";
    case AX_RUN_FAILURE:return "F_SEMANTIC_FAILURE";
    case AX_RUN_HOST:return "F_HOST_FAULT";
    default:return "F_RUNTIME";
    }
}
