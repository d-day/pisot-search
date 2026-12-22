# One test entry for the whole repo. Linux / WSL / CI.
# Suites that shell out to bash or git (node update, ops) are skipped on
# hosts without them; everything else is plain unittest.

PYTHON ?= python3

.PHONY: test test-python test-shell
test: test-python test-shell

test-python:
	$(PYTHON) -m unittest discover -s analysis -p 'test_*.py' -v
	$(PYTHON) -m unittest cluster.test_s3_queue -v
	$(PYTHON) -m unittest discover -s cluster/control -p 'test_*.py' -v
	$(PYTHON) -m unittest cluster.node.test_update -v

test-shell:
	bash cluster/ops/test_ops.sh
	bash cluster/node/test_run.sh
