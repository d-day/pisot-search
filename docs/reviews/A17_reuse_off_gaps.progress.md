# A17 reuse-off gaps: progress

- 2026-12-31T10:39:35Z started on branch reuse-off-gaps (from origin/t3/qcache-reuse-off 07c99982)
- design: identity key `qcache_reuse: false` only when off (default byte-identical); check_shared_run_env records/compares it;
  piece-queue refresh hard-stops an off node on a done A1/B0 summary that is a qcache hit or lacks `qcache_reuse: false`;
  `_get_Q_lines` gate widened to modes A1B0 and B0 (G5); run_start event + one stdout line + run.json carry the setting (G3 logging)
- code edits done (qcache_reuse.py, piece_worker.py, worker.py, q_search.py); next: tests
- tests written in analysis/test_qcache_reuse_off.py; running in WSL next
- mutation check: 13/13 caught; run.json field untested so removed (run_start ledger event + stdout line are the record)
- checks (WSL, single files): test_qcache_reuse_off 32 tests OK ~5 s; test_walk_selection 47 OK 34 s; test_piece_worker 94 OK 45 s;
  test_biased_split 5 OK 20 s; test_test_runs/test_coord_caps shared-run functions OK (run by hand, no pytest in WSL); test_classify_paths 31 OK
- done: committing locally, not pushed
