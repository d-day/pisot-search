// node screen.cjs [sample cap] [seed]. Experimental floating point.
const {abs,log,log1p,sqrt,cos,sin,PI,min,max,floor,ceil}=Math
const cap=+(process.argv[2]||500)

let seed=+(process.argv[3]||619)
function rng(){seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296}
function choose(n,k){let v=1;for(let i=1;i<=k;i++)v=v*(n+1-i)/i;return Math.round(v)}
const lam=[0,.125,.25,.5,1,1.5,2,3,4,6,8,12]
function bank(N){
 let W=[]
 for(let M=N;M<=3*N+5;M++){
   function g(k){let s=0;for(let j=1;j<M;j++)s+=cos(2*PI*j*k/M)*log(2*sin(PI*j/M));return s}
   let v=1-M/2-g(1),p=(v+log(M))/M
   let w=Array.from({length:N},(_,k)=>sqrt(max(0,-2*((M-k)*(g(k)+v)+k-M/2)/M**2)))
   let tailZ=Array(N).fill(0)
   if(M===N)for(let k=N-1;k>0;k--)tailZ[k-1]=tailZ[k]+w[k]**2/4
   W.push({M,p,v,w,tailZ,C:p*N*N-N*v,D:p*N,E:(p-v)/4})
 }
 return W
}
function tail(a,n,t,w){ // real least squares through 2n-1
 let N=2*t,L=a[0],K=2*n-1,h=[1],b=[],g=[],c=[0]
 for(let j=n+1;j<=t;j++)g.push([])
 a=a.slice()
 for(let k=1;k<=K;k++){
   let s=0
   for(let j=1;j<k;j++)s+=a[min(j,N-j)]*c[k-j]
   if(k>n&&k<=t)a[k]=Math.round(-s/k)
   c[k]=-(s+k*a[min(k,N-k)])/L
   if(k<=n){
     let d=0;for(let j=1;j<=k;j++)d+=a[j]*h[k-j]
     h.push(-d/L)
   }else{
     b.push(w[k]*(c[k]+(k%2?-.5:.5)))
     for(let j=n+1;j<=t;j++)g[j-n-1].push(-k*w[k]/L*((h[k-j]||0)+(j<t?h[k-N+j]||0:0)))
   }
 }
 function dot(x,y){let z=0;for(let i=0;i<x.length;i++)z+=x[i]*y[i];return z}
 function sub(x,y){let s=dot(x,y);for(let i=0;i<x.length;i++)x[i]-=s*y[i]}
 for(let i=0;i<g.length;i++){
   let v=g[i],r=sqrt(dot(v,v));if(r<1e-10)return 0
   for(let j=0;j<v.length;j++)v[j]/=r
   for(let j=i+1;j<g.length;j++)sub(g[j],v)
   sub(b,v)
 }
 return dot(b,b)
}

// m_k=(-1)^k c_k, cos(k*pi/3) for the primitive cube root pair.
const co=[1,.5,-.5,-1,-.5,.5]
const channels=[[.5,.5],[.5,.58],[.5,.69],[.5,.8],[.5,.88],[-.5,-.43],[-.5,-.32],[-.5,-.22],[-.5,-.12]]
function prepare(N,L,W){
 let out=[]
 for(let idx of [0,8,16]){
   let {M,p,v,w}=W[idx]
   for(let f of [0,1]){
     let J=N-2*f
     let grid=[]
     for(let l of [0,2,4,6,8,10,12,16,20,24,28,32,40,48,60,80]) for(let u of [0,2,4,6,8,10,12,16,20,24,28,32,40,48,60,80]){
       let a=(l+1)/2,b=(2*f+u)/2,B=b-2*f,R=J+l+f*u
       let val=p*(J+a+b)**2-(J+a*a+b*b/2)*v-b*b/4*log(3)+(J+N+3)*log(L)-R*log(R)
       if(l)val+=l*log(L*l)
       if(f&&u)val+=u*log(L*u*sqrt(3)/2)
       if(!f)val+=u*log(L)
       grid.push({l,u,a,B,R,val})
     }
     let models=channels.map(([z,s])=>{
       let ratio=s/z, bias=(1-ratio)*(1-z*s)/(1-z*z)*(1+2*(1/z-z)/L)
       let xe=log(((1+s)/(1+z))**2), yc=log((1+s+s*s)/(1+z+z*z))
       let err=2*J*(abs(s)**(M-1)/(1-abs(s))+abs(z)**(M-1)/(1-abs(z)))/(M-1)
       if(s===z)err=0
       let ell=[0],tail=err,ta=0,tb=0
       for(let k=1;k<M-1;k++){
         let v=0
         if(k<N)v=w[k]**2
         else {
           let g=0
           for(let j=1;j<M;j++)g+=cos(2*PI*k*j/M)*log(2*sin(PI*j/M))
           v=-2*((M-k)*(g+W[idx].v)+k-M/2)/M**2
         }
         if(!(v>0))throw Error('bad weight')
         let e=ell[k]=((-s)**k-(-z)**k)/k
         tail+=e*e/v;ta-=2*e;tb-=2*e*co[k%6]
       }
       return {ratio,bias,xe,yc,ell,tail,ta,tb}
     })
     out.push({grid,models,w,f})
   }
 }
 return out
}
let sets=[[],[]]
function train(c,F,bank){
 for(let {f,w,grid} of bank.slice(0,2)){
   let ds=new Set()
   for(let {l,u,a,B,R,val} of grid){
     let score=val+R*log(F)
     for(let k=1;k<c.length;k++)score-=(w[k]*((k%2?-1:1)*c[k]+a+B*co[k%6]))**2
     if(score < -1e-5)ds.add(l+','+u)
   }
   if(ds.size)sets[f].push(ds)
 }
}
function test(t,L,W){
 const N=2*t,eps=1e-6
 let bank=prepare(N,L,W),pool=[{a:[L],c:[N],e:[L],f:[L],phi:[1],beta:N,sd:N*log(N),s0:0,dead:false}]
 for(let n=1;n<=t-3;n++){
   let count=[0,0,0,0,0,0],live=[],seen=0,ck=0,tz=0,both=0,carry=0,attempt=0,fast=0,fresh=0,untouched=0
   let T=lam.map(l=>{
     let a=1+l,v=a*log(2)
     for(let j=1;j<N-n;j++){let x=a/(2*j+a);v+=j*log1p(-x*x)+a*log1p(x)}
     return v
   })
   for(let P of pool){
     let s=0,ee=0,ff=0,sg=n%2?-1:1,ps=0
     for(let j=0;j<n;j++){
       let b=choose(N-2*j,n-j)
       ee+=(j%2?-1:1)*b*P.e[j];ff+=(j%2?-1:1)*b*P.f[j]
       if(j)s+=P.a[j]*P.c[n-j]
       if(j<n-1)ps+=P.phi[j]*P.c[j+1]
     }
     let low=ceil((-N*L-s)/n-eps),high=floor((N*L-s)/n+eps)
     if(n===1)low=max(low,floor(L*L/2+L)+1)
     for(let A=low;A<=high;A++){
       attempt++
       let E=sg*(A-ee),H=A-sg*ff
       if(E<=0||H<=0)continue
       let norm=choose(t,n),prev=choose(t,n-1)
       let x=E/norm,y=H/norm,rx=x*prev/P.e[n-1],ry=y*prev/P.f[n-1]
       if(n>1&&(rx>P.e[n-1]*choose(t,n-2)/prev/P.e[n-2]+eps||ry>P.f[n-1]*choose(t,n-2)/prev/P.f[n-2]+eps))continue
       let F=n===1?2*(A+L)/L**2-4/L-1:P.F
       let U=x*rx**(t-n)
       if(U<floor(1/F+1e-9)+1-eps||y*ry**(t-n)<1-eps)continue
       let v=-(s+n*A)/L,al=(ps+v)/P.beta,om=1-al*al
       if(om<=0)continue
       let sd=P.sd+(N-n)*log(om),s0=P.s0+log1p(-sg*al)
       let B=(2*N+3)*log(L)+N*log(F/N),ext=log(U/L),pen=N*log1p(-1/(U*F))
       if(sd+B+min(s0+T[0],ext)+pen< -eps)continue
       let c=P.c.concat(v),a=P.a.concat(A),good=true,fail=false,quick=false
       let cost=n===1?lam.map(l=>l?l*log(L*F*l/(N+l))+N*log(N/(N+l)):0):P.cost
       for(let m=0;m<W.length;m++){
         let {w,C,D,E:Z}=W[m]
         C+=B
         for(let k=1;k<=n;k++){
           let r=w[k]**2;C-=r*c[k]**2;D-=(k%2?-1:1)*r*c[k];Z-=r/4
         }
         if(C+min(ext,D+Z)+pen< -eps){good=false;break}
         if(m===N&&2*n-1>t&&C+D+Z+pen-tail(a,n,t,w)< -eps){good=false;break}
         if(m===0)for(let i=1;i<lam.length;i++){
           let r=1+lam[i]
           if(C+r*(D+r*Z)+cost[i]< -eps){good=false;break}
         }
         if(!good)break
       }
       if(!good)continue
       seen++
       if(n>=t-7)train(c,F,bank)
       let mask=3,pos=3,neg=3
       let idx=seen<=cap?seen-1:floor(rng()*seen)
       if(idx>=cap)continue
       let phi=[0,...P.phi];for(let j=0;j<n;j++)phi[j]-=al*P.phi[n-1-j]
       live[idx]={a,c,e:P.e.concat(E),f:P.f.concat(H),F,phi,beta:P.beta*om,sd,s0,cost,mask,pos,neg}
     }
   }

   pool=live
   if(!pool.length)break
 }
}
console.log('t,L,depth,left,baseline,parent_ok,free,positive,negative,either,no_cube_only')
for(let t of [13,14,15,16,17]){let W=bank(2*t);for(let L of [4,5,6,7])test(t,L,W)}
for(let arr of sets){
 let picked=[]
 for(let i=0;i<10;i++){
   let hist={}
   for(let ds of arr)for(let k of ds)hist[k]=(hist[k]||0)+1
   let choice=Object.keys(hist).sort((a,b)=>hist[b]-hist[a])[0]
   console.error(choice,hist[choice],arr.length)
   arr=arr.filter(ds=>!ds.has(choice))
 }
}
