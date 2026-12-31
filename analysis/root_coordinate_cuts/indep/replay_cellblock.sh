#!/bin/sh
# Replay the closed cells of one t from the stored S3 set (save_cellblock.sh, PR #896).
#
# It downloads t$T/ of the closed-cells folder to this node, checks every file against the
# committed hash list (certs/cellblock.sha256): the same names, the same bytes, nothing
# more or less.  Then it stages the closed cells into one flat folder and runs
# replay_folder.py with the committed claims table (claims_table_t$T.json).
#
#   t = 14: L = 7, 8, all cases.  Files come from six search outputs; no file name occurs in
#           two of them (a repeat stops the run).  Claim rows come from claims-t14-8.
#   t = 15: L = 8, 9, all cases, and B1 L = 7, as replay_cellblock_t15.sh.
#
# Claim files are written fresh, keeping only rows of the closed cells; the table says what
# each mask must cover, so which rows are kept does not decide the result.
#
# Program job:  replay_cellblock.sh {out} {workers} T
set -eu
[ $# -eq 3 ] || { echo "usage: replay_cellblock.sh OUT WORKERS T" >&2; exit 2; }
case "$3" in 14|15) T=$3 ;; *) echo "T must be 14 or 15" >&2; exit 2 ;; esac
mkdir -p "$1"
out=$(cd "$1" && pwd)               # absolute: the replay runs after cd "$here"
workers=$2
here=$(cd "$(dirname "$0")" && pwd)
hashes="$here/../certs/cellblock.sha256"
table="$here/claims_table_t$T.json"
[ -f "$hashes" ] && [ -f "$table" ] || { echo "hash list or claims table missing" >&2; exit 2; }
rm -f "$out/result.json"            # a run that stops early leaves no old result behind

up=${PISOT_TEST_UPLOAD:?the job upload location is not set}
bucket=$(printf '%s' "$up" | sed -E 's#^s3://([^/]+)/.*#\1#')
path=$(printf '%s' "$up" | sed -E 's#^s3://[^/]+/##; s#/+$##')
base=${path%/*/out}                 # .../test-runs
case "$base" in */test-runs) ;; *) echo "unexpected job upload location" >&2; exit 2 ;; esac
src="s3://$bucket/${base%/test-runs}/closed-cells/t$T"
echo "source: <bucket>/${base%/test-runs}/closed-cells/t$T"

# Beside {out}, so neither is uploaded; fresh names per run.
work=$(mktemp -d "$(dirname "$out")/replay-stored-t$T.XXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 143' TERM                # exit runs the EXIT trap; a bare signal would not
trap 'exit 130' INT
dl="$work/dl"; stage="$work/stage"
mkdir -p "$dl/t$T" "$stage"

aws s3 cp "$src/" "$dl/t$T/" --recursive --only-show-errors
echo "downloaded $(find "$dl/t$T" -type f | wc -l) files"

# Every file, by name and bytes, against the committed list for t$T/.
sha256sum "$hashes"
# No pipes: under sh a failed step inside a pipeline would not stop the run (no pipefail).
grep -E "^[0-9a-f]{64}  t$T/" "$hashes" > "$work/want.raw"      # no match stops the run
(cd "$dl" && find "t$T" -type f -print0 > "$work/files" && xargs -0 sha256sum < "$work/files" > "$work/have.raw")
LC_ALL=C sort -k2 "$work/want.raw" > "$work/want"
LC_ALL=C sort -k2 "$work/have.raw" > "$work/have"
if ! cmp -s "$work/want" "$work/have"; then
    echo "the stored files differ from the committed hash list:" >&2
    diff "$work/want" "$work/have" | head -20 >&2
    exit 3
fi
echo "hash list: all $(wc -l < "$work/want") files of t$T match"

if [ "$T" = 14 ]; then
    find "$dl"/t14/certsearch-* -type f > "$work/certs"   # any depth: stage1a keeps some in subfolders
    claims="$dl/t14/claims-t14-8/claims"
else
    find "$dl/t15" -mindepth 1 -maxdepth 1 -type f > "$work/certs"
    claims="$dl/t15"
fi

n=0
while IFS= read -r f; do            # one path per line; the hash list has no newlines in names
    name=$(basename "$f")
    case "$name" in
        claims*) continue ;;        # never linked: the filter below writes fresh copies
    esac
    if [ "$T" = 14 ]; then
        case "$name" in *_t14_A0_L[78]_m*|*_t14_A1_L[78]_m*|*_t14_B0_L[78]_m*|*_t14_B1_L[78]_m*) ;; *) continue ;; esac
    else
        case "$name" in *_t15_A0_L[89]_m*|*_t15_A1_L[89]_m*|*_t15_B0_L[89]_m*|*_t15_B1_L[789]_m*) ;; *) continue ;; esac
    fi
    [ ! -e "$stage/$name" ] || { echo "file name occurs twice: $name" >&2; exit 3; }
    ln "$f" "$stage/$name" 2>/dev/null || cp -p "$f" "$stage/$name"; n=$((n + 1))
done < "$work/certs"
echo "staged $n files of the closed t=$T cells"

python3 - "$claims" "$stage" "$T" <<'EOF'
import json, os, sys
src, stage, t = sys.argv[1], sys.argv[2], int(sys.argv[3])
if t == 14:
    closed = {(c, L) for L in (7, 8) for c in ('A0', 'A1', 'B0', 'B1')}
else:
    closed = {(c, L) for L in (8, 9) for c in ('A0', 'A1', 'B0', 'B1')} | {('B1', 7)}
used = 0
for name in sorted(os.listdir(src)):
    if not (name.startswith('claims') and name.endswith('.jsonl')):
        continue
    kept = dropped = 0
    rows = []
    with open(os.path.join(src, name)) as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get('t') == t and (row.get('case'), row.get('L')) in closed:
                rows.append(line if line.endswith('\n') else line + '\n'); kept += 1
            else:
                dropped += 1
    print('%s: kept %d rows of the closed cells, left out %d' % (name, kept, dropped))
    if rows:                        # files with no kept row are left out of the staged inputs
        with open(os.path.join(stage, name), 'w') as dst:
            dst.writelines(rows)
        used += 1
if not used:
    sys.exit('no claim rows for the closed cells')
EOF

sha256sum "$table"
cd "$here"
python3 replay_folder.py "$out" "$workers" --data "$stage" --claims-table "$table" --t "$T"
