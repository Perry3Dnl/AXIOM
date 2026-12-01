#include <jni.h>
#include "axiom_runtime.h"
#include "axiom_native.h"
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <sys/random.h>
#include <time.h>

#define OUTPUT_CAP (256u*1024u)
typedef struct {
    unsigned char *output;
    size_t written;
    const unsigned char *input;
    size_t length, position;
    int overflow;
} AndroidHost;

static int write_text(void *context,const unsigned char *p,size_t n) {
    AndroidHost *h=context;
    if(n>OUTPUT_CAP-h->written) { h->overflow=1; return 0; }
    memcpy(h->output+h->written,p,n); h->written+=n; return 1;
}
static int read_line(void *context,unsigned char **p,size_t *n) {
    AndroidHost *h=context;
    if(h->position==h->length) return 0;
    size_t start=h->position;
    while(h->position<h->length && h->input[h->position]!='\n') h->position++;
    *n=h->position-start;
    if(h->position<h->length) h->position++;
    if(*n && h->input[start+*n-1]=='\r') --*n;
    *p=malloc(*n?*n:1);
    if(!*p) return -1;
    memcpy(*p,h->input+start,*n); return 1;
}
static int entropy(void *context,unsigned char *p,size_t n) {
    (void)context;
    while(n) {
        ssize_t got=getrandom(p,n,0);
        if(got<0 && errno==EINTR) continue;
        if(got<=0) return 0;
        p+=(size_t)got; n-=(size_t)got;
    }
    return 1;
}
static int clock_ms(void *context,uint64_t *ms) {
    (void)context; struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)) return 0;
    *ms=(uint64_t)t.tv_sec*1000u+(uint64_t)t.tv_nsec/1000000u; return 1;
}
JNIEXPORT jobject JNICALL Java_nl_perry3d_axiom_NativeEngine_run(
    JNIEnv *env,jclass cls,jbyteArray code,jbyteArray input) {
    (void)cls;
    jsize cn=(*env)->GetArrayLength(env,code), in=(*env)->GetArrayLength(env,input);
    if(cn>4*1024*1024 || in>64*1024) return NULL;
    jbyte *cp=(*env)->GetByteArrayElements(env,code,NULL);
    if(!cp) return NULL;
    jbyte *ip=(*env)->GetByteArrayElements(env,input,NULL);
    if(!ip) { (*env)->ReleaseByteArrayElements(env,code,cp,JNI_ABORT); return NULL; }
    AndroidHost h={0}; h.output=malloc(OUTPUT_CAP); h.input=(unsigned char*)ip; h.length=(size_t)in;
    if(!h.output) {
        (*env)->ReleaseByteArrayElements(env,code,cp,JNI_ABORT);
        (*env)->ReleaseByteArrayElements(env,input,ip,JNI_ABORT); return NULL;
    }
    AxHost host={0}; host.context=&h; host.write_text=write_text;
    host.read_line=read_line; host.entropy=entropy; host.clock_ms=clock_ms;
    ax_native_attach(NULL);
    AxRunResult r=ax_run((unsigned char*)cp,(size_t)cn,host);
    const char *issue=r.status==AX_RUN_OK ? "" : r.failure ? r.failure : ax_run_issue(r.status);
    if(h.overflow) issue="Output limit (256 KiB)";
    jbyteArray out=(*env)->NewByteArray(env,(jsize)h.written);
    jbyteArray err=(*env)->NewByteArray(env,(jsize)strlen(issue));
    jobject result=NULL;
    if(out && err) {
        (*env)->SetByteArrayRegion(env,out,0,(jsize)h.written,(const jbyte*)h.output);
        (*env)->SetByteArrayRegion(env,err,0,(jsize)strlen(issue),(const jbyte*)issue);
        jclass rc=(*env)->FindClass(env,"nl/perry3d/axiom/NativeEngine$Result");
        if(rc) {
            jmethodID ctor=(*env)->GetMethodID(env,rc,"<init>","(IJ[B[B)V");
            if(ctor) result=(*env)->NewObject(env,rc,ctor,(jint)r.status,(jlong)r.instruction,out,err);
        }
    }
    free(h.output);
    (*env)->ReleaseByteArrayElements(env,code,cp,JNI_ABORT);
    (*env)->ReleaseByteArrayElements(env,input,ip,JNI_ABORT);
    return result;
}
