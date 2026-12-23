import numpy as np, math, itertools
from scipy.optimize import linprog
import sympy as sp
z,y=sp.symbols('z y')
def cyclo_Q(n):
    Phi=sp.cyclotomic_poly(n,z); deg=sp.Poly(Phi,z).degree()
    if deg%2==1: return None
    t=deg//2
    expr=sp.expand(Phi/z**t)
    # express in s=z+1/z via polynomial in s: use sp symmetrize? do linear algebra numeric exact with basis s^k
    # coefficients of expr as Laurent: get poly in z times z^t = Phi; Q(y) with y=s+2.
    # Solve for coeffs q_k of (s+2)^k basis using values / linear system rational
    # basis polys B_k(z)=z^t*(z+1/z+2)^k ; find q s.t. sum q_k B_k = Phi
    Bs=[]
    for k in range(t+1):
        Bs.append(sp.expand(z**t*(z+1/z+2)**k))
    # coeff matrix rows power 0..2t
    M=sp.Matrix([[sp.expand(B).coeff(z,i) for B in Bs] for i in range(2*t+1)])
    rhs=sp.Matrix([sp.expand(Phi).coeff(z,i) for i in range(2*t+1)])
    # least squares exact via first t+1 independent rows: use M.gauss_jordan_solve? use pinv rational via (M.T*M)^-1
    q=(M.T*M).inv()*M.T*rhs
    assert M*q==rhs
    return [int(q[k]) for k in range(t+1)]  # low->high, monic? lead q_t

D=[]
def add(name,coeff):
    coeff=tuple(coeff)
    if coeff not in [c for _,c in D]: D.append((name,coeff))
for k in range(5): add(f"y-{k}",[-k,1])
for n in range(3,41):
    q=cyclo_Q(n)
    if q and len(q)>2: add(f"Qcyclo{n}",q)
# extra small quadratics from kind4 winners
for name,c in [("y2-2y",[0,-2,1]),("2y2-4y+1",[1,-4,2]),("2y2-3y+1",[1,-3,2]),
               ("3y2-7y+3",[3,-7,3]),("3y2-6y+1",[1,-6,3]),("3y2-5y+1",[1,-5,3]),
               ("2y-1",[-1,2]),("y2-2y+2",[2,-2,1]),("y2-4y+5",[5,-4,1])]:
    add(name,c)
print("dict",len(D),[n for n,_ in D])

def solve(t,L,reward0=0.0,reward4=0.0,ngrid=1601):
    ys=np.linspace(0.0005,3.9995,ngrid)
    A=[];degs=[]
    for name,coeff in D:
        v=np.polyval(coeff[::-1],ys); A.append(np.log(np.maximum(np.abs(v),1e-12))); degs.append(len(coeff)-1)
    A=np.array(A).T; m=len(D)
    c=np.concatenate([np.array(degs)*math.log(L),[t]]).astype(float)
    # rewards: subtract reward*w for h=y (idx0) and h=y-4 (idx4)
    c[0]-=reward0; c[4]-=reward4
    Aub=np.hstack([A,-np.ones((len(ys),1))])
    res=linprog(c,A_ub=Aub,b_ub=ys,bounds=[(0,None)]*m+[(None,None)],method="highs")
    w=res.x[:m];beta=res.x[m];LB=-res.fun
    ys2=np.linspace(0,4,200001)[1:-1];phi=np.zeros_like(ys2)
    for wi,(name,coeff) in zip(w,D):
        if wi>1e-9: phi+=wi*np.log(np.maximum(np.abs(np.polyval(coeff[::-1],ys2)),1e-300))
    excess=np.max(phi-ys2-beta)
    used=[(D[i][0],round(float(w[i]),4)) for i in range(m) if w[i]>1e-5]
    return LB,beta,excess,used

cases=[("A37 L15",17,15,23.5,0,0),("A37 L14",17,14,24,0,0),("B37 L16",17,16,25,0,0),
       ("B36 L15 mod2",17,15,24.5,math.log(2),math.log(2)),("B36 L16 mod2",17,16,24,math.log(2),math.log(2)),
       ("A22 L7",9,7,12.5,0,0),("B22 L10 mod2",10,10,13,math.log(2),math.log(2)),
       ("A25 L10",11,10,14,0,0),("B25 L11",11,11,15.5,0,0),
       ("A28 L10",12,10,17,0,0),("B28 L13 mod2",13,13,17.5,math.log(2),math.log(2))]
for name,t,L,ceil,r0,r4 in cases:
    LB,beta,ex,used=solve(t,L,r0,r4)
    print(f"{name}: ceil={ceil} LB={LB:.4f} gap={ceil-LB:+.4f} excess={ex:.1e} used={used}")
