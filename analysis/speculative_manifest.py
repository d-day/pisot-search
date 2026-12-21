#!/usr/bin/env python3
"""Speculative-mode run manifest validator + survivor-parity checker.

Contract: docs/SPECULATIVE_SEARCH.md. Stdlib only; touches no proof-path
code and reads proof ledgers only for the parity comparison.

Usage:
  python3 analysis/speculative_manifest.py validate MANIFEST.json
  python3 analysis/speculative_manifest.py parity BASELINE.jsonl CANDIDATE.jsonl

`validate` enforces the checkable hard invariants: mode stamped
speculative with a purpose tag (spotlight/benchmark/litmus/scout — labels
for why the run exists, not separate modes), cluster provisioned
speculative and quarantined (never shared
with a proof cluster), explicit per-service budget, outputs inside a
speculative namespace and never at proof-ledger / live-checkpoint / queue
paths, trust tier declared, parity recorded for old/mixed spaces, finds
reported only when exact-verified, metrics arithmetically consistent.

`parity` compares two results JSONL files task by task: for each
(case, t, delta, L) the multiset of survivor Q vectors must be identical.
Duplicates count. Exits 1 on any difference, including missing/extra tasks.
"""
import hashlib
import json
import os
import re
import sys
from collections import Counter

SCHEMA_VERSION = 1
TRUST_TIERS = ("unverified", "parity-tested", "proof-grade")
PURPOSES = ("spotlight", "benchmark", "litmus", "scout")
SPACE_KINDS = ("old", "new", "mixed")
SERVICES = ("google", "amazon", "oracle", "local")
PROOF_BASENAMES = ("q_search_results.jsonl",)
PROOF_BASENAME_RE = re.compile(r"^q_search_results(_tr\d+)?\.jsonl$")
LIVE_CKPT_COMPONENTS = ("q_search_checkpoint",)
QUEUE_COMPONENTS = ("done", "claims")


class ManifestError(ValueError):
    pass


def _require(cond, msg):
    if not cond:
        raise ManifestError(msg)


def _is_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _path_components(path):
    return [c for c in re.split(r"[/\\]+", str(path)) if c not in ("", ".")]


def check_speculative_path(path, field):
    """A speculative output path: inside a `speculative` namespace, never a
    proof-ledger file, live checkpoint dir, or S3-queue done/claims path."""
    _require(isinstance(path, str) and path, f"{field}: must be a non-empty path string")
    comps = _path_components(path)
    _require("speculative" in comps,
             f"{field}: {path!r} is not inside a 'speculative' namespace")
    base = comps[-1] if comps else ""
    _require(not PROOF_BASENAME_RE.match(base),
             f"{field}: {path!r} names the proof results ledger; speculative "
             "runs never write it (use e.g. speculative/<run_id>/results.jsonl)")
    for comp in comps:
        _require(not re.match(r"^q_search_checkpoint(_tr\d+)?$", comp),
                 f"{field}: {path!r} points at the live checkpoint directory")
        _require(comp not in QUEUE_COMPONENTS,
                 f"{field}: {path!r} contains queue component {comp!r}; "
                 "speculative runs never claim or mark done queue tasks")
    _require("://" not in path or path.startswith("speculative://"),
             f"{field}: {path!r} looks like a remote URI; speculative outputs "
             "live in the speculative namespace, not shared proof storage")
    return path


def validate_manifest(m):
    """Raise ManifestError on any invariant violation; return m if valid."""
    _require(isinstance(m, dict), "manifest must be a JSON object")
    _require(m.get("schema_version") == SCHEMA_VERSION,
             f"schema_version must be {SCHEMA_VERSION}")
    _require(m.get("mode") == "speculative",
             'mode must be "speculative" (this validator is only for '
             "speculative runs; proof runs need no manifest and must not "
             "borrow this one's authority)")
    _require(isinstance(m.get("run_id"), str) and m["run_id"],
             "run_id must be a non-empty string")
    _require(m.get("purpose") in PURPOSES,
             f"purpose must be one of {PURPOSES}: a tag saying why this "
             "speculative run exists (spotlight = hunt for Pisots in a "
             "huge space; benchmark = is a cut fast/worth it at scale; "
             "litmus = does it preserve inclusion/exclusion properties; "
             "scout = measure unknown space size/cost/ETA). Purposes are "
             "labels, not separate modes, lifecycles, or code paths")

    algo = m.get("algorithm")
    _require(isinstance(algo, dict), "algorithm must be an object")
    for field in ("name", "version"):
        _require(isinstance(algo.get(field), str) and algo[field],
                 f"algorithm.{field} must be a non-empty string")
    _require(isinstance(algo.get("git_sha"), str)
             and re.fullmatch(r"[0-9a-f]{40}", algo["git_sha"]),
             "algorithm.git_sha must be a full 40-hex commit SHA")
    _require(isinstance(algo.get("git_dirty"), bool),
             "algorithm.git_dirty must be a boolean")
    _require(algo.get("trust_tier") in TRUST_TIERS,
             f"algorithm.trust_tier must be one of {TRUST_TIERS}")
    _require(isinstance(algo.get("config"), dict),
             "algorithm.config must be an object (every flag/env var that "
             "affects the search; {} only if truly none)")
    _require(isinstance(algo.get("fail_safe"), bool),
             "algorithm.fail_safe must be a boolean (errors/timeouts retain)")

    cluster = m.get("cluster")
    _require(isinstance(cluster, dict), "cluster must be an object")
    _require(cluster.get("mode") == "speculative",
             'cluster.mode must be "speculative": mode is a per-cluster '
             "lifecycle property, chosen at provision time for the "
             "cluster's whole life")
    _require(cluster.get("proof_cluster_shared") is False,
             "cluster.proof_cluster_shared must be false: speculative runs "
             "are quarantined and never share a live proof cluster")
    _require(cluster.get("lifecycle") == "ephemeral",
             'cluster.lifecycle must be "ephemeral": speculative clusters '
             "are disposable; killing one loses nothing proof-relevant")
    _require(cluster.get("service") in SERVICES,
             f"cluster.service must be one of {SERVICES} (speculative spend "
             "counts against that service's cap, labelled speculative)")
    _require(_is_number(cluster.get("budget_usd")) and cluster["budget_usd"] >= 0,
             "cluster.budget_usd must be a non-negative number: an explicit "
             "budget at provision time, charged to the service cap")

    space = m.get("space")
    _require(isinstance(space, dict), "space must be an object")
    _require(space.get("kind") in SPACE_KINDS,
             f"space.kind must be one of {SPACE_KINDS}")
    _require(isinstance(space.get("trace_k"), int)
             and not isinstance(space.get("trace_k"), bool),
             "space.trace_k must be an integer")
    _require(isinstance(space.get("spec"), (dict, list, str)) and space["spec"],
             "space.spec must describe the cells or sampling actually run")

    outputs = m.get("outputs")
    _require(isinstance(outputs, dict), "outputs must be an object")
    for field in ("dir", "results_path", "shadow_ledger_path", "ckpt_dir"):
        _require(field in outputs, f"outputs.{field} is required")
        check_speculative_path(outputs[field], f"outputs.{field}")

    metrics = m.get("metrics")
    _require(isinstance(metrics, dict), "metrics must be an object")
    for field in ("nodes", "wall_sec", "candidates_in", "candidates_out"):
        _require(_is_number(metrics.get(field)) and metrics[field] >= 0,
                 f"metrics.{field} must be a non-negative number")
    _require(metrics["candidates_out"] <= metrics["candidates_in"],
             "metrics.candidates_out exceeds candidates_in")
    if metrics["candidates_in"] > 0 and "cut_pct" in metrics:
        expected = 100.0 * (1.0 - metrics["candidates_out"] / metrics["candidates_in"])
        _require(_is_number(metrics["cut_pct"])
                 and abs(metrics["cut_pct"] - expected) < 0.05,
                 f"metrics.cut_pct {metrics['cut_pct']} inconsistent with "
                 f"candidates {metrics['candidates_in']} -> "
                 f"{metrics['candidates_out']} (expected {expected:.2f})")
    if "cost_usd" in metrics:
        _require(_is_number(metrics["cost_usd"]) and metrics["cost_usd"] >= 0,
                 "metrics.cost_usd must be a non-negative number")
        _require(metrics["cost_usd"] <= cluster["budget_usd"] + 1e-9,
                 "metrics.cost_usd exceeds cluster.budget_usd")

    parity = m.get("parity")
    if space["kind"] in ("old", "mixed"):
        _require(isinstance(parity, dict),
                 "parity is required for old/mixed spaces (differential "
                 "benchmarking against the proof ledger is the point)")
        _require(parity.get("result") in ("identical", "different", "not-run"),
                 'parity.result must be "identical", "different", or "not-run"')
        if parity["result"] == "identical":
            for field in ("baseline_survivor_md5", "candidate_survivor_md5"):
                _require(isinstance(parity.get(field), str)
                         and re.fullmatch(r"[0-9a-f]{32}", parity[field]),
                         f"parity.{field} must be an md5 hex digest")
            _require(parity["baseline_survivor_md5"] == parity["candidate_survivor_md5"],
                     "parity.result is 'identical' but survivor md5s differ")
    else:
        _require(parity is None or isinstance(parity, dict),
                 "parity must be null or an object for new spaces")

    controls = m.get("positive_controls")
    _require(controls is None or isinstance(controls, dict),
             "positive_controls must be null or an object")
    if algo["trust_tier"] in ("parity-tested", "proof-grade"):
        _require(isinstance(controls, dict) and controls,
                 f"positive_controls are required at trust tier "
                 f"{algo['trust_tier']!r} (parity on Pisot-free spaces "
                 "cannot detect losing a true Pisot)")
        for name, retained in controls.items():
            _require(retained is True,
                     f"positive control {name!r} not retained: the cut is "
                     "wrong regardless of parity numbers")

    finds = m.get("finds", [])
    _require(isinstance(finds, list), "finds must be a list")
    for i, find in enumerate(finds):
        _require(isinstance(find, dict), f"finds[{i}] must be an object")
        if find.get("reported"):
            _require(find.get("exact_verified") is True,
                     f"finds[{i}] is reported but not exact-verified; a "
                     "speculative find is reported only after independent "
                     "exact verification")

    return m


def survivor_multiset(path):
    """{(case,t,delta,L): Counter of survivor Q tuples} from a results JSONL."""
    tasks = {}
    with open(path) as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            key = (row["case"], row["t"], row["delta"], row["L"])
            counter = tasks.setdefault(key, Counter())
            for survivor in row.get("survivors", []):
                counter[tuple(survivor["Q"])] += 1
    return tasks


def survivor_md5(tasks):
    """Canonical md5 over task keys and survivor Q multisets (duplicates count)."""
    h = hashlib.md5()
    for key in sorted(tasks):
        h.update(repr(key).encode())
        for q in sorted(tasks[key]):
            h.update(repr((q, tasks[key][q])).encode())
    return h.hexdigest()


def parity_report(baseline_path, candidate_path):
    base = survivor_multiset(baseline_path)
    cand = survivor_multiset(candidate_path)
    problems = []
    for key in sorted(set(base) | set(cand)):
        if key not in base:
            problems.append(f"task {key}: only in candidate")
        elif key not in cand:
            problems.append(f"task {key}: only in baseline (missing from candidate)")
        elif base[key] != cand[key]:
            only_base = base[key] - cand[key]
            only_cand = cand[key] - base[key]
            problems.append(
                f"task {key}: survivor Q multisets differ "
                f"({sum(only_base.values())} only in baseline, "
                f"{sum(only_cand.values())} only in candidate)")
    return {
        "identical": not problems,
        "tasks": len(set(base) | set(cand)),
        "baseline_survivor_md5": survivor_md5(base),
        "candidate_survivor_md5": survivor_md5(cand),
        "problems": problems,
    }


def main(argv):
    if len(argv) == 3 and argv[1] == "validate":
        with open(argv[2]) as f:
            manifest = json.load(f)
        try:
            validate_manifest(manifest)
        except ManifestError as e:
            print(f"INVALID: {e}")
            return 1
        print(f"ok: speculative manifest {manifest['run_id']} "
              f"(purpose={manifest['purpose']}, "
              f"{manifest['algorithm']['name']} "
              f"{manifest['algorithm']['version']}, "
              f"tier={manifest['algorithm']['trust_tier']}, "
              f"space={manifest['space']['kind']}, "
              f"cluster={manifest['cluster']['service']}/ephemeral)")
        return 0
    if len(argv) == 4 and argv[1] == "parity":
        report = parity_report(argv[2], argv[3])
        print(json.dumps(report, indent=2))
        return 0 if report["identical"] else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
