#!/usr/bin/env bash
# Allow, check or stop allowing a node to mount one snapshot volume read-only (docs/SNAPSHOT_INSPECT.md).
#   snapshot_mount_setup.sh <cluster...> [--check] [--remove] [--yes] [--dry-run]
# Default: install the root-owned helper /usr/local/sbin/pisot-snapshot-mount and a sudoers rule that lets
#   the node's `pisot` user run it with `mount` or `umount` and nothing else.
# --check:  say whether both are in place (changes nothing).
# --remove: take both away again. Do this when the inspection is over.
# The node must be running. Nothing is installed by bootstrap.sh: this is off until you run it.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

REMOVE=0; ARGS=()
for a in "$@"; do case "$a" in --remove) REMOVE=1 ;; *) ARGS+=("$a") ;; esac; done

do_setup() {
  [ "$REMOVE" = 1 ] && [ "$CHECK" = 1 ] && die "use --check or --remove, not both"
  [ "$PROVIDER" = local ] && die "$CLUSTER: a local node has no root to give; this is for cloud nodes"
  local st; st="$(node_state)"
  [ "$st" = running ] || die "$CLUSTER: state is '$st'; it must be running (the change is on the node's own disk)"
  local script="$NODE_SRC/cluster/node/install_snapshot_mount.sh" flag=""
  [ "$CHECK" = 1 ] && flag=--check
  [ "$REMOVE" = 1 ] && flag=--remove
  if [ "$DRY_RUN" = 1 ]; then echo "[dry-run] $CLUSTER: sudo bash $script $flag"; return 0; fi
  if [ "$CHECK" != 1 ] && [ "$REMOVE" != 1 ]; then
    confirm "$CLUSTER: let its pisot user mount one spare disk read-only (a root-owned helper plus a sudoers rule)?" || die "aborted"
  fi
  node_ssh "sudo bash $script $flag"
}

parse_args ${ARGS[@]+"${ARGS[@]}"}; dispatch do_setup
