# A17 qcache fix: progress

- Branch `fix-qcache` (from `origin/t3/a15-17-astra-review`).
- Done: `_get_Q_lines` strips `ENUM_Q_RESUME` / `ENUM_Q_MAX_SEC`, refuses output with `RESUME_CURSOR`.
- Done: split state records per piece (`qparts`: file -> n, sha256); `_assemble_qcache` verifies, else refuses
  (`qcache_refused` on stderr, stale cache removed, `qcache_refused` counter in the state).
- Next: tests in `analysis/test_qcache_complete.py`, before/after check, update `analysis/astra/a15_17_review_check.py`.
- Done: `analysis/test_qcache_complete.py` (18 tests, ~1 s in WSL). On the old `q_search.py` plus a no-op shim for the new
  names, 14 of 18 fail (the 4 that pass are the "unchanged behaviour" checks); on the fix all 18 pass.
- Done: `analysis/astra/a15_17_review_check.py` now asserts refusal; the original reproductions are kept as "before" comments.
- Not done (follow-ups): truncated pending-slice check; verify at consumption (worker.py ~1618, `q_search.py` B0 cache branch)
  so a cache file published by an older build is also not trusted; a one-shot cache written before this fix; run_case progress binding.
