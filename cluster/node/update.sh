#!/usr/bin/env bash
# Safe self-update for a Pisot node. Runs before the worker starts.
#
#   update.sh            update if safe (what systemd runs on every start)
#   update.sh --check    report what would happen; change nothing
#   update.sh --force    update even if that restarts in-flight tasks from scratch
#
# Safety rules:
#   * Never discards work: no `reset --hard`, no `clean`. The update is a detached
#     `git checkout`, which refuses to overwrite local edits.
#   * Results and checkpoints live outside the tracked files, so they are untouched.
#   * If tasks are in flight and the new code changes ENUM_Q_VERSION, resuming them
#     would be impossible (the worker archives incompatible checkpoints and starts the
#     tasks again), so the update is held until the node has drained.
#   * A search that the service did not start (by hand, or by an agent outside the harness)
#     holds the update until it ends, since new code or a rebuilt enum_q under it can break it.
#   * A failed fetch, hold, or build never stops the node from starting.
# Phone notices (docs/NOTIFICATIONS.md): "code updated" when it applies an update,
# "update held" once per held commit, "update failed" when a build is rolled back.
set -u
MODE=apply
case "${1:-}" in --check) MODE=check ;; --force) MODE=force ;; "") ;; *) echo "usage: $0 [--check|--force]" >&2; exit 2 ;; esac

[ -z "${PISOT_REF:-}" ] && [ -r /etc/pisot/node.env ] && { set -a; . /etc/pisot/node.env; set +a; }
SRC="${PISOT_SRC:-/opt/pisot/src}"
REF="${PISOT_REF:-main}"
DATA="${PISOT_DATA:-/var/lib/pisot/data}"
PIPE="$SRC/muse-resume/pipeline"
CKPT="${PISOT_CKPT:-$PIPE/q_search_checkpoint}"
log() { echo "[update] $*"; }
# A node sender: the orchestrator deletes its Bark notices after verification
# (docs/NOTIFICATIONS.md), never a local child that dies with the service.
export PISOT_BARK_SENDER=node
export PISOT_BARK_LOG="${PISOT_BARK_LOG:-$DATA/bark.log}"
notify() {  # KIND key=value ...: a notice from the catalog in pisot_ntfy.py
  [ -n "${PISOT_NTFY_TOPIC:-}${PISOT_BARK_KEY:-}" ] && [ "$MODE" != check ] || return 0
  mkdir -p "$DATA" 2>/dev/null || true
  python3 "$PIPE/pisot_ntfy.py" "$@" </dev/null >>"$PISOT_BARK_LOG" 2>&1 || true
}
held_notice() {  # version|edited|checkout: once per held commit, not at every restart
  [ "$(cat "$DATA/update_held_notified" 2>/dev/null)" = "$NEW" ] && return 0
  [ "$MODE" = check ] && return 0
  echo "$NEW" > "$DATA/update_held_notified" 2>/dev/null
  notify update_held old="${OLD:0:7}" new="${NEW:0:7}" reason="$1" inflight="${INFLIGHT:-}"
}

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SRC" 2>/dev/null || { log "no checkout at $SRC; nothing to do"; exit 0; }
if [ "${PISOT_AUTO_UPDATE:-1}" != 1 ] && [ "$MODE" != force ]; then log "disabled (PISOT_AUTO_UPDATE=0)"; exit 0; fi

# Skip one redundant git fetch when another caller (e.g. test.sh) just updated this commit.
OLD=$(git rev-parse HEAD 2>/dev/null || echo "")
SKIP_ONCE="$DATA/update_skip_once"
if [ "$MODE" = apply ] && [ -r "$SKIP_ONCE" ]; then
  read -r _upd_ts _upd_sha < "$SKIP_ONCE" || true
  rm -f "$SKIP_ONCE" 2>/dev/null || true
  _upd_age=$(( $(date +%s) - ${_upd_ts:-0} ))
  if [ -n "${_upd_sha:-}" ] && [ "$_upd_sha" = "$OLD" ] && [ "$_upd_age" -ge 0 ] && [ "$_upd_age" -lt 60 ]; then
    log "recently updated (${_upd_age}s ago) at ${OLD:0:7}; skipping duplicate fetch"
    exit 0
  fi
fi

if ! timeout 90 git fetch --quiet --depth=1 origin "$REF" 2>/dev/null; then
  log "cannot reach origin; staying on $(git rev-parse --short HEAD)"; exit 0
fi
OLD=$(git rev-parse HEAD); NEW=$(git rev-parse FETCH_HEAD)
SRC_SHA=$(git rev-parse "HEAD:muse-resume/pipeline/enum_q.c" 2>/dev/null || true)
REPAIR_BUILD=0
if [ ! -x "$PIPE/enum_q" ] || [ -f "$PIPE/enum_q.prev" ] || [ -f "$PIPE/.enum_q.needs_build" ]; then
  REPAIR_BUILD=1
elif [ -n "$SRC_SHA" ] && [ -f "$PIPE/.enum_q.sha" ] && [ "$(cat "$PIPE/.enum_q.sha" 2>/dev/null)" != "$SRC_SHA" ]; then
  REPAIR_BUILD=1
fi
if [ "$OLD" = "$NEW" ] && [ "$REPAIR_BUILD" = 0 ]; then log "up to date at ${OLD:0:7}"; exit 0; fi

# The worker rewrites a few tracked files while it runs (a progress report). They are
# regenerated output, not edits worth protecting, and they must not block updates.
for f in muse-resume/pipeline/progress_pipeline.txt; do
  git ls-files --error-unmatch "$f" >/dev/null 2>&1 && git checkout --quiet -- "$f" 2>/dev/null
done
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  log "HOLD: tracked files were modified on this node; not touching them"
  held_notice edited; exit 0
fi

version_of() { git show "$1:muse-resume/pipeline/q_search.py" 2>/dev/null |
                 sed -n 's/^ENUM_Q_VERSION *= *\([0-9][0-9]*\).*/\1/p' | head -1; }
OLDV=$(version_of "$OLD"); NEWV=$(version_of "$NEW")
INFLIGHT=$(find -L "$CKPT" -maxdepth 1 -name 'split_*.json' 2>/dev/null | wc -l)

if [ "$INFLIGHT" -gt 0 ] && [ "$OLDV" != "$NEWV" ] && [ "$MODE" != force ]; then
  log "HOLD: ${NEW:0:7} changes ENUM_Q_VERSION ($OLDV -> $NEWV) and $INFLIGHT task(s) are in flight; they would restart from scratch. Staying on ${OLD:0:7}. Update after draining, or use --force."
  [ "$MODE" = check ] || echo "${NEW}" > "$DATA/update_held" 2>/dev/null
  held_notice version
  exit 0
fi
# A search that is running but is not this service's own (started by hand, or by an agent
# outside the harness) is not drained by anything here, and a new enum_q or new worker code
# under it can break it. Hold the update until it ends (PISOT_STRAY_GUARD=0 turns this off;
# --force overrides it). cluster/node/strays.py reads /proc and signals nothing. A check that
# fails lets the update go on, as every other failure here does.
if [ "$MODE" != force ] && [ "${PISOT_STRAY_GUARD:-1}" != 0 ] && [ -f "$HERE/strays.py" ]; then
  LOGARG=(); [ "$MODE" = check ] || LOGARG=(--log "$DATA/stray_guard.log")
  STRAYS=$(python3 "$HERE/strays.py" --any-search --where update ${LOGARG[@]+"${LOGARG[@]}"} </dev/null 2>/dev/null); STRAY_RC=$?
  if [ "$STRAY_RC" = 1 ]; then
    log "HOLD: a search is running on this machine that the service did not start (${STRAYS//$'\n'/; }). Staying on ${OLD:0:7}. Update after it ends, or use --force."
    held_notice stray
    exit 0
  fi
  [ "$STRAY_RC" = 0 ] || log "stray check failed (status $STRAY_RC); going on"
fi
if [ "$MODE" = check ]; then log "WOULD UPDATE ${OLD:0:7} -> ${NEW:0:7} ($INFLIGHT in flight, version $OLDV -> $NEWV)"; exit 0; fi

if ! git checkout --quiet --detach "$NEW" 2>/tmp/pisot-update.err; then
  log "HOLD: checkout refused ($(head -c 200 /tmp/pisot-update.err | tr '\n' ' ')); staying on ${OLD:0:7}"
  held_notice checkout; exit 0
fi
rm -f "$DATA/update_held" 2>/dev/null

NEED_BUILD="$REPAIR_BUILD"
[ -x "$PIPE/enum_q" ] || NEED_BUILD=1
git diff --name-only "$OLD" "$NEW" 2>/dev/null | grep -q '^muse-resume/pipeline/enum_q\.c$' && NEED_BUILD=1
if [ "$NEED_BUILD" = 1 ]; then
  log "enum_q.c changed or binary missing/incomplete; rebuilding"
  echo "$NEW" > "$PIPE/.enum_q.needs_build" 2>/dev/null || true
  [ -x "$PIPE/enum_q" ] && [ ! -f "$PIPE/enum_q.prev" ] && cp -p "$PIPE/enum_q" "$PIPE/enum_q.prev"
  if ! bash "$SRC/cluster/build_linux.sh" >/tmp/pisot-build.log 2>&1; then
    log "BUILD FAILED; rolling back to ${OLD:0:7} (see /tmp/pisot-build.log)"
    git checkout --quiet --detach "$OLD"
    [ -f "$PIPE/enum_q.prev" ] && mv -f "$PIPE/enum_q.prev" "$PIPE/enum_q"
    notify update_failed old="${OLD:0:7}" new="${NEW:0:7}" log=/tmp/pisot-build.log
    exit 0
  fi
  rm -f "$PIPE/enum_q.prev" "$PIPE/.enum_q.needs_build"
  NEW_SRC_SHA=$(git rev-parse "HEAD:muse-resume/pipeline/enum_q.c" 2>/dev/null || true)
  [ -n "$NEW_SRC_SHA" ] && echo "$NEW_SRC_SHA" > "$PIPE/.enum_q.sha" 2>/dev/null || true
fi
log "updated ${OLD:0:7} -> ${NEW:0:7}"
notify code_updated old="${OLD:0:7}" new="${NEW:0:7}" subject="$(git log -1 --format=%s "$NEW" 2>/dev/null)"
exit 0
