"""Fix the endpoint and intersect the integer intervals for Q(1) at both kernel orders."""
from compare import *
from check_sample import up

@cache
def fix(t,L,A1,x,f,l,u):
    W=Q(2*(A1+L),L*L)-Q(4,L)-1
    p=1 if x%2 else 2
    Z=W-Q(p,x)
    assert Z>0
    R=2*t-2*f+f*u
    val=up(R,Z/R)+up(-R-l,W/(R+l))+up(-l,l*x)
    return -((-val*SCALE)//1)

def equations(t,A,x,f,mat,pairs):
    for M,(H,D) in mat:
        for l,u in pairs:
            a,b=l+1,u-2*f
            U=H[1][1]
            V=H[0][1]*x+H[1][2]+a*H[1][3]+b*H[1][4]
            C=H[2][2]+2*a*H[2][3]+2*b*H[2][4]+a*a*H[3][3]+2*a*b*H[3][4]+b*b*H[4][4]
            C+=x*(H[0][0]*x+2*(H[0][2]+a*H[0][3]+b*H[0][4]))
            C-=D*(ceiling(t,A[0],A[1],f,l,u,M)+fix(t,A[0],A[1],x,f,l,u))
            yield U,V,C,0 if f else D*u

def feasible(t,A,x,f,mat,pairs):
    if f:
        return all(C<=0 for U,V,C,u in equations(t,A,x,f,mat,pairs))
    eq=[]
    for U,V,C,u in equations(t,A,x,f,mat,pairs):
        if V*V<U*C: return False
        eq.append((U,V,C,u))
    for sign in (-1,1):
        lo,hi=1,None
        for i in range(12):
            old=lo
            for U,V,C,u in eq:
                disc=V*V-U*(C+u*lower_log(old))
                if disc<0:
                    hi=0
                    break
                r=isqrt(disc)
                lo=max(lo,-((r+sign*V)//U))
                b=(r-sign*V)//U
                hi=b if hi is None else min(hi,b)
                if lo>hi: break
            if lo>hi: break
            if lo==old or i==11: return True
    return False

def joint(t,A,mask):
    # The original single-site bound through K=2n+1 supplies a finite X interval.
    L=A[0]
    H,D=gram(t,A,M=4*t,endpoint=True)
    U,V=H[0][0],H[0][1]+H[0][2]
    C=H[1][1]+2*H[1][2]+H[2][2]-D*ceiling(t,L,A[1],0,0,0,4*t)
    disc=V*V-U*C
    if disc<0: return 0,0,0
    root=isqrt(disc)
    lo=max(1,-((root+V)//U))
    hi=(root-V)//U
    if hi-lo>512: return mask,mask,mask
    mat=[(M,gram(t,A,M=M,joint=True)) for M in (4*t,2*t)]
    short=cheap=full=0
    for x in range(lo,hi+1):
        e=payment(t,L,A[1],x)
        if e is None or U*x*x+2*V*x+C+D*e>0: continue
        short=mask
        for f in [0,1]:
            bit=1<<f
            if mask&bit and not full&bit:
                if feasible(t,A,x,f,mat,PICKS[f]):
                    cheap|=bit
                    if feasible(t,A,x,f,mat,grid[f]): full|=bit
        if full==mask: break
    return short,cheap,full

if __name__=='__main__':
    stats=defaultdict(lambda:[0]*7)
    for t in range(13,18):
        for L in range(4,8):
            stats[t,L]=[0]*7
    for t,A,mask,pos,neg in json.load(open('survivors.json')):
        r=stats[t,A[0]]
        short,cheap,full=joint(t,A,mask)
        for i,v in enumerate([mask,short,cheap,full,pos&full,neg&full,(pos|neg)&full]):
            r[i]+=bool(v)
    with open('joint.csv','w',newline='') as file:
        out=csv.writer(file)
        out.writerow(['t','L','two_orders','longer_endpoint','joint8','joint','positive','negative','either'])
        for (t,L),v in sorted(stats.items()):
            out.writerow([t,L,*v])
    for L in range(4,8):
        print(L,[sum(stats[t,L][i] for t in range(13,18)) for i in range(7)])
