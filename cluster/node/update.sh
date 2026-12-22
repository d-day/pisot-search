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
notify() {  # title body [priority] [tags]; the title gets "<node>: " in front
  [ -n "${PISOT_NTFY_TOPIC:-}" ] && [ "$MODE" != check ] || return 0
  python3 "$PIPE/pisot_ntfy.py" --title "$1" --priority "${3:-default}" --tags "${4:-}" "$2" \
    </dev/null >/dev/null 2>&1 || true
}
held_notice() {  # reason: once per held commit, not at every restart
  [ "$(cat "$DATA/update_held_notified" 2>/dev/null)" = "$NEW" ] && return 0
  [ "$MODE" = check ] && return 0
  echo "$NEW" > "$DATA/update_held_notified" 2>/dev/null
  notify "update held" "${NEW:0:7} not applied:
$1
Staying on ${OLD:0:7}" default pause_button
}

cd "$SRC" 2>/dev/null || { log "no checkout at $SRC; nothing to do"; exit 0; }
if [ "${PISOT_AUTO_UPDATE:-1}" != 1 ] && [ "$MODE" != force ]; then log "disabled (PISOT_AUTO_UPDATE=0)"; exit 0; fi

if ! timeout 90 git fetch --quiet --depth=1 origin "$REF" 2>/dev/null; then
  log "cannot reach origin; staying on $(git rev-parse --short HEAD)"; exit 0
fi
OLD=$(git rev-parse HEAD); NEW=$(git rev-parse FETCH_HEAD)
if [ "$OLD" = "$NEW" ]; then log "up to date at ${OLD:0:7}"; exit 0; fi

# The worker rewrites a few tracked files while it runs (a progress report). They are
# regenerated output, not edits worth protecting, and they must not block updates.
for f in muse-resume/pipeline/progress_pipeline.txt; do
  git ls-files --error-unmatch "$f" >/dev/null 2>&1 && git checkout --quiet -- "$f" 2>/dev/null
done
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  log "HOLD: tracked files were modified on this node; not touching them"
  held_notice "tracked files changed here"; exit 0
fi

version_of() { git show "$1:muse-resume/pipeline/q_search.py" 2>/dev/null |
                 sed -n 's/^ENUM_Q_VERSION *= *\([0-9][0-9]*\).*/\1/p' | head -1; }
OLDV=$(version_of "$OLD"); NEWV=$(version_of "$NEW")
INFLIGHT=$(find -L "$CKPT" -maxdepth 1 -name 'split_*.json' 2>/dev/null | wc -l)

if [ "$INFLIGHT" -gt 0 ] && [ "$OLDV" != "$NEWV" ] && [ "$MODE" != force ]; then
  log "HOLD: ${NEW:0:7} changes ENUM_Q_VERSION ($OLDV -> $NEWV) and $INFLIGHT task(s) are in flight; they would restart from scratch. Staying on ${OLD:0:7}. Update after draining, or use --force."
  [ "$MODE" = check ] || echo "${NEW}" > "$DATA/update_held" 2>/dev/null
  held_notice "$INFLIGHT task(s) in flight
and ENUM_Q_VERSION changes
Drain, then restart"
  exit 0
fi
if [ "$MODE" = check ]; then log "WOULD UPDATE ${OLD:0:7} -> ${NEW:0:7} ($INFLIGHT in flight, version $OLDV -> $NEWV)"; exit 0; fi

if ! git checkout --quiet --detach "$NEW" 2>/tmp/pisot-update.err; then
  log "HOLD: checkout refused ($(head -c 200 /tmp/pisot-update.err | tr '\n' ' ')); staying on ${OLD:0:7}"
  held_notice "git checkout refused"; exit 0
fi
rm -f "$DATA/update_held" 2>/dev/null

NEED_BUILD=0
[ -x "$PIPE/enum_q" ] || NEED_BUILD=1
git diff --name-only "$OLD" "$NEW" 2>/dev/null | grep -q '^muse-resume/pipeline/enum_q\.c$' && NEED_BUILD=1
if [ "$NEED_BUILD" = 1 ]; then
  log "enum_q.c changed or binary missing; rebuilding"
  [ -x "$PIPE/enum_q" ] && cp -p "$PIPE/enum_q" "$PIPE/enum_q.prev"
  if ! bash "$SRC/cluster/build_linux.sh" >/tmp/pisot-build.log 2>&1; then
    log "BUILD FAILED; rolling back to ${OLD:0:7} (see /tmp/pisot-build.log)"
    git checkout --quiet --detach "$OLD"
    [ -f "$PIPE/enum_q.prev" ] && mv -f "$PIPE/enum_q.prev" "$PIPE/enum_q"
    notify "update failed" "Build of ${NEW:0:7} failed
Rolled back to ${OLD:0:7}
Log: /tmp/pisot-build.log" high warning
    exit 0
  fi
  rm -f "$PIPE/enum_q.prev"
fi
log "updated ${OLD:0:7} -> ${NEW:0:7}"
notify "code updated" "${OLD:0:7} -> ${NEW:0:7}
$(git log -1 --format=%s "$NEW" 2>/dev/null | cut -c1-80)" low arrows_counterclockwise
exit 0
