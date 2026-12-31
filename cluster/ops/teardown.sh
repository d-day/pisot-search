#!/usr/bin/env bash
# Delete a node and everything billed with it, after saving its data.
#   teardown.sh <cluster> [--no-archive] [--skip-grace] [--yes] [--dry-run]
# Saves /var/lib/pisot/data (results, cost state, checkpoints, logs) to
#   $ARCHIVE_DIR (default ~/pisot-archives) as <cluster>-<UTC time>.tgz with a sha256,
#   verifies the copy, and only then deletes. A stopped node is started briefly to read it.
# An Oracle preemptible node that is off cannot be started to read it: stop.sh it (keeps the disk), then start.sh.
# AWS: also cancels the persistent Spot request so it cannot relaunch.
# local: removes the service and ~/.pisot (your own repo checkout is not touched).
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

archive_node() {
  local dir="${ARCHIVE_DIR:-$HOME/pisot-archives}" stamp name sum remote_sum
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"; name="$CLUSTER-$stamp.tgz"
  mkdir -p "$dir"
  say "$CLUSTER: archiving to $dir/$name"
  [ "$DRY_RUN" = 1 ] && return 0
  node_ssh "$SYSTEMCTL stop pisot-node; $SUDO tar -C $NODE_HOME -czf /tmp/$name data && $SUDO chown \$(id -u):\$(id -g) /tmp/$name && sha256sum /tmp/$name" \
    > "$dir/$name.sha256.remote" || return 1
  remote_sum="$(awk '{print $1}' "$dir/$name.sha256.remote")"
  node_scp_from "/tmp/$name" "$dir/$name" || return 1
  sum="$(sha256sum "$dir/$name" | awk '{print $1}')"
  [ -n "$remote_sum" ] && [ "$sum" = "$remote_sum" ] || { warn "checksum mismatch after copy"; return 1; }
  echo "$sum  $name" > "$dir/$name.sha256"; rm -f "$dir/$name.sha256.remote"
  node_ssh "rm -f /tmp/$name" >/dev/null 2>&1 || true
  say "$CLUSTER: archive verified ($(du -h "$dir/$name" | cut -f1), sha256 $sum)"
}

do_teardown() {
  local st; st="$(node_state)"
  [ "$st" = none ] || [ "$st" = terminated ] && { say "$CLUSTER: no node"; ! oci_preemptible || oci_say_kept; return 0; }
  say "Teardown of $CLUSTER (state: $st): this DELETES the machine and its disk."
  [ "$NO_ARCHIVE" = 1 ] && say "  --no-archive: its data will NOT be saved."
  confirm_typed "" || die "aborted"
  [ "$st" = running ] && grace_guard "delete it"   # a node in its grace period is not deleted before its data is collected
  if [ "$NO_ARCHIVE" != 1 ]; then
    if [ "$st" = stopped ]; then
      oci_preemptible && die "$CLUSTER: its guest is off and a preemptible machine cannot be started; nothing deleted. Use stop.sh $CLUSTER, then start.sh $CLUSTER (a new machine on the same disk), or --no-archive"
      say "$CLUSTER: starting briefly to read its data"; node_start || die "$CLUSTER: not started; nothing deleted"
      wait_state running 300 || die "$CLUSTER: did not start"
    fi
    wait_ssh || die "$CLUSTER: cannot reach it to archive; nothing deleted (use --no-archive to delete anyway)"
    drain_node patient
    archive_node || die "$CLUSTER: archive failed; nothing deleted"
  fi
  say "$CLUSTER: deleting"
  node_terminate
  unpark_node
  [ "$NO_WAIT" = 1 ] && return 0
  [ "$DRY_RUN" = 1 ] || while node_exists; do sleep "$POLL"; [ "$(node_state)" = terminated ] && break; done
  say "$CLUSTER: gone"
}

parse_args "$@"
[ "${#NAMES[@]}" -eq 1 ] || die "teardown takes one cluster at a time"
dispatch do_teardown
