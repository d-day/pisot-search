# Overnight runs, 2026-12-27

This file explains the 49 rows `n2w-*`, `n2e-*`, `n4-*`, `n5-*` and `n6-*` in `history.jsonl`.
The rows do not record job settings, so `overnight-2026-12-27.tsv` lists them, with the table counters.

## What the runs are

- **`n2w-*`, `n2e-*`:** 22 piece-queue runs on `aws-west2` and `aws-east1`, one at a time, one free table, fan-out always on.
- **`n4-*`:** 14 plain-worker runs on `oci-e3-ad2` (10 cores): slice limit 30, 60 or 120 s, and idle cores taking over slices older than off, 5, 10 or 20 s.
- **`n5-*`:** 7 plain-worker runs on `oci-e5-ad1` (8 cores): 4, 8 or 16 workers, take-over off or 10 s.
- **`n6-*`:** 6 piece-queue runs on `aws-west2` comparing one table with two (the second table is `PISOT_TEST_PIECE_QUEUE_TABLE2=1`). The series was stopped after run 6 and replaced.

## How to read the columns

- **`paced_sec`:** seconds the queue's threads waited for table budget, summed over threads and nodes. Near the table (`aws-east1`) it was 60 to 210 s a run; far from it (`aws-west2`) 2 to 11 s.
- **`units_written`, `units_read`:** table units the run used, summed over nodes.
- **`units_written_t1`, `units_written_t2`:** the split on two tables; empty with one table.
- **`throttled`:** 0 in every run, because the runs were serial.

Every run used cell `A12.0.5`, and every answer matched the committed ledger.
Noise between repeats was about ±20 s, so only gaps larger than that mean anything.
