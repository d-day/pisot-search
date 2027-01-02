# One test entry for the whole repo. Linux / WSL / CI.
# Suites that shell out to bash or git (node update, ops) are skipped on
# hosts without them; everything else is plain unittest.

PYTHON ?= python3
# Parallel test workers (defaults to local CPU count, capped at 8; pass TEST_JOBS=1 for sequential).
TEST_JOBS ?= $(shell $(PYTHON) -c "import os; print(max(1, min(os.cpu_count() or 1, 8)))" 2>/dev/null || echo 1)
# Diff base for the checks; empty means the merge base with origin/main.
BASE ?=

# Suites written as scripts (plain functions, no unittest classes): discovery
# imports them but runs nothing, so they are started one by one. Not listed:
# test_test_runs (slow, has its own target),
# test_v04_bounds (needs a built enum_q and numpy).
SCRIPT_TESTS = dashboard_actions dashboard_beats dashboard_billing_unit dashboard_bootloop_unit dashboard_cache_refresh dashboard_capmath_unit dashboard_certactions_unit dashboard_checkpoint_unit dashboard_compact dashboard_cost dashboard_ddb_cap dashboard_ddb_unit dashboard_eta dashboard_eta_unit dashboard_feeds_unit dashboard_flex dashboard_flex_unit dashboard_foreign dashboard_format_unit dashboard_found_unit dashboard_frozen dashboard_heatmap_unit dashboard_heatprefix_unit dashboard_heartbeat dashboard_hidden dashboard_hold dashboard_jobs dashboard_jobs_unit dashboard_labels dashboard_local dashboard_markers dashboard_marks dashboard_modules dashboard_ora dashboard_oradefault dashboard_orchbar dashboard_orchbar_unit dashboard_orchcpu dashboard_orchdisk dashboard_orchnode dashboard_parallel dashboard_pills_unit dashboard_playback_unit dashboard_poweringoff dashboard_providers dashboard_renderall_unit dashboard_sampled dashboard_scrollhold dashboard_sim dashboard_snapshot dashboard_spark dashboard_spark_unit dashboard_spent dashboard_steady_beats dashboard_testabout_unit dashboard_testruns_unit dashboard_ticks dashboard_tollbooth dashboard_tour dashboard_tour_unit dashboard_unmanaged coord_caps quickfix recertify \
               shadow_egress shadow_ledger split_deep watch_speed

.PHONY: test test-analysis test-analysis-nightly test-analysis-1 test-analysis-2 test-analysis-3 test-analysis-4 test-analysis-5 test-analysis-6 test-fleet test-fleet-1 test-fleet-2 test-fleet-share test-cluster test-cluster-jobs test-cluster-rest test-cluster-rest-1 test-cluster-rest-2 test-pages test-scripts test-shell test-math test-rust test-rust-certcheck test-rust-certcheck-unchanged test-rust-certcheck-negated test-rust-certcheck-missing test-rust-certsearch test-rust-fast check check-secrets check-results check-survivors check-certify-pin check-test-notes check-fleet check-docs audit-secrets
# With TEST_JOBS > 1 (the default), run analysis, fleet and cluster together in one pool
# so all local cores stay busy without waiting at suite boundaries.
test:
	@if [ "$(TEST_JOBS)" -le 1 ]; then \
	  $(MAKE) --no-print-directory test-analysis TEST_JOBS=1 && \
	  $(MAKE) --no-print-directory test-fleet TEST_JOBS=1 && \
	  $(MAKE) --no-print-directory test-cluster TEST_JOBS=1; \
	else \
	  printf '%s\n' $(FLEET_SHARDS) $(CLUSTER_REST_TESTS) | $(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) \
	    $(ANALYSIS_ARGS) \
	    --shard-unittest cluster.node.test_jobs:4 cluster.test_audit_cell:3 \
	    --priority test_test_runs.py $(ANALYSIS_PRIORITY) cluster.node.test_jobs cluster.test_audit_cell test_run.sh test_ops.sh \
	    --stdin; \
	fi

# Slowest analysis suites scheduled first when TEST_JOBS > 1.
ANALYSIS_PRIORITY = test_certsearch_sweep.py test_certsearch_suite.py test_fast_drain.py test_share_long.py recertify test_certsearch_fin.py test_exclusion_library.py watch_speed test_phi3_weight.py
# Pulled out of CI on 2026-12-27 (Drew): it re-checks the whole committed ledger, took 70 to 112 s in CI after the
# t=14 archive of #579 and grows with every new archive. Nothing runs it now. It still exists, and
# `python3 cluster/certify_rows.py --check` still checks docs/certified_rows.json by hand. Its replacement is open.
ANALYSIS_PULLED = test_certify_rows.py
ANALYSIS_ARGS = --python "$(PYTHON)" --discover-dir analysis \
  --skip $(ANALYSIS_PULLED) test_test_runs.py test_v04_bounds.py test_run_report.py $(addprefix test_,$(addsuffix .py,$(SCRIPT_TESTS))) \
  --scripts $(SCRIPT_TESTS) --priority $(ANALYSIS_PRIORITY)

ANALYSIS_SLOW_SKIP = test_certsearch_sweep.py test_certsearch_claims.py test_certsearch_suite.py test_fast_drain.py test_share_long.py test_walk_evidence.py test_classic_research_counters.py
# Nightly only (2026-12-31, Drew): the two cube-pair files take ~156 s and ~106 s in CI and set the
# floor for the whole run, while the exact constants and FP16 builds they check change rarely.
# The six shards skip them; the nightly schedule runs `test-analysis-nightly` instead (tests.yml).
# `make test-analysis` still runs them, so a local full run loses nothing.
ANALYSIS_NIGHTLY = test_cube_pair_consts_a.py test_cube_pair_fp16_eval.py
# Expected seconds per analysis test file, so `--shard K/6` balances the six CI jobs by time instead of by position.
# Refresh it from CI logs: `python3 checks/run_parallel.py --update-weights checks/shard_weights.json LOG...` (checks/README.md).
ANALYSIS_WEIGHTS = checks/shard_weights.json
ANALYSIS_FAST_ARGS = --python "$(PYTHON)" --discover-dir analysis \
  --skip $(ANALYSIS_PULLED) test_test_runs.py test_v04_bounds.py test_run_report.py $(ANALYSIS_SLOW_SKIP) $(ANALYSIS_NIGHTLY) $(addprefix test_,$(addsuffix .py,$(SCRIPT_TESTS))) \
  --scripts $(SCRIPT_TESTS) --priority $(ANALYSIS_PRIORITY) --weights $(ANALYSIS_WEIGHTS)

test-analysis:
	$(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) $(ANALYSIS_ARGS)

# The nightly-only files above, in parallel (the two together are the longest pole of a full run).
test-analysis-nightly:
	@printf '%s\n' \
	  "$(PYTHON) -m unittest analysis.test_cube_pair_consts_a" \
	  "$(PYTHON) -m unittest analysis.test_cube_pair_fp16_eval" \
	| $(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --stdin

# The slow modules that run as pieces. A piece is `module [k/n]`: the module's test ids dealt round-robin into n parts.
# They go through the same balancer as the plain files, so a heavy piece can land in any job.
ANALYSIS_PIECES = analysis.test_certsearch_sweep:4 analysis.test_certsearch_suite:4 analysis.test_fast_drain:3 \
  analysis.test_share_long:3 analysis.test_certsearch_claims:3 analysis.test_walk_evidence:3 \
  analysis.test_classic_research_counters:2
ANALYSIS_SHARD_ARGS = $(ANALYSIS_FAST_ARGS) --shard-unittest $(ANALYSIS_PIECES)

# One pool per job (CI passes TEST_JOBS=4, the runner's cores), not a pair of pools that together
# start up to 6 test processes on 4 cores.
test-analysis-1:
	$(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) $(ANALYSIS_SHARD_ARGS) --shard 1/6

test-analysis-2:
	$(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) $(ANALYSIS_SHARD_ARGS) --shard 2/6

test-analysis-3:
	$(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) $(ANALYSIS_SHARD_ARGS) --shard 3/6

test-analysis-4:
	$(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) $(ANALYSIS_SHARD_ARGS) --shard 4/6

test-analysis-5:
	$(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) $(ANALYSIS_SHARD_ARGS) --shard 5/6

test-analysis-6:
	$(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) $(ANALYSIS_SHARD_ARGS) --shard 6/6

FLEET_SHARDS_1 = \
	"$(PYTHON) analysis/test_test_runs.py --shard 1/12" \
	"$(PYTHON) analysis/test_test_runs.py --shard 3/12" \
	"$(PYTHON) analysis/test_test_runs.py --shard 5/12" \
	"$(PYTHON) analysis/test_test_runs.py --shard 7/12" \
	"$(PYTHON) analysis/test_test_runs.py --shard 9/12" \
	"$(PYTHON) analysis/test_test_runs.py --shard 11/12"

FLEET_SHARDS_2 = \
	"$(PYTHON) analysis/test_test_runs.py --shard 2/12" \
	"$(PYTHON) analysis/test_test_runs.py --shard 4/12" \
	"$(PYTHON) analysis/test_test_runs.py --shard 6/12" \
	"$(PYTHON) analysis/test_test_runs.py --shard 8/12" \
	"$(PYTHON) analysis/test_test_runs.py --shard 10/12" \
	"$(PYTHON) analysis/test_test_runs.py --shard 12/12"

FLEET_SHARDS = $(FLEET_SHARDS_1) $(FLEET_SHARDS_2)

# Real workers on a throwaway queue.
test-fleet:
	@if [ "$(TEST_JOBS)" -le 1 ]; then \
	  $(PYTHON) analysis/test_test_runs.py; \
	else \
	  printf '%s\n' $(FLEET_SHARDS) | $(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --stdin; \
	fi

test-fleet-1:
	PISOT_SKIP_TEST_RUN=test_two_nodes_share_a_run printf '%s\n' $(FLEET_SHARDS_1) | PISOT_SKIP_TEST_RUN=test_two_nodes_share_a_run $(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --stdin

test-fleet-2:
	PISOT_SKIP_TEST_RUN=test_two_nodes_share_a_run printf '%s\n' $(FLEET_SHARDS_2) | PISOT_SKIP_TEST_RUN=test_two_nodes_share_a_run $(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --stdin

test-fleet-share:
	$(PYTHON) analysis/test_test_runs.py --only test_two_nodes_share_a_run

# Slowest cluster suites first so parallel workers stay balanced.
# test_run.sh runs in 3 parts (sections 1-3h, 4-6, 7-13; its dead `sleep`s are shortened by
# the stub in test_run.sh itself), one part in this list and two in the next.
CLUSTER_REST_1 = \
	"bash cluster/node/test_run.sh 1" \
	"bash cluster/ops/test_ops.sh" \
	"bash cluster/ops/test_node.sh" \
	"bash cluster/ops/test_oci_burst.sh" \
	"$(PYTHON) -m unittest cluster.test_dynamo_soak -v" \
	"$(PYTHON) -m unittest cluster.ops.test_wake -v" \
	"$(PYTHON) -m unittest cluster.ops.test_flex_wake -v" \
	"$(PYTHON) -m unittest cluster.test_flex_budget -v" \
	"$(PYTHON) -m unittest cluster.test_job_memory -v" \
	"$(PYTHON) -m unittest cluster.ops.test_where -v" \
	"$(PYTHON) -m unittest cluster.ops.test_results_missing -v" \
	"$(PYTHON) -m unittest cluster.ops.test_same_code -v" \
	"$(PYTHON) -m unittest cluster.ops.test_job_status -v" \
	"$(PYTHON) -m unittest cluster.ops.test_cell_feed -v" \
	"$(PYTHON) -m unittest cluster.ops.test_config_store -v" \
	"$(PYTHON) -m unittest cluster.ops.test_pin_code -v" \
	"$(PYTHON) -m unittest cluster.ops.test_proof_switch_pin -v" \
	"$(PYTHON) -m unittest cluster.ops.test_start_needs_wake -v" \
	"$(PYTHON) -m unittest cluster.ops.test_interrupt -v" \
	"$(PYTHON) -m unittest cluster.node.test_update -v" \
	"$(PYTHON) -m unittest cluster.node.test_job_code -v" \
	"$(PYTHON) -m unittest cluster.test_work_list -v" \
	"$(PYTHON) -m unittest cluster.test_job_helpers -v" \
	"$(PYTHON) -m unittest cluster.test_evaluate -v" \
	"$(PYTHON) -m unittest cluster.test_node_facts -v" \
	"$(PYTHON) -m unittest cluster.test_cost -v" \
	"$(PYTHON) -m unittest cluster.node.test_cloud_stop -v" \
	"$(PYTHON) -m unittest cluster.orchestrator.test_ddb_escalate -v" \
	"$(PYTHON) -m unittest cluster.orchestrator.test_ddb_escalate_lambda -v" \
	"$(PYTHON) -m unittest cluster.orchestrator.test_ddb_idle_watchdog -v" \
	"$(PYTHON) -m unittest cluster.orchestrator.test_ci_limits -v" \
	"$(PYTHON) -m unittest cluster.orchestrator.test_ddb_lower -v" \
	"$(PYTHON) -m unittest cluster.test_ckpt_sync -v"

CLUSTER_REST_2 = \
	"bash cluster/node/test_run.sh 2" \
	"bash cluster/node/test_run.sh 3" \
	"$(PYTHON) -m unittest cluster.orchestrator.test_watchdog -v" \
	"$(PYTHON) -m unittest cluster.orchestrator.test_lease -v" \
	"bash cluster/node/test_run_budget.sh" \
	"$(PYTHON) -m unittest cluster.test_piece_store_dynamo -v" \
	"$(PYTHON) -m unittest cluster.test_piece_queue_dynamo -v" \
	"$(PYTHON) -m unittest cluster.test_table_pool -v" \
	"$(PYTHON) -m unittest cluster.test_table_pool_io -v" \
	"$(PYTHON) -m unittest cluster.test_piece_store -v" \
	"$(PYTHON) -m unittest cluster.test_dynamo_latency -v" \
	"$(PYTHON) -m unittest cluster.node.test_cloud_init_once -v" \
	"$(PYTHON) -m unittest cluster.node.test_needrestart -v" \
	"$(PYTHON) -m unittest cluster.test_aws_lib -v" \
	"$(PYTHON) -m unittest cluster.node.test_strays -v" \
	"$(PYTHON) -m unittest cluster.test_work_list_s3 -v" \
	"$(PYTHON) -m unittest cluster.node.test_notices -v" \
	"$(PYTHON) -m unittest cluster.node.test_restore_cost_state -v" \
	"$(PYTHON) -m unittest cluster.ops.test_flex_status -v" \
	"$(PYTHON) -m unittest cluster.node.test_grace_commitment -v" \
	"$(PYTHON) -m unittest cluster.test_grace_state -v" \
	"$(PYTHON) -m unittest cluster.test_live_settings -v" \
	"$(PYTHON) -m unittest cluster.orchestrator.test_keepalive -v" \
	"$(PYTHON) -m unittest cluster.test_run_about -v" \
	"$(PYTHON) -m unittest cluster.ops.test_disk_sizes -v" \
	"$(PYTHON) -m unittest cluster.ops.test_snapshot_volume -v" \
	"$(PYTHON) -m unittest cluster.node.test_snapshot_mount -v" \
	"$(PYTHON) -m unittest cluster.test_snapshot_inspect -v" \
	"$(PYTHON) -m unittest cluster.test_s3_queue -v" \
	"$(PYTHON) -m unittest cluster.test_gcp_budget_guard -v" \
	"$(PYTHON) -m unittest discover -s checks -p test_*.py -v"

CLUSTER_REST_TESTS = $(CLUSTER_REST_1) $(CLUSTER_REST_2)

test-cluster-jobs:
	@job_shards=1; [ "$(TEST_JOBS)" -gt 1 ] && job_shards=8; \
	$(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --python "$(PYTHON)" --shard-unittest cluster.node.test_jobs:$$job_shards

test-cluster-rest:
	@audit_shards=1; [ "$(TEST_JOBS)" -gt 1 ] && audit_shards=8; \
	printf '%s\n' $(CLUSTER_REST_TESTS) | $(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --python "$(PYTHON)" --shard-unittest cluster.test_audit_cell:$$audit_shards --stdin

test-cluster-rest-1:
	printf '%s\n' $(CLUSTER_REST_1) | $(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --python "$(PYTHON)" --stdin

test-cluster-rest-2:
	@audit_shards=1; [ "$(TEST_JOBS)" -gt 1 ] && audit_shards=8; \
	printf '%s\n' $(CLUSTER_REST_2) | $(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --python "$(PYTHON)" --shard-unittest cluster.test_audit_cell:$$audit_shards --stdin

test-cluster:
	@job_shards=1; audit_shards=1; \
	if [ "$(TEST_JOBS)" -gt 1 ]; then job_shards=8; audit_shards=8; fi; \
	printf '%s\n' $(CLUSTER_REST_TESTS) | $(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --python "$(PYTHON)" \
	  --shard-unittest cluster.node.test_jobs:$$job_shards cluster.test_audit_cell:$$audit_shards --stdin

# Pages tier (CI): the tests that read the dashboard page, its script harness and the exclusion library pages,
# and nothing else. It runs when a pull request changes only those files (checks/classify_paths.py, PAGES_FILES).
# The page-drawing tests of test_test_runs.py are named here because the rest of that file runs real workers.
# checks/test_classify_paths.py fails when a test that reads a page file is missing from this list.
PAGES_SCRIPTS = $(filter dashboard_% watch_speed,$(SCRIPT_TESTS))
PAGES_RUN_TESTS = test_row_percent_counts_running_cells,test_dashboard_draws_the_run,test_two_runs_at_once,test_finished_run_clears,test_test_row_equals_normal_row,test_dashboard_draws_a_checker_run,test_dashboard_draws_a_certificate_check,test_dashboard_draws_a_program_run,test_dashboard_shows_the_undecided_cells_of_a_sweep,test_dashboard_draws_cells_that_share_one_progress_as_one_row,test_dashboard_draws_no_frozen_mark_on_a_program_run,test_each_kind_of_run_shows_the_marks_its_kind_has,test_the_frozen_mark_is_only_for_runs_whose_count_moves_inside_a_step,test_a_run_can_say_what_it_shows_and_the_page_ignores_what_it_cannot_read,test_dashboard_draws_a_recheck_run,test_excluded_cells_show_excluded,test_root_coordinate_overlay_is_only_an_outline,test_event_key_shows_only_what_the_run_can_emit,test_the_header_chips_come_from_nodes_still_running_the_run,test_piece_counts_reach_the_feed_and_the_page_only_while_fresh
test-pages:
	@printf '%s\n' \
	  "$(PYTHON) analysis/test_exclusion_library.py" \
	  "$(PYTHON) analysis/test_test_runs.py --only $(PAGES_RUN_TESTS)" \
	  "$(PYTHON) -m unittest discover -s checks -p test_nodes.py -v" \
	| $(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --python "$(PYTHON)" --script-dir analysis --scripts $(PAGES_SCRIPTS) --priority test_exclusion_library.py --stdin

test-scripts:
	$(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --python "$(PYTHON)" --script-dir analysis --scripts $(SCRIPT_TESTS) --priority $(ANALYSIS_PRIORITY)

test-shell:
	@printf '%s\n' \
	  "bash cluster/ops/test_ops.sh" \
	  "bash cluster/ops/test_node.sh" \
	  "bash cluster/ops/test_oci_burst.sh" \
	  "bash cluster/node/test_run.sh" \
	  "bash cluster/node/test_run_budget.sh" \
	| $(PYTHON) checks/run_parallel.py -j $(TEST_JOBS) --stdin

# Fast local mathematical parity and witness gates before proposing a cluster run.
# Not part of `test`: builds enum_q locally and checks trace -1 parity plus exact certificates.
test-math:
	gcc -O2 -o muse-resume/pipeline/enum_q muse-resume/pipeline/enum_q.c -lm
	$(PYTHON) muse-resume/pipeline/pisot_solver.py --self-test
	$(PYTHON) analysis/astra/verify.py
	$(PYTHON) analysis/root_caps/check_caps.py witnesses
	cd muse-resume/pipeline && $(PYTHON) bench_trace1.py

# The Rust certificate tools: unit tests, then both checkers on a real sample and on broken
# copies of it. Needs cargo, gcc and m4. Not part of `test`: the first build compiles GMP.
RUST_TARGET ?= $(HOME)/.cargo-target/pisot
test-rust:
	@set -e; for c in certcheck certcheck-fast certsearch; do echo "== rust/$$c"; \
	  cargo test --release --locked --manifest-path rust/$$c/Cargo.toml --target-dir "$(RUST_TARGET)"; \
	  cargo build --release --locked --manifest-path rust/$$c/Cargo.toml --target-dir "$(RUST_TARGET)"; done
	$(PYTHON) checks/check_rust_certs.py "$(RUST_TARGET)/release/certcheck" "$(RUST_TARGET)/release/certcheck-fast"

test-rust-certcheck:
	@set -e; echo "== rust/certcheck"; \
	  cargo test --release --locked --manifest-path rust/certcheck/Cargo.toml --target-dir "$(RUST_TARGET)"; \
	  cargo build --release --locked --manifest-path rust/certcheck/Cargo.toml --target-dir "$(RUST_TARGET)"
	$(PYTHON) checks/check_rust_certs.py "$(RUST_TARGET)/release/certcheck"

test-rust-certcheck-unchanged:
	@set -e; echo "== rust/certcheck (unchanged)"; \
	  cargo test --release --locked --manifest-path rust/certcheck/Cargo.toml --target-dir "$(RUST_TARGET)"; \
	  cargo build --release --locked --manifest-path rust/certcheck/Cargo.toml --target-dir "$(RUST_TARGET)"
	$(PYTHON) checks/check_rust_certs.py --case unchanged "$(RUST_TARGET)/release/certcheck"

test-rust-certcheck-negated:
	@set -e; echo "== rust/certcheck (negated)"; \
	  cargo build --release --locked --manifest-path rust/certcheck/Cargo.toml --target-dir "$(RUST_TARGET)"
	$(PYTHON) checks/check_rust_certs.py --case negated "$(RUST_TARGET)/release/certcheck"

test-rust-certcheck-missing:
	@set -e; echo "== rust/certcheck (missing)"; \
	  cargo build --release --locked --manifest-path rust/certcheck/Cargo.toml --target-dir "$(RUST_TARGET)"
	$(PYTHON) checks/check_rust_certs.py --case missing "$(RUST_TARGET)/release/certcheck"

test-rust-certsearch:
	@set -e; echo "== rust/certsearch"; \
	  cargo test --release --locked --manifest-path rust/certsearch/Cargo.toml --target-dir "$(RUST_TARGET)"; \
	  cargo build --release --locked --manifest-path rust/certsearch/Cargo.toml --target-dir "$(RUST_TARGET)"

test-rust-fast:
	@set -e; echo "== rust/certcheck-fast"; \
	  cargo test --release --locked --manifest-path rust/certcheck-fast/Cargo.toml --target-dir "$(RUST_TARGET)"; \
	  cargo build --release --locked --manifest-path rust/certcheck-fast/Cargo.toml --target-dir "$(RUST_TARGET)"
	$(PYTHON) checks/check_rust_certs.py "$(RUST_TARGET)/release/certcheck-fast"

# Repository checks (see checks/README.md). Docs only warn; the others fail.
check:
	@rc=0; \
	$(MAKE) --no-print-directory check-secrets || rc=1; \
	$(MAKE) --no-print-directory check-results || rc=1; \
	$(MAKE) --no-print-directory check-survivors || rc=1; \
	$(MAKE) --no-print-directory check-certify-pin || rc=1; \
	$(MAKE) --no-print-directory check-test-notes || rc=1; \
	$(MAKE) --no-print-directory check-fleet || rc=1; \
	$(MAKE) --no-print-directory check-docs; \
	exit $$rc

check-secrets:
	$(PYTHON) checks/check_secrets.py --base "$(BASE)"

check-results:
	$(PYTHON) checks/check_results.py --base "$(BASE)"

# Hashed pin (checks/ledger_pin.py, like check-certify-pin): the full check_survivors.py
# re-reads every survivor (~25-45 s); against identical ledger bytes that proves nothing new.
# Run the full script once by hand, then `ledger_pin.py survivors --write`, to refresh the pin.
check-survivors:
	$(PYTHON) checks/ledger_pin.py survivors

check-certify-pin:
	$(PYTHON) checks/certify_pin.py

check-test-notes:
	$(PYTHON) cluster/run_about.py --check-notes

check-fleet:
	$(PYTHON) checks/check_nodes.py

check-docs:
	$(PYTHON) checks/check_docs.py --base "$(BASE)"

audit-secrets:
	$(PYTHON) checks/check_secrets.py --all
