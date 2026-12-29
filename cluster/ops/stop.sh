#!/usr/bin/env bash
# Stop a node cleanly: drain in-flight work, then power it off (billing stops).
#   stop.sh <cluster...|all> [--now] [--no-wait] [--skip-grace] [--dry-run] [--yes]
# Default: ask the worker for a patient drain (up to DRAIN_WAIT, 210s) so running
#   subtasks finish and their progress is checkpointed; fall back to a normal stop.
# --now: short drain only (30s), like a cloud preemption.
# A node in its grace period (it ran out of work and waits PISOT_IDLE_GRACE_SEC seconds so its data
#   can be collected) is not stopped, unless --skip-grace. A node that cannot be reached is stopped.
# If the node cannot be reached over SSH, the cloud stop (ACPI shutdown) still lets
# systemd stop the service gracefully. The node is then parked: the orchestrator's
# watchdog leaves it off until start.sh.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

do_stop() {
  local st; st="$(node_state)"
  case "$st" in
    none|terminated) say "$CLUSTER: no node"; return 0 ;;
    stopped)
      if [ "$PROVIDER" = oci ] && oci_running_but_guest_off; then
        say "$CLUSTER: its guest is powered off but Oracle still lists it as running, and bills it; stopping it"
        node_stop_cloud; park_node "stopped by stop.sh"
      else
        say "$CLUSTER: already stopped"; park_node "stopped by stop.sh"; return 0
      fi ;;
    stopping) say "$CLUSTER: already stopping" ;;
    running|pending)
      if [ "$st" = running ] && node_ssh true >/dev/null 2>&1; then
        grace_guard "power it off"
        say "$CLUSTER: draining ($([ "$NOW" = 1 ] && echo short || echo patient))"
        drain_node "$([ "$NOW" = 1 ] && echo short || echo patient)"
      else
        warn "$CLUSTER: cannot reach the node over SSH; using the cloud stop (graceful via ACPI)"
      fi
      say "$CLUSTER: powering off"
      node_stop_cloud
      park_node "stopped by stop.sh" ;;
    *) die "$CLUSTER: unexpected state '$st'" ;;
  esac
  [ "$NO_WAIT" = 1 ] && return 0
  wait_state stopped 300 || die "$CLUSTER: did not reach stopped"
  say "$CLUSTER: stopped"
}

parse_args "$@"; dispatch do_stop
