"""Honest ETA sampling for t=15,16,17 + Fable advisory payload (dry-run).

No fleet runs, no API calls. Samples are shadow-ledger style records:
{case,delta,t,L,subtasks_total,subtasks_done,nodes,seconds,survivors,
 phase_seconds:{enum,stage1,io},complete}
Estimator: stratified (case,delta,L-band) ratio estimator, heavy strata
oversampled, bootstrap CI over sampled tasks. Extrapolation is labelled.
"""
import json, math, random, statistics
from collections import defaultdict

T_VALUES=(15,16,17); CASES=("A","B"); DELTAS=(0,1)
L_BANDS=((2,3),(4,7),(8,99))  # peak band 4-7 per dashboard
# Dashboard ETA_ROWS hard-coded priors (nodes), replaced as samples arrive
PRIOR_NODES={15:(25e12,55e12),16:(250e12,550e12),17:(2.5e15,5.5e15)}
TOTAL_TASKS={15:34,16:36,17:29}

def stratum(r):
    band=next(i for i,(lo,hi) in enumerate(L_BANDS) if lo<=r["L"]<=hi)
    return (r["t"],r["case"],r["delta"],band)

def sampling_plan(budget_tasks=60, seed=1):
    """Weighted plan: peak L band gets half the budget (heavy tasks)."""
    rng=random.Random(seed); plan=[]
    weights=[0.25,0.5,0.25]
    for t in T_VALUES:
        for case in CASES:
            for delta in DELTAS:
                for band,(lo,hi) in enumerate(L_BANDS):
                    n=max(1,round(budget_tasks*weights[band]/(len(T_VALUES)*4)))
                    plan.append({"t":t,"case":case,"delta":delta,"L_band":[lo,hi],
                        "sample_tasks":n,"weight":weights[band],
                        "why":"peak-cost band" if band==1 else "coverage"})
    rng.shuffle(plan); return plan

def _task_nodes(r):
    # scale partial subtask progress; refuse tiny fractions (dishonest)
    frac=r["subtasks_done"]/r["subtasks_total"] if r.get("subtasks_total") else 1.0
    if frac<0.05: return None
    return r["nodes"]/frac

def estimate(samples, nps=5e6, burn_per_hr=1.52, boot=400, seed=2):
    """Return per-t estimate dict; prior used+labelled where unsampled."""
    by_t=defaultdict(list)
    for r in samples:
        v=_task_nodes(r)
        if v is not None and r["t"] in T_VALUES: by_t[r["t"]].append((r,v))
    rng=random.Random(seed); out={}
    for t in T_VALUES:
        rows=by_t.get(t,[]); total=TOTAL_TASKS[t]
        if not rows:
            lo,hi=PRIOR_NODES[t]
            out[t]={"t":t,"basis":"prior-only (dashboard ETA_ROWS), NOT sampled",
              "sampled_tasks":0,"total_tasks":total,"nodes":[lo,hi],
              "eta_days":[lo/nps/86400,hi/nps/86400],
              "cost_usd":[lo/nps/3600*burn_per_hr,hi/nps/3600*burn_per_hr]}
            continue
        # stratified mean per task, strata weighted by plan weights
        strata=defaultdict(list)
        for r,v in rows: strata[stratum(r)].append(v)
        def total_nodes(draw):
            s=0.0
            for k,vals in strata.items():
                w=[0.25,0.5,0.25][k[3]]/4  # per case/delta share
                picked=[rng.choice(vals) for _ in vals] if draw else vals
                s+=w*statistics.mean(picked)
            return s*total
        point=total_nodes(False)
        boots=sorted(total_nodes(True) for _ in range(boot))
        lo,hi=boots[int(.05*boot)],boots[int(.95*boot)-1]
        phases=defaultdict(float)
        for r,v in rows:
            for k,x in (r.get("phase_seconds") or {}).items(): phases[k]+=x
        out[t]={"t":t,"basis":"sampled" if len(rows)>=8 else "sampled (thin, wide CI)",
          "sampled_tasks":len(rows),"total_tasks":total,
          "strata_covered":len(strata),"strata_total":12,
          "nodes":[lo,point,hi],"eta_days":[lo/nps/86400,point/nps/86400,hi/nps/86400],
          "cost_usd":[lo/nps/3600*burn_per_hr,point/nps/3600*burn_per_hr,hi/nps/3600*burn_per_hr],
          "phase_seconds_sampled":dict(phases),
          "survivors_sampled":sum(r.get("survivors",0) for r,v in rows),
          "extrapolation":"unsampled strata contribute 0 weight; CI is bootstrap over sampled tasks only"}
    return out

def calibration(samples_done):
    """Predicted vs actual on completed rows (t<=14) -> correction factor."""
    ratios=[r["actual_nodes"]/r["predicted_nodes"] for r in samples_done
            if r.get("predicted_nodes")]
    if not ratios: return {"n":0,"factor":None,"note":"no calibration rows"}
    return {"n":len(ratios),"factor":statistics.median(ratios),
            "spread":[min(ratios),max(ratios)]}

def fable_payload(estimates, survivor_summary=None, calibration_=None):
    """Dry-run Batch API JSONL record. Advisory only; holdout-checked."""
    prompt=("You are refining an ETA model for a Pisot search. Given sampled "
      "benchmark estimates for t=15,16,17 and survivor characterization, "
      "propose multiplicative corrections per t with reasons. Output JSON "
      "{corrections:{15:x,16:y,17:z},reasons:[...],risks:[...]}. "
      "Your output is advisory and will be checked against holdout samples; "
      "it is never proof. Flag where data is prior-only.")
    return {"custom_id":"bench-eta-t15-17","params":{"model":"claude-fable-5",
      "max_tokens":2000,"messages":[{"role":"user","content":prompt+"\n"+
      json.dumps({"estimates":estimates,"survivors":survivor_summary,
                  "calibration":calibration_},default=str)}]}}

def check_correction(corr, holdout):
    """Mechanical gate: accept only if it improves holdout log-error."""
    def err(f): return statistics.mean(abs(math.log(f(h)/h["actual_nodes"])) for h in holdout)
    base=err(lambda h:h["predicted_nodes"])
    new=err(lambda h:h["predicted_nodes"]*corr.get(str(h["t"]),corr.get(h["t"],1.0)))
    return {"accepted":new<base,"holdout_n":len(holdout),
            "log_err_before":base,"log_err_after":new}

if __name__=="__main__":
    import argparse; a=argparse.ArgumentParser()
    a.add_argument("--samples"); a.add_argument("--dry-run-fable",action="store_true")
    a.add_argument("--plan",action="store_true"); x=a.parse_args()
    if x.plan: print(json.dumps(sampling_plan(),indent=1))
    samples=[json.loads(l) for l in open(x.samples)] if x.samples else []
    est=estimate(samples); print(json.dumps(est,indent=1,default=str))
    if x.dry_run_fable: print(json.dumps(fable_payload(est)))
