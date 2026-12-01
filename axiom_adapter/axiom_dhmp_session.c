#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "axiom_dhmp_session.h"
#include "axiom_dhmp.h"
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
static int clock_ms(uint64_t *v) { *v=GetTickCount64(); return 1; }
#else
#include <time.h>
static int clock_ms(uint64_t *v) {
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)!=0) return 0;
    *v=(uint64_t)t.tv_sec*1000u+(uint64_t)t.tv_nsec/1000000u;
    return 1;
}
#endif
struct AxDhmpSession { AxDhmpCarrier *data; };

static int config_valid(const AxDhmpSessionConfig *c) {
    if(!c||!c->local||!c->remote||c->allow_plaintext!=1 ||
       !ax_dhmp_endpoints_valid(c->local,c->remote,c->mode==AX_DHMP_RAW6)) return 0;
    if(c->mode==AX_DHMP_UDP) {
        if(!c->local_data_port||!c->remote_data_port||!c->local_control_port||!c->remote_control_port||
            c->local_data_port>65535||c->remote_data_port>65535||
            c->local_control_port>65535||c->remote_control_port>65535||
            c->local_data_port==c->local_control_port||c->remote_data_port==c->remote_control_port) return 0;
        return ax_dhmp_record_valid(c->record_size,c->record_size,1232);
    }
    return c->mode==AX_DHMP_RAW6&&c->allow_experimental==1&&
        !c->local_data_port&&!c->remote_data_port&&!c->local_control_port&&!c->remote_control_port&&
        ax_dhmp_record_valid(c->record_size,c->record_size,1240);
}
int ax_dhmp_session_open(AxDhmpSession **out,const AxDhmpSessionConfig *c,
    int role,uint32_t correlation,unsigned timeout_ms,unsigned *reject_reason) {
    if(!out||!reject_reason) return AX_DHMP_INVALID;
    *out=NULL; *reject_reason=0;
    if(!config_valid(c)||!timeout_ms||timeout_ms>60000||
        (role!=AX_DHMP_INITIATE&&role!=AX_DHMP_ACCEPT_PEER)||
        (role==AX_DHMP_INITIATE&&!correlation)) return AX_DHMP_INVALID;
    uint64_t start,now;
    if(!clock_ms(&start)) return AX_DHMP_IO;
    int result=AX_DHMP_IO;
    AxDhmpSession *s=calloc(1,sizeof *s);
    AxDhmpCarrier *control=NULL;
    if(!s) return AX_DHMP_IO;
    s->data=ax_dhmp_carrier_open(c->mode,c->local,c->local_data_port,c->remote,c->remote_data_port,
        c->record_size,c->allow_plaintext,c->allow_experimental);
    if(!s->data) goto finish;
    control=ax_dhmp_control_open(c->mode,c->local,c->local_control_port,c->remote,c->remote_control_port,
        c->allow_plaintext,c->allow_experimental);
    if(!control) goto finish;
    AxDhmpControl local={0}, incoming;
    local.version=AX_DHMP_VERSION; local.type=AX_DHMP_HELLO;
    local.record_size=c->record_size; local.receive_limit=c->record_size;
    memcpy(local.schema,c->schema,16); local.correlation=correlation;
    uint8_t bytes[AX_DHMP_CONTROL_SIZE];
    if(!clock_ms(&now)) goto finish;
    if(now-start>=timeout_ms) {result=AX_DHMP_TIMEOUT; goto finish;}
    if(role==AX_DHMP_INITIATE) {
        if(!ax_dhmp_encode(bytes,&local)||ax_dhmp_carrier_send(control,bytes,sizeof bytes)!=AX_DHMP_OK) goto finish;
    }
    for(;;) {
        if(!clock_ms(&now)) {result=AX_DHMP_IO; goto finish;}
        if(now-start>=timeout_ms) {result=AX_DHMP_TIMEOUT; goto finish;}
        result=ax_dhmp_carrier_recv(control,bytes,sizeof bytes,(unsigned)(timeout_ms-(now-start)));
        if(result!=AX_DHMP_OK) goto finish;
        if(!clock_ms(&now)) {result=AX_DHMP_IO; goto finish;}
        if(now-start>=timeout_ms) {result=AX_DHMP_TIMEOUT; goto finish;}
        /* Fail closed on malformed control input from the configured peer,
           as the reference Control V1 contract specifies. */
        if(!ax_dhmp_decode(&incoming,bytes,sizeof bytes)) {result=AX_DHMP_BAD_RECORD; goto finish;}
        if(role==AX_DHMP_INITIATE) {
            if(incoming.correlation!=correlation) continue;
            if(incoming.type==AX_DHMP_REJECT) {
                *reject_reason=incoming.reason; result=AX_DHMP_INCOMPATIBLE; goto finish;
            }
            if(incoming.type!=AX_DHMP_ACCEPT) {result=AX_DHMP_BAD_RECORD; goto finish;}
            /* Evaluate compatibility symmetrically; ACCEPT carries the same fields. */
            incoming.type=AX_DHMP_HELLO;
            *reject_reason=ax_dhmp_evaluate(&local,&incoming);
            result=*reject_reason?AX_DHMP_INCOMPATIBLE:AX_DHMP_OK;
            break;
        }
        if(incoming.type!=AX_DHMP_HELLO) continue;
        *reject_reason=ax_dhmp_evaluate(&local,&incoming);
        local.correlation=incoming.correlation;
        local.type=*reject_reason?AX_DHMP_REJECT:AX_DHMP_ACCEPT;
        local.reason=(uint8_t)*reject_reason;
        if(!clock_ms(&now)) {result=AX_DHMP_IO; goto finish;}
        if(now-start>=timeout_ms) {result=AX_DHMP_TIMEOUT; goto finish;}
        if(!ax_dhmp_encode(bytes,&local)||ax_dhmp_carrier_send(control,bytes,sizeof bytes)!=AX_DHMP_OK) {
            result=AX_DHMP_IO; goto finish;
        }
        result=*reject_reason?AX_DHMP_INCOMPATIBLE:AX_DHMP_OK;
        break;
    }
finish:
    ax_dhmp_carrier_close(control);
    if(result==AX_DHMP_OK) *out=s;
    else ax_dhmp_session_close(s);
    return result;
}
int ax_dhmp_session_send(AxDhmpSession *s,const uint8_t *p,size_t n) {
    return s?ax_dhmp_carrier_send(s->data,p,n):AX_DHMP_INVALID;
}
int ax_dhmp_session_recv(AxDhmpSession *s,uint8_t *p,size_t n,unsigned ms) {
    return s?ax_dhmp_carrier_recv(s->data,p,n,ms):AX_DHMP_INVALID;
}
int ax_dhmp_session_recv_private(AxDhmpSession *s,uint8_t *p,size_t n,unsigned ms) {
    return s?ax_dhmp_carrier_recv_private(s->data,p,n,ms):AX_DHMP_INVALID;
}
void ax_dhmp_session_close(AxDhmpSession *s) {
    if(s) {ax_dhmp_carrier_close(s->data); free(s);}
}
