# One test entry for the whole repo. Linux / WSL / CI.
# Suites that shell out to bash or git (node update, ops) are skipped on
# hosts without them; everything else is plain unittest.

PYTHON ?= python3
# Diff base for the checks; empty means the merge base with origin/main.
BASE ?=

# Suites written as scripts (plain functions, no unittest classes): discovery
# imports them but runs nothing, so they are started one by one. Not listed:
# test_test_runs (slow, has its own target),
# test_v04_bounds (needs a built enum_q and numpy).
SCRIPT_TESTS = certify_rows dashboard_actions dashboard_beats dashboard_compact dashboard_cost dashboard_eta dashboard_foreign dashboard_frozen dashboard_heartbeat dashboard_hidden dashboard_labels dashboard_local dashboard_markers dashboard_marks dashboard_orabig dashboard_oradefault dashboard_orchbar dashboard_orchcpu dashboard_orchdisk dashboard_orchnode dashboard_providers dashboard_sim dashboard_spent dashboard_tour dashboard_unmanaged quickfix recertify \
               shadow_egress shadow_ledger split_deep watch_speed

.PHONY: test test-analysis test-fleet test-cluster test-scripts test-shell check check-secrets check-results check-survivors check-test-notes check-fleet check-docs audit-secrets
# CI runs these three in parallel, so every suite belongs in exactly one.
test: test-analysis test-fleet test-cluster

test-analysis:
	$(PYTHON) -m unittest discover -s analysis -p 'test_*.py' -v
	@$(MAKE) --no-print-directory test-scripts

# Real workers on a throwaway queue.
test-fleet:
	$(PYTHON) analysis/test_test_runs.py

test-cluster:
	$(PYTHON) -m unittest cluster.test_s3_queue -v
	$(PYTHON) -m unittest cluster.test_aws_lib -v
	$(PYTHON) -m unittest cluster.test_piece_store -v
	$(PYTHON) -m unittest cluster.test_piece_store_dynamo -v
	$(PYTHON) -m unittest cluster.test_work_list -v
	$(PYTHON) -m unittest cluster.test_work_list_s3 -v
	$(PYTHON) -m unittest cluster.test_audit_cell -v
	$(PYTHON) -m unittest cluster.test_dynamo_latency -v
	$(PYTHON) -m unittest cluster.test_dynamo_soak -v
	$(PYTHON) -m unittest cluster.node.test_strays -v
	$(PYTHON) -m unittest cluster.node.test_update -v
	$(PYTHON) -m unittest cluster.node.test_notices -v
	$(PYTHON) -m unittest cluster.node.test_grace_commitment -v
	$(PYTHON) -m unittest cluster.node.test_cloud_init_once -v
	$(PYTHON) -m unittest cluster.node.test_jobs -v
	$(PYTHON) -m unittest cluster.node.test_foreign_watch -v
	$(PYTHON) -m unittest cluster.test_run_about -v
	$(PYTHON) -m unittest cluster.test_cost -v
	$(PYTHON) -m unittest cluster.test_gcp_budget_guard -v
	$(PYTHON) -m unittest cluster.test_evaluate -v
	$(PYTHON) -m unittest cluster.ops.test_wake -v
	$(PYTHON) -m unittest cluster.ops.test_disk_sizes -v
	$(PYTHON) -m unittest cluster.orchestrator.test_watchdog -v
	$(PYTHON) -m unittest cluster.orchestrator.test_keepalive -v
	$(PYTHON) -m unittest discover -s checks -p 'test_*.py' -v
	@$(MAKE) --no-print-directory test-shell

test-scripts:
	@rc=0; for s in $(SCRIPT_TESTS); do echo "== analysis/test_$$s.py"; \
	  $(PYTHON) analysis/test_$$s.py || { rc=1; echo "FAILED: analysis/test_$$s.py"; }; done; exit $$rc

test-shell:
	bash cluster/ops/test_ops.sh
	bash cluster/ops/test_oci_burst.sh
	bash cluster/node/test_run.sh
	bash cluster/node/test_run_budget.sh

# The Rust certificate tools: unit tests, then both checkers on a real sample and on broken
# copies of it. Needs cargo, gcc and m4. Not part of `test`: the first build compiles GMP.
RUST_TARGET ?= $(HOME)/.cargo-target/pisot
test-rust:
	@set -e; for c in certcheck certcheck-fast certsearch; do echo "== rust/$$c"; \
	  cargo test --release --locked --manifest-path rust/$$c/Cargo.toml --target-dir "$(RUST_TARGET)"; \
	  cargo build --release --locked --manifest-path rust/$$c/Cargo.toml --target-dir "$(RUST_TARGET)"; done
	$(PYTHON) checks/check_rust_certs.py "$(RUST_TARGET)/release/certcheck" "$(RUST_TARGET)/release/certcheck-fast"

# Repository checks (see checks/README.md). Docs only warn; the others fail.
check:
	@rc=0; \
	$(MAKE) --no-print-directory check-secrets || rc=1; \
	$(MAKE) --no-print-directory check-results || rc=1; \
	$(MAKE) --no-print-directory check-survivors || rc=1; \
	$(MAKE) --no-print-directory check-test-notes || rc=1; \
	$(MAKE) --no-print-directory check-fleet || rc=1; \
	$(MAKE) --no-print-directory check-docs; \
	exit $$rc

check-secrets:
	$(PYTHON) checks/check_secrets.py --base "$(BASE)"

check-results:
	$(PYTHON) checks/check_results.py --base "$(BASE)"

check-survivors:
	$(PYTHON) checks/check_survivors.py

check-test-notes:
	$(PYTHON) cluster/run_about.py --check-notes

check-fleet:
	$(PYTHON) checks/check_fleet.py

check-docs:
	$(PYTHON) checks/check_docs.py --base "$(BASE)"

audit-secrets:
	$(PYTHON) checks/check_secrets.py --all
