# ASTRA batch 1 handoff for Opus

This is an experimental research handoff. The C header has not been compiled or integrated. No production worker has been changed. The results concern ordinary unit trace −2 cases and do not cover nonunits.

## Full replay archive

The scripts and summaries in this directory are copied from ASTRA-batch1.zip. The sample pack, proof records, projection records, bank data and SHA256SUMS are in the full [ASTRA-batch1.zip](https://chatgpt.com/library?file_id=libfile_bf5363019a8481918abfbb280fc86862&account_id=1e1f83aa-3b21-460f-8870-948f8c3cea5c), which may require Drew's Library access.

- Archive SHA-256: `00d1ab2f4ad62a763d7735c7c5a75e1437e6602cac2655988246c4d1a475f2a6`
- Embedded pack.zip SHA-256: `d350c97d86d2d7ef7f7c311a2f0b861d1c883283250f2ccf4ffe6b6e9e1cebf7`

The files committed here alone do not constitute the complete replay. Extract the archive in a scratch directory and run `python verify_all.py` with Python 3.10+ and assertions enabled. On an error, timeout, unsupported case or exhausted cap retain the prefix. Full replay can be computationally significant. The delivered checker logs are historical observations, not substitutes for a fresh replay.

## Requested work

1. Review the mathematical assumptions and the corrected reflection in independent.py. Independently examine any proof gap before using a result.
2. Review and compile astra_walk.h, then integrate an opt-in default-off path in enum_q. Check table identity and ordering, arithmetic overflow and timeout behavior. Handle shared A1/B0 only when both modes are excluded.
3. Extend arithmetic coverage for t=14–17 and L=5–7 only with proven bounds or conservative overflow handling.
4. Benchmark production prefixes at depths 5–9, including costly L=5–7 cells. Measure wall and CPU time as well as node counts. Reuse parent energy state if the resulting invariants can be verified.
5. Compare complete Q output where feasible, run positive controls for actual Pisot examples, independently replay certificates and document limitations. The fixed-pivot 512-visit experiment crossed three recorded Q lines and is unsuitable where output parity is required.
6. Keep research output separate from proof-path deployment until the implementation and its premises are reviewed.

Read Batch1.md for sample measurements and PORT.md for the proposed integer arithmetic and data layout. scores.csv reports all stage/depth results and increment.csv reports additional exclusions. The sample does not establish speedups at t>=14 or L=5–7. PR #65 gives a short higher-t overview.
