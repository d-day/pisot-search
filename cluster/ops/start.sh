#!/usr/bin/env bash
# Start a stopped node and wait until it is working again.
#   start.sh <cluster...|all> [--no-wait] [--dry-run] [--yes]
# On every start the node runs its safe updater first (it holds back an update that
# would invalidate in-flight checkpoints), then resumes from its checkpoints.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,6p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

do_start() {
  local st; st="$(node_state)"
  [ "$st" = none ] || unpark_node   # wanted on again: the watchdog may restart it after a preemption
  case "$st" in
    none)    die "$CLUSTER: no node found (deploy it first: deploy.sh $CLUSTER)" ;;
    running) say "$CLUSTER: already running"; return 0 ;;
    pending) say "$CLUSTER: already starting" ;;
    stopping) say "$CLUSTER: still stopping; waiting"; wait_state stopped 300 || die "$CLUSTER: did not reach stopped"; node_start ;;
    stopped) say "$CLUSTER: starting"; node_start ;;
    *) die "$CLUSTER: unexpected state '$st'" ;;
  esac
  [ "$NO_WAIT" = 1 ] && return 0
  wait_state running 300 || die "$CLUSTER: did not reach running"
  wait_ssh || die "$CLUSTER: running but SSH did not come up in ${SSH_WAIT}s"
  wait_service 900 || die "$CLUSTER: service pisot-node is not active (check: journalctl -u pisot-node)"
  say "$CLUSTER: working. $(show_update_line)"
}

parse_args "$@"; dispatch do_start
