#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>
#define M UINT64_C(1000000007)
static uint64_t pow10(uint64_t e){
  e%=M-1;
  uint64_t b=10,v=1;
  while(e){if(e&1)v=v*b%M;b=b*b%M;e>>=1;}
  return v;
}
static uint64_t S(uint64_t n){
  uint64_t r=n%9;
  return ((6+r*(r+3)/2)*pow10(n/9)%M+2*M-n%M-6)%M;
}
static uint64_t prefix(unsigned last){
  uint64_t a=0,b=1,total=0;
  for(unsigned i=2;i<=last;i++){uint64_t f=a+b;a=b;b=f;total=(total+S(f))%M;}
  return total;
}
int main(int argc,char **argv){
  if(argc!=2)return 2;
  unsigned n=(unsigned)strtoul(argv[1],0,10);
  uint64_t sum=0;
  for(unsigned i=1;i<=n;i++)sum=(sum+prefix(2+i%89))%M;
  printf("%" PRIu64 "\n",sum);
}
