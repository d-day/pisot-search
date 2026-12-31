#!/usr/bin/env bash
# Release a held node so it starts picking up work (only needed for non-job nodes or legacy held nodes).
#   release.sh <cluster...|all> [--dry-run] [--yes]
# Sets PISOT_HOLD=0 in the node's settings and restarts its service. A worker that
# is already running (a node that was not held) is drained first, so its
# checkpoints are saved before the restart. A node that is already released is a no-op.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,6p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

do_release() {
  local st envf held
  [ -n "${PISOT_JOBS:-}" ] && echo "note: $CLUSTER uses PISOT_JOBS; new job nodes start with PISOT_HOLD=0 and no longer need release.sh" >&2
  st="$(node_state)"
  case "$st" in
    running) ;;
    stopped) die "$CLUSTER: stopped; start it first with start.sh" ;;
    none|terminated) die "$CLUSTER: no node" ;;
    *) die "$CLUSTER: unexpected state '$st'" ;;
  esac
  if [ "$PROVIDER" = local ]; then envf='$HOME/.pisot/node.env'; else envf=/etc/pisot/node.env; fi
  held="$(node_ssh "$SUDO grep -c '^PISOT_HOLD=1' $envf" 2>/dev/null || true)"
  if [ "${held:-0}" != 1 ]; then say "$CLUSTER: already released"; return 0; fi
  confirm "Release $CLUSTER so it starts working?" || die "aborted"
  if [ "$DRY_RUN" = 1 ]; then
    echo "[dry-run] set PISOT_HOLD=0 in $envf, drain any running worker, restart the service"
    return 0
  fi
  say "$CLUSTER: releasing"
  if node_ssh "pgrep -f '[w]orker.py' >/dev/null"; then
    say "$CLUSTER: a worker is already running; draining first"
    drain_node patient
  fi
  node_ssh "$SUDO sed -i 's/^PISOT_HOLD=1/PISOT_HOLD=0/' $envf" || die "$CLUSTER: could not update $envf"
  node_ssh "$SYSTEMCTL restart pisot-node" || die "$CLUSTER: restart failed"
  notify node_action action=restart by="$(ops_by)" detail="the hold was lifted, so it takes work"
  wait_service 300 || die "$CLUSTER: service did not come up after release"
  say "$CLUSTER: released; work starts from its checkpoints"
}

parse_args "$@"; dispatch do_release
