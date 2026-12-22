import sys,os; sys.path.insert(0,os.path.dirname(__file__))
from bench_eta import *
def synth():
 rows=[]
 for t in (15,16,17):
  for case in "AB":
   for delta in (0,1):
    for L in (2,5,9):
     rows.append({"case":case,"delta":delta,"t":t,"L":L,"subtasks_total":100,
       "subtasks_done":50,"nodes":1e11*(t-14),"seconds":100,"survivors":3,
       "phase_seconds":{"enum":80,"stage1":20},"complete":False})
 return rows
def test_plan_peak_weighted():
 p=sampling_plan(60); assert sum(x["sample_tasks"] for x in p if x["L_band"]==[4,7])>=sum(x["sample_tasks"] for x in p if x["L_band"]==[2,3])
def test_prior_labelled():
 e=estimate([]); assert "NOT sampled" in e[17]["basis"] and e[15]["sampled_tasks"]==0
def test_sampled_ci():
 e=estimate(synth()); assert e[15]["sampled_tasks"]==12 and e[15]["nodes"][0]<=e[15]["nodes"][1]<=e[15]["nodes"][2]
def test_tiny_fraction_refused():
 r=synth(); r[0]["subtasks_done"]=1; assert estimate(r)[15]["sampled_tasks"]==11
def test_fable_dry_and_gate():
 assert fable_payload(estimate([]))["custom_id"]
 h=[{"t":15,"predicted_nodes":100,"actual_nodes":200}]
 assert check_correction({15:2.0},h)["accepted"]
 assert not check_correction({15:0.5},h)["accepted"]
if __name__=="__main__":
 for n,f in list(globals().items()):
  if n.startswith("test_"): f(); print("[ok]",n)
 print("all bench_eta checks passed")
