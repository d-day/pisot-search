// Test driver for muse-resume/pipeline/astra_walk.h.
// usage: aw_driver BANKFILE CAP < records     record line: j A0 A1 .. Aj
// prints one line per record: 1 (excluded) or 0 (retained).
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../../muse-resume/pipeline/astra_walk.h"
int main(int argc,char**argv){
  if(argc!=3){ fprintf(stderr,"usage: aw_driver BANK CAP\n"); return 2; }
  FILE *fp=fopen(argv[1],"r"); if(!fp) return 2;
  char tag[16],m[16]; int ver,t,L;
  if(fscanf(fp,"%15s %d %d %d %15s",tag,&ver,&t,&L,m)!=5 || strcmp(tag,"AWALK")) return 2;
  int shared=!strcmp(m,"A1B0"), nsub=shared?2:1, amax=2*t*L;
  int cmode = shared?AW_SHARED : !strcmp(m,"A0")?AW_A0 : !strcmp(m,"A1")?AW_A1 : !strcmp(m,"B0")?AW_B0 : AW_B1;
  aw_bank *tab=calloc((size_t)(amax+1)*nsub*2,sizeof(aw_bank));
  unsigned char *have=calloc((size_t)(amax+1)*nsub*2,1);
  int bt,bL,a1,f,cnt; char bm[16];
  while(fscanf(fp,"%d %15s %d %d %d %d",&bt,bm,&bL,&a1,&f,&cnt)==6){
    int sub = shared ? (!strcmp(bm,"B0")) : 0;
    int bmode = !strcmp(bm,"A0")?AW_A0 : !strcmp(bm,"A1")?AW_A1 : !strcmp(bm,"B0")?AW_B0 : AW_B1;
    aw_bank *b=&tab[((size_t)a1*nsub+sub)*2+f];
    b->t=bt; b->L=bL; b->first=a1; b->mode=bmode; b->f=f; b->count=cnt;
    for(int r=0;r<cnt;r++){
      long long z; if(fscanf(fp,"%lld",&z)!=1) return 2; b->row[r].z=z;
      for(int i=0;i<2*t;i++) if(fscanf(fp,"%d",&b->row[r].w[i])!=1) return 2;
      for(int i=0;i<2*t;i++) if(fscanf(fp,"%d",&b->row[r].s[i])!=1) return 2;
    }
    have[((size_t)a1*nsub+sub)*2+f]=1;
  }
  fclose(fp);
  int cap=atoi(argv[2]), j;
  while(scanf("%d",&j)==1){
    int64_t A[40]; for(int i=0;i<=j;i++) if(scanf("%lld",(long long*)&A[i])!=1) return 2;
    int ok=A[1]>=1 && A[1]<=amax;
    for(int u=0;ok && u<2*nsub;u++) ok=have[((size_t)A[1]*nsub)*2+u];
    printf("%d\n", ok && aw_cut(t,cmode,j,A,tab+((size_t)A[1]*nsub)*2,(size_t)(2*nsub),cap));
  }
  return 0;
}
