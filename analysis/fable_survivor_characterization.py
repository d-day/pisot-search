#!/usr/bin/env python3
"""Fable API survivor-characterization harness (speculative tooling).

Characterizes hard (BUDGET_EXCEEDED) vs easy (EMPTY) survivors with a
frontier model via the Anthropic Batch API. Fable output is conjecture:
hypotheses are mechanically falsified on a cell-level holdout before any
parameter/bound proposal touches the proof. This module never writes to
the search ledger and never decides Pisot-or-not.

Default mode is --dry-run: builds Batch API request payloads (JSONL) and a
cost estimate with no API key and no network. Live submission is a separate,
explicit step (--submit) requiring ANTHROPIC_API_KEY in the environment;
the key is read from env only and never logged or committed.

See docs/FABLE_SURVIVOR_CHARACTERIZATION.md.
"""
import argparse, hashlib, json, math, os, statistics, sys
from collections import Counter, defaultdict

MODEL = os.environ.get("FABLE_MODEL", "claude-fable-5-2")
# USD per million tokens; verify at run time. Batch API halves both.
PRICE_IN, PRICE_OUT = 8.0, 40.0
HOLDOUT_CELLS = {("B", 13, 1, 4), ("A", 13, 1, 2), ("B", 13, 1, 2)}

def load_rows(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]

def q_key(q):
    return hashlib.sha256(json.dumps(q).encode()).hexdigest()[:16]

def features(row, surv):
    q = surv["Q"]
    def q_at(y):  # Q coefficients descending? stored ascending in ledger rows observed: evaluate both-safe via Horner on reversed if needed
        v = 0
        for c in q: v = v * y + c
        return v
    signs = [1 if c > 0 else -1 if c < 0 else 0 for c in q]
    return {
        "id": q_key(q), "case": row["case"], "t": row["t"], "delta": row["delta"],
        "L": row["L"], "d": row.get("d"), "ceiling": row.get("ceiling"),
        "Q": q, "Q_len": len(q), "Q_max_abs": max(abs(c) for c in q),
        "Q_mean_abs": round(statistics.mean(abs(c) for c in q), 3),
        "sign_changes": sum(1 for a, b in zip(signs, signs[1:]) if a and b and a != b),
        "F0": surv.get("F0"), "LB": surv.get("LB"),
        "F0_minus_LB": (surv["F0"] - surv["LB"]) if surv.get("F0") is not None and surv.get("LB") is not None else None,
        "label": surv.get("lll_status") or surv.get("status") or "missing",
    }

def extract(rows):
    """Dedupe by Q; return (records, stats). Duplicates fake cluster density."""
    seen, recs, dupes = set(), [], 0
    for row in rows:
        for surv in row.get("survivors", []):
            k = q_key(surv["Q"])
            if k in seen:
                dupes += 1; continue
            seen.add(k); recs.append(features(row, surv))
    return recs, {"rows": len(rows), "survivors_deduped": len(recs),
                  "duplicates_removed": dupes,
                  "labels": dict(Counter(r["label"] for r in recs))}

def split(recs, controls_per_undecided=4, seed=0):
    """Cell-level holdout; stratified EMPTY controls from same cells as undecided.
    Positive controls (known Pisot Qs) are added by caller, unlabeled."""
    import random; rng = random.Random(seed)
    gen, hold = [], []
    for r in recs:
        (hold if (r["case"], r["t"], r["delta"], r["L"]) in HOLDOUT_CELLS else gen).append(r)
    def sample(pool):
        undec = [r for r in pool if r["label"] == "BUDGET_EXCEEDED"]
        cells = {(r["case"], r["t"], r["delta"], r["L"]) for r in undec}
        empty = [r for r in pool if r["label"] == "EMPTY" and (r["case"], r["t"], r["delta"], r["L"]) in cells]
        rng.shuffle(empty)
        return undec + empty[: controls_per_undecided * max(len(undec), 1)] + \
               [r for r in pool if r["label"] not in ("EMPTY", "BUDGET_EXCEEDED")]
    return sample(gen), hold

PROMPT = """You are characterizing survivors of a Pisot-polynomial search.
Labels are mechanical ground truth: EMPTY = exact check ruled it out;
BUDGET_EXCEEDED = undecided (NOT ruled out, NOT Pisot). Do not claim any
survivor is or is not a Pisot polynomial. Prefer hypotheses that predict
held-out cells over descriptions of these cells. Return only JSON:
{"clusters":[{"name":str,"members":str,"label_mix":{"EMPTY":int,"BUDGET_EXCEEDED":int}}],
 "hypotheses":[{"statement":str,"mechanism":str,
   "falsification":{"feature":str,"op":">=","threshold":float,"min_precision":float},
   "proof_implication":str}],
 "anomalies":[str]}
Each falsification must name one numeric feature from the records, a threshold,
and the minimum precision (fraction of holdout records matching the predicate
that are BUDGET_EXCEEDED) that would keep the hypothesis alive."""

def batch_requests(gen, positive_controls=(), chunk=1500):
    recs = list(gen) + [dict(r, label="unlabeled") for r in positive_controls]
    by_cell = defaultdict(list)
    for r in recs: by_cell[(r["case"], r["t"], r["delta"], r["L"])].append(r)
    reqs = []
    for cell, rs in sorted(by_cell.items()):
        for i in range(0, len(rs), chunk):
            part = rs[i:i + chunk]
            reqs.append({"custom_id": f"{cell[0]}{cell[1]}d{cell[2]}L{cell[3]}-{i//chunk}",
                "params": {"model": MODEL, "max_tokens": 8000,
                    "messages": [{"role": "user", "content": PROMPT + "\n\nRecords:\n" +
                        json.dumps([{k: v for k, v in r.items() if k != "Q"} | {"Q": r["Q"]} for r in part])}]}})
    return reqs

def estimate_cost(reqs, out_tokens_per_req=8000):
    in_tok = sum(len(json.dumps(r)) // 4 for r in reqs)
    out_tok = out_tokens_per_req * len(reqs)
    batch = (in_tok * PRICE_IN + out_tok * PRICE_OUT) / 1e6 / 2
    return {"requests": len(reqs), "est_input_tokens": in_tok,
            "est_output_tokens_max": out_tok, "est_batch_cost_usd": round(batch, 2)}

def parse_hypotheses(text):
    obj = json.loads(text[text.index("{"):text.rindex("}") + 1])
    return obj.get("hypotheses", [])

def falsify(hyp, holdout):
    """Mechanical check: predicate precision on holdout vs pre-registered floor."""
    f = hyp["falsification"]; feat, thr = f["feature"], f["threshold"]
    ops = {">=": lambda v: v >= thr, "<=": lambda v: v <= thr,
           ">": lambda v: v > thr, "<": lambda v: v < thr}
    match = [r for r in holdout if isinstance(r.get(feat), (int, float)) and ops[f["op"]](r[feat])]
    if not match: return {"statement": hyp["statement"], "matches": 0, "precision": None, "verdict": "no_matches"}
    prec = sum(r["label"] == "BUDGET_EXCEEDED" for r in match) / len(match)
    return {"statement": hyp["statement"], "matches": len(match),
            "precision": round(prec, 4),
            "verdict": "survives" if prec >= f["min_precision"] else "falsified"}

class SpendLedger:
    """Remaining credit = granted - sum(usage cost). Admin API reports spend,
    not balance, so track locally from response usage objects."""
    def __init__(self, granted_usd=100.0): self.granted, self.entries = granted_usd, []
    def record(self, usage, batch=True):
        cost = (usage["input_tokens"] * PRICE_IN + usage["output_tokens"] * PRICE_OUT) / 1e6
        if batch: cost /= 2
        self.entries.append({"usage": usage, "cost_usd": round(cost, 6)}); return cost
    @property
    def spent(self): return round(sum(e["cost_usd"] for e in self.entries), 6)
    @property
    def remaining(self): return round(self.granted - self.spent, 6)

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ledger", default="muse-resume/pipeline/q_search_results.jsonl")
    ap.add_argument("--dry-run", action="store_true", default=True)
    ap.add_argument("--submit", action="store_true", help="actually submit Batch API (needs ANTHROPIC_API_KEY)")
    ap.add_argument("--out", default="fable_batch_requests.jsonl")
    a = ap.parse_args(argv)
    recs, stats = extract(load_rows(a.ledger))
    gen, hold = split(recs)
    reqs = batch_requests(gen)
    print(json.dumps({"extraction": stats, "generation_records": len(gen),
                      "holdout_records": len(hold), "cost": estimate_cost(reqs)}, indent=2))
    with open(a.out, "w") as f:
        for r in reqs: f.write(json.dumps(r) + "\n")
    print(f"wrote {len(reqs)} batch requests to {a.out} (dry-run, nothing sent)")
    if a.submit:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            sys.exit("--submit requires ANTHROPIC_API_KEY in env (never commit it)")
        sys.exit("live submission intentionally not wired in this PR; review payloads first")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
