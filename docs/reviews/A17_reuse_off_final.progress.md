# A17 reuse-off final: progress
- 16:05Z started on branch reuse-off-final at ede99f18; read review section 10
- read code: N4 at piece_worker.py:1457 (pending-finish retry); other broad excepts audited (list in final report); worker.py handlers do not wrap _reuse_vet (SystemExit not caught by `except Exception`)
- plan: N5 constant `qcache_reuse.HOLD_GIVE_UP_SEC` (=TRANSIENT_GIVE_UP_SEC 900 s) + `HOLD_RETRY_SEC` (10 s, now named); worker.py `reuse_held_since`, piece_worker `_accept` held clock
- 16:07Z code done: qcache_reuse.HOLD_GIVE_UP_SEC/HOLD_RETRY_SEC/hold_text; worker.py _reuse_vet held clock; piece_worker _hold in _accept + N4 re-raise at pending-finish retry. next: tests
- 16:09Z tests added (S17 x2, S14 x2, N4, N5 x4 incl. constant check); iterating to green
- tests green: test_qcache_reuse_off 74 tests OK (10.4 s test time, 12.8 s wall; baseline 64 tests 7.2 s); test_reconcile 16 OK 3.3 s; test_piece_worker 94 OK 41 s (over the 10 s local rule, run once to check for regressions); checks/test_classify_paths 31 OK 4.5 s
- mutation: N4, N5 classic, N5 piece queue, S17a, S17b, S14, hold-retry constant all CAUGHT. Two "clock never cleared" mutants were equivalent (a passed cell is never held again), so the pops were removed instead
- commit next
