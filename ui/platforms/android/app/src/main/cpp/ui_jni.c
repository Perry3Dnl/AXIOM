#include <jni.h>
#include "axiom_runtime.h"
#include "axiom_native.h"
#include <stdlib.h>
#include <string.h>

#define FRAME_MAX 65536u
typedef struct {
    JNIEnv *env; jobject bridge; jmethodID present, read;
    unsigned char frame[FRAME_MAX];
    size_t expected, used;
    unsigned digits;
    int header;
} UiHost;
static int emit(void *context,const unsigned char *p,size_t n) {
    UiHost *h=context; JNIEnv *env=h->env;
    for(size_t i=0;i<n;i++) {
        unsigned char c=p[i];
        if(h->header) {
            if(c=='\n') {
                if(!h->digits || !h->expected) return 0;
                h->header=0;
            } else {
                if(c<'0'||c>'9'||h->digits>=5) return 0;
                if(!h->digits && c=='0') return 0;
                h->expected=h->expected*10u+(size_t)(c-'0'); h->digits++;
                if(h->expected>FRAME_MAX) return 0;
            }
        } else {
            h->frame[h->used++]=c;
            if(h->used==h->expected) {
                jbyteArray bytes=(*env)->NewByteArray(env,(jsize)h->used);
                if(!bytes) return 0;
                (*env)->SetByteArrayRegion(env,bytes,0,(jsize)h->used,(const jbyte*)h->frame);
                jboolean ok=(*env)->CallBooleanMethod(env,h->bridge,h->present,bytes);
                (*env)->DeleteLocalRef(env,bytes);
                if((*env)->ExceptionCheck(env)||!ok) return 0;
                h->expected=h->used=0; h->digits=0; h->header=1;
            }
        }
    }
    return 1;
}
static int read_line(void *context,unsigned char **p,size_t *n) {
    UiHost *h=context; JNIEnv *env=h->env;
    if(!h->header || h->digits) return -1; /* a snapshot must be complete before input */
    jbyteArray bytes=(jbyteArray)(*env)->CallObjectMethod(env,h->bridge,h->read);
    if((*env)->ExceptionCheck(env)) return -1;
    if(!bytes) return 0;
    jsize size=(*env)->GetArrayLength(env,bytes);
    if(size>64) { (*env)->DeleteLocalRef(env,bytes); return -1; }
    *p=malloc(size?(size_t)size:1);
    if(!*p) { (*env)->DeleteLocalRef(env,bytes); return -1; }
    (*env)->GetByteArrayRegion(env,bytes,0,size,(jbyte*)*p);
    (*env)->DeleteLocalRef(env,bytes);
    if((*env)->ExceptionCheck(env)) { free(*p); *p=NULL; return -1; }
    *n=(size_t)size; return 1;
}
JNIEXPORT jint JNICALL Java_nl_perry3d_axiom_ui_UiNative_run(
    JNIEnv *env,jclass cls,jbyteArray code,jobject bridge) {
    (void)cls;
    jsize size=(*env)->GetArrayLength(env,code);
    if(size<=0 || size>65536) return -1;
    jclass type=(*env)->GetObjectClass(env,bridge);
    jmethodID present=(*env)->GetMethodID(env,type,"present","([B)Z");
    jmethodID read=(*env)->GetMethodID(env,type,"read","()[B");
    if(!present||!read) return -1;
    jbyte *program=(*env)->GetByteArrayElements(env,code,NULL);
    if(!program) return -1;
    UiHost *h=calloc(1,sizeof *h);
    if(!h) { (*env)->ReleaseByteArrayElements(env,code,program,JNI_ABORT); return -1; }
    h->env=env; h->bridge=bridge; h->present=present; h->read=read; h->header=1;
    AxHost host={0}; host.context=h; host.write_text=emit; host.read_line=read_line;
    ax_native_attach(NULL);
    AxRunResult result=ax_run((unsigned char*)program,(size_t)size,host);
    int status=(int)result.status;
    if(!h->header || h->digits) status=-2;
    free(h);
    (*env)->ReleaseByteArrayElements(env,code,program,JNI_ABORT);
    return status;
}
