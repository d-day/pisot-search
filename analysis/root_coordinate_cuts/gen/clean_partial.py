"""python clean_partial.py OUTDIR
Removes the files of jobs that were stopped before they finished: root_*.jsonl and l2_*.jsonl without a
.res.json next to them, and temporary files.  A file cut off in the middle of a line would make the
re-check fail.  Run only when no driver is writing into OUTDIR."""
import sys, os, glob
d = sys.argv[1]; n = 0
for f in sorted(glob.glob(os.path.join(d, '*.jsonl'))):
    b = os.path.basename(f)
    if b.startswith(('root_', 'l2_')) and not os.path.exists(f[:-6] + '.res.json'):
        os.remove(f); n += 1; print('removed cut-off file', b)
for f in glob.glob(os.path.join(d, '*.tmp')):
    os.remove(f); n += 1
print('files removed', n)
