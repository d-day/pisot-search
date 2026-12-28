# Dated checks

These are things nobody can look at yet, because the data is still being collected.\
Each has a time. On or after that time, whoever starts a session runs the check, tells Drew what it showed, and marks it done here.

| Due (UTC) | Check | State |
|---|---|---|
| 2026-12-28 00:00 | `orch-cpu-first-look` | done 2026-12-28 |
| 2027-01-03 00:00 | `orch-cpu-week` | open |

The dates come from when the CPU minute log started:

* **Start:** 2026-12-26 01:39 UTC. Its first full minute is the line with `ts` 1798249140.
* **Dates:** about 2 days and 7 days after the start, rounded to the nearest midnight.
* **Gaps:** if the watchdog was down, do not count the missed time toward the 7 days.

## `orch-cpu-first-look`

Does the free micro (`oci-free-micro`) look idle by Oracle's rule?\
Two days of one-minute CPU means will not settle it, but they show whether the 20% line is anywhere near.

* **Why:** the earlier note that the orchestrator keeps the micro at or over 20% in 60% of minutes had no data behind it ([ORACLE.md](ORACLE.md#always-free)).\
  The [CPU minute log](ORCHESTRATOR.md#cpu-minute-log) is the first real record.
* **Read it:** the `cpu_minutes` field of the orchestrator's `status_orchestrator.json`, or `tail -n 60 ~/.cache/pisot/cpu_minutes.jsonl` on the micro.
* **Check it is running:** `written` is above 0 and rising, `errors` is 0, and `last_ts` is within a few minutes of now.
* **Report:** `minutes`, `coverage`, `median`, `pct`, `share_over` against `need_share`, and the verdict.
* **If it is not recording:** find out why before anything else; a week of nothing is the worst outcome.

### Result (run 2026-12-28, about 18:20 UTC)

The log is recording and the micro is well above Oracle's line so far, with 2.7 of the 7 days in.\
Nothing needs deciding yet; `orch-cpu-week` stays the decision.

* **Recording:** `errors` is `0`, `last_ts` was under 2 minutes old, and the file had `3869` lines.\
  It has `9` gaps totalling `14` missing minutes, the largest `5` minutes at 2026-12-28 01:36 UTC (a watchdog restart).
* **Whole log:** median `8.42%`, 95th percentile `35.27%`, `31.0%` of minutes at or over 20% against the `5.0%` the rule needs. Verdict `above`.
* **Per UTC day:** minutes at or over 20% were `34.6%` (12-26), `26.4%` (12-27) and `32.7%` (12-28, partial). The 95th percentile was `38.9%`, `25.9%` and `35.2%`.
* **Worst case:** the worst rolling 24 hours had `25.6%` of minutes at or over 20% and a 95th percentile of `24.1%`. The longest run under 20% was `16` minutes.
* **Read from:** the raw `~/.cache/pisot/cpu_minutes.jsonl` on the micro (copied read-only), and `status_orchestrator.json` for the summary. Both agree.
* **Thin margin:** most minutes over 20% sit between 20% and 40%, and only `1.3%` are above 40%.\
  The load is many modest, regular bumps, so a lighter orchestrator (for example a longer `ORCH_PUBLISH_SEC`) could erode the margin. This cause is not checked against the micro's processes.
* **Not covered:** this is the guest's own `/proc/stat`, not Oracle's metric, and it is CPU only.

## `orch-cpu-week`

The 7-day answer: does the micro's 95th percentile reach 20%?\
This is the window Oracle's rule uses.

* **Read it:** the same fields as above, now with `coverage` near 1.
* **If `verdict` is `above`:** the orchestrator alone keeps the micro busy enough.\
  Write the measured numbers into [ORACLE.md](ORACLE.md#always-free) and [ORCHESTRATOR.md](ORCHESTRATOR.md#keep-alive-for-the-free-micro), and ask Drew whether to leave the log on.
* **If `verdict` is `below`:** the micro risks being reclaimed.\
  Ask Drew to choose between approving the metrics-read policy for `keepalive.py`, upgrading the account to pay-as-you-go, and accepting the risk. Do not queue jobs on the micro without that choice.
* **If `coverage` is under about 0.9:** the log has gaps (the watchdog was down, or the file failed).\
  Say so, and extend the check by a week rather than deciding.
* **Not covered:** Oracle's rule also looks at network and memory; this log is CPU only.
