#!/usr/bin/env bash
# Start a stopped node and wait until it is working again.
#   start.sh <cluster...|all> [--no-wait] [--dry-run] [--yes] [--expect-commit=SHA|main]
# On every start the node runs its safe updater first (it holds back an update that
# would invalidate in-flight checkpoints), then resumes from its checkpoints.
# An Oracle preemptible node that is gone is made again from its kept disk (deploy.sh --from-disk).
# A flex node (NODE_SHAPE=flex) with no machine is never started here: node.sh acquire makes it on a fresh disk.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,/^set -/p' "${BASH_SOURCE[0]}" | sed '$d' | sed 's/^# \{0,1\}//'; }

# --expect-commit=SHA|main (or START_EXPECT_COMMIT): the started node must run that commit (a prefix of the sha, or
# `main` for the head of origin/main). A node on other code has every piece it finishes refused ("identity differs
# from roots.json in code_id"), so it costs money and does nothing. A mismatch warns loudly and exits 3; the node is
# left on, because stopping it is for the person to decide. A commit that cannot be read is UNCHECKED, not a pass.
check_expected_commit() {
  [ -n "${EXPECT_COMMIT:-}" ] || return 0
  local want="$EXPECT_COMMIT" got="${NODE_UP_COMMIT:-}"
  if [ "$want" = main ]; then
    want="$(git -C "$(dirname "${BASH_SOURCE[0]}")" ls-remote origin refs/heads/main 2>/dev/null | cut -c1-12)"
    [ -n "$want" ] || { warn "$CLUSTER: UNCHECKED: could not read the head of origin/main to compare with the node's commit"; return 0; }
  fi
  [ -n "$got" ] && [ "$got" != unknown ] || { warn "$CLUSTER: UNCHECKED: the node did not report its commit, so it was not compared with $want"; return 0; }
  case "$got" in "$want"*) say "$CLUSTER: code matches ($got)"; return 0 ;; esac
  case "$want" in "$got"*) say "$CLUSTER: code matches ($got)"; return 0 ;; esac
  warn "$CLUSTER: CODE MISMATCH: the node runs commit $got, expected $want. A run that shares pieces will refuse its work. Update it (cluster/ops/update.sh $CLUSTER) or leave it out of the run"
  return 3
}

finish_unpark() { [ -z "${UNPARK_PID:-}" ] || { wait "$UNPARK_PID" 2>/dev/null; UNPARK_PID=""; }; }

do_start() {
  local st t0=""; st="$(node_state)"
  if oci_preemptible; then
    case "$st" in
      none|terminated)
        [ "${NODE_SHAPE:-fixed}" != flex ] || die "$CLUSTER: a flex node with no machine is not started from a kept disk (that breaks its fresh-disk rule); make one with: node.sh acquire $CLUSTER --yes"
        local kept; kept="$(oci_kept_disks)" || die "$CLUSTER: could not list its kept disks; not starting"
        [ -n "$kept" ] || die "$CLUSTER: no node and no kept disk (deploy it first: deploy.sh $CLUSTER)"
        say "$CLUSTER: its machine is gone; making a new one from its kept disk"
        bash "$OPS_DIR/deploy.sh" "$CLUSTER" --from-disk $([ "$YES" = 1 ] && echo --yes) \
          $([ "$NO_WAIT" = 1 ] && echo --no-wait) $([ "$DRY_RUN" = 1 ] && echo --dry-run) || exit $?
        unpark_node; return 0 ;;
      stopped) die "$CLUSTER: its guest is off and a preemptible machine cannot be started again. Run stop.sh $CLUSTER (deletes the machine, keeps the disk), then start.sh $CLUSTER" ;;
    esac
  fi
  # Wanted on again: remove the parked marker (else the watchdog may restart it after a preemption).
  # It runs beside the cloud start, not before it, and is always waited for (finish_unpark) before
  # this script reports anything. unpark_node never fails (see lib.sh), so there is no error to lose.
  # The START_PUSH=1 curl stream never outlives this script either.
  # An Oracle guest that powered itself off is still RUNNING to Oracle, so node_start must STOP it before it
  # can START it. Its proof is the parked marker, which unpark_node removes, so ask first (lib.sh guest_parked_off).
  # A node with a snapshot-inspection volume attached is not started or unparked (lib.sh snapshot_volume_guard).
  case "$st" in stopped|stopping) snapshot_volume_guard || exit $? ;; esac
  GUEST_OFF=0; [ "$st" = stopped ] && [ "$PROVIDER" = oci ] && guest_parked_off && GUEST_OFF=1
  # No marker, but Oracle says running while the node has been silent and SSH is dead (lib.sh guest_silent_off):
  # the guest is off or hung, and START does nothing to a RUNNING instance, so STOP it first like the case above.
  if [ "$st" = running ] && [ "$PROVIDER" = oci ] && guest_silent_off; then
    say "$CLUSTER: Oracle lists it running, but it has not reported for $((SILENT_AGE_SEC / 60)) min and SSH does not answer; stopping, then starting it"
    st=stopped; GUEST_OFF=1
  fi
  UNPARK_PID=""; trap 'push_listen_stop; finish_unpark' EXIT
  [ "$st" = none ] || { unpark_node & UNPARK_PID=$!; }
  case "$st" in
    none)    die "$CLUSTER: no node found (deploy it first: deploy.sh $CLUSTER)" ;;
    running) finish_unpark; say "$CLUSTER: already running"; return 0 ;;
    pending) say "$CLUSTER: already starting" ;;
    stopping) say "$CLUSTER: still stopping; waiting"; wait_state stopped 300 || die "$CLUSTER: did not reach stopped"; t0="$(date -u +%s)"; push_listen_start "$t0"; node_start || exit $? ;;
    stopped) say "$CLUSTER: starting"; t0="$(date -u +%s)"; push_listen_start "$t0"; node_start || exit $? ;;
    *) die "$CLUSTER: unexpected state '$st'" ;;
  esac
  finish_unpark
  [ "$NO_WAIT" = 1 ] && { push_listen_stop; return 0; }
  # START_WAIT=node: trust the node's own "up" signal for this boot instead of SSH. Only when
  # this script issued the start (t0 set); a node found already starting may carry an older signal.
  # START_PUSH=1 adds the node's ntfy push (a curl stream opened before the start) to that wait.
  if [ "$START_WAIT" = node ]; then
    if [ -z "$t0" ]; then say "$CLUSTER: START_WAIT=node needs a start issued here; checking over SSH"
    elif { if [ -n "$PUSH_PID" ]; then wait_node_push "$t0"; else NODE_UP_VIA=""; wait_node_signal "$t0"; fi; }; then
      push_listen_stop
      say "$CLUSTER: working (node signal${NODE_UP_VIA:+ via $NODE_UP_VIA}: commit ${NODE_UP_COMMIT:-unknown}, boot ${NODE_UP_BOOT:0:8})"
      check_expected_commit; return $?
    else push_listen_stop; warn "$CLUSTER: no fresh up signal from the node within ${START_NODE_WAIT}s (or no PISOT_STATUS_S3_URI); checking over SSH"
    fi
  fi
  wait_state running 300 || die "$CLUSTER: did not reach running"
  wait_ssh || die "$CLUSTER: running but SSH did not come up in ${SSH_WAIT}s"
  wait_service 900 || die "$CLUSTER: service pisot-node is not active (check: journalctl -u pisot-node)"
  say "$CLUSTER: working. $(show_update_line)"
}

parse_args "$@"; dispatch do_start
