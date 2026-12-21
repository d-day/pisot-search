using System;
using System.IO;
using System.Linq;
using System.Diagnostics;
using System.Collections.Generic;
public class Walk {
 class Branch {
  public int t,f; public bool even; public long[][] bank;
 }
 class Input {
  public long id; public Branch[] cases; public long[] prefix;
 }
 long[] A=new long[66], P=new long[66], C=new long[66];
 long[] S=new long[66],R=new long[66];
 int t,n,left,stage; long L; Branch B; long[] H;
 const long Unit=1L<<40;
 bool unstable(){
  // Outward uniform error on coefficients of G' and its Schur transforms.
  checked {
   for(int i=0;i<n;i++)S[i]=(n-i)*A[i];
   long err=0;
   for(int m=n-1;m>=1;m--){
    long mx=0;
    for(int i=0;i<=m;i++)mx=Math.Max(mx,Math.Abs(S[i]));
    if(Math.Abs(S[m])-Math.Abs(S[0])>=2*err)return true;
    if(mx==0 || err>=mx || mx>Unit*4)return false;
    while(mx<Unit){mx*=2;err*=2;for(int i=0;i<=m;i++)S[i]*=2;}
    Int128 E=(Int128)4*mx*err+(Int128)2*err*err;
    long ne=(long)(E>>43)+1;
    for(int i=0;i<m;i++)R[i]=(long)(((Int128)S[0]*S[i]-(Int128)S[m]*S[m-i])>>43);
    var tmp=S;S=R;R=tmp;err=ne;
   }
   return false;
  }
 }
 long start(int k){
  checked {
   long v=0;
   for(int i=1;i<k;i++)v-=A[i]*P[i-1]*C[k-i];
   return v;
  }
 }
 long cost(int k,long v){
  checked {
   long h=Math.Abs(4*((k&1)==0?v:-v)+H[2+n+k]*P[k]);
   long z=h*64/P[k];
   return H[2+k]*z*z/65536;
  }
 }
 bool tail(long budget){
  checked {
   long x=0,y=A[t];
   for(int i=0;i<t;i++){
    x+=2*((i&1)==0?A[i]:-A[i]);
    y+=((t-i)%3==0?2:-1)*A[i];
   }
   x+=((t&1)==0?A[t]:-A[t]);
   if(x<=0 || (B.even && (x&1)!=0) || (y==0)!=(B.f==1))return true;
   for(int k=t+1;k<n;k++)A[k]=A[n-k];
   for(int k=t+1;k<n;k++){
    long v=C[k]=start(k)-k*P[k-1]*A[k];
    if(Math.Abs(v)>n*P[k] || (budget-=cost(k,v))<0)return true;
   }
   return stage>=2 && unstable();
  }
 }
 bool descend(int k,long budget){
  checked {
   long h=start(k),step=k*P[k-1],limit=n*P[k];
   long lo=(h-limit)/step,hi=(h+limit)/step;
   for(long a=lo;a<=hi;a++){
    long v=h-a*step;
    if(Math.Abs(v)>limit)continue;
    long rest=budget-cost(k,v);
    if(rest<0)continue;
    if(--left<0)return false;
    C[k]=v;A[k]=a;
    if(!(k==t?tail(rest):descend(k+1,rest)))return false;
   }
   return true;
  }
 }
 bool run(Input input,int level,int cap){
  checked {
   stage=level; t=input.cases[0].t;n=t*2;
   int j=input.prefix.Length-1;
   if(t<2 || t>32 || j<1 || j>t)return false;
   input.prefix.CopyTo(A,0);L=A[0];P[0]=1;
   for(int k=1;k<n;k++)P[k]=L*P[k-1];
   for(int k=1;k<=j;k++){
    C[k]=start(k)-k*P[k-1]*A[k];
    if(Math.Abs(C[k])>n*P[k])return true;
   }
   foreach(var b in input.cases){
    B=b;
    if(b.bank.Length==0)continue;
    long best=long.MaxValue;long[] pick=null;
    foreach(var row in b.bank){
     H=row;long budget=row[1];
     for(int k=1;k<=j && budget>=0;k++)budget-=cost(k,C[k]);
     if(budget<best){best=budget;pick=row;}
     if(best<0)break;
    }
    if(best<0)continue;
    H=pick;left=cap;
    if(stage==0 || !(j==t?tail(best):descend(j+1,best)))return false;
   }
   return true;
  }
 }
 int errors=0;
 bool safe(Input x,int level,int cap){
  try{return run(x,level,cap);}catch(OverflowException){errors++;return false;}
 }
 static long[] nums(string line)=>line.Split(' ').Select(long.Parse).ToArray();
 public static void MainRun(){
  var worker=new Walk();var table=new List<Branch>();
  string line;
  using(var file=File.OpenText("bank.txt")){
   while((line=file.ReadLine())!=null){
    var p=line.Split(' ');var b=new Branch{t=int.Parse(p[1]),f=int.Parse(p[5]),even=p[2]=="B0",bank=new long[int.Parse(p[6])][]};
    for(int i=0;i<b.bank.Length;i++)b.bank[i]=nums(file.ReadLine());
    table.Add(b);
   }
  }
  using var src=File.OpenText("rows.txt");
  using var dst=File.CreateText("fast.tsv");
  using var proc=Process.GetCurrentProcess();
  while((line=src.ReadLine())!=null){
   var p=line.Split(' ');var g=new Input[int.Parse(p[3])];
   for(int i=0;i<g.Length;i++){
    var a=nums(src.ReadLine());int k=(int)a[1];
    g[i]=new Input{id=a[0],prefix=a.Skip(k+2).ToArray(),cases=a.Skip(2).Take(k).Select(id=>table[(int)id]).ToArray()};
   }
   foreach(int level in new[]{0,1,2}){
    int cap=48;
    var hits=g.Where(x=>worker.safe(x,level,cap)).Select(x=>x.id).ToArray();
    worker.errors=0;
    int repeat=0;long count=0;
    long start=proc.TotalProcessorTime.Ticks,elapsed;
    do{
     foreach(var x in g)if(worker.safe(x,level,cap))count++;
     repeat++;
     elapsed=proc.TotalProcessorTime.Ticks-start;
    }while(elapsed<625000 && repeat<5000);
    if(count!=repeat*hits.Length)throw new Exception();
    dst.WriteLine(line+" "+level+" "+cap+" "+elapsed+" "+repeat+" "+worker.errors+" "+string.Join(",",hits));dst.Flush();
   }
  }
 }
}
