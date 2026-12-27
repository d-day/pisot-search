#!/usr/bin/env bash
# Allow, check or stop allowing a node to mount one snapshot volume read-only (docs/SNAPSHOT_INSPECT.md).
#   snapshot_mount_setup.sh <cluster...> [--check] [--remove] [--yes] [--dry-run]
# Default: install the root-owned helper /usr/local/sbin/pisot-snapshot-mount and a sudoers rule that lets
#   the node's `pisot` user run it with `mount` or `umount` and nothing else.
# --check:  say whether both are in place and match THIS checkout (changes nothing).
# --remove: unmount the snapshot disk if one is mounted, then take both away. Do this when the inspection is over.
# The node must be running. Nothing is installed by bootstrap.sh: this is off until you run it.
# The installer and the helper are sent from this checkout into a root-owned temporary folder on the node and
# run from there. They are never run from /opt/pisot/src, which the node's pisot user owns and can edit.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

REMOVE=0; ARGS=()
for a in "$@"; do case "$a" in --remove) REMOVE=1 ;; *) ARGS+=("$a") ;; esac; done

do_setup() {
  [ "$REMOVE" = 1 ] && [ "$CHECK" = 1 ] && die "use --check or --remove, not both"
  [ "$PROVIDER" = local ] && die "$CLUSTER: a local node has no root to give; this is for cloud nodes"
  local helper="$OPS_DIR/../node/snapshot_mount.py" inst="$OPS_DIR/../node/install_snapshot_mount.sh" flag=""
  [ -f "$helper" ] && [ -f "$inst" ] || die "this checkout has no cluster/node/snapshot_mount.py and install_snapshot_mount.sh"
  [ "$CHECK" = 1 ] && flag=--check
  [ "$REMOVE" = 1 ] && flag=--remove
  local sum; sum="$(cat "$helper" "$inst" | sha256sum | cut -c1-12)"
  local st; st="$(node_state)"
  [ "$st" = running ] || die "$CLUSTER: state is '$st'; it must be running (the change is on the node's own disk)"
  if [ "$DRY_RUN" = 1 ]; then echo "[dry-run] $CLUSTER: send helper and installer (checkout files, sha256 $sum), run as root: install_snapshot_mount.sh $flag"; return 0; fi
  if [ "$CHECK" != 1 ] && [ "$REMOVE" != 1 ]; then
    confirm "$CLUSTER: let its pisot user mount one spare disk read-only (a root-owned helper plus a sudoers rule)?" || die "aborted"
  fi
  local b_helper b_inst; b_helper="$(base64 -w0 "$helper")"; b_inst="$(base64 -w0 "$inst")"
  say "$CLUSTER: sending the helper and installer from this checkout (sha256 $sum)"
  node_ssh 'sudo bash -s' <<EOF
set -eu
d="\$(mktemp -d)"; trap 'rm -rf "\$d"' EXIT
echo '$b_helper' | base64 -d > "\$d/snapshot_mount.py"
echo '$b_inst' | base64 -d > "\$d/install_snapshot_mount.sh"
SRC="\$d/snapshot_mount.py" bash "\$d/install_snapshot_mount.sh" $flag
EOF
}

parse_args ${ARGS[@]+"${ARGS[@]}"}; dispatch do_setup
