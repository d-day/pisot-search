#!/usr/bin/env bash
# The code a pinned job runs on: a checkout of one commit, made here once and reused, whatever
# the node's own code has moved to since (docs/JOBS.md, "Pinned code"). Then it starts that
# checkout's run.sh, so the worker, enum_q, the budget guard and the report all come from the pin.
#   job_code.sh <node checkout> <data folder> <commit>
# The commit is a full 40-digit id. It is fetched when the node's shallow clone lacks it.
# Checkouts live in <data>/code/<commit>; the newest PISOT_PIN_KEEP (default 3) are kept.
# A checkout counts as made only when <data>/code/<commit>/.pin_ready exists, written last.
# Exit: 75 stopped while preparing; 2 a bad commit id; 1 anything else (the job loop retries).
set -u
SRC="$1"; DATA="$2"; PIN="$3"
P=muse-resume/pipeline
ROOT="$DATA/code"; TREE="$ROOT/$PIN"
KEEP="${PISOT_PIN_KEEP:-3}"; case "$KEEP" in ''|*[!0-9]*|0) KEEP=3 ;; esac
log() { echo "[pin] $*"; }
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
    g worktree remove --force "$t" >/dev/null 2>&1 || rm -rf "$t"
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

T0=$(date +%s); MADE=reused; FETCHED=no; BUILD=none
mkdir -p "$ROOT" || exit 1
if [ ! -f "$TREE/.pin_ready" ]; then
  MADE=made
  drop_tree "$TREE"             # what a stopped or failed start left
  if ! g cat-file -e "$PIN^{commit}" 2>/dev/null; then
    FETCHED=yes
    step timeout 90 git -C "$SRC" fetch --quiet --depth=1 origin "$PIN" || { log "cannot fetch ${PIN:0:7} from origin"; exit 1; }
  fi
  step git -C "$SRC" worktree add --quiet --detach "$TREE" "$PIN" || { log "cannot check out ${PIN:0:7}"; exit 1; }
  build || exit 1
  : > "$TREE/.pin_ready"
fi
touch "$TREE/.pin_ready"        # when it was last used, for the clean-up below

# Keep the newest few checkouts, and drop any half-made one of another commit.
for d in "$ROOT"/*/; do
  d="${d%/}"; [ "$d" = "$TREE" ] && continue
  [ -f "$d/.pin_ready" ] || drop_tree "$d"
done
ls -1t "$ROOT"/*/.pin_ready 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r f; do drop_tree "$(dirname "$f")"; done

[ -f "$TREE/cluster/node/run.sh" ] || { log "commit ${PIN:0:7} has no cluster/node/run.sh"; exit 1; }
log "ready pin=${PIN:0:7} checkout=$MADE fetched=$FETCHED enum_q=$BUILD sec=$(( $(date +%s) - T0 )) keep=$KEEP"
trap - TERM INT USR1
export PISOT_SRC="$TREE"
cd "$TREE/$P" || exit 1
exec bash "$TREE/cluster/node/run.sh"
