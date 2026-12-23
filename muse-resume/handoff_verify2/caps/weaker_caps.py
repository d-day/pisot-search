import numpy as np, math, itertools, json
exec(open('lp2.py').read().split("cases=")[0])  # defines D, solve, cyclo_Q ; prints dict
# fixed phi from t=17,L=15 solve: need weights; redo solve internals
def solve_weights(t,L,ngrid=1601):
    ys=np.linspace(0.0005,3.9995,ngrid); A=[];degs=[]
    for name,coeff in D:
        v=np.polyval(coeff[::-1],ys); A.append(np.log(np.maximum(np.abs(v),1e-12))); degs.append(len(coeff)-1)
    A=np.array(A).T;m=len(D)
    c=np.concatenate([np.array(degs)*math.log(L),[t]]).astype(float)
    Aub=np.hstack([A,-np.ones((len(ys),1))])
    from scipy.optimize import linprog
    res=linprog(c,A_ub=Aub,b_ub=ys,bounds=[(0,None)]*m+[(None,None)],method="highs")
    return res.x[:m],res.x[m],degs
w,beta,degs=solve_weights(17,15)
used=[(D[i][0],D[i][1],float(w[i])) for i in range(len(D)) if w[i]>1e-7]
Ddeg=sum(degs[i]*w[i] for i in range(len(D)))
w0=float(w[0])
print("phi used",[(n,round(wi,5)) for n,_,wi in used],"beta",beta,"Ddeg",Ddeg,"w0",w0)
# continuum excess fine grid
ys=np.linspace(0,4,400001)[1:-1];phi=np.zeros_like(ys)
for name,coeff,wi in used:
    phi+=wi*np.log(np.maximum(np.abs(np.polyval(coeff[::-1],ys)),1e-300))
excess=np.max(phi-ys-beta); print("fine excess",excess)
beta_cert=beta+excess+0.002  # safety margin for grid->continuum (not a formal interval proof)
print("beta_cert used",beta_cert)

# special irreducible factors that can divide Q and share root with used h
# used h roots: y(0 impossible),y-1,y-2,Q5,Q7,Q8,Q12,Q30,2y2-4y+1,3y2-7y+3,3y2-6y+1,2y-1
# (y-2 root possible; Q12=y2-4y+1; Q30 degree4)
special=[]
def add_special(name,coeff):
    # coeff low->high, lead, degree, sum roots=-coeff[-2]/lead, Q(0)=coeff[0]
    special.append((name,len(coeff)-1,-coeff[-2]/coeff[-1],coeff[-1],coeff[0]))
add_special("y-1",[-1,1]); add_special("y-2",[-2,1])
for n in [5,7,8,12,30]:
    add_special(f"Qcyclo{n}",cyclo_Q(n))
add_special("2y2-4y+1",[1,-4,2]); add_special("3y2-7y+3",[3,-7,3])
add_special("3y2-6y+1",[1,-6,3]); add_special("2y-1",[-1,2])
print("special",special)
# DP over subsets: state (t_used, lead_prod, q0_parity) -> (min Y_S, subset tuple)
# q0_parity = Q_S(0) mod2 (product)
from collections import defaultdict
dp={(0,1,1):(0.0,())}
for name,ts,ysum,lead,q0 in special:
    ndp=dict(dp)
    for (tu,lp,par),(yv,sub) in dp.items():
        key=(tu+ts,lp*lead,(par*(q0&1))&1)
        val=(yv+ysum,sub+(name,))
        if key not in ndp or val[0]<ndp[key][0]: ndp[key]=val
    dp=ndp
print("dp states",len(dp))

def LB_total(case,d,L):
    degA=d-3 if case=='A' else d-2
    if degA<0: return None
    t=degA//2; delta=degA%2
    ceil=2*t+delta-((3+L/2) if case=='A' else (2+L/2))
    best=(1e9,None)
    for (tu,lp,par),(yv,sub) in dp.items():
        if tu>t or L%lp!=0: continue
        trem=t-tu; Lrem=L//lp
        if trem==0:
            if case=='B' and d%2==0 and par==1: continue # Q(0) must be even
            lb=yv
        else:
            reward=w0*math.log(2) if (case=='B' and d%2==0 and par==1) else 0.0
            lb=yv + (-trem*beta_cert - Ddeg*math.log(Lrem) + reward)
        if lb<best[0]: best=(lb,sub)
    # effective ceiling from a1 integrality Y in (1/L)Z, Y<ceil
    ceil_eff=(math.ceil(L*ceil-1e-9)-1)/L if ceil>0 else ceil
    return t,delta,ceil,ceil_eff,best[0],best[1]

for case,d,L in [('A',37,15),('A',37,14),('B',37,16),('B',36,15),('A',22,7),('B',22,10),('A',25,10),('B',25,11),('A',28,10),('B',28,13)]:
    print(case,d,L,LB_total(case,d,L))
print("\nWeaker caps (fixed-phi sum-LP + S-splitting + mod2 + a1 integrality):")
for dmax in [22,25,28,30,32,34,35,36,37]:
    caps={}
    for case in 'AB':
        notruled=[]
        for L in range(2,81):
            ruled=True
            for d in range(4,dmax+1):
                t,delta,ceil,ceil_eff,lb,sub=LB_total(case,d,L)
                if ceil<=0: continue
                if lb<=ceil_eff+1e-9: ruled=False;break
            if not ruled: notruled.append(L)
        caps[case]=max(notruled) if notruled else None
    print(dmax,caps)
