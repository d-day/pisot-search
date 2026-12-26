#!/usr/bin/env bash
# Update a node to the latest PISOT_REF, without losing work.
#   update.sh <cluster...|all> [--check] [--force] [--dry-run] [--yes]
# Running node: patient drain, then restart the service. Its start-up step runs the
#   safe updater, which holds an update back if tasks are in flight and the checkpoint
#   format (ENUM_Q_VERSION) changed. --force applies it anyway (in-flight tasks restart).
# Stopped node: nothing to do now; it updates itself the next time it starts.
# --check: only report what an update would do (changes nothing).
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

do_update() {
  local st; st="$(node_state)"
  case "$st" in
    none) die "$CLUSTER: no node found" ;;
    stopped) say "$CLUSTER: stopped; it will update itself the next time it starts"; return 0 ;;
    running) ;;
    *) die "$CLUSTER: state is '$st'; try again when it is running or stopped" ;;
  esac
  if [ "$CHECK" = 1 ]; then
    node_ssh "$NODE_ENV_LOAD$RUN_AS bash $NODE_SRC/cluster/node/update.sh --check"; return
  fi
  if [ "$FORCE" = 1 ]; then
    confirm "$CLUSTER: --force restarts in-flight tasks if the checkpoint format changed. Continue?" || die "aborted"
    say "$CLUSTER: draining, then forcing the update"
    drain_node patient
    node_ssh "$NODE_ENV_LOAD$RUN_AS bash $NODE_SRC/cluster/node/update.sh --force; $SYSTEMCTL start pisot-node" || die "$CLUSTER: forced update failed"
  else
    say "$CLUSTER: draining, then restarting (start-up runs the safe updater)"
    drain_node patient
    node_ssh "$SYSTEMCTL start pisot-node" || die "$CLUSTER: restart failed"
  fi
  notify node_action action=restart by="$(ops_by)" detail="update to the latest code"
  wait_service 900 || die "$CLUSTER: service pisot-node is not active (check: journalctl -u pisot-node)"
  say "$CLUSTER: working. $(show_update_line)"
}

parse_args "$@"; dispatch do_update
