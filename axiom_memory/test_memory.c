#include "axiom_memory.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

#define OK(expr) assert((expr) == AX_OK)

static void fragmented_growth(void) {
    AxMemory *m; OK(ax_memory_create(4, 8, 8, &m));
    AxRef a, blocker, hole;
    OK(ax_allocate(m, 4, &a)); OK(ax_allocate(m, 4, &blocker));
    OK(ax_allocate(m, 4, &hole));
    OK(ax_write(m,a,0,"ABCD",4)); OK(ax_write(m,blocker,0,"KEEP",4));
    size_t before, blocker_before, after;
    OK(ax_debug_block(m,a,0,&before));
    OK(ax_debug_block(m,blocker,0,&blocker_before));
    OK(ax_release(m,hole)); OK(ax_resize(m,a,12));
    OK(ax_debug_block(m,a,0,&after)); assert(before == after);
    OK(ax_debug_block(m,a,1,&after)); assert(after != before + 1);
    OK(ax_debug_block(m,blocker,0,&after)); assert(after == blocker_before);
    char buf[13] = {0};
    OK(ax_read(m,a,0,buf,4)); assert(memcmp(buf,"ABCD",4)==0);
    OK(ax_write(m,a,4,"EFGHIJKL",8)); OK(ax_read(m,a,0,buf,12));
    assert(memcmp(buf,"ABCDEFGHIJKL",12)==0);
    OK(ax_read(m,blocker,0,buf,4)); assert(memcmp(buf,"KEEP",4)==0);
    size_t free_before=ax_free_blocks(m); OK(ax_resize(m,a,5));
    assert(ax_free_blocks(m)==free_before+1);
    OK(ax_resize(m,a,8));
    assert(ax_read(m,a,5,buf,1)==AX_F_UNINITIALIZED);
    OK(ax_resize(m,a,12));
    assert(ax_read(m,a,8,buf,1)==AX_F_UNINITIALIZED);
    printf("PASS fragmented growth and local shrink; existing blocks unchanged\n");
    ax_memory_destroy(m);
}

static void safe_reuse(void) {
    AxMemory *m; OK(ax_memory_create(8, 2, 2, &m));
    AxRef old, replacement; char out[8];
    OK(ax_allocate(m,8,&old)); OK(ax_write(m,old,0,"SECRET!!",8));
    size_t b1,b2; OK(ax_debug_block(m,old,0,&b1)); OK(ax_release(m,old));
    OK(ax_allocate(m,8,&replacement)); OK(ax_debug_block(m,replacement,0,&b2));
    assert(b1==b2); assert(old.slot==replacement.slot);
    assert(old.generation!=replacement.generation);
    assert(ax_write(m,old,0,"X",1)==AX_F_INVALID_REFERENCE);
    assert(ax_resize(m,old,16)==AX_F_INVALID_REFERENCE);
    assert(ax_release(m,old)==AX_F_INVALID_REFERENCE);
    memset(out,'?',sizeof(out));
    assert(ax_read(m,replacement,0,out,8)==AX_F_UNINITIALIZED);
    assert(memcmp(out,"????????",8)==0);
    OK(ax_write(m,replacement,0,"NEW",3));
    assert(ax_read(m,replacement,0,out,4)==AX_F_UNINITIALIZED);
    assert(memcmp(out,"????????",8)==0);
    OK(ax_read(m,replacement,0,out,3)); assert(memcmp(out,"NEW",3)==0);
    printf("PASS block reuse, stale references and read-before-write protection\n");
    ax_memory_destroy(m);
}

static void failure_atomicity(void) {
    AxMemory *m; OK(ax_memory_create(4,2,2,&m));
    AxRef a,b; OK(ax_allocate(m,4,&a)); OK(ax_write(m,a,0,"LIVE",4));
    OK(ax_allocate(m,4,&b));
    assert(ax_resize(m,a,8)==AX_F_NO_MEMORY);
    size_t n; OK(ax_length(m,a,&n)); assert(n==4);
    char out[4]; OK(ax_read(m,a,0,out,4)); assert(memcmp(out,"LIVE",4)==0);
    assert(ax_free_blocks(m)==0);
    assert(ax_read(m,a,SIZE_MAX,out,1)==AX_F_BOUNDS);
    assert(ax_write(m,a,1,"x",SIZE_MAX)==AX_F_BOUNDS);
    OK(ax_release(m,b));
    assert(ax_resize(m,a,SIZE_MAX)==AX_F_NO_MEMORY);
    assert(ax_allocate(m,12,&b)==AX_F_NO_MEMORY);
    OK(ax_allocate(m,4,&b)); /* Failed allocation returned its slot. */
    printf("PASS failed growth preserves contents, length and allocation state\n");
    ax_memory_destroy(m);
}

static void empty_allocations(void) {
    AxMemory *m; OK(ax_memory_create(3,3,2,&m));
    AxRef a; OK(ax_allocate(m,0,&a)); assert(ax_free_blocks(m)==3);
    OK(ax_read(m,a,0,NULL,0)); OK(ax_write(m,a,0,NULL,0));
    OK(ax_resize(m,a,7)); assert(ax_free_blocks(m)==0);
    OK(ax_resize(m,a,0)); assert(ax_free_blocks(m)==3);
    OK(ax_resize(m,a,1)); char out;
    assert(ax_read(m,a,0,&out,1)==AX_F_UNINITIALIZED);
    OK(ax_release(m,a)); assert(ax_free_blocks(m)==3);
    printf("PASS empty values and shrink-to-zero/regrow\n");
    ax_memory_destroy(m);
}

static unsigned rng=741;
static unsigned random_value(void) { rng=rng*1664525u+1013904223u; return rng; }
static void model_check(void) {
    AxMemory *m; OK(ax_memory_create(7,64,8,&m));
    AxRef refs[6]; size_t sizes[6]={0};
    unsigned char values[6][128]={{0}}, initialized[6][128]={{0}};
    for(size_t i=0;i<6;i++) OK(ax_allocate(m,0,&refs[i]));
    for(size_t step=0;step<10000;step++) {
        size_t i=random_value()%6, action=random_value()%3;
        if(action==0) {
            size_t wanted=random_value()%128;
            AxStatus s=ax_resize(m,refs[i],wanted);
            if(s==AX_OK) {
                if(wanted<sizes[i]) memset(initialized[i]+wanted,0,sizes[i]-wanted);
                sizes[i]=wanted;
            } else assert(s==AX_F_NO_MEMORY);
        } else if(action==1 && sizes[i]) {
            size_t pos=random_value()%sizes[i]; unsigned char v=(unsigned char)random_value();
            OK(ax_write(m,refs[i],pos,&v,1)); values[i][pos]=v; initialized[i][pos]=1;
        } else {
            for(size_t j=0;j<sizes[i];j++) {
                unsigned char v=0; AxStatus s=ax_read(m,refs[i],j,&v,1);
                if(initialized[i][j]) { assert(s==AX_OK); assert(v==values[i][j]); }
                else assert(s==AX_F_UNINITIALIZED);
            }
        }
        size_t used=0;
        for(size_t j=0;j<6;j++) used+=sizes[j]/7+(sizes[j]%7!=0);
        assert(ax_free_blocks(m)+used==64);
    }
    for(size_t i=0;i<6;i++) OK(ax_release(m,refs[i]));
    assert(ax_free_blocks(m)==64);
    printf("PASS 10000 deterministic model-check steps and block accounting\n");
    ax_memory_destroy(m);
}

int main(void) {
    fragmented_growth(); safe_reuse(); failure_atomicity();
    empty_allocations(); model_check();
    puts("All AXIOM memory prototype tests passed."); return 0;
}
