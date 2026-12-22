# One test entry for the whole repo. Linux / WSL / CI.
# Suites that shell out to bash or git (node update, ops) are skipped on
# hosts without them; everything else is plain unittest.

PYTHON ?= python3
# Diff base for the checks; empty means the merge base with origin/main.
BASE ?=

# Suites written as scripts (plain functions, no unittest classes): discovery
# imports them but runs nothing, so they are started one by one. Not listed:
# test_construct (a 5-minute search), test_patches and test_v04_bounds (need a
# built enum_q and numpy).
SCRIPT_TESTS = certify_rows dashboard_actions dashboard_compact dashboard_eta dashboard_labels dashboard_local quickfix recertify \
               shadow_egress shadow_ledger split_deep test_runs watch_speed

.PHONY: test test-python test-scripts test-shell check check-secrets check-results check-survivors check-test-notes check-docs audit-secrets
test: test-python test-scripts test-shell

test-python:
	$(PYTHON) -m unittest discover -s analysis -p 'test_*.py' -v
	$(PYTHON) -m unittest cluster.test_s3_queue -v
	$(PYTHON) -m unittest discover -s cluster/control -p 'test_*.py' -v
	$(PYTHON) -m unittest cluster.node.test_update -v
	$(PYTHON) -m unittest cluster.node.test_notices -v
	$(PYTHON) -m unittest cluster.node.test_jobs -v
	$(PYTHON) -m unittest cluster.test_run_about -v
	$(PYTHON) -m unittest cluster.orchestrator.test_watchdog -v
	$(PYTHON) -m unittest discover -s checks -p 'test_*.py' -v

test-scripts:
	@rc=0; for s in $(SCRIPT_TESTS); do echo "== analysis/test_$$s.py"; \
	  $(PYTHON) analysis/test_$$s.py || { rc=1; echo "FAILED: analysis/test_$$s.py"; }; done; exit $$rc

test-shell:
	bash cluster/ops/test_ops.sh
	bash cluster/ops/test_check_setup.sh
	bash cluster/node/test_run.sh
	bash cluster/node/test_run_budget.sh

# Repository checks (see checks/README.md). Docs only warn; the others fail.
check:
	@rc=0; \
	$(MAKE) --no-print-directory check-secrets || rc=1; \
	$(MAKE) --no-print-directory check-results || rc=1; \
	$(MAKE) --no-print-directory check-survivors || rc=1; \
	$(MAKE) --no-print-directory check-test-notes || rc=1; \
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

check-docs:
	$(PYTHON) checks/check_docs.py --base "$(BASE)"

audit-secrets:
	$(PYTHON) checks/check_secrets.py --all
