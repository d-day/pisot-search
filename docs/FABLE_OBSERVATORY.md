# Fable observatory

A timer on the orchestrator asks Claude Fable for a short plain-English note on each heatmap cell.\
The dashboard shows the note under the selected cell, and this week's API spend in the orchestrator bar.

Nothing runs until Drew turns it on, and it never spends past its weekly cap.

## What you see

Three things appear on the dashboard, each hidden until its file exists.

- **Fuel pill:** `Fable ▮▮▯ $42/$100 wk` in the orchestrator bar.\
  Amber means paced (waiting for the daily pace), red means stopped at the hard stop or not published for 6 hours.
- **Cell note:** click a cell, and a box under the cell detail shows Fable's note.\
  It is labelled `AI-written, unreviewed` and sits above the counted facts, which code produced, not the model.
- **Spotlight:** a box for items Fable found, such as an open barrier or a flagged thin exclusion.\
  Nothing writes these yet (see "Not in this change"), so it stays hidden.

## What it is allowed to say

The model gets only the counted facts for one cell and writes one plain-text paragraph of at most 70 words.

- **Plain words:** search pieces, not quadrants; no status codes; times in hours or days.
- **No claims:** it never calls anything proven or ruled out, and a `BUDGET_EXCEEDED` survivor is undecided.
- **No markdown:** code strips any that slips through, and the dashboard cleans older notes the same way.
- **New prompt:** `PROMPT_VERSION` is raised, and notes written under an older one are written again, after any cell with no note yet.
- **Certified rows:** they come from `docs/certified_rows.json`, shown by the grid, never by the note.

Claim level: every note is exploratory narration.\
It is not a proof step, and it changes nothing the search excludes.

## Money rules

- **Weekly cap:** `FABLE_WEEKLY_CAP_USD`, default `100`.\
  The week runs Monday 00:00 UTC to Sunday.
- **Hard stop:** `FABLE_HARD_STOP_FRAC` of the cap, default `0.95`, so `$95`.
- **Pace:** the hard stop minus `FABLE_BURST_RESERVE_USD` (default `16`), spread over 7 days.\
  Day 3 may have spent at most 3 sevenths of it.
- **Before each call:** a worst-case cost (prompt at one token per 3 characters, plus a full reply) must fit the room left.\
  If it does not, the call is skipped.
- **After each call:** the real cost, from the reply's `usage`, goes in the local ledger `~/.local/state/pisot/fable_ledger.jsonl`.
- **Prices:** `FABLE_PRICE_IN` and `FABLE_PRICE_OUT` (USD per million tokens) have no default.\
  Without them nothing is sent, because the cap could not be kept.\
  Cache prices default to 0.1 and 1.25 times the input price; set them if Anthropic's page says otherwise.
- **One failure stops the run.**\
  The next timer tick tries again.

## Files it publishes

Both go to the status bucket, gzipped, with no key and no account id.\
The bucket's public pattern is `status_*.json`, so the names must start that way.

| File | Holds | Size |
|---|---|---|
| `status_fable.json` | spend, cap, pacing, last run, `spotlight` | under 2 KB |
| `status_fable_dossiers.json` | per cell: `facts`, `narrative`, `stale` | about 1 KB a cell |

A note is rewritten only when its facts change (a hash of the facts), so a quiet grid costs nothing.\
`stale: true` means the counts moved after the note was written.

Facts are counted from the main ledger file `muse-resume/pipeline/q_search_results.jsonl`.\
Cells kept in the ledger archive are not included, so their counts read low, and each entry says so.

## Turn it on

`setup.sh` installs `pisot-fable.service` and `pisot-fable.timer` and leaves the timer disabled.\
It runs every two hours at 15 minutes past, with `Nice=10` and `MemoryMax=200M`, so it cannot hurt `watchdog.py`.

1. Copy `cluster/orchestrator/fable.env.example` to `~/.config/pisot/fable.env` and `chmod 600` it.
2. Fill in the key, the status bucket, and both prices.
3. Check without spending: `python3 cluster/orchestrator/fable_observatory.py plan`.\
   It lists the cells it would write and the worst-case cost of each.
4. Set `FABLE_ENABLED=1`, then `sudo systemctl enable --now pisot-fable.timer`.
5. The orchestrator's AWS user needs `s3:PutObject` on `status_fable.json` and `status_fable_dossiers.json`.

Read-only check at any time: `python3 cluster/orchestrator/fable_observatory.py status`.

## Not in this change

- **No discovery loop.**\
  Nothing here asks Fable for new inequalities or tests them against the witness library.\
  The spotlight shows items if `status_fable.json` carries them, but nothing writes them yet.
- **Live questions are separate.**\
  The browser `Ask Fable 🔒` button talks to the relay's `/ask` route ([relay README](../cluster/relay/README.md)), which has its own cap.\
- **No deployment.**\
  Nothing was installed, enabled or paid for by this change.

## Tests

- **Publisher:** `python3 -m unittest cluster.orchestrator.test_fable_observatory -v`.\
  Offline: the API and the upload are replaced.
- **Dashboard:** `python3 analysis/test_dashboard_fable.py`.
