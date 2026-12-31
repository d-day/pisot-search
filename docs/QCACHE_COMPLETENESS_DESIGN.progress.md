# Progress: QCACHE_COMPLETENESS_DESIGN

- 2026-12-31: branch `design-qcache` from `t3/a17-qcache-complete` (6dc0caf1). Read A15_17 §17 and A17 rejection.
- read q_search split/one-shot/apply paths, worker B0 dispatch+cleanup, ckpt_sync, piece queue walk/_verify_assembled_tree. Found: A1 also takes qcache path; orphan parent part after split; duplicate apply double-counts; 41 committed rows with qcache_hit. Writing doc.
- wrote docs/QCACHE_COMPLETENESS_DESIGN.md; fixed line refs; docs lint clean. Committing.
