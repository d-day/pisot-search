"""Compare with the B1 single endpoint projection on precisely the same prefixes."""
from combined import *
@cache
def payment(t,L,A1,x):
    W=Q(2*(A1+L),L*L)-Q(4,L)-1
    p=1 if x%2 else 2
    if W*x<=p: return None
    return (2*t*ln(W*x/(W*x-p))[0]*SCALE)//1

def endpoint(t,A):
    L=A[0]
    M=4*t
    H,D=gram(t,A,M=M,endpoint=True,short=True)
    U=H[0][0]
    V=H[0][1]+H[0][2]
    C=H[1][1]+2*H[1][2]+H[2][2]-D*ceiling(t,L,A[1],0,0,0,M)
    delta=V*V-U*C
    if delta<0: return False
    r=isqrt(delta)
    lo,hi=-((r+V)//U),(r-V)//U
    if hi-lo>512: return True
    for x in range(max(1,lo),hi+1):
        e=payment(t,L,A[1],x)
        if e is not None and U*x*x+2*V*x+C+D*e<=0: return True
    return False

if __name__=='__main__':
    survivors=[]
    stats=defaultdict(lambda:[0]*9)
    for t,A,mask in json.load(open('sample.json')):
        row=stats[t,A[0]]
        row[0]+=1
        if not endpoint(t,A): continue
        row[1]+=1
        if not mask: continue
        row[2]+=1
        v=tails(t,A,mask,PICKS)[2]
        if not v: continue
        row[3]+=1
        v=tails(t,A,v,grid)[2]
        if not v: continue
        row[4]+=1
        v=tails(t,A,v,grid,M=4*t)[2]
        if not v: continue
        row[5]+=1
        pos=conditional(t,A,v,0)
        neg=conditional(t,A,v,1)
        survivors.append([t,A,v,pos,neg])
        row[6]+=bool(pos)
        row[7]+=bool(neg)
        row[8]+=bool(pos|neg)
    with open("survivors.json","w") as out:
        json.dump(survivors,out)
    with open('compare.csv','w',newline='') as file:
        out=csv.writer(file)
        out.writerow(['t','L','sample','reference','eight','tail8','wide','two_orders','pos','neg','either'])
        for (t,L),v in sorted(stats.items()):
            out.writerow([t,L,*v])
    for L in range(4,8):
        print(L,[sum(stats[t,L][i] for t in range(13,18)) for i in range(9)])
