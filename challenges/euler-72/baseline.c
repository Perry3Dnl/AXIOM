#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <inttypes.h>
#include <stdlib.h>
#include <stdio.h>
#include <time.h>
static uint64_t now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
int main(int argc,char **argv){
  if(argc!=2)return 2;
  unsigned n=(unsigned)strtoul(argv[1],0,10);
  uint64_t start=now(),sum=0;
  uint32_t *t=malloc(((size_t)n+1)*sizeof(*t));
  if(!t)return 2;
  for(unsigned i=0;i<=n;i++)t[i]=i;
  for(unsigned p=2;p<=n;p++)if(t[p]==p)
    for(unsigned m=p;m<=n;m+=p)t[m]-=t[m]/p;
  for(unsigned i=2;i<=n;i++)sum+=t[i];
  free(t);
  uint64_t elapsed=now()-start;
  printf("%" PRIu64 "\n",sum);
  fprintf(stderr,"{\"kernel_ns\":%" PRIu64 "}\n",elapsed);
}
