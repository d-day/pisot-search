

## Compare runs

The Cutboard page has two drop-down lists under the cell detail, "Run A" and "Run B".\\
They read `docs/sampler_runs.json`, which keeps each run's size and error per cell.\\
The page shows the two runs side by side for the selected cell, for each row of `t`, and in total.

A cell "agrees" when the two sizes differ by at most twice their combined standard error.\\
This compares the runs; it does not say either is right.\\
The Cutboard's own numbers stay in `docs/sampler_data.json` and do not change when you pick runs.

To add a run, use the file its job wrote:

```bash
python3 analysis/sampler_runs.py add sampler-3 --data ~/pisot-test-runs/sampler-3/out/sampler_data.json \
    --label "sampler-3: 20,000 paths per slice" --where "fleet: <node>, job sampler-3"
```
