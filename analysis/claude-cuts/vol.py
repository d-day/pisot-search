# Heuristic expected number of monic integer Q of degree e with e-1 roots in (0,4) and one in (-Y,0):
# E = (1/(e-1)!) * int_{y0} int_{[0,4]^{e-1}} |Vand(y)| prod (y_i - y0) dy dy0   (Monte Carlo)
import numpy as np, math
rng=np.random.default_rng(0)
Y=22.1
for e in range(2,19):
    n=e-1; M=200000
    y=rng.uniform(0,4,(M,n)); y0=rng.uniform(-Y,0,M)
    lv=np.zeros(M)
    for i in range(n):
        for j in range(i+1,n): lv+=np.log(np.abs(y[:,i]-y[:,j]))
    lv+=np.log(y-y0[:,None]).sum(1)
    mx=lv.max(); est=np.exp(mx)*np.mean(np.exp(lv-mx))*4**n*Y/math.factorial(n)
    print(e, '%.3g'%est)
