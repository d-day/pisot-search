"""Checks for the speculative-mode manifest validator + parity checker.

Run:  python3 analysis/test_speculative_manifest.py
Stdlib only. Contract: docs/SPECULATIVE_SEARCH.md.
"""
import copy
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import speculative_manifest as sm  # noqa: E402

EXAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "speculative_example_manifest.json")


def load_example():
    with open(EXAMPLE) as f:
        return json.load(f)


def expect_invalid(manifest, needle):
    try:
        sm.validate_manifest(manifest)
    except sm.ManifestError as e:
        assert needle in str(e), f"expected {needle!r} in {e!r}"
        return
    raise AssertionError(f"manifest unexpectedly valid (wanted {needle!r})")


def test_example_manifest_valid():
    m = sm.validate_manifest(load_example())
    assert m["mode"] == "speculative"
    assert m["algorithm"]["trust_tier"] == "unverified"
    print("[ok] example Astra t=17 manifest validates")


def test_purpose_tags():
    for purpose in sm.PURPOSES:
        m = load_example()
        m["purpose"] = purpose
        sm.validate_manifest(m)
    m = load_example()
    m["purpose"] = "audit"
    expect_invalid(m, "purpose must be one of")
    m = load_example()
    del m["purpose"]
    expect_invalid(m, "purpose must be one of")
    print("[ok] purpose tags: spotlight/benchmark/litmus/scout accepted, "
          "invalid/missing rejected")


def test_proof_mode_rejected():
    m = load_example()
    m["mode"] = "proof"
    expect_invalid(m, "speculative")
    print("[ok] proof-mode manifest rejected by speculative validator")


def test_quarantine_enforced():
    m = load_example()
    m["cluster"]["proof_cluster_shared"] = True
    expect_invalid(m, "quarantined")
    m = load_example()
    m["cluster"]["mode"] = "proof"
    expect_invalid(m, "per-cluster")
    m = load_example()
    m["cluster"]["lifecycle"] = "persistent"
    expect_invalid(m, "ephemeral")
    m = load_example()
    del m["cluster"]["budget_usd"]
    expect_invalid(m, "budget")
    m = load_example()
    m["cluster"]["service"] = "someone-elses-cloud"
    expect_invalid(m, "service")
    print("[ok] cluster quarantine / lifecycle / budget enforced")


def test_proof_paths_rejected():
    for bad in ("muse-resume/pipeline/q_search_results.jsonl",
                "speculative/run1/q_search_results.jsonl",
                "speculative/run1/q_search_results_tr1.jsonl",
                "q_search_checkpoint/speculative",
                "speculative/run1/q_search_checkpoint",
                "speculative/run1/queue/done/task.json",
                "speculative/run1/claims/task.json",
                "results.jsonl"):
        m = load_example()
        m["outputs"]["results_path"] = bad
        expect_invalid(m, "outputs.results_path")
    print("[ok] proof-ledger / live-checkpoint / queue paths rejected")


def test_old_space_requires_parity():
    m = load_example()
    m["space"]["kind"] = "old"
    m["parity"] = None
    expect_invalid(m, "parity is required")
    m["parity"] = {"result": "identical",
                   "baseline_survivor_md5": "0" * 32,
                   "candidate_survivor_md5": "1" * 32}
    expect_invalid(m, "md5s differ")
    m["parity"]["candidate_survivor_md5"] = "0" * 32
    sm.validate_manifest(m)
    print("[ok] old-space parity required and md5-consistent")


def test_positive_controls_gate_tier():
    m = load_example()
    m["algorithm"]["trust_tier"] = "parity-tested"
    expect_invalid(m, "positive_controls are required")
    m["positive_controls"] = {"degree38_trace2": False}
    expect_invalid(m, "not retained")
    m["positive_controls"] = {"degree38_trace2": True,
                              "degree16_trace1": True}
    sm.validate_manifest(m)
    print("[ok] parity-tested tier requires retained positive controls")


def test_finds_and_metrics():
    m = load_example()
    m["finds"] = [{"reported": True, "exact_verified": False}]
    expect_invalid(m, "exact-verified")
    m = load_example()
    m["metrics"]["cut_pct"] = 50.0
    expect_invalid(m, "inconsistent")
    m = load_example()
    m["metrics"]["cost_usd"] = 10
    expect_invalid(m, "exceeds cluster.budget_usd")
    print("[ok] unverified finds, bad cut %, over-budget cost rejected")


def write_jsonl(path, rows):
    with open(path, "w") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")


def row(case, t, delta, L, qs):
    return {"case": case, "t": t, "delta": delta, "L": L,
            "Q_count": len(qs),
            "survivors": [{"Q": q} for q in qs]}


def test_parity_checker():
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "base.jsonl")
        cand = os.path.join(tmp, "cand.jsonl")
        rows = [row("B", 12, 1, 4, [[3, 1], [5, 2], [5, 2]]),
                row("A", 12, 0, 3, [])]
        write_jsonl(base, rows)
        # Same multisets, different row/survivor order: identical.
        write_jsonl(cand, [rows[1], row("B", 12, 1, 4, [[5, 2], [3, 1], [5, 2]])])
        report = sm.parity_report(base, cand)
        assert report["identical"], report
        assert report["baseline_survivor_md5"] == report["candidate_survivor_md5"]
        # Dropping a duplicate survivor is a parity failure.
        write_jsonl(cand, [rows[1], row("B", 12, 1, 4, [[5, 2], [3, 1]])])
        report = sm.parity_report(base, cand)
        assert not report["identical"] and "differ" in report["problems"][0]
        # Missing task is a parity failure.
        write_jsonl(cand, [rows[0]])
        report = sm.parity_report(base, cand)
        assert not report["identical"] and "only in baseline" in report["problems"][0]
    print("[ok] parity checker: order-free, duplicate- and task-sensitive")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("all checks passed")
