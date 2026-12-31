#!/bin/sh
# Replay the 9 closed t=15 cells (L = 8, 9 all cases; B1 L = 7) with replay_folder.py and the
# claims table built from the window bound (claims_table_t15.json).
#
# root_t15 also holds A0, A1, B0 at L = 7, which are not closed, and replay_folder.py fails any
# group missing from the table.  So this first makes a fresh folder holding only the closed
# cells: certificate files and result summaries are hard links, or copies where links are not
# allowed, and the claim files keep only rows of those cells.  Which rows are kept does not decide the result:
# the table says what each mask must cover.
#
# Program job:  replay_cellblock_t15.sh {out} {workers} DATA_DIR
set -eu
[ $# -eq 3 ] || { echo "usage: replay_cellblock_t15.sh OUT WORKERS DATA_DIR" >&2; exit 2; }
[ -d "$3" ] || { echo "DATA_DIR $3 is not a folder" >&2; exit 2; }
mkdir -p "$1"
out=$(cd "$1" && pwd)               # absolute: the replay runs after cd "$here"
workers=$2
data=$(cd "$3" && pwd)
here=$(cd "$(dirname "$0")" && pwd)
rm -f "$out/result.json"            # a run that stops early leaves no old result behind
# Beside {out}, so it is not uploaded; a fresh name per run, so two runs never share it.
stage=$(mktemp -d "$(dirname "$out")/stage-closed-t15.XXXXXX")
trap 'rm -rf "$stage"' EXIT
trap 'exit 143' TERM                # exit runs the EXIT trap; a bare signal would not
trap 'exit 130' INT

echo "DATA_DIR $data"
sha256sum "$data"/claims*.jsonl     # the source claim files, before filtering

n=0
for f in "$data"/*_t15_*; do        # root_, fb_ and l2_ files alike
    name=$(basename "$f")
    case "$name" in
        claims*) ;;                 # never linked: the filter below writes fresh copies
        *_t15_A0_L[89]_m*|*_t15_A1_L[89]_m*|*_t15_B0_L[89]_m*|*_t15_B1_L[789]_m*)
            ln "$f" "$stage/$name" 2>/dev/null || cp -p "$f" "$stage/$name"; n=$((n + 1)) ;;
    esac
done
echo "staged $n files of the 9 closed cells into $stage"

python3 - "$data" "$stage" <<'EOF'
import json, os, sys
data, stage = sys.argv[1:]
closed = {(c, L) for L in (8, 9) for c in ('A0', 'A1', 'B0', 'B1')} | {('B1', 7)}
for name in sorted(os.listdir(data)):
    if not (name.startswith('claims') and name.endswith('.jsonl')):
        continue
    kept = dropped = 0
    with open(os.path.join(data, name)) as src, open(os.path.join(stage, name), 'w') as dst:
        for line in src:
            if not line.strip():
                continue
            row = json.loads(line)
            if (row.get('case'), row.get('L')) in closed:
                dst.write(line if line.endswith('\n') else line + '\n'); kept += 1
            else:
                dropped += 1
    print('%s: kept %d rows of the closed cells, left out %d' % (name, kept, dropped))
EOF

sha256sum "$here/claims_table_t15.json"
cd "$here"
python3 replay_folder.py "$out" "$workers" --data "$stage" --claims-table "$here/claims_table_t15.json" --t 15
