#!/usr/bin/env bash
# The boot disks an Oracle node left behind when its machine was deleted or reclaimed (docs/ORACLE.md).
#   oci_disks.sh <cluster> [--delete] [--yes] [--dry-run]
# Lists them (size, age); a disk that a machine still uses is never listed. --delete removes them all,
# with any data on them, after you type the cluster's name.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,5p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

do_disks() {
  local rows id ad gb made n
  [ "$PROVIDER" = oci ] || die "$CLUSTER is not an Oracle node"
  rows="$(oci_kept_disks)" || die "$CLUSTER: could not list its disks; nothing done"
  n="$(grep -c . <<<"$rows")"
  say "$CLUSTER: $n kept disk(s)"
  [ "$n" -gt 0 ] || return 0
  while read -r id ad gb made; do say "  $gb GB, made $made, in $ad"; done <<<"$rows"
  [ "${DELETE:-0}" = 1 ] || return 0
  confirm_typed "This DELETES them and the data on them." || die "aborted"
  while read -r id ad gb made; do
    run oci_cli bv boot-volume delete --boot-volume-id "$id" --force </dev/null || die "$CLUSTER: a delete failed"
  done <<<"$rows"
  say "$CLUSTER: deleted $n disk(s)"
}

parse_args "$@"
[ "${#NAMES[@]}" -eq 1 ] || die "oci_disks takes one cluster at a time"
dispatch do_disks
