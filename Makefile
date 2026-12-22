# One test entry for the whole repo. Linux / WSL / CI.
# Suites that shell out to bash or git (node update, ops) are skipped on
# hosts without them; everything else is plain unittest.

PYTHON ?= python3
# Diff base for the checks; empty means the merge base with origin/main.
BASE ?=

.PHONY: test test-python test-shell check check-secrets check-results check-docs audit-secrets
test: test-python test-shell

test-python:
	$(PYTHON) -m unittest discover -s analysis -p 'test_*.py' -v
	$(PYTHON) -m unittest cluster.test_s3_queue -v
	$(PYTHON) -m unittest discover -s cluster/control -p 'test_*.py' -v
	$(PYTHON) -m unittest cluster.node.test_update -v
	$(PYTHON) -m unittest cluster.node.test_notices -v
	$(PYTHON) -m unittest discover -s checks -p 'test_*.py' -v

test-shell:
	bash cluster/ops/test_ops.sh
	bash cluster/node/test_run.sh
	bash cluster/node/test_run_budget.sh

# Repository checks (see checks/README.md). Secrets and results fail; docs only warn.
check:
	@rc=0; \
	$(MAKE) --no-print-directory check-secrets || rc=1; \
	$(MAKE) --no-print-directory check-results || rc=1; \
	$(MAKE) --no-print-directory check-docs; \
	exit $$rc

check-secrets:
	$(PYTHON) checks/check_secrets.py --base "$(BASE)"

check-results:
	$(PYTHON) checks/check_results.py --base "$(BASE)"

check-docs:
	$(PYTHON) checks/check_docs.py --base "$(BASE)"

audit-secrets:
	$(PYTHON) checks/check_secrets.py --all
