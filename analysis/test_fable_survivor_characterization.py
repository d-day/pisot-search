import json, sys, os
sys.path.insert(0, os.path.dirname(__file__))
from fable_survivor_characterization import *

def row(case,t,delta,L,survs):
    return {"case":case,"t":t,"delta":delta,"L":L,"d":2*t+delta+2,"ceiling":1.0,"survivors":survs}
def surv(q,status,F0=1.0,LB=0.9):
    return {"Q":q,"F0":F0,"LB":LB,"lll_status":status}

ROWS=[row("B",12,1,3,[surv([3,-1,2],"BUDGET_EXCEEDED"),surv([3,-1,2],"BUDGET_EXCEEDED"),
                      surv([2,0,1],"EMPTY"),surv([4,1,1],"EMPTY")]),
      row("B",13,1,4,[surv([5,9,1],"BUDGET_EXCEEDED"),surv([5,0,1],"EMPTY")]),
      row("B",11,1,2,[surv([2,2,1],"missing")])]

def test_dedupe_and_labels():
    recs,stats=extract(ROWS)
    assert stats["duplicates_removed"]==1 and stats["survivors_deduped"]==6
    assert stats["labels"]=={"BUDGET_EXCEEDED":2,"EMPTY":3,"missing":1}

def test_holdout_split_by_cell():
    recs,_=extract(ROWS); gen,hold=split(recs)
    assert all((r["t"],r["L"])==(13,4) for r in hold) and len(hold)==2
    assert any(r["label"]=="missing" for r in gen)

def test_batch_payload_and_cost():
    recs,_=extract(ROWS); gen,_=split(recs)
    reqs=batch_requests(gen,positive_controls=[dict(gen[0],label="FOUND")])
    assert reqs and all("custom_id" in r and r["params"]["model"] for r in reqs)
    assert "unlabeled" in json.dumps(reqs)  # positive control label stripped
    c=estimate_cost(reqs); assert c["requests"]==len(reqs) and c["est_batch_cost_usd"]>=0

def test_falsify():
    recs,_=extract(ROWS); _,hold=split(recs)
    hyp={"statement":"big Q","falsification":{"feature":"Q_max_abs","op":">=","threshold":9,"min_precision":0.5}}
    assert falsify(hyp,hold)["verdict"]=="survives"
    hyp["falsification"]["threshold"]=0
    assert falsify(hyp,hold)["verdict"] in ("survives","falsified")
    assert parse_hypotheses('x {"hypotheses":[{"statement":"s"}]} y')[0]["statement"]=="s"

def test_spend_ledger():
    led=SpendLedger(100); led.record({"input_tokens":1_000_000,"output_tokens":0})
    assert led.spent==4.0 and led.remaining==96.0  # batch halves $8/M
