# Work-list job example

This folder is a minimal template for writing a multi-node research sweep with `cluster/job_helpers.py`.\
Copy it, replace `check_one_a1`, commit to a `runs/<id>` branch, and submit it with `cluster/ops/job.py`.

## Submit as a work-list job

```bash
SHA=$(git rev-parse HEAD)
python3 cluster/ops/job.py start my-sweep-1 \
    --code "$SHA" --workdir analysis/examples/work_list_example \
    --program "run_item.py {item} {item_out} {workers}" \
    --items items.jsonl --lease-min 15 --budget 1 \
    --what "Running a small two-item template job to confirm multi-node work distribution works." \
    --learn "Whether items claim cleanly, finish across machines, and copy canonical answers back." \
    --series "This test stands alone as a template check."
```
