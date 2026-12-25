"""Cross-check projected energies against full Newton recurrences with no moment derivatives."""
from tail import *

def direct(t,A,M,s,endpoint,short,l,u,f,y,x=None):
    L=A[0]
    K=2*len(A)-1-2*short
    def score(r):
        b=A+list(r)
        if x is not None:
            b.append(y-(-1)**t*x+sum((2*(-1)**(t-i)-(2 if (t-i)%3==0 else -1))*v for i,v in enumerate(b)))
        if endpoint:
            mid=(-1)**t*y-sum(2*(-1)**(t-i)*v for i,v in enumerate(b))
        else:
            mid=y-sum((2 if (t-i)%3==0 else -1)*v for i,v in enumerate(b))
        coeff=b+[mid]+b[::-1]
        sums=[0]
        val=0
        for k in range(1,K+1):
            sums.append(-(sum(coeff[j]*sums[k-j] for j in range(1,k))+k*Q(coeff[k]))/L)
            co=Q([2,1,-1,-2,-1,1][k%6],2)
            m=(-1)**k*sums[k]
            val+=(weight(M,k)*SCALE//1)*(m+Q(1+l,2)+Q(u-2*f,2)*co)**2
            if s: val-=2*tilt(t,s)[1][k]*m
        return val
    n=3 if x is None else 2
    zero=[0]*n
    C=score(zero)
    E=[[int(i==j) for j in range(n)] for i in range(n)]
    h=[score(e) for e in E]
    V=[(h[i]-score([-v for v in e]))/4 for i,e in enumerate(E)]
    H=[[(score([x+y for x,y in zip(e,b)])-h[i]-h[j]+C)/2 for j,b in enumerate(E)] for i,e in enumerate(E)]
    for i in range(n):
        C-=V[i]**2/H[i][i]
        for j in range(i+1,n):
            V[j]-=V[i]*H[i][j]/H[i][i]
            for k in range(i+1,n):
                H[j][k]-=H[i][j]*H[i][k]/H[i][i]
    return C

seen=set()
tests=0
for t,A,mask in json.load(open("sample.json")):
    if (t,A[0]) in seen: continue
    seen.add((t,A[0]))
    for M,s,endpoint,short in [(4*t,0,True,True),(2*t,0,False,False),(4*t,0,False,False),(2*t,Q(3,4),False,False),(2*t,Q(-3,10),False,False)]:
        H,D=gram(t,A,s,M,endpoint,short)
        l,u,f,y=(0,0,0,7) if endpoint else (12,20,t%2,3)
        v=[y,1,1+l,u-2*f]
        result=Q(sum(v[i]*v[j]*H[min(i,j)][max(i,j)] for i in range(4) for j in range(4)),D)
        assert direct(t,A,M,s,endpoint,short,l,u,f,y)==result
        tests+=1
    for M in (2*t,4*t):
        H,D=gram(t,A,M=M,joint=True)
        v=[7,-3,1,11,28]
        result=Q(sum(v[i]*v[j]*H[min(i,j)][max(i,j)] for i in range(5) for j in range(5)),D)
        assert direct(t,A,M,0,False,False,10,28,0,-3,7)==result
        tests+=1
assert tests==140
print(tests,"independent exact projection checks passed")
