#!/usr/bin/env python3
"""Knuth tree sampler aggregation, shadow-cut attribution, cut-status schema.

The C side (`enum_q` with `ENUM_Q_SAMPLE_PATHS`, see `docs/SAMPLER.md`)
emits one `PATH` line per random root-to-leaf path: the surviving-child
count `b_d` at each depth, whether the path ended on a solution leaf,
the first would-prune depth of each shadow cut, and shadow evaluation
timing. This module turns paths into estimates with ranges.

Estimators (per path, `P_d = b_1*...*b_d`):
- nodes at depth d: `P_d` (unbiased for the true width).
- total nodes: `sum_d P_d`.
- solutions: `P_t` if the path ended on a solution leaf, else 0.
- nodes saved by a shadow cut first hitting at depth h:
  `P_h * S_h`, where `S_h` is the sampled subtree size of the chosen
  node. First hit only, so overlapping cuts are not double counted.
  Leave-one-out attribution for a set of cuts is
  `saved(all) - saved(all without this cut)`, per path then averaged.

Sampling measures size saved. It never proves a cut safe: a cut that
prunes a real solution looks like a triumph here. Safety still needs
mathematics, a known-survivor check, and a witness-path check.
"""
import argparse
import json
import math
import statistics
import sys


def parse_paths(text):
    """Parse SAMPLE/PATH lines from enum_q sampler output."""
    meta, paths = {}, []
    for line in text.splitlines():
        if line.startswith("SAMPLE "):
            for tok in line.split()[1:]:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    meta[k] = v
        elif line.startswith("PATH "):
            parts = line.split()
            kv = {}
            b = []
            for tok in parts[1:]:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    kv[k] = int(v)
                else:
                    b.append(int(tok))
            paths.append({"b": b, "leaf": kv.get("leaf", 0),
                          "hit": {"cube-pair": kv.get("hit_cube", 0),
                                  "endpoint-dual": kv.get("hit_ed", 0)},
                          "eval_ns": {"cube-pair": kv.get("eval_ns_cube", 0),
                                      "endpoint-dual": kv.get("eval_ns_ed", 0)},
                          "eval_calls": {"cube-pair": kv.get("eval_calls_cube", 0),
                                         "endpoint-dual": kv.get("eval_calls_ed", 0)}})
    if not paths:
        raise ValueError("no PATH lines in sampler output")
    return meta, paths


def _widths(b):
    """P_d per depth; zero after the path dies."""
    out, p = [], 1.0
    for x in b:
        p *= x
        out.append(p)
    return out


def _saved(b, widths, hit):
    """Estimated nodes saved if a cut first prunes the chosen node at `hit`."""
    if not hit:
        return 0.0
    # S_h: sampled subtree size of the chosen node at depth hit.
    s, q = 0.0, 1.0
    for j in range(hit - 1, len(b)):
        if j > hit - 1:
            q *= b[j]
        s += q
        if j > hit - 1 and b[j] == 0:
            break
    return widths[hit - 1] * s


def _summary(values):
    n = len(values)
    mean = statistics.fmean(values)
    se = (statistics.stdev(values) / math.sqrt(n)) if n > 1 else 0.0
    ordered = sorted(values)
    return {"mean": mean, "se": se,
            "lo95": max(0.0, mean - 1.96 * se), "hi95": mean + 1.96 * se,
            "median": ordered[n // 2]}


def aggregate(paths, shadow=()):
    """Aggregate parsed paths into node/solution/shadow estimates."""
    t = len(paths[0]["b"])
    totals, solutions = [], []
    width = [[] for _ in range(t)]
    saved = {name: [] for name in shadow}
    saved_all, saved_loo = [], {name: [] for name in shadow}
    for path in paths:
        b, w = path["b"], _widths(path["b"])
        totals.append(sum(w))
        solutions.append(w[-1] if path["leaf"] else 0.0)
        for d in range(t):
            width[d].append(w[d])
        hits = {name: path["hit"].get(name, 0) for name in shadow}
        for name in shadow:
            saved[name].append(_saved(b, w, hits[name]))
        if shadow:
            first = min((h for h in hits.values() if h), default=0)
            all_saved = _saved(b, w, first)
            saved_all.append(all_saved)
            for name in shadow:
                rest = [h for other, h in hits.items() if other != name and h]
                saved_loo[name].append(all_saved - _saved(b, w, min(rest) if rest else 0))
    result = {
        "paths": len(paths),
        "nodes": _summary(totals),
        "solutions": _summary(solutions),
        "width_by_depth": [_summary(width[d])["mean"] for d in range(t)],
        "shadow": {},
    }
    base = result["nodes"]["mean"]
    for name in shadow:
        calls = sum(p["eval_calls"].get(name, 0) for p in paths)
        eval_ns = sum(p["eval_ns"].get(name, 0) for p in paths)
        entry = _summary(saved[name])
        entry["saved_frac"] = entry["mean"] / base if base else 0.0
        entry["loo_saved"] = statistics.fmean(saved_loo[name]) if shadow else 0.0
        entry["eval_ns_per_call"] = eval_ns / calls if calls else None
        entry["eval_calls_per_path"] = calls / len(paths)
        result["shadow"][name] = entry
    if shadow:
        result["shadow_all_saved_frac"] = (
            statistics.fmean(saved_all) / base if base else 0.0)
        result["shadow_overlap_frac"] = (
            sum(result["shadow"][n]["saved_frac"] for n in shadow)
            - result["shadow_all_saved_frac"])
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["aggregate"],
                    help="aggregate PATH lines on stdin")
    ap.add_argument("--shadow", default="",
                    help="comma list: cube-pair,endpoint-dual")
    args = ap.parse_args(argv)
    meta, paths = parse_paths(sys.stdin.read())
    shadow = [s for s in args.shadow.split(",") if s]
    print(json.dumps({"meta": meta, "estimate": aggregate(paths, shadow)},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
