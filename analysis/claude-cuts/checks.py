import numpy as np, random
# (b) exterior-root identity on P2 (case A, L=1): (2/L)(beta-1/beta) - 1 = sum r_zeta * Poisson_{1/beta}(zeta)
P=np.array([1,2,-1,-13,-37,-74,-123,-182,-247,-313,-376,-435,-489,-537,-577,-607,-625,-630,-621,-599,-566,-525,-479,-431,-382,-333,-285,-239,-195,-153,-113,-77,-47,-24,-8,1,4,3,1],float)
Ps=P[::-1]; D=Ps-P            # c0=+1
L=abs(np.trim_zeros(D,'f')[0]); r=np.roots(np.trim_zeros(D,'f')); dD=np.polyder(np.trim_zeros(D,'f'))
beta=max(np.roots(P).real); b=1/beta
poles=[z for z in r if abs(z)>0.5]
m=[(-np.polyval(Ps,z)/(z*np.polyval(dD,z))).real for z in poles]
W=sum(m); lhs=(2/L)*(beta-b)-1; rhs=sum(mi*(1-b*b)/abs(z-b)**2 for mi,z in zip(m,poles))
print('P2: L',L,'W',round(W,6),'beta',beta,'lhs',lhs,'rhs',rhs)
# (a) Jensen bound (|c0|-1)|x| <= 2 beta on random non-unit Pisot
rng=random.Random(3); worst=0
for _ in range(400):
    d=rng.randint(5,16); c0=rng.choice([2,3,5,-2,-3,-5])
    while True:
        cs=[rng.randint(-2,2) for _ in range(d-2)]; a=-(sum(map(abs,cs))+abs(c0)+1+rng.randint(0,3))
        Q=np.array([1,a]+cs+[c0],float); rr=np.roots(Q); out=[x for x in rr if abs(x)>1+1e-9]
        if len(out)==1 and out[0].real>1 and abs(out[0].imag)<1e-9: break
    s=1 if c0>0 else -1; Dn=Q[::-1]-s*Q; x=max(abs(np.roots(Dn)))
    worst=max(worst,(abs(c0)-1)*x/(2*out[0].real))
print('max (|c0|-1)|x|/(2 beta) over 400 non-unit examples:',worst)
