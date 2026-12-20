# Corrected model: raw count of degree-t half-forms with leading L, t-1 roots in (0,4), one root y0<0
# with |x| <= beta/L (x+1/x+2 = y0).  count ~ L^t * vol.  Ratio between L=m+1 and L=m-1.
import numpy as np, math
rng=np.random.default_rng(1)
def logvol(t, Y, M=100000):
    n=t-1; y=rng.uniform(0,4,(M,n)); y0=rng.uniform(-Y,0,M)
    lv=np.zeros(M)
    for i in range(n):
        for j in range(i+1,n): lv+=np.log(np.abs(y[:,i]-y[:,j]))
    lv+=np.log(y-y0[:,None]).sum(1)
    mx=lv.max(); return mx+math.log(np.mean(np.exp(lv-mx)))+math.log(Y)
for t in (8,17):
  for m,beta in ((2,3),(2,6),(2,11),(3,6),(3,11),(5,8),(11,12)):
    r=[]
    for L in (m-1,m+1):
        xmax=beta/L
        Y=max(xmax+1/xmax-2,1e-9)
        r.append(t*math.log(L)+logvol(t,Y))
    print('t',t,'m',m,'beta',beta,'ratio N(m+1)/N(m-1) = %.3g'%math.exp(r[1]-r[0]))
