const old=(()=>{const {log,sqrt,max,min,abs,round}=Math, wk=(M,k)=>{let h=0,kk=k;k=Math.min(k,M-k);for(let j=1;j<=10;j++)h+=(k*k/(M*M*j*j-k*k)-1/(M*M*j*j-1))/j;return (kk===k?1/k-2/M:0)+2*(M-kk)*h/(M*M)}
const dot=(x,y)=>x.reduce((tilt,v,i)=>tilt+v*y[i],0)
function fit(n,d,L,f,M,z0,tilt,large=false){
 let A=tilt/z0, V=1+2*(1/z0-z0)/L, shift=-(1-A)*(1-z0*tilt)/(1-z0*z0)*V/A,
   ge=(1+tilt)**2/(1+z0)**2, gc=(1+tilt+tilt*tilt)/(1+z0+z0*z0),ell=Array.from({length:M},(_,k)=>k?((-tilt)**k-(-z0)**k)/k:0)
 const N=n-2*f,K=M-1,W=Array.from({length:K},(_,k)=>wk(M,k)),w=W[1],co=Array.from({length:K},(_,k)=>[1,.5,-.5,-1,-.5,.5][k%6])
 if(W.slice(1).some(x=>x<=0))throw Error('weights')
 function calc(v){
   const [l,u,...p]=v,a=d+l,b=2*f+u,T=N+(a+b)/2,S=a*a/4+b*b/8,B=T*T/M-N-S,R=N+d*l+f*u,H=2*N+2+d+2*f+l+u-R
   let r=Array(K).fill(0)
   for(let i=0;i<K;i++)for(let k=0;k<K-i;k++)r[k]+=p[i]*p[i+k]
   let C=L*shift/2+2-d-f+a/2+b/4,D=C+L/2-(r[1]+ell[1])/w,h=(D+sqrt(D*D+2*R/w))/2,x=R/(2*w*h),y=C+L/2+x,F=2*x/L
   if(large){
      let F0=.6*(1+3/L)**2
      x=max(x,L*F0/2); y=C+L/2+x; h=D+x; F=2*x/L
   }
   let z=B+max(0,B)*2/(M*M-1)+(N+S)*log(M)-b*b/16*log(3)-N*log(R)-w*y*y+(2*N+2+d+2*f)*log(L)+N*log(F)+(d?l*log(L*F*l/R):l*log(L/2))+(f?u*log(L*F*u*sqrt(3)/2/R):u*log(L/(n%2?sqrt(3):1)))
   z+=R*log(A)-d*l*log(ge)-f*u*log(gc)
   let e=B>0?2/(M*M-1):0
   let dl=d*log(A/ge)+(T/M-a/2)*(1+e)+a/2*log(M)-w*y+(d?log(L*F*l/R):log(L/2))
   let du=f*log(A/gc)+(T/M-b/4)*(1+e)+b/4*log(M)-b/8*log(3)-w*y/2+(f?log(L*F*u*sqrt(3)/2/R):log(L/(n%2?sqrt(3):1)))
   let dr=[N,2*y-a-b/2];z+=N*r[0]+dr[1]*(r[1]+ell[1])
   for(let k=2;k<K;k++){
     r[k]+=ell[k];let q=a+b*co[k]
     z+=r[k]*(r[k]/W[k]-q);dr[k]=2*r[k]/W[k]-q
     dl-=r[k];du-=r[k]*co[k]
   }
   let g=[dl,du]
   for(let i=0;i<K;i++){
     let m=0
     for(let j=0;j<K;j++)m+=dr[abs(i-j)]*p[j]
     g.push(0.03*m)
   }
   return {z,g,h,slope:H/L-w*h}
 }
 let v=[d?13:11,7,...Array.from({length:K},(_,i)=>.12*Math.sin(Math.PI*(i+1)/(K+1))+.025*co[i])]
 let P=v.map((_,i)=>v.map((_,j)=>+(i===j))),s=calc(v)
 for(let it=0;it<90;it++){
   let dir=P.map(row=>-dot(row,s.g)),u,o,step=1
   do{
     u=v.map((a,i)=>a+step*dir[i]*(i<2?1:.03));step*=.5
     o=u[0]>.001&&u[1]>.001?calc(u):null
   }while((!o||!Number.isFinite(o.z)||o.z>=s.z)&&step>1e-12)
   if(!o||!Number.isFinite(o.z)||o.z>s.z-1e-10)break
   let dx=dir.map(x=>2*step*x),dy=o.g.map((g,i)=>g-s.g[i]),r=dot(dx,dy)
   if(r>1e-16){
     let b=P.map(row=>dot(row,dy)),c=(r+dot(dy,b))/r
     for(let i=0;i<P.length;i++)for(let j=0;j<P.length;j++)P[i][j]+=(c*dx[i]*dx[j]-dx[i]*b[j]-b[i]*dx[j])/r
   }
   s=o;v=u
 }
 return {n,d,L,f,M,large,z0,tilt,z:s.z,h:round(s.h*1e6),v:v.map(x=>round(x*1e6))}
}
;return fit})()

const cert=[]
for(let n=26;n<=35;n++)for(let d=0;d<=1&&n+d<=35;d++)for(let L of [4,5,6,7]){
 const rows=[]
 for(let f of [0,1]){
  let b=null
  for(let [inc,u] of [[12,.86],[8,.85],[16,.87],[18,.89],[22,.9],[6,.8],[14,.83],[20,.87]]){
    let a=old(n,d,L,f,n+inc,.5,u)
    let err=2*(n-2*f)*(u**(a.M-1)/(1-u)+.5**(a.M-2))/(a.M-1)
    if(a.z+err<-.002){b=a;break}
  }
  if(!b)break
  rows.push(b)
  for(let k of [12,8,16,20,6,24]){
   let a=old(n,d,L,f,n+k,.5,.5,true)
   if(a.z<-.01){rows.push(a);break}
  }
 }
 if(rows.filter(x=>!x.large).length===2){
   console.log(n,d,L,rows.map(x=>x.z.toFixed(2)).join(','))
   cert.push(...rows)
 }
}
require('fs').writeFileSync('positive.json',JSON.stringify(cert))
