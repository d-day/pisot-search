# A17 reuse-off switch: progress

Breadcrumbs for `PISOT_QCACHE_REUSE` (branch `qcache-reuse-off`, 2026-12-31).

- Read the clean-run review ("How small could a guard be?", "Recommendation for this run"): gate every reader, close saved bypasses, keep writers.
- Found the readers: `q_search.py` (`_get_Q_lines`, `process_one_subtask`, `load_or_init_split` for saved hits), `worker.py` (`_b0_cache_ready`, dispatch in `_pick_next_spec`, `_b0_waits`), `piece_worker.py` (fast B0 path in `_seed_next_cell`, `_b0_waits_pq`), `cluster/audit_cell.py` (`read_local_q`).
- Wrote `muse-resume/pipeline/qcache_reuse.py` (own module: the worker tests replace `q_search` with a mock) and gated the readers above.
- Job path: `PISOT_TEST_QCACHE_REUSE` in `cluster/jobs.py` `SETTINGS`, exported as `PISOT_QCACHE_REUSE` by `cluster/node/run.sh` (test runs only, like the other `PISOT_TEST_*` settings).
- Next: `analysis/test_qcache_reuse_off.py`, mutation check, `test_classify_paths`.
- test file written; running in WSL
- tests pass 18/18; mutation check 12/12 killed (get_Q_lines, split_distrust, process_one_subtask, worker x3, pw x2, audit, 3 rows); running neighbours
- neighbours pass: test_reconcile 16, test_resumable_check 10, test_audit_cell 82, test_piece_worker 94 (42 s, over 10 s, run once for regressions), test_classify_paths 31, test_jobs settings tests; test_run.sh not finished in 25 s on /mnt/c (bash -n ok) -> CI. Committing locally.
