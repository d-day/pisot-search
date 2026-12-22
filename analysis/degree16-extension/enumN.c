// Degree-generic version of docs/trace-minus-1-proof/enum.txt (benchmark only).
// Enumerates monic integer polynomials of degree N with root sum S, N distinct positive
// real roots, at least N-1 of them < 4. Same recursion over normalized derivatives
// g_k = f^{(N-k)}/(N-k)!, same interval widening, so output is a superset like the original.
// Per S prints: leaves (all), leaves with f(4)<0 (exactly one root > 4), nodes, seconds,
// and writes a parity histogram (c2..cN mod 2) for pair-count estimates.
// build: gcc -O2 -o enumN enumN.c -lm     usage: ./enumN N Smin Smax outdir  (e.g. ./enumN 9 15 15 raw)
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <time.h>
#define MAXN 12
typedef long double R;
static int N;
static long long B[MAXN+1][MAXN+1]; static long long c[MAXN+1]; static int S;
static R rt[MAXN+1][MAXN+1];
static long flags=0, nodes[MAXN+1], leaves=0, leaves4=0; static FILE*out;
static long *histA, *histB;
static R ev(const long long*g,int k,R x){R v=g[0];for(int i=1;i<=k;i++)v=v*x+g[i];return v;}
static R root_in(const long long*g,int k,R lo,R hi){
  R flo=ev(g,k,lo);
  for(int it=0;it<200;it++){R m=(lo+hi)/2; if(m<=lo||m>=hi)break; R fm=ev(g,k,m);
    if(fm==0)return m; if((fm>0)==(flo>0)){lo=m;flo=fm;}else hi=m;}
  return (lo+hi)/2;}
static void visit(int k){
  long long g[MAXN+1]; for(int i=0;i<k;i++)g[i]=B[N-i][k-i]*c[i]; g[k]=0;
  R L=-1e30L,U=1e30L; if(k%2==0)L=0; else U=0;
  for(int i=1;i<=k-1;i++){R h=ev(g,k,rt[k-1][i-1]); if((k-i)%2==0){if(-h>L)L=-h;}else{if(-h<U)U=-h;}}
  if(L>=U)return;
  long long lo=(long long)ceill(L-1e-6L), hi=(long long)floorl(U+1e-6L);
  for(long long cc=lo;cc<=hi;cc++){
    R eps=1e-7L*(1+fabsl(cc));
    if(cc!=0 && (fabsl(cc-L)<eps||fabsl(cc-U)<eps)){flags++;}
    if(cc==0)continue;
    g[k]=cc; c[k]=cc;
    R prev=0; for(int i=0;i<k;i++){R hiB=(i<k-1)?rt[k-1][i]:((R)k*S/N+1); rt[k][i]=root_in(g,k,prev,hiB); prev=(i<k-1)?rt[k-1][i]:0;}
    if(k>=2){R x=rt[k][k-2]; if(fabsl(x-4)<1e-9L){flags++;} if(!(x<4+1e-9L))continue;}
    nodes[k]++;
    if(k==N){
      long long v=0; for(int i=0;i<=N;i++)v=v*4+c[i];
      int cls=0; for(int i=2;i<=N;i++) cls=(cls<<1)|(int)(llabs(c[i])&1);
      leaves++; histA[cls]++;
      if(v<0){leaves4++; histB[cls]++;}
      for(int i=0;i<=N;i++)fprintf(out,"%lld%c",c[i],i<N?' ':'\n');
    } else visit(k+1);
  }
}
int main(int argc,char**argv){
  if(argc<5){fprintf(stderr,"usage: enumN N Smin Smax outdir\n");return 2;}
  N=atoi(argv[1]); int smin=atoi(argv[2]), smax=atoi(argv[3]); const char*dir=argv[4];
  if(N<3||N>MAXN)return 2;
  for(int i=0;i<=N;i++){B[i][0]=B[i][i]=1;for(int j=1;j<i;j++)B[i][j]=B[i-1][j]+B[i-1][j-1];}
  int ncls=1<<(N-1);
  histA=calloc(ncls,sizeof(long)); histB=calloc(ncls,sizeof(long));
  for(S=smin;S<=smax;S++){
    char fn[512];
    snprintf(fn,sizeof fn,"%s/deg%d_S%d.txt",dir,N,S); out=fopen(fn,"w");
    for(int i=0;i<=MAXN;i++)nodes[i]=0; leaves=leaves4=0;
    for(int i=0;i<ncls;i++)histA[i]=histB[i]=0;
    struct timespec t0,t1; clock_gettime(CLOCK_MONOTONIC,&t0);
    c[0]=1;c[1]=-S; rt[1][0]=(R)S/N; visit(2); fclose(out);
    clock_gettime(CLOCK_MONOTONIC,&t1);
    double sec=(t1.tv_sec-t0.tv_sec)+1e-9*(t1.tv_nsec-t0.tv_nsec);
    long tot=0; for(int i=2;i<=N;i++)tot+=nodes[i];
    printf("N=%d S=%d leaves=%ld leaves_f4neg=%ld nodes=%ld sec=%.2f flags=%ld\n",N,S,leaves,leaves4,tot,sec,flags);
    fflush(stdout);
    snprintf(fn,sizeof fn,"%s/hist_deg%d_S%d.txt",dir,N,S); FILE*h=fopen(fn,"w");
    for(int i=0;i<ncls;i++) if(histA[i]||histB[i]) fprintf(h,"%d %ld %ld\n",i,histA[i],histB[i]);
    fclose(h);
  }
  return 0;
}
