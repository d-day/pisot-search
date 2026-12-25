"""Exact charged tail bound for the B1 audit. Only Python's standard library is needed."""
from check_sample import weight, ceiling, SCALE, cache, ln, Q, PICKS, up
from math import isqrt
from collections import defaultdict
import csv,json

@cache
def setup(M,L,K):
    return [(weight(M,k)*SCALE//1)*L**(2*(K-k)) for k in range(1,K+1)]

@cache
def tilt(t,s):
    z=Q(1 if s>0 else -1,2)
    assert (z==Q(1,2) and z<s<1) or (z==Q(-1,2) and z<s<0)
    K=2*(t-4)+1
    errors=Q(abs(s)**(2*t-1)/(1-abs(s))+abs(z)**(2*t-1)/(1-abs(z)),2*t-1)
    ecoef=[0]
    correction=0
    const=lin=coslin=0
    for k in range(1,2*t-1):
        e=((-s)**k-(-z)**k)/k
        co=Q([2,1,-1,-2,-1,1][k%6],2)
        if k<=K:
            v=round(e*SCALE)
            ecoef.append(v)
            errors+=abs(e-Q(v,SCALE))
            correction+=4*Q(v,SCALE)*co
        else:
            const+=e*e/weight(2*t,k)
            lin-=e
            coslin-=e*co
    return z,ecoef,errors,correction,const,lin,coslin

@cache
def correction_terms(t,L,A,f,s):
    z,_,err,corr,c,lin,coslin=tilt(t,s)
    F=Q(2*(A+L),L*L)-Q(4,L)-1
    ratio=s/z
    V=1+2*(1/z-z)/L
    W=ratio*F+(1-ratio)*(1-z*s)*V/(1-z*z)
    if W<=0: return None
    ge=((1+s)/(1+z))**2
    gc=(1+s+s*s)/(1+z+z*z)
    N=2*t-2*f
    h=up(1,W/F)
    return (N*h+2*N*err+c+lin+2*f*coslin-f*corr,
            h+up(-1,ge)+lin, f*(h+up(-1,gc))+coslin)

@cache
def rhs(t,L,A,f,l,u,s,M):
    val=ceiling(t,L,A,f,l,u,M)
    if s:
        x,y,z=correction_terms(t,L,A,f,s)
        val-=(-(x+l*y+u*z)*SCALE)//1
    return val

def gram(t,A,slope=0,M=None,endpoint=False,short=False,joint=False):
    M=M or 2*t
    if slope: assert M==2*t and not short
    L=A[0]
    n=len(A)-1
    K=2*n+1-2*short
    # Coordinates (A[n+1],...,A[t-1], y=Q(1), 1, l+1, u-2f)
    assert t-n==4
    dy=lambda i: 2 if (t-i)%3==0 else -1
    if endpoint: dy=lambda i: 2*(-1)**(t-i)  # Q(0) coefficients before the sign change
    y0=sum(dy(i)*v for i,v in enumerate(A))
    if joint:
        assert not endpoint and not slope
        diff=lambda i: 2*(-1)**(t-i)-dy(i)
        offset=sum(diff(i)*v for i,v in enumerate(A))
    B=A+[0]*4
    B+=B[-2:0:-1]
    c=[0]
    inv=[1]
    H=[[0]*7 for i in range(7)]
    for k,w in enumerate(setup(M,L,K),1):
        # c[k] = L**k times the uncharged power sum for a zero tail.
        c.append(-k*B[k]*L**(k-1)-sum(B[j]*c[k-j]*L**(j-1) for j in range(1,k)))
        if k<=n:
            inv.append(-sum(A[j]*inv[k-j]*L**(j-1) for j in range(1,k+1)))
        s=4*(-1)**k
        def sensitivity(j):
            return -s*k*L**(j-1)*inv[k-j] if j<=k else 0
        Y=sensitivity(t)
        row=[sensitivity(i)+sensitivity(2*t-i)-dy(i)*Y for i in range(n+1,t)]
        row.extend([(-1)**t*Y if endpoint else Y,s*c[k]-y0*Y,2*L**k,[2,1,-1,-2,-1,1][k%6]*L**k])
        if joint:
            # Set A[t-1] = y - (-1)^t x + sum_{i<t-1} diff(i) A[i].
            delta=row[2]
            row[0]+=delta*diff(n+1)
            row[1]+=delta*diff(n+2)
            row[2]=-(-1)**t*delta
            row[3]+=delta
            row[4]+=offset*delta
        for i,h in enumerate(H):
            wi=w*row[i]
            for j in range(i,7):
                h[j]+=wi*row[j]
        if slope:
            # Add -2*ell*m for the raw circle. The removed pair is in correction_terms.
            coef=-4*tilt(t,slope)[1][k]*L**(2*K-k)
            for i in range(5):
                H[i][4]+=coef*row[i]*(2 if i==4 else 1)
    # Exact Schur complement by fraction-free elimination of the first 3 variables.
    denom=1
    pivots=2 if joint else 3
    for r in range(pivots):
        pivot=H[r][r]
        assert pivot>0
        for i in range(r+1,7):
            for j in range(i,7):
                v=pivot*H[i][j]-H[r][i]*H[r][j]
                H[i][j],rem=divmod(v,denom)
                assert not rem
        denom=pivot
    return [row[pivots:] for row in H[pivots:]],denom*16*L**(2*K)

@cache
def lower_log(m):
    return (ln(Q(m))[0]*SCALE)//1

def tails(t,A,mask,grid,slope=0,M=None):
    M=M or 2*t
    if slope and correction_terms(t,A[0],A[1],0,slope) is None: return (0,0,0)
    H,D=gram(t,A,slope,M)
    initial=project=integer=0
    for f in (0,1):
        bit=1<<f
        if not (mask & bit): continue
        U=H[0][0]
        assert U>0
        equations=[]
        for l,u in grid[f]:
            a,b=l+1,u-2*f
            V=H[0][1]+a*H[0][2]+b*H[0][3]
            C=H[1][1]+2*a*H[1][2]+2*b*H[1][3]+a*a*H[2][2]+2*a*b*H[2][3]+b*b*H[3][3]
            C-=D*rhs(t,A[0],A[1],f,l,u,slope,M)
            if V*V<U*C: break
            equations.append((V,C,u))
        else:
            initial|=bit
            if f:
                if all(C<=0 for V,C,u in equations):
                    project|=bit
                    integer|=bit
                continue
            for sign in [-1,1]:
                lo,hi=1,None
                for iteration in range(10):
                    old=lo
                    for V,C,u in equations:
                        delta=V*V-U*(C+D*u*lower_log(old))
                        if delta<0:
                            hi=0
                            break
                        root=isqrt(delta)
                        lo=max(lo,-((root+sign*V)//U))
                        top=(root-sign*V)//U
                        hi=top if hi is None else min(hi,top)
                        if lo>hi: break
                    if lo>hi: break
                    if iteration==0: project|=bit
                    if lo==old or iteration==9:
                        integer|=bit
                        break
    return initial,project,integer

if __name__=='__main__':
    stats=defaultdict(lambda:[0]*7)
    for t,A,mask in json.load(open('sample.json')):
        row=stats[t,A[0]]
        row[0]+=1
        if mask:
            row[1]+=1
            a,b,c=tails(t,A,mask,PICKS)
            row[2]+=bool(a)
            row[3]+=bool(b)
            row[4]+=bool(c)
            row[5]+=bool(c&1)
            row[6]+=bool(c&2)
    with open('tail.csv','w',newline='') as file:
        out=csv.writer(file)
        out.writerow(['t','L','sample','eight','real_tail','integer_y','with_log','possible_nonfactor','possible_factor'])
        for (t,L),v in sorted(stats.items()):
            out.writerow([t,L,*v])
    for L in range(4,8):
        print(L,[sum(stats[t,L][i] for t in range(13,18)) for i in range(7)])
