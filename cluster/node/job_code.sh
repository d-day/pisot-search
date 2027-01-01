#!/usr/bin/env bash
# The code a pinned job runs on: a checkout of one commit, made here once and reused, whatever
# the node's own code has moved to since (docs/JOBS.md, "Pinned code"). Then it starts that
# checkout's run.sh, so the worker, enum_q, the budget guard and the report all come from the pin.
#   job_code.sh <node checkout> <data folder> <commit>
# The commit is a full 40-digit id. It is fetched when the node's shallow clone lacks it.
# Checkouts live in <data>/code/<commit>; the newest PISOT_PIN_KEEP (default 3) are kept.
# A checkout counts as made only when <data>/code/<commit>/.pin_ready exists, written last.
# Exit: 75 stopped while preparing; 2 a bad commit id, or one too old to pin; 1 anything else (the job loop retries).
set -u
SRC="$1"; DATA="$2"; PIN="$3"
P=muse-resume/pipeline
ROOT="$DATA/code"; TREE="$ROOT/$PIN"
KEEP="${PISOT_PIN_KEEP:-3}"; case "$KEEP" in ''|*[!0-9]*) KEEP=3 ;; esac
KEEP=$((10#$KEEP)); [ "$KEEP" -ge 1 ] || KEEP=3
# Each line goes to stdout (the node journal) and to <data>/worker.log, which the result copy collects.
# A failed write to worker.log never stops the job.
log() { echo "[pin] $*"; echo "[pin] $*" >>"$DATA/worker.log" 2>/dev/null || true; }
case "$PIN" in *[!0-9a-f]*) log "not a commit id: $PIN"; exit 2 ;; esac
[ "${#PIN}" = 40 ] || { log "not a full 40-digit commit id: $PIN"; exit 2; }
g() { git -C "$SRC" "$@"; }

# A step runs in the background, in its own process group, so a stop request ends it at once:
# bash would otherwise hold the signal until a foreground compiler finished.
set -m
BP=""
stop() {
  [ -n "$BP" ] && kill -TERM -- "-$BP" 2>/dev/null
  log "stopped while preparing ${PIN:0:7}"
  exit 75
}
trap stop TERM INT USR1
step() { "$@" & BP=$!; wait "$BP"; local rc=$?; BP=""; return $rc; }

drop_tree() {  # a checkout made here. The run's link to the shared checkpoint folder goes first, so nothing in $DATA is touched.
  local t="$1"
  if [ -e "$t" ] || [ -L "$t" ]; then
    [ -L "$t/$P/q_search_checkpoint" ] && rm -f "$t/$P/q_search_checkpoint"
    g worktree remove -f -f "$t" >/dev/null 2>&1 || rm -rf "$t"     # twice: git keeps a checkout it was killed making locked
  fi
  g worktree prune >/dev/null 2>&1
}

build() {  # enum_q for this checkout: the node's own binary when it was built from the same source, else built here
  local want have
  want="$(g rev-parse "$PIN:$P/enum_q.c" 2>/dev/null)-$(g rev-parse "$PIN:cluster/build_linux.sh" 2>/dev/null)"
  have="$(g rev-parse "HEAD:$P/enum_q.c" 2>/dev/null)-$(g rev-parse "HEAD:cluster/build_linux.sh" 2>/dev/null)"
  if [ -x "$SRC/$P/enum_q" ] && [ "$want" = "$have" ] && [ ! -f "$SRC/$P/enum_q.prev" ] && [ ! -f "$SRC/$P/.enum_q.needs_build" ] &&
     [ "$(cat "$SRC/$P/.enum_q.sha" 2>/dev/null)" = "$(g rev-parse "HEAD:$P/enum_q.c" 2>/dev/null)" ]; then
    cp -p "$SRC/$P/enum_q" "$TREE/$P/enum_q" || return 1
    BUILD=copied; return 0
  fi
  [ -f "$TREE/cluster/build_linux.sh" ] || { log "commit ${PIN:0:7} has no cluster/build_linux.sh"; return 1; }
  BUILD=built
  step bash -c 'bash "$1/cluster/build_linux.sh" > "$2" 2>&1' _ "$TREE" "$DATA/pin_build.log" || {
    log "the build failed (last lines of $DATA/pin_build.log):"; tail -n 8 "$DATA/pin_build.log" 2>/dev/null; return 1; }
}

fetch_pin() {  # three tries, so a short outage of origin does not cost the job its crash allowance. --no-write-fetch-head:
  # update.sh reads FETCH_HEAD of this same repository right after its own fetch, and must never find this commit there.
  local i
  for i in 1 2 3; do
    step timeout 90 git -C "$SRC" fetch --quiet --no-write-fetch-head --depth=1 origin "$PIN" && return 0
    [ "$i" = 3 ] || step sleep "${PISOT_PIN_FETCH_WAIT:-15}"
  done
  return 1
}

T0=$(date +%s); MADE=reused; FETCHED=no; BUILD=none
mkdir -p "$ROOT" || exit 1
if [ ! -f "$TREE/.pin_ready" ]; then
  MADE=made
  drop_tree "$TREE"             # what a stopped or failed start left
  if ! g cat-file -e "$PIN^{commit}" 2>/dev/null; then
    FETCHED=yes
    fetch_pin || { log "cannot fetch ${PIN:0:7} from origin"; exit 1; }
  fi
  # Code from before test jobs ignores PISOT_MODE and would do this job as proof work (cluster/ops/test.sh checks the
  # same for a test run). Every commit that has this very file knows test jobs.
  g cat-file -e "$PIN:cluster/node/job_code.sh" 2>/dev/null || {
    log "commit ${PIN:0:7} has no cluster/node/job_code.sh: it is older than the first code a job can be pinned to, and code that old does not know test jobs (it could do the job as proof work). Refused"
    exit 2; }
  step git -C "$SRC" worktree add --quiet -f -f --detach "$TREE" "$PIN" || { log "cannot check out ${PIN:0:7}"; exit 1; }
  build || exit 1
  sync -f "$TREE" 2>/dev/null || sync     # the files first, then the mark that says they are whole
  : > "$TREE/.pin_ready"
fi
touch "$TREE/.pin_ready"        # when it was last used, for the clean-up below

# Keep the newest few checkouts, and drop any half-made one of another commit.
for d in "$ROOT"/*/; do
  d="${d%/}"; [ "$d" = "$TREE" ] && continue
  [ -f "$d/.pin_ready" ] || drop_tree "$d"
done
# This one stays, whatever the clock says; so KEEP-1 of the others do.
ls -1t "$ROOT"/*/.pin_ready 2>/dev/null | grep -vxF "$TREE/.pin_ready" | tail -n +"$KEEP" | while read -r f; do drop_tree "$(dirname "$f")"; done

[ -f "$TREE/cluster/node/run.sh" ] || { log "commit ${PIN:0:7} has no cluster/node/run.sh"; exit 1; }
# A proof job from t = 14 needs every search switch on each cell record (cluster/certify_rows.py); code that cannot
# write one would be refused at certification after hours of work. This node's own code says which switches are
# needed; the pinned checkout must define them all (muse-resume/pipeline/switch_guard.py). Exit 2: settings refused.
GUARD="$SRC/muse-resume/pipeline/switch_guard.py"
if [ "${PISOT_MODE:-}" = proof ] && [ -f "$GUARD" ]; then
  GMSG=$(python3 "$GUARD" guard --tree "$TREE" --need "$SRC" --mode proof --t-max "${PISOT_T_MAX:-0}" \
           --cells "${PISOT_ONLY_CELLS:-}" 2>&1); GRC=$?
  if [ "$GRC" != 0 ]; then
    case "$GMSG" in refused:*) ;; *) GMSG="refused: the search-switch check failed (status $GRC): $GMSG" ;; esac
    log "$GMSG"; exit 2
  fi
fi
log "ready pin=${PIN:0:7} checkout=$MADE fetched=$FETCHED enum_q=$BUILD sec=$(( $(date +%s) - T0 )) keep=$KEEP"
trap - TERM INT USR1
export PISOT_SRC="$TREE"
cd "$TREE/$P" || exit 1
exec bash "$TREE/cluster/node/run.sh"
