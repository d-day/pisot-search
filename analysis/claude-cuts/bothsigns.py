import numpy as np, random
rng=random.Random(11)
def gen(d,c0):
    while True:
        cs=[rng.randint(-2,2) for _ in range(d-2)]; a=-(sum(map(abs,cs))+abs(c0)+1+rng.randint(0,3))
        P=np.array([1,a]+cs+[c0],float); r=np.roots(P); out=[x for x in r if abs(x)>1+1e-9]
        if len(out)==1 and out[0].real>1 and abs(out[0].imag)<1e-9 and min(abs(abs(x)-1) for x in r)>1e-6: return P,out[0].real
print('c0  d  beta   | lc*|x| (m-1 sign)  lc*|x| (m+1 sign)')
for _ in range(12):
    d=rng.randint(8,16); c0=rng.choice([2,3,-2,-3,5]); P,b=gen(d,c0); s=1 if c0>0 else -1
    out=[]
    for ss in (s,-s):
        D=P[::-1]-ss*P; r=np.roots(D); x=max(abs(r)); out.append(abs(D[0])*x)
    print(c0,d,round(b,2),'|',round(out[0],2),round(out[1],2))
