/* Exact reference, dense expansion + transposed RHS, same signed input.
   Bounds n<=1024, rank<=16, seed<=100 ensure all int64 results fit. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>
#include <string.h>
int main(int argc,char **argv){
 if(argc!=5&&argc!=6)return 2;
 int factored=argc==6&&!strcmp(argv[5],"factored");
 int n=atoi(argv[1]),r=atoi(argv[2]),seed=atoi(argv[3]);
 if(n<1||n>1024||r<1||r>16||seed<0||seed>100)return 2;
 int64_t *u=malloc((size_t)n*r*sizeof *u),*v=malloc((size_t)n*r*sizeof *v);
 int64_t *a=malloc((size_t)(factored?n*r:n*n)*sizeof *a),*bt=malloc((size_t)n*n*sizeof *bt),*out=malloc((size_t)n*n*sizeof *out);
 if(!u||!v||!a||!bt||!out)return 3;
 for(int i=0;i<n*r;i++){u[i]=(i*7+seed*3)%17-8;v[i]=(i*11+seed*5)%19-9;}
 for(int i=0;i<n;i++)for(int j=0;j<n;j++)
   bt[j*n+i]=((i*n+j)*13+seed*7)%23-11;
 if(factored){
   for(int j=0;j<n;j++)for(int t=0;t<r;t++){
     int64_t s=0;for(int k=0;k<n;k++)s+=v[k*r+t]*bt[j*n+k];
     a[j*r+t]=s;
   }
   for(int i=0;i<n;i++)for(int j=0;j<n;j++){
     int64_t s=0;for(int t=0;t<r;t++)s+=u[i*r+t]*a[j*r+t];
     out[i*n+j]=s;
   }
 }else{
   for(int i=0;i<n;i++)for(int j=0;j<n;j++){
     int64_t s=0;for(int t=0;t<r;t++)s+=u[i*r+t]*v[j*r+t];
     a[i*n+j]=s;
   }
   for(int i=0;i<n;i++)for(int j=0;j<n;j++){
     int64_t s=0;for(int k=0;k<n;k++)s+=a[i*n+k]*bt[j*n+k];
     out[i*n+j]=s;
   }
 }
 int64_t sum=0;for(int i=0;i<n*n;i++)sum+=out[i]*(1+i%97);
 if(!strcmp(argv[4],"full")){for(int i=0;i<n*n;i++)printf("%" PRId64 "\n",out[i]);}
 else printf("%" PRId64 "\n",sum);
 free(u);free(v);free(a);free(bt);free(out);return 0;
}
