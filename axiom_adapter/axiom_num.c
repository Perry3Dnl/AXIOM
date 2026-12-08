#include "axiom_num.h"
#include <stdlib.h>
#include <string.h>

void axb_free(AxBig *a) { free(a->d); a->d = NULL; a->n = 0; a->neg = false; }
static bool reserve(AxBig *r, size_t n) {
    r->d = calloc(n ? n : 1, sizeof(uint32_t)); r->n = n; r->neg = false;
    return r->d != NULL;
}
static void trim(AxBig *a) {
    while (a->n && !a->d[a->n - 1]) --a->n;
    if (!a->n) a->neg = false;
}
bool axb_from_i64(AxBig *r, int64_t v) {
    if (!reserve(r, 2)) return false;
    uint64_t m = v < 0 ? (uint64_t)0 - (uint64_t)v : (uint64_t)v;
    r->d[0] = (uint32_t)m; r->d[1] = (uint32_t)(m >> 32); r->neg = v < 0;
    trim(r); return true;
}
bool axb_copy(AxBig *r, const AxBig *a) {
    if (!reserve(r, a->n)) return false;
    if (a->n) memcpy(r->d, a->d, a->n * sizeof(uint32_t));
    r->neg = a->neg; return true;
}
bool axb_to_i64(const AxBig *a, int64_t *out) {
    if (a->n > 2) return false;
    uint64_t m = 0;
    if (a->n > 0) m = a->d[0];
    if (a->n > 1) m |= (uint64_t)a->d[1] << 32;
    if (!a->neg) { if (m > (uint64_t)INT64_MAX) return false; *out = (int64_t)m; return true; }
    if (m > (uint64_t)INT64_MAX + 1) return false;
    *out = m == (uint64_t)INT64_MAX + 1 ? INT64_MIN : -(int64_t)m;
    return true;
}
static int cmp_mag(const AxBig *a, const AxBig *b) {
    if (a->n != b->n) return a->n < b->n ? -1 : 1;
    for (size_t i = a->n; i > 0; --i)
        if (a->d[i-1] != b->d[i-1]) return a->d[i-1] < b->d[i-1] ? -1 : 1;
    return 0;
}
int axb_cmp(const AxBig *a, const AxBig *b) {
    if (a->neg != b->neg) return a->neg ? -1 : 1;
    int c = cmp_mag(a, b);
    return a->neg ? -c : c;
}
/* |a| + |b| */
static bool add_mag(AxBig *r, const AxBig *a, const AxBig *b) {
    size_t n = (a->n > b->n ? a->n : b->n) + 1;
    if (!reserve(r, n)) return false;
    uint64_t carry = 0;
    for (size_t i = 0; i < n; ++i) {
        uint64_t s = carry + (i < a->n ? a->d[i] : 0) + (i < b->n ? b->d[i] : 0);
        r->d[i] = (uint32_t)s; carry = s >> 32;
    }
    trim(r); return true;
}
/* |a| - |b| with |a| >= |b| */
static bool sub_mag(AxBig *r, const AxBig *a, const AxBig *b) {
    if (!reserve(r, a->n)) return false;
    int64_t borrow = 0;
    for (size_t i = 0; i < a->n; ++i) {
        int64_t s = (int64_t)a->d[i] - (i < b->n ? b->d[i] : 0) - borrow;
        borrow = s < 0; r->d[i] = (uint32_t)(s + (borrow ? ((int64_t)1 << 32) : 0));
    }
    trim(r); return true;
}
static bool signed_add(AxBig *r, const AxBig *a, bool aneg, const AxBig *b, bool bneg) {
    if (aneg == bneg) { if (!add_mag(r, a, b)) return false; r->neg = aneg && r->n; return true; }
    int c = cmp_mag(a, b);
    if (c >= 0) { if (!sub_mag(r, a, b)) return false; r->neg = aneg && r->n; }
    else { if (!sub_mag(r, b, a)) return false; r->neg = bneg && r->n; }
    return true;
}
bool axb_add(AxBig *r, const AxBig *a, const AxBig *b) { return signed_add(r, a, a->neg, b, b->neg); }
bool axb_sub(AxBig *r, const AxBig *a, const AxBig *b) { return signed_add(r, a, a->neg, b, !b->neg && b->n); }
bool axb_mul(AxBig *r, const AxBig *a, const AxBig *b) {
    /* Select storage and work from the actual operands, not a language width.
       A zero product needs no limb loop; one-limb products fit a CPU word.
       Keep the existing arbitrary-width path for all larger operands. */
    if (!a->n || !b->n) return reserve(r, 0);
    if (a->n == 1 && b->n == 1) {
        uint64_t product = (uint64_t)a->d[0] * b->d[0];
        size_t n = (product >> 32) ? 2 : 1;
        if (!reserve(r, n)) return false;
        r->d[0] = (uint32_t)product;
        if (n == 2) r->d[1] = (uint32_t)(product >> 32);
        r->neg = a->neg != b->neg;
        return true;
    }
    if (a->n > SIZE_MAX / sizeof(uint32_t) - b->n) return false;
    if (!reserve(r, a->n + b->n)) return false;
    for (size_t i = 0; i < a->n; ++i) {
        uint64_t carry = 0;
        for (size_t j = 0; j < b->n; ++j) {
            uint64_t t = (uint64_t)a->d[i] * b->d[j] + r->d[i+j] + carry;
            r->d[i+j] = (uint32_t)t; carry = t >> 32;
        }
        size_t k = i + b->n;
        while (carry) { uint64_t t = (uint64_t)r->d[k] + carry; r->d[k++] = (uint32_t)t; carry = t >> 32; }
    }
    r->neg = a->neg != b->neg; trim(r); return true;
}
static size_t bit_length(const AxBig *a) {
    if (!a->n) return 0;
    size_t bits = (a->n - 1) * 32; uint32_t top = a->d[a->n - 1];
    while (top) { ++bits; top >>= 1; }
    return bits;
}
size_t axb_bit_length(const AxBig *a) { return bit_length(a); }
uint64_t ax_isqrt64(uint64_t n) {
    if (n < 2) return n;
#if defined(__GNUC__) && (defined(__x86_64__) || defined(__aarch64__)) && !defined(AX_NO_HW_SQRT)
    /* The processor's square root instruction gives a guess within 1 of the answer (the double is
       rounded twice); the two loops below then make it exact, whatever the guess was. */
    double d = (double)n, s;
#if defined(__x86_64__)
    __asm__("sqrtsd %1, %0" : "=x"(s) : "x"(d));
#else
    __asm__("fsqrt %d0, %d1" : "=w"(s) : "w"(d));
#endif
    uint64_t r = s >= 4294967295.0 ? 4294967295u : (uint64_t)s;   /* floor(sqrt(n)) < 2^32 */
    while (r * r > n) r--;
    while (r < 4294967295u && (r + 1) * (r + 1) <= n) r++;
    return r;
#else
    /* Newton from above: x0 = 2^ceil(bits/2) >= sqrt(n); x(k+1) = (x + n/x) / 2 decreases strictly
       until it reaches floor(sqrt(n)), then would not decrease. Integers only. */
    unsigned bits = 0; uint64_t u = n;
    while (u) { ++bits; u >>= 1; }
    uint64_t x = (uint64_t)1 << ((bits + 1) / 2);   /* bits <= 64: x <= 2^32 */
    for (;;) {
        uint64_t y = (x + n / x) / 2;                /* x <= 2^32, n/x < 2^64 - 2^32: no wrap */
        if (y >= x) return x;
        x = y;
    }
#endif
}
/* Shared normalized division kernel. All scratch and quotient storage is
   supplied by the caller; return the normalization shift for a requested
   remainder. Inputs remain immutable. b has at least two limbs, a >= b. */
static unsigned div_normalized(uint32_t *quotient, uint32_t *u, uint32_t *v,
                               const AxBig *a, const AxBig *b) {
    size_t n=b->n, digits=a->n-n+1;
    unsigned shift=0;
    for (uint32_t top=b->d[n-1]; !(top&UINT32_C(0x80000000)); top<<=1) ++shift;
    uint64_t carry=0;
    for (size_t i=0;i<n;++i) {
        uint64_t x=((uint64_t)b->d[i]<<shift)|carry;
        v[i]=(uint32_t)x; carry=x>>32;
    }
    carry=0;
    for (size_t i=0;i<a->n;++i) {
        uint64_t x=((uint64_t)a->d[i]<<shift)|carry;
        u[i]=(uint32_t)x; carry=x>>32;
    }
    u[a->n]=(uint32_t)carry;
    const uint64_t base=UINT64_C(1)<<32;
    for (size_t jj=digits;jj>0;--jj) {
        size_t j=jj-1;
        uint64_t estimate, remainder;
        if (u[j+n]==v[n-1]) {
            estimate=base-1;
            remainder=(uint64_t)u[j+n-1]+v[n-1];
        } else {
            uint64_t top=((uint64_t)u[j+n]<<32)|u[j+n-1];
            estimate=top/v[n-1]; remainder=top%v[n-1];
        }
        while (remainder<base &&
               estimate*v[n-2] > (remainder<<32)+u[j+n-2]) {
            --estimate; remainder+=v[n-1];
        }
        uint64_t borrow=0;
        for (size_t i=0;i<n;++i) {
            uint64_t product=estimate*v[i]+borrow;
            uint32_t low=(uint32_t)product, old=u[j+i];
            u[j+i]=old-low;
            borrow=(product>>32)+(old<low);
        }
        bool negative=(uint64_t)u[j+n]<borrow;
        u[j+n]-=(uint32_t)borrow;
        if (negative) {
            --estimate;
            uint64_t add=0;
            for (size_t i=0;i<n;++i) {
                uint64_t sum=(uint64_t)u[j+i]+v[i]+add;
                u[j+i]=(uint32_t)sum; add=sum>>32;
            }
            u[j+n]+=(uint32_t)add;
        }
        if (quotient) quotient[j]=(uint32_t)estimate;
    }
    return shift;
}
bool axb_isqrt(AxBig *r, const AxBig *a) {
    if (a->n <= 2) {                                 /* fits in 64 bits */
        uint64_t m = a->n ? a->d[0] : 0;
        if (a->n > 1) m |= (uint64_t)a->d[1] << 32;
        /* sqrt(UINT64_MAX) fits a single 32-bit limb. */
        uint32_t root = (uint32_t)ax_isqrt64(m);
        if (!reserve(r, root ? 1 : 0)) return false;
        if (root) r->d[0] = root;
        return true;
    }
    /* Use the leading 63 or 64 bits to construct a tighter upper bound.
       For k=(bits-63)/2 and t=floor(a/2^(2k)),
       a < (t+1)*2^(2k) <= (isqrt(t)+1)^2*2^(2k).
       Thus x=(isqrt(t)+1)*2^k starts strictly above sqrt(a).
       The remaining Newton steps use the entire input exactly. */
    size_t bits=bit_length(a), k=(bits-63)/2;
    size_t cut=2*k, word=cut/32;
    unsigned offset=(unsigned)(cut%32);
    uint64_t top=(uint64_t)a->d[word]>>offset;
    if (word+1<a->n) top|=(uint64_t)a->d[word+1]<<(32-offset);
    if (offset && word+2<a->n) top|=(uint64_t)a->d[word+2]<<(64-offset);
    uint64_t seed=(ax_isqrt64(top)+1)<<(k%32);
    size_t low=k/32, n=low+((seed>>32) ? 2 : 1);
    AxBig x;
    if (!reserve(&x,n)) return false;
    x.d[low]=(uint32_t)seed;
    if (seed>>32) x.d[low+1]=(uint32_t)(seed>>32);
    /* Every estimate stays >= floor(sqrt(a)), whose bit length is ceil(bits/2).
       This bounds all three scratch spans once, even if x loses a limb.
       Newton only consumes the quotient: no remainder is constructed. */
    size_t root_words=((bits/2+bits%2)-1)/32+1;
    size_t limit=SIZE_MAX/sizeof(uint32_t);
    if (a->n>=limit) { axb_free(&x); *r=(AxBig){0}; return false; }
    size_t ucap=a->n+1, vcap=x.n, qcap=a->n-root_words+1;
    if (vcap>limit-ucap || qcap>limit-ucap-vcap) {
        axb_free(&x); *r=(AxBig){0}; return false;
    }
    uint32_t *workspace=malloc((ucap+vcap+qcap)*sizeof *workspace);
    if (!workspace) { axb_free(&x); *r=(AxBig){0}; return false; }
    uint32_t *u=workspace, *divisor=u+ucap, *quotient=divisor+vcap;
    for (;;) {
        AxBig q={a->n-x.n+1,quotient,false};
        div_normalized(quotient,u,divisor,a,&x);
        trim(&q);
        if (cmp_mag(&q,&x)>=0) {
            free(workspace); *r=x; return true;
        }
        /* x <- floor((x+q)/2). The sum may have one extra carry bit,
           but the average cannot grow. Add low-to-high, then shift
           high-to-low using that carry without allocating a sum. */
        uint64_t carry=0;
        for (size_t i=0;i<x.n;++i) {
            uint64_t v=(uint64_t)x.d[i]+(i<q.n ? q.d[i] : 0)+carry;
            x.d[i]=(uint32_t)v; carry=v>>32;
        }
        for (size_t i=x.n;i>0;--i) {
            uint32_t v=x.d[i-1];
            x.d[i-1]=(v>>1)|((uint32_t)carry<<31);
            carry=v&1u;
        }
        trim(&x);
    }
}
/* Magnitude division in base 2^32. Inputs are normalized; b != 0.
   Multi-limb divisors use normalized quotient-digit estimates and correction,
   rather than visiting every numerator bit. All intermediates fit uint64_t. */
bool axb_divmod_trunc(AxBig *q, AxBig *r, const AxBig *a, const AxBig *b) {
    int order = cmp_mag(a,b);
    if (order < 0) {
        if (!reserve(q,0)) return false;
        if (!axb_copy(r,a)) { axb_free(q); return false; }
        return true;
    }
    if (order == 0) {
        if (!reserve(q,1)) return false;
        if (!reserve(r,0)) { axb_free(q); return false; }
        q->d[0]=1; q->neg=a->neg!=b->neg;
        return true;
    }
    if (a->n<=2) {
        uint64_t av=a->d[0], bv=b->d[0];
        if (a->n==2) av|=(uint64_t)a->d[1]<<32;
        if (b->n==2) bv|=(uint64_t)b->d[1]<<32;
        if (!reserve(q,2)) return false;
        if (!reserve(r,2)) { axb_free(q); return false; }
        uint64_t quotient=av/bv, remainder=av%bv;
        q->d[0]=(uint32_t)quotient; q->d[1]=(uint32_t)(quotient>>32);
        r->d[0]=(uint32_t)remainder; r->d[1]=(uint32_t)(remainder>>32);
    } else if (b->n==1) {
        if (!reserve(q,a->n)) return false;
        if (!reserve(r,1)) { axb_free(q); return false; }
        uint64_t remainder=0;
        for (size_t i=a->n;i>0;--i) {
            uint64_t digit=(remainder<<32)|a->d[i-1];
            q->d[i-1]=(uint32_t)(digit/b->d[0]);
            remainder=digit%b->d[0];
        }
        r->d[0]=(uint32_t)remainder;
    } else {
        size_t n=b->n, digits=a->n-n+1;
        if (!reserve(q,digits)) return false;
        if (!reserve(r,n)) { axb_free(q); return false; }
        /* The remainder buffer is not needed until quotient estimation ends.
           Use its owned storage for the normalized divisor first, then replace
           those limbs with the denormalized remainder. Inputs stay immutable. */
        if (a->n>=SIZE_MAX/sizeof(uint32_t)) {
            axb_free(q); axb_free(r); return false;
        }
        uint32_t *u=malloc((a->n+1)*sizeof *u);
        if (!u) { axb_free(q); axb_free(r); return false; }
        uint32_t *v=r->d;
        unsigned shift=div_normalized(q->d,u,v,a,b);
        for (size_t i=0;i<n;++i)
            r->d[i]=shift ? (u[i]>>shift)|(u[i+1]<<(32-shift)) : u[i];
        free(u);
    }
    q->neg=a->neg!=b->neg; trim(q);
    r->neg=a->neg; trim(r);
    return true;
}
/* Divide an owned magnitude by all its powers of two, in place. */
static size_t strip_twos(AxBig *a) {
    size_t words=0;
    while (words<a->n && !a->d[words]) ++words;
    if (words==a->n) return 0; /* caller normally excludes zero */
    unsigned bits=0;
    uint32_t low=a->d[words];
    while (!(low&1u)) { ++bits; low>>=1; }
    size_t count=a->n-words;
    for (size_t i=0;i<count;++i) {
        uint32_t lo=a->d[i+words];
        uint32_t hi=i+words+1<a->n ? a->d[i+words+1] : 0;
        a->d[i]=bits ? (lo>>bits)|(hi<<(32-bits)) : lo;
    }
    a->n=count; trim(a);
    return words*32+bits;
}
/* Nonnegative GCD: two owned work buffers, no quotient/remainder allocation
   per iteration. Switch to hardware Euclid once both magnitudes fit uint64_t. */
bool axb_gcd(AxBig *r, const AxBig *a, const AxBig *b) {
    AxBig x,y;
    if (!axb_copy(&x,a)) return false;
    if (!axb_copy(&y,b)) { axb_free(&x); return false; }
    x.neg=y.neg=false;
    if (!x.n) { axb_free(&x); *r=y; return true; }
    if (!y.n) { axb_free(&y); *r=x; return true; }
    size_t xs=strip_twos(&x), ys=strip_twos(&y), common=xs<ys ? xs:ys;
    for (;;) {
        if (x.n<=2 && y.n<=2) {
            uint64_t xv=x.d[0], yv=y.d[0];
            if (x.n==2) xv|=(uint64_t)x.d[1]<<32;
            if (y.n==2) yv|=(uint64_t)y.d[1]<<32;
            while (yv) { uint64_t t=xv%yv; xv=yv; yv=t; }
            x.d[0]=(uint32_t)xv;
            if (x.n==2) x.d[1]=(uint32_t)(xv>>32);
            trim(&x);
            break;
        }
        int order=cmp_mag(&x,&y);
        if (!order) break;
        if (order>0) { AxBig tmp=x; x=y; y=tmp; }
        /* y -= x, with y > x. Reuse y's original allocation. */
        uint64_t borrow=0;
        for (size_t i=0;i<y.n;++i) {
            uint64_t sub=(i<x.n ? (uint64_t)x.d[i]:0)+borrow;
            uint32_t old=y.d[i];
            y.d[i]=(uint32_t)((uint64_t)old-sub);
            borrow=(uint64_t)old<sub;
        }
        trim(&y);
        strip_twos(&y);
    }
    axb_free(&y);
    if (!common) { *r=x; return true; }
    bool ok=axb_shl(r,&x,(uint64_t)common);
    axb_free(&x);
    return ok;
}
bool axb_from_zigzag(AxBig *r, const unsigned char *p, size_t len) {
    size_t limbs = (len * 7 + 31) / 32 + 1;
    if (!reserve(r, limbs)) return false;
    for (size_t i = 0; i < len; ++i) {
        uint32_t v = p[i] & 127u; size_t bit = i * 7;
        r->d[bit / 32] |= v << (bit % 32);
        if (bit % 32 > 25) r->d[bit / 32 + 1] |= v >> (32 - bit % 32);
    }
    bool odd = r->d[0] & 1u;
    if (odd) for (size_t i = 0; i < limbs; ++i) if (++r->d[i]) break;      /* z + 1 */
    for (size_t i = 0; i < limbs; ++i)                                      /* >> 1 */
        r->d[i] = (r->d[i] >> 1) | (i + 1 < limbs ? r->d[i+1] << 31 : 0);
    trim(r); r->neg = odd && r->n; return true;
}
bool axb_to_decimal(const AxBig *a, char **out, size_t *len) {
    AxBig t;
    if (!axb_copy(&t, a)) return false;
    size_t cap = t.n * 10 + 2;
    char *s = malloc(cap);
    if (!s) { axb_free(&t); return false; }
    size_t k = 0;
    if (!t.n) s[k++] = '0';
    while (t.n) {               /* divide by 10^9 per round */
        uint64_t rem = 0;
        for (size_t i = t.n; i > 0; --i) {
            uint64_t cur = (rem << 32) | t.d[i-1];
            t.d[i-1] = (uint32_t)(cur / 1000000000u); rem = cur % 1000000000u;
        }
        while (t.n && !t.d[t.n - 1]) --t.n;
        for (int j = 0; j < 9; ++j) {
            s[k++] = (char)('0' + rem % 10); rem /= 10;
            if (!t.n && !rem) break;
        }
    }
    if (a->neg) s[k++] = '-';
    for (size_t i = 0; i < k / 2; ++i) { char c = s[i]; s[i] = s[k-1-i]; s[k-1-i] = c; }
    axb_free(&t); *out = s; *len = k; return true;
}
bool axb_from_decimal(AxBig *r, const char *s, size_t len) {
    bool neg = len && s[0] == '-';
    size_t i = neg ? 1 : 0;
    /* Input is a validated decimal digit sequence. Leading zeros need no
       magnitude storage. Four bits per remaining digit is a safe upper bound. */
    while (i < len && s[i] == '0') ++i;
    size_t digits = len - i;
    if (!digits) return reserve(r, 0);
    if (!reserve(r, digits / 8 + 1)) return false;
    r->n = 0;
    /* Nine decimal digits fit one uint32_t. Each limb update fits uint64_t:
       (2^32-1)*10^9 + (10^9-1). The total value is not word-width limited. */
    size_t chunk = digits % 9;
    if (!chunk) chunk = 9;
    while (i < len) {
        uint32_t scale = 1, part = 0;
        for (size_t j = 0; j < chunk; ++j) {
            part = part * 10 + (uint32_t)(s[i++] - '0');
            scale *= 10;
        }
        uint64_t carry = part;
        for (size_t k = 0; k < r->n; ++k) {
            uint64_t t = (uint64_t)r->d[k] * scale + carry;
            r->d[k] = (uint32_t)t; carry = t >> 32;
        }
        if (carry) r->d[r->n++] = (uint32_t)carry;
        chunk = 9;
    }
    r->neg = neg && r->n; return true;
}


/* ---- bitwise operations: infinite two's complement (a negative value has infinitely many leading 1 bits) */
/* Nonnegative operands need neither sign extension nor conversion.
   Separate the common span from the tail so the compiler can vectorize. */
static bool bitop_positive(AxBig *r,const AxBig *a,const AxBig *b,int op) {
    if (a->n<b->n) { const AxBig *t=a; a=b; b=t; }
    size_t n=op==AXB_AND ? b->n : a->n;
    if (!reserve(r,n)) return false;
    switch (op) {
    case AXB_AND:
        for (size_t i=0;i<b->n;++i) r->d[i]=a->d[i]&b->d[i];
        break;
    case AXB_OR:
        for (size_t i=0;i<b->n;++i) r->d[i]=a->d[i]|b->d[i];
        break;
    default:
        for (size_t i=0;i<b->n;++i) r->d[i]=a->d[i]^b->d[i];
        break;
    }
    if (n>b->n) memcpy(r->d+b->n,a->d+b->n,(n-b->n)*sizeof(uint32_t));
    trim(r); return true;
}
/* Generate two's-complement digits from a preselected sign mask.
   The carry is zero for a nonnegative operand. */
static uint32_t twos_digit(const AxBig *a,size_t i,uint32_t mask,uint64_t *carry) {
    uint32_t m=i<a->n ? a->d[i] : 0;
    uint64_t v=(uint64_t)(m^mask)+*carry;
    *carry=v>>32;
    return (uint32_t)v;
}
bool axb_bitop(AxBig *r, const AxBig *a, const AxBig *b, int op) {
    if (!a->neg && !b->neg) return bitop_positive(r,a,b,op);
    size_t max=a->n>b->n ? a->n : b->n;
    if (max>=SIZE_MAX/sizeof(uint32_t)) { *r=(AxBig){0}; return false; }
    size_t len=max+1;
    if (!reserve(r,len)) return false;
    uint64_t ac=a->neg,bc=b->neg;
    uint32_t am=a->neg ? UINT32_MAX : 0, bm=b->neg ? UINT32_MAX : 0;
    for (size_t i=0;i<len;++i) {
        uint32_t x=twos_digit(a,i,am,&ac), y=twos_digit(b,i,bm,&bc);
        r->d[i]=op==AXB_AND ? (x&y) : op==AXB_OR ? (x|y) : (x^y);
    }
    bool neg=(r->d[len-1]>>31)!=0;
    if (neg) {
        uint64_t carry=1;
        for (size_t i=0;i<len;++i) {
            uint64_t v=(uint64_t)(uint32_t)~r->d[i]+carry;
            r->d[i]=(uint32_t)v; carry=v>>32;
        }
    }
    r->neg=neg; trim(r); return true;
}
bool axb_shl(AxBig *r, const AxBig *a, uint64_t k) {
    if (!a->n) return reserve(r, 0);
    uint64_t limbs = k / 32; unsigned bits = (unsigned)(k % 32);
    if (limbs > (SIZE_MAX / sizeof(uint32_t)) - a->n - 1) return false;
    size_t n = a->n + (size_t)limbs + 1;
    if (!reserve(r, n)) return false;
    for (size_t i = 0; i < a->n; ++i) {
        uint64_t v = (uint64_t)a->d[i] << bits;
        r->d[i + limbs] |= (uint32_t)v; r->d[i + limbs + 1] |= (uint32_t)(v >> 32);
    }
    r->neg = a->neg; trim(r); return true;
}
bool axb_shr(AxBig *r, const AxBig *a, uint64_t k) {      /* floor(a / 2^k) */
    uint64_t limbs = k / 32; unsigned bits = (unsigned)(k % 32);
    bool lost = false;                                       /* a nonzero bit was shifted out */
    for (size_t i = 0; i < a->n && i < limbs; ++i) lost |= a->d[i] != 0;
    if (limbs < a->n && bits) lost |= (a->d[limbs] & ((1u << bits) - 1)) != 0;
    size_t n = limbs < a->n ? a->n - (size_t)limbs : 0;
    if (!reserve(r, n + 1)) return false;
    for (size_t i = 0; i < n; ++i) {
        uint64_t lo = a->d[i + limbs], hi = i + limbs + 1 < a->n ? a->d[i + limbs + 1] : 0;
        r->d[i] = (uint32_t)(((hi << 32) | lo) >> bits);
    }
    if (a->neg && lost) {                                    /* -m >> k = -(ceil(m / 2^k)) */
        uint64_t carry = 1;
        for (size_t i = 0; i <= n && carry; ++i) { uint64_t s = (uint64_t)r->d[i] + carry; r->d[i] = (uint32_t)s; carry = s >> 32; }
    }
    r->neg = a->neg; r->n = n + 1; trim(r); return true;
}

/* ---- modular exponentiation */
/* r = x mod |m| with 0 <= r < |m| (m != 0); x is consumed.
   Only the remainder escapes; no quotient buffer is needed. */
static bool mod_abs(AxBig *r, AxBig *x, const AxBig *mabs) {
    int order=cmp_mag(x,mabs);
    if (order<0 && !x->neg) { *r=*x; return true; }
    AxBig t;
    if (order==0) {
        axb_free(x);
        return reserve(r,0);
    }
    if (order<0) {
        bool ok=sub_mag(r,mabs,x);
        axb_free(x);
        return ok;
    }
    if (mabs->n==1) {
        uint64_t rem=0;
        for (size_t i=x->n;i>0;--i)
            rem=((rem<<32)|x->d[i-1])%mabs->d[0];
        if (x->neg && rem) rem=mabs->d[0]-rem;
        x->d[0]=(uint32_t)rem; x->n=rem?1:0; x->neg=false;
        *r=*x; return true;
    }
    size_t n=mabs->n;
    if (x->n>=SIZE_MAX/sizeof(uint32_t)) { axb_free(x); return false; }
    uint32_t *u=malloc((x->n+1)*sizeof *u);
    if (!u) { axb_free(x); return false; }
    if (!reserve(&t,n)) { free(u); axb_free(x); return false; }
    unsigned shift=div_normalized(NULL,u,t.d,x,mabs);
    for (size_t i=0;i<n;++i)
        t.d[i]=shift ? (u[i]>>shift)|(u[i+1]<<(32-shift)) : u[i];
    free(u);
    t.neg=x->neg; axb_free(x); trim(&t);
    if (t.neg) { bool ok=sub_mag(r,mabs,&t); axb_free(&t); return ok; }
    *r=t; return true;
}
/* A modulus fitting one limb bounds every reduced product below 2^64.
   Neither the base nor the exponent needs to fit a machine word. */
static bool powmod_limb(AxBig *r,const AxBig *b,const AxBig *e,uint32_t m) {
    uint64_t base=0;
    for (size_t i=b->n;i>0;--i)
        base=((base<<32)|b->d[i-1])%m;
    if (b->neg && base) base=m-base;
    uint64_t acc=base;
    if (base>1) {
        for (size_t bit=bit_length(e)-1;bit>0;--bit) {
            size_t i=bit-1;
            acc=(acc*acc)%m;
            if ((e->d[i/32]>>(i%32))&1u) acc=(acc*base)%m;
            if (!acc) break;
        }
    }
    if (!reserve(r,acc?1:0)) return false;
    if (acc) r->d[0]=(uint32_t)acc;
    return true;
}
bool axb_powmod(AxBig *r, const AxBig *b, const AxBig *e, const AxBig *m) {
    /* b^e mod |m| by square-and-multiply, most significant bit of e first; every intermediate is below m^2. */
    AxBig mabs, base, acc, t;
    if (m->n==1 && m->d[0]==1) return reserve(r,0);
    if (!e->n) return axb_from_i64(r,1);
    if (m->n==1) return powmod_limb(r,b,e,m->d[0]);
    mabs=*m; /* Borrow the immutable magnitude for this call. */
    mabs.neg = false;
    if (!axb_copy(&t, b)) { return false; }
    if (!mod_abs(&base, &t, &mabs)) { return false; }
    /* The leading exponent bit is known to be one. Start with base
       rather than computing 1^2 mod m and 1*base mod m. */
    if (!base.n || (base.n==1 && base.d[0]==1)) {
        *r=base; return true;
    }
    if (bit_length(e)==1) { *r=base; return true; }
    if (!axb_copy(&acc,&base)) { axb_free(&base); return false; }
    for (size_t bit = bit_length(e)-1; bit > 0; --bit) {
        size_t i = bit - 1;
        if (!axb_mul(&t, &acc, &acc)) goto fail;
        axb_free(&acc);
        if (!mod_abs(&acc, &t, &mabs)) goto fail0;
        if ((e->d[i / 32] >> (i % 32)) & 1u) {
            if (!axb_mul(&t, &acc, &base)) goto fail;
            axb_free(&acc);
            if (!mod_abs(&acc, &t, &mabs)) goto fail0;
        }
    }
    axb_free(&base);
    *r = acc; return true;
fail:
    axb_free(&acc);
fail0:
    axb_free(&base); return false;
}
