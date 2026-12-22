/* C11 GCC/Clang. Ordinary unit trace -2 only. Compile without -fwrapv assumptions.
   Tables are trusted exact precomputations for the task. See PORT.md. */
#ifndef ASTRA_WALK_H
#define ASTRA_WALK_H
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
typedef __int128 aw_i;
typedef struct { int64_t z; int32_t w[38],s[38]; } aw_row;
enum aw_mode { AW_A0, AW_A1, AW_B0, AW_B1, AW_SHARED };
typedef struct {
 int t,L,first,mode,f,count;
 aw_row row[16];
} aw_bank;
typedef struct {
 int t,n,left,f,even;
 aw_i p[38],a[38],c[38];
 const aw_row *h;
} aw_state;
static inline aw_i aw_abs(aw_i v){return v<0?-v:v;}
static inline aw_i aw_base(aw_state *s,int k){
 aw_i v=0;
 for(int i=1;i<k;i++) v-=s->a[i]*s->p[i-1]*s->c[k-i];
 return v;
}
static inline int64_t aw_cost(aw_state *s,int k,aw_i v){
 aw_i r=aw_abs(4*((k&1)?-v:v)+s->h->s[k]*s->p[k])*64/s->p[k];
 return (int64_t)(s->h->w[k]*r*r/65536);
}
static inline bool aw_end(aw_state *s,int64_t h){
 int t=s->t,n=s->n;
 aw_i x=(t&1)?-s->a[t]:s->a[t],y=s->a[t];
 for(int i=0;i<t;i++){
  x+=2*((i&1)?-s->a[i]:s->a[i]);
  y+=((t-i)%3?-1:2)*s->a[i];
 }
 if(x<=0 || (s->even && x%2) || ((y==0)!=s->f))return true;
 for(int i=t+1;i<n;i++)s->a[i]=s->a[n-i];
 for(int k=t+1;k<n;k++){
  aw_i v=s->c[k]=aw_base(s,k)-k*s->p[k-1]*s->a[k];
  if(aw_abs(v)>n*s->p[k] || (h-=aw_cost(s,k,v))<0)return true;
 }
 return false;
}
static bool aw_visit(aw_state *s,int k,int64_t h){
 aw_i v=aw_base(s,k),d=k*s->p[k-1],m=s->n*s->p[k];
 for(aw_i a=(v-m)/d;a<=(v+m)/d;a++){
  aw_i y=v-a*d;
  if(aw_abs(y)>m)continue;
  int64_t b=h-aw_cost(s,k,y);
  if(b<0)continue;
  if(--s->left<0 || aw_abs(a)>((aw_i)1<<40))return false;
  s->a[k]=a;s->c[k]=y;
  if(!(k==s->t?aw_end(s,b):aw_visit(s,k+1,b)))return false;
 }
 return true;
}
/* A has j+1 entries. banks in mode order, each absent then present.
   All lengths, task binding and integrity checked by caller. True = exclude. */
static inline bool aw_cut(int t,int mode,int j,const int64_t *A,
 const aw_bank *banks,size_t nb,int cap){
 if(!A || !banks || t<2 || t>19 || j<1 || j>t ||
    mode<0 || mode>AW_SHARED || nb!=(mode==AW_SHARED?4u:2u) ||
    cap<0 || cap>512 || A[0]<1 || A[0]>7)return false;
 aw_state s={0};s.t=t;s.n=2*t;s.p[0]=1;
 for(int i=0;i<=j;i++){
  if(aw_abs(A[i])>((aw_i)1<<40))return false;
  s.a[i]=A[i];
 }
 for(int i=1;i<s.n;i++){
  s.p[i]=s.p[i-1]*A[0];
  if(s.p[i]>((aw_i)1<<72))return false;
 }
 for(int i=1;i<=j;i++){
  s.c[i]=aw_base(&s,i)-i*s.p[i-1]*s.a[i];
  if(aw_abs(s.c[i])>s.n*s.p[i])return false;
 }
 for(size_t u=0;u<nb;u++){
  const aw_bank *b=banks+u;
  int m=mode==AW_SHARED?(u<2?AW_A1:AW_B0):mode;
  if(b->t!=t || b->mode!=m || b->L!=A[0] || b->first!=A[1] ||
     b->f!=(int)(u%2) || b->count<1 || b->count>16)return false;
  int64_t best=INT64_MAX;const aw_row *pick=NULL;
  for(int r=0;r<b->count;r++){
   s.h=b->row+r;
   int64_t h=s.h->z;
   if(h<-(INT64_C(1)<<50) || h>(INT64_C(1)<<50))return false;
   for(int i=1;i<s.n;i++)
    if(s.h->w[i]<0 || s.h->w[i]>65536 || aw_abs(s.h->s[i])>128)return false;
   for(int i=1;i<=j && h>=0;i++)h-=aw_cost(&s,i,s.c[i]);
   if(h<best){best=h;pick=s.h;}
   if(best<0)break;
  }
  if(best<0)continue;
  if(!cap)return false;
  s.h=pick;s.left=cap;s.f=b->f;s.even=m==AW_B0;
  if(!(j==t?aw_end(&s,best):aw_visit(&s,j+1,best)))return false;
 }
 return true;
}
#endif

