#!/bin/sh
# Save the certificates of the closed cells to one S3 folder and write their hash list.
#
# t = 14, L = 7 and 8, all cases: the certificate and result files that claims-t14-8 read,
#   from the six sweep outputs in the job bucket (the SOURCES of indep/cloud.py), plus the
#   claims-t14-8 claim files and report.
# t = 15: the whole folder replay_cellblock_t15.sh read (indep-t15-closed-4).
#
# Files keep their source job in the path, so nothing is merged or renamed.  The folder
# must not exist yet: a saved set is never overwritten.  {out}/cellblock.sha256 lists
# every saved file; it is also stored next to them, as closed_cells.sha256.
#
# Program job:  save_cellblock.sh {out} T15_DIR
set -eu
[ $# -eq 2 ] || { echo "usage: save_cellblock.sh OUT T15_DIR" >&2; exit 2; }
[ -d "$2" ] || { echo "T15_DIR $2 is not a folder" >&2; exit 2; }
mkdir -p "$1"
out=$(cd "$1" && pwd)
t15=$(cd "$2" && pwd)

up=${PISOT_TEST_UPLOAD:?the job upload location is not set}
bucket=$(printf '%s' "$up" | sed -E 's#^s3://([^/]+)/.*#\1#')
path=$(printf '%s' "$up" | sed -E 's#^s3://[^/]+/##; s#/+$##')
base=${path%/*/out}                       # .../test-runs
case "$base" in */test-runs) ;; *) echo "unexpected job upload location" >&2; exit 2 ;; esac
dest="s3://$bucket/${base%/test-runs}/closed-cells"
echo "destination: <bucket>/${base%/test-runs}/closed-cells"

if [ -n "$(aws s3 ls "$dest/" 2>/dev/null | head -1)" ]; then
    echo "the closed-cells folder already holds files; refusing to overwrite" >&2; exit 3
fi

stage=$(mktemp -d "$(dirname "$out")/closed-cells.XXXXXX")
trap 'rm -rf "$stage"' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
avail=$(df -Pk "$stage" | awk 'NR==2 {print $4}')
echo "free disk: $((avail / 1048576)) GB"
need=${SAVE_MIN_FREE_KB:-15728640}       # 15 GB; tests lower it
[ "$avail" -ge "$need" ] || { echo "need $((need / 1048576)) GB free for the staging copy" >&2; exit 2; }

# t = 14: only the closed cells, as named by the certificate search (root_, fb_, l2_).
for src in certsearch-stage1a-1/out/sweep/cells certsearch-fin-1/out/fin/results \
           certsearch-stage1b-1/out/sweep/cells certsearch-stage1b-2/out/sweep/cells \
           certsearch-stage1b-3/out/sweep/cells certsearch-stage1b-4/out/sweep/cells; do
    job=${src%%/*}
    aws s3 cp "s3://$bucket/$base/$src/" "$stage/t14/$job/" --recursive --only-show-errors \
        --exclude '*' --include '*_t14_A0_L[78]_m*' --include '*_t14_A1_L[78]_m*' \
        --include '*_t14_B0_L[78]_m*' --include '*_t14_B1_L[78]_m*'
    echo "t14 $job: $(find "$stage/t14/$job" -type f 2>/dev/null | wc -l) files"   # a source may hold none
done
# Every closed t = 14 group (4 cases x L = 7, 8 x 8 masks) must have files from some source.
missing=0
for c in A0 A1 B0 B1; do for L in 7 8; do for m in 0 1 2 3 4 5 6 7; do
    [ -n "$(find "$stage/t14" -type f -name "*_t14_${c}_L${L}_m${m}_*" 2>/dev/null | head -1)" ] ||
        { echo "no files for t=14 $c L=$L mask $m" >&2; missing=$((missing + 1)); }
done; done; done
[ "$missing" -eq 0 ] || { echo "$missing closed t=14 groups have no files" >&2; exit 3; }
echo "t14: all 64 closed groups have files"
aws s3 cp "s3://$bucket/$base/claims-t14-8/out/claims/" "$stage/t14/claims-t14-8/claims/" \
    --recursive --only-show-errors
for f in claims_report.json claims_report.txt; do
    aws s3 cp "s3://$bucket/$base/claims-t14-8/out/$f" "$stage/t14/claims-t14-8/$f" --only-show-errors
done

# t = 15: the folder as it is (hard links where the disk allows them).
mkdir -p "$stage/t15"
cp -rl "$t15"/. "$stage/t15/" 2>/dev/null || cp -rp "$t15"/. "$stage/t15/"
echo "t15: $(find "$stage/t15" -type f | wc -l) files"

# The hash list: one line per file, sorted, paths relative to the folder.
(cd "$stage" && find . -type f | sed 's#^\./##' | LC_ALL=C sort | while IFS= read -r f; do
    sha256sum "$f"; done) > "$out/cellblock.sha256"
files=$(wc -l < "$out/cellblock.sha256")
bytes=$(cd "$stage" && find . -type f -printf '%s\n' | awk '{s += $1} END {print s}')
echo "hash list: $files files, $bytes bytes"

aws s3 cp "$stage/" "$dest/" --recursive --only-show-errors
aws s3 cp "$out/cellblock.sha256" "$dest/closed_cells.sha256" --only-show-errors

# Read the folder back: same file count (plus the hash list) and the same bytes.
aws s3 ls "$dest/" --recursive > "$out/listing.txt"
got_files=$(grep -vc '/closed_cells.sha256$' "$out/listing.txt" || true)
got_bytes=$(grep -v '/closed_cells.sha256$' "$out/listing.txt" | awk '{s += $3} END {print s}')
echo "stored: $got_files files, $got_bytes bytes"
[ "$got_files" -eq "$files" ] && [ "$got_bytes" -eq "$bytes" ] ||
    { echo "the stored folder does not match the staging copy" >&2; exit 4; }
printf '{"files": %s, "bytes": %s, "folder": "%s"}\n' "$files" "$bytes" \
    "${base%/test-runs}/closed-cells" > "$out/summary.json"
sha256sum "$out/cellblock.sha256"
echo "saved"
