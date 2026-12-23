import numpy as np, math, sys
exec(open('lp2.py').read().split("cases=")[0])
from scipy.optimize import linprog
# special factors as in weaker_caps (roots of dictionary polys that lie in (0,4), irreducible)
special=[]
def add_special(name,coeff): special.append((name,len(coeff)-1,-coeff[-2]/coeff[-1],coeff[-1],coeff[0]))
add_special("y-1",[-1,1]);add_special("y-2",[-2,1]);add_special("y-3",[-3,1])
for n in range(5,41):
    q=cyclo_Q(n)
    if q: add_special(f"Qcyclo{n}",q)
for name,c in [("2y2-4y+1",[1,-4,2]),("2y-1",[-1,2]),("3y2-7y+3",[3,-7,3]),("3y2-6y+1",[1,-6,3]),
               ("3y2-5y+1",[1,-5,3]),("y2-2y",None)]:
    if c: add_special(name,c)
# deduplicate by coeff identity via name/params: keep unique (ts,ysum,lead,q0)?? distinct factors could share params but both present (e.g. Q8 and Q12 both t2 sum4 lead1 q0 2 vs1) keep.
print("special count",len(special))
# DP states (tu,lead,par)->min Ys, subset
dp={(0,1,1):(0.0,())}
for name,ts,ysum,lead,q0 in special:
    ndp=dict(dp)
    for (tu,lp,par),(yv,sub) in dp.items():
        if tu+ts>17 or lp*lead>80: continue
        key=(tu+ts,lp*lead,(par*(q0&1))&1); val=(yv+ysum,sub+(name,))
        if key not in ndp or val[0]<ndp[key][0]: ndp[key]=val
    dp=ndp
print("dp states",len(dp))
# grid matrix
ys=np.linspace(0.0005,3.9995,1201); A=[];degs=[]
for name,coeff in D:
    v=np.polyval(coeff[::-1],ys); A.append(np.log(np.maximum(np.abs(v),1e-12))); degs.append(len(coeff)-1)
A=np.array(A).T; m=len(D); degs=np.array(degs,float)
def check(case,d,L):
    degA=d-3 if case=='A' else d-2; t=degA//2; delta=degA%2
    ceil=2*t+delta-((3+L/2) if case=='A' else (2+L/2))
    if ceil<=0: return (t,delta,ceil,ceil,1e9,None,None) # ruled out trivially, slack inf
    ceil_eff=(math.ceil(L*ceil-1e-9)-1)/L
    # variables w_m, beta, slack s ; minimize s
    # grid: A w - beta <= ys
    # S: Ys -(t-tu)beta - log(L/lp)*(degs.w) + reward*w0 >= ceil_eff - s
    #  => log(L/lp) degs.w + (t-tu)beta - reward*w0 - s <= Ys-ceil_eff
    rows=[];rhs=[];subs=[]
    for (tu,lp,par),(yv,sub) in dp.items():
        if tu>t or L%lp!=0: continue
        trem=t-tu
        if trem==0:
            if case=='B' and d%2==0 and par==1: continue
            # need yv >= ceil_eff - s  => -s <= yv-ceil_eff
            row=np.zeros(m+2); row[-1]=-1; rows.append(row);rhs.append(yv-ceil_eff);subs.append(sub);continue
        reward=math.log(2) if (case=='B' and d%2==0 and par==1) else 0.0
        row=np.zeros(m+2); row[:m]=math.log(L/lp)*degs; row[0]-=reward; row[m]=trem; row[m+1]=-1
        rows.append(row);rhs.append(yv-ceil_eff);subs.append(sub)
    Aub=np.vstack([np.hstack([A,-np.ones((len(ys),1)),np.zeros((len(ys),1))]),np.array(rows)])
    bub=np.concatenate([ys,np.array(rhs)])
    c=np.zeros(m+2);c[-1]=1
    res=linprog(c,A_ub=Aub,b_ub=bub,bounds=[(0,None)]*m+[(None,None),(None,None)],method="highs")
    w=res.x[:m];beta=res.x[m];s=res.x[m+1]
    # worst S = tightest
    vals=[]
    for row,sub in zip(rows,subs):
        vals.append((row[:m]@w+row[m]*beta-row[m+1]*0,sub)) # not directly
    used=[(D[i][0],round(float(w[i]),4)) for i in range(m) if w[i]>1e-5]
    return t,delta,ceil,ceil_eff,s,beta,used
if __name__=="__main__":
    for case,d,L in [('A',37,15),('A',37,14),('B',37,16),('B',36,15),('A',22,7),('B',22,10),('A',25,10),('B',25,11),('A',28,10),('B',28,13),
                     ('A',37,20),('B',37,23),('A',22,14),('B',22,17)]:
        t,delta,ceil,ce,s,beta,used=check(case,d,L)
        print(f"{case} d{d} L{L} t{t} delta{delta} ceil{ceil} ceil_eff{ce:.4f} slack_needed={s:.4f} beta={beta:.4f} used={used}")
