#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>
#define M UINT64_C(1000000007)
static uint64_t prefix(uint64_t last){
  uint64_t a=0,b=1,ra=0,rb=1,pa=1,pb=1,total=0;
  for(uint64_t i=2;i<=last;i++){
    uint64_t f=(a+b)%M,rsum=ra+rb,r=rsum%9;
    uint64_t p=pa*pb%M;
    if(rsum>=9)p=10*p%M;
    uint64_t term=((6+r*(r+3)/2)*p%M+2*M-f-6)%M;
    a=b;b=f;ra=rb;rb=r;pa=pb;pb=p;total=(total+term)%M;
  }
  return total;
}
int main(int argc,char **argv){
  if(argc!=3)return 2;
  uint64_t n=strtoull(argv[2],0,10),sum=0;
  if(argv[1][0]=='p')sum=prefix(n);
  else for(uint64_t i=1;i<=n;i++)sum=(sum+prefix(2+i%89))%M;
  printf("%" PRIu64 "\n",sum);
}
