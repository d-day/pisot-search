"""Check the dual corollary and D1-D4 of docs/T16_T17_CUT_PROPOSALS.md on real Pisot units.

Checks 1-7 are exact (Fraction and int); the partner relation (item 8) and the witness points use floats.
- D1: lc(W~) = 2, lc(Q) = L, w_1 = L + 2k - 4m - 2(e - delta).
- sum: sum of tau_k = A/2 by Euler-Jacobi. Given D1 this is an algebraic identity, so it adds no evidence beyond D1.
- positive: Cauchy index of (Q~ - (L/2) W~)/W~ equals m, so W~ has m simple real roots and every tau_k > 0.
- D2: by Sturm counts, m - 1 roots in (0, 4), all roots > 0, all roots < 4 + A/L; a root at exactly 4 is
  allowed only as the top root (Theorem 2 lets v_m be >= 4; it happens in case B).
- D3: pole sums equal L/2 by Euler-Jacobi on Q~/y and Q~/(y - 4).
- resultant: |Res(Q, W~)| = 2^t' n with n >= 1 (Theorem 4).
- D4: |disc W~| >= 2^(t'-2) n |W~(0)|^delta |W~(4)|^e (2m/A)^m, compared as rationals.
Item 8 compares the z-masses of D/S with tau_k / (2 v_k (4 - v_k)); units where a float check misses 1e-8 are
redone at 60 decimal digits. Roots at exactly v = 4 are skipped there (z = 1 is then a multiple root of S).
"""
import argparse, cmath, json, math, sys, time
from decimal import Decimal, getcontext
from fractions import Fraction as F
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from qw_tools import pmul, peval

ROOT = Path(__file__).resolve().parents[1]
def strip(p):
    p=list(p)
    while len(p)>1 and not p[0]: p.pop(0)
    return p

def rem(a,b):
    a=list(map(F,a)); b=strip(list(map(F,b)))
    if b == [0]: raise ZeroDivisionError
    while len(a)>=len(b) and a != [0]:
        c=a[0]/b[0]
        for j,x in enumerate(b): a[j]-=c*x
        a=strip(a)
    return a

def resultant(a,b):
    a=strip(list(map(F,a))); b=strip(list(map(F,b)))
    if a==[0] or b==[0]: return F(0)
    m=len(a)-1; n=len(b)-1
    if n==0: return b[0]**m
    if m==0: return a[0]**n
    if m<n: return (-1)**(m*n)*resultant(b,a)
    r=rem(a,b)
    if r==[0]: return F(0)
    return (-1)**(m*n)*b[0]**(m-(len(r)-1))*resultant(b,r)

def primitive(p):
    p=strip(p)
    den=math.lcm(*(x.denominator if isinstance(x,F) else 1 for x in p))
    v=[int(x*den) for x in p]; gcd=math.gcd(*v)
    return [x//gcd for x in v] if gcd else [0]

def derivative(p): return [c*(len(p)-1-i) for i,c in enumerate(p[:-1])] or [0]
def chain(a,b):
    out=[primitive(a),primitive(b)]
    if out[1]==[0]: return out[:1]
    while True:
        r=primitive([-x for x in rem(out[-2],out[-1])])
        if r==[0]: return out
        out.append(r)

def signs(seq,x):
    vals=[]
    for p in seq:
        if x is None: v=p[0]
        elif x=='-inf': v=p[0]*(-1 if (len(p)-1)%2 else 1)
        else: v=peval(p,x)
        if v: vals.append(1 if v>0 else -1)
    return sum(a!=b for a,b in zip(vals,vals[1:]))
def count(seq,a,b): return signs(seq,a)-signs(seq,b)
def ej(g,w):
    r=rem(g,w)
    return (r[0] if len(r)==len(w)-1 else F(0))/w[0]
def setup(u):
    e=int(u['case'][0]=='A'); d=int(u['case'][1]); L=u['L']; t=u['t']; m=t+e+d
    A=F(u['Q'][1]+2*t*L-L*(u['k']+e-d))-F(L*L,2)
    q=u['Q'][:]
    if d: q=pmul(q,[1,0])
    if e: q=pmul(q,[1,-4])
    return e,d,L,t,m,A,q

def evaluate(u, floats=True):
    e,d,L,t,m,A,q=setup(u); w=u['Wt']; sc=chain(w,derivative(w)); f=strip([F(x)-F(L,2)*y for x,y in zip(q,w)]); idx=count(chain(w,f),'-inf',None)
    bound=4+A/L
    residue=ej(q,w)
    d3= (not d or ej(q[:-1],w)==F(L,2)) and (not e or ej(div_linear(q,4),w)==F(L,2))
    res=abs(resultant(u['Q'],w)); disc=abs(F(resultant(w,derivative(w)),w[0])); tp=t-(u['case']=='B0')
    rhs=d4_rhs(u,A)
    checks={'D1':w[0]==2 and u['Q'][0]==L and w[1]==L+2*u['k']-4*m-2*(e-d), 'sum':residue==A/2,'positive':idx==m,'D2':d2(w,m,bound),'D3':d3,'resultant':u['n']>=1 and res==2**tp*u['n'],'D4':disc>=rhs}
    result={'checks':checks,'slack':float(format(math.log10(abs(disc.numerator*rhs.denominator))-math.log10(abs(disc.denominator*rhs.numerator)),'.6g')) if disc and rhs else None,'slack_exact_zero':disc==rhs,'root_at_4':peval(w,4)==0}
    if floats and checks['positive']:
        try:
            result.update(partner(u,sc,A,q))
        except (ZeroDivisionError, OverflowError, ValueError) as exc:
            result['partner_error_message']=str(exc)
    return result

def d4_rhs(u,A):
    e,d,L,t,m,_,_=setup(u); w=u['Wt']; tp=t-(u['case']=='B0')
    return F(2)**(tp-2)*u['n']*abs(peval(w,0))**d*abs(peval(w,4))**e*(F(2*m,1)/A)**m

def d4_holds(u,A):
    w=u['Wt']; return abs(F(resultant(w,derivative(w)),w[0]))>=d4_rhs(u,A)

def d2(w,m,bound):
    """D2 by Sturm counts on the square-free W~; a root at 4 is deflated and must be the top root."""
    if peval(w,0)==0 or peval(w,bound)==0: return False
    top4=peval(w,4)==0
    if top4: w=div_linear(w,4)
    if peval(w,4)==0: return False
    sc=chain(w,derivative(w)); deg=len(w)-1
    inside=count(sc,F(0),F(4)); positive=count(sc,F(0),None); beyond=count(sc,bound,None)
    if top4: return inside==deg==m-1 and positive==deg and beyond==0
    return inside>=m-1 and positive==m and beyond==0

def div_linear(p,a):
    out=[p[0]]
    for c in p[1:-1]: out.append(c+a*out[-1])
    if p[-1]+a*out[-1]!=0: raise ValueError('not divisible')
    return out

def roots(w,sc,upper,iterations=65,exact=False):
    # Isolate by exact Sturm counts, then evaluate bisection in float arithmetic.
    intervals=[(F(0),F(upper),count(sc,F(0),F(upper)))]; isolated=[]
    while intervals:
        a,b,n=intervals.pop()
        if not n: continue
        if n==1: isolated.append((a,b)); continue
        mid=(a+b)/2
        if peval(w,mid)==0: mid=(2*a+b)/3
        left=count(sc,a,mid); intervals.extend([(a,mid,left),(mid,b,n-left)])
    out=[]
    for a,b in sorted(isolated):
        for _ in range(iterations):
            mid=(a+b)/2
            if peval(w,mid)==0: a=b=mid; break
            if count(sc,a,mid): b=mid
            else: a=mid
        out.append((a+b)/2 if exact else float((a+b)/2))
    return out

def dc_mul(x,y): return (x[0]*y[0]-x[1]*y[1], x[0]*y[1]+x[1]*y[0])
def dc_div(x,y):
    n=y[0]*y[0]+y[1]*y[1]; return ((x[0]*y[0]+x[1]*y[1])/n, (x[1]*y[0]-x[0]*y[1])/n)
def dc_eval(p,z):
    acc=(Decimal(0),Decimal(0))
    for c in p: acc=dc_mul(acc,z); acc=(acc[0]+Decimal(c),acc[1])
    return acc

def partner_precise(u,sc,A,q):
    """Item 8 at 60 digits: roots to about 2^-200 by exact Sturm bisection, then Decimal complex arithmetic."""
    getcontext().prec=60
    w=u['Wt']; vs=roots(w,sc,math.ceil(float(4+A/u['L']))+1,iterations=200,exact=True)
    p=u['P']; s=p[-1]; rev=p[::-1]; D=[a-s*b for a,b in zip(rev,p)]; Sp=derivative([a+s*b for a,b in zip(rev,p)]); wp=derivative(w)
    worst=Decimal(0)
    for vf in vs:
        if vf==4: continue
        v=Decimal(vf.numerator)/Decimal(vf.denominator)
        dec=lambda x: Decimal(x.numerator)/Decimal(x.denominator)
        tau=dec(F(peval(q,vf)))/dec(F(peval(wp,vf)))
        target=tau/(2*v*(4-v)); a=v-2; disc=a*a-4
        z1=((a+disc.sqrt())/2,Decimal(0)) if disc>=0 else (a/2,(-disc).sqrt()/2)
        for z in (z1,dc_div((Decimal(1),Decimal(0)),z1)):
            r=dc_div(dc_eval(D,z),dc_mul((2*z[0],2*z[1]),dc_eval(Sp,z))); r=(-r[0],-r[1])
            err=((r[0]-target)**2+r[1]**2).sqrt()/abs(target); worst=max(worst,err)
    return float(worst)

def partner(u,sc,A,q):
    w=u['Wt']; vs=roots(w,sc,math.ceil(float(4+A/u['L']))+1)
    if peval(w,4)==0: vs=[v for v in vs if v!=4.0]  # exact root 4: bisection stops on it, so the float is exactly 4.0
    if not vs: return {'partner_skipped':'the only root of W~ is y = 4'}
    p=u['P']; s=p[-1]; rev=p[::-1]; D=[a-s*b for a,b in zip(rev,p)]; S=[a+s*b for a,b in zip(rev,p)]; Sp=derivative(S); wp=derivative(w)
    errors=[]; masses=[]; taus=[]
    for v in vs:
        tau=peval(q,v)/peval(wp,v); taus.append(tau)
        target=tau/(2*v*(4-v)); a=v-2; z1=(a+cmath.sqrt(a*a-4))/2; z2=1/z1
        pair=[]
        for z in (z1,z2):
            r=-peval(D,z)/(2*z*peval(Sp,z)); errors.append(abs(r-target)/abs(target)); pair.append(r.real)
        masses.append(sum(pair)/2)
    out={'above4':vs[-1]>4,'last_negative':masses[-1]<0,'circle_ratio':float(format(sum(2*r for v,r in zip(vs,masses) if 0<v<4)/float(A/2),'.6g')),'tau_sum':float(format(sum(taus),'.6g')),'partner_error':float(format(max(errors),'.6g')),'partner_pass':max(errors)<1e-8,'v4_skipped':peval(w,4)==0}
    if not out['partner_pass']:
        out['partner_error_precise']=float(format(partner_precise(u,sc,A,q),'.6g')); out['partner_pass']=out['partner_error_precise']<1e-8
    return out

def witness(path):
    raw=Path(path).read_bytes(); lines=raw.decode('utf-8-sig').splitlines(); data=[]
    for i,line in enumerate(lines,1):
        if not line.strip() or line.startswith('surviving (cell, class, A_1) at L=6 with a stored point: '): continue
        try: data.append(json.loads(line))
        except ValueError as ex: raise ValueError(f'{path}:{i}: {ex}') from ex
    results=[]
    for u in data:
        e=int(u['case'][0]=='A'); d=int(u['case'][1]); v=u['v']; ys=u['y']+([0] if d else [])+([4] if e else []); m=len(v); A=F(u['A1'])-6*(2+e-d)-18
        tau=[3*math.prod(x-y for y in ys)/math.prod(x-z for j,z in enumerate(v) if j!=i) for i,x in enumerate(v)]
        err=abs(sum(tau)-float(A/2)); poles=all(abs(sum(a/(x-p) for a,x in zip(tau,v))-3)<1e-3 for p,on in ((0,d),(4,e)) if on)
        complete=len(u['y'])==14 and len(v)==14+e+d
        results.append({'complete':complete,'positive':complete and all(x>0 for x in tau),'sum':complete and err<1e-3,'sum_error':err,'D3':complete and poles,'D2':complete and sum(0<x<=4 for x in v)>=m-1 and all(0<x<4+float(A)/6 for x in v)})
    return results

def controls(units):
    results={'Q1':True,'W1':True,'nonreal':True,'D4':True}
    for u in units:
        base=evaluate(u,False); v=dict(u); v['Q']=u['Q'][:]; v['Q'][1]+=1; results['Q1'] &= ej(setup(v)[-1],v['Wt']) != setup(u)[5]/2
        v=dict(u); v['Wt']=u['Wt'][:]; v['Wt'][1]+=2; results['W1'] &= not evaluate(v,False)['checks']['D1']
        v=dict(u); v['Wt']=u['Wt'][:]; v['Wt'][len(v['Wt'])//2]+=10**6; e,d,L,t,m,A,q=setup(v); f=strip([F(x)-F(L,2)*y for x,y in zip(q,v['Wt'])]); results['nonreal'] &= count(chain(v['Wt'],f),'-inf',None)!=m
        # D4 must hold at the true A and fail once A is divided by c with c^m above the slack (RHS grows like A^-m).
        e,d,L,t,m,A,q=setup(u); w=u['Wt']; slack=abs(F(resultant(w,derivative(w)),w[0]))/d4_rhs(u,A)
        c=2
        while F(c)**m<=slack: c+=1
        results['D4'] &= d4_holds(u,A) and not d4_holds(u,A/c)
    return results

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--units',default=str(ROOT/'data/units1.json')); ap.add_argument('--witness',default=str(ROOT/'certs/witness_points_t14_L6.jsonl')); ap.add_argument('--every',type=int,default=1); ap.add_argument('--json'); args=ap.parse_args()
    units=json.loads(Path(args.units).read_text(encoding='utf-8-sig'))[::args.every]; start=time.perf_counter(); rows=[]
    for i,u in enumerate(units):
        try: rows.append(evaluate(u))
        except Exception as exc: rows.append({'checks':{},'error':str(exc)})
        if (i+1)%50==0: print(f'{i+1}/{len(units)} units, {time.perf_counter()-start:.1f}s',flush=True)
    names=['D1','sum','positive','D2','D3','resultant','D4']; counts={name:sum(r.get('checks',{}).get(name,False) for r in rows) for name in names}; witnesses=witness(args.witness); neg=controls(units[::25]); partners=[r for r in rows if 'partner_pass' in r]
    summary={'units':len(rows),'counts':counts,'controls':neg,'control_units':len(units[::25]),'min_slack':min((r['slack'] for r in rows if 'slack' in r),default=None),'slack_exact_zero':sum(r.get('slack_exact_zero',False) for r in rows),'root_at_4':sum(r.get('root_at_4',False) for r in rows),'errors':sum('error' in r for r in rows),'partner_precise_redone':sum('partner_error_precise' in r for r in partners),'v4_skipped':sum(r['v4_skipped'] for r in partners),'partner_skipped':sum('partner_skipped' in r for r in rows),'partner_pass':sum(r['partner_pass'] for r in partners),'partner_tested':len(partners),'last_negative':sum(r['last_negative'] for r in partners),'above4':sum(r['above4'] for r in partners),'sign_agree':sum(r['above4']==r['last_negative'] for r in partners),'circle_ratio_range':[min((r['circle_ratio'] for r in partners),default=None),max((r['circle_ratio'] for r in partners),default=None)],'witness_counts':{k:sum(x[k] for x in witnesses) for k in ('complete','positive','sum','D3','D2')},'witness_count':len(witnesses),'witness_max_sum_error':max((x['sum_error'] for x in witnesses if x['complete']),default=0),'seconds':round(time.perf_counter()-start,3)}
    print(json.dumps(summary,indent=2),flush=True)
    if args.json: Path(args.json).write_text(json.dumps({'summary':summary,'units':rows},separators=(',',':')),encoding='utf-8')
    return 0 if all(n==len(rows) for n in counts.values()) and all(neg.values()) else 1
if __name__=='__main__': sys.exit(main())
