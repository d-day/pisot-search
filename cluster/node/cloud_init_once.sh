#!/usr/bin/env bash
# Skip cloud-init on every boot after a node's first one.
#
#   cloud_init_once.sh            write /etc/cloud/cloud-init.disabled (needs root)
#   cloud_init_once.sh --undo     remove it again: cloud-init runs on the next boot
#   cloud_init_once.sh --status   say whether the marker is there
#
# cloud-init has done its job by the end of a node's first boot (SSH keys, host name, network
# file, our setup script). On later boots it only costs about 2.5 s of the boot (inferred from
# `systemd-analyze blame` on a live AWS node: cloud-init-local, cloud-init, cloud-config, cloud-final).
# /etc/cloud/cloud-init.disabled is the standard Ubuntu marker that makes it skip them.
#
# Only on AWS (the machine says "Amazon EC2" in its firmware data). Nothing is written elsewhere:
#   * AWS Ubuntu keeps the SSH keys (authorized_keys) and the network file (/etc/netplan) on disk.
#   * Google and Oracle machines are left alone, because we have not checked what they still
#     need cloud-init for on later boots (SSH keys, network, secondary NICs).
# PISOT_CLOUD_INIT_ONCE=0 (in the environment or /etc/pisot/node.env) turns this off. Default is on.
# Testing: PISOT_CLOUD_DIR, PISOT_DMI_DIR and PISOT_NODE_ENV_FILE point at stand-ins for /etc/cloud,
# /sys/class/dmi/id and /etc/pisot/node.env.
set -u
CLOUD_DIR="${PISOT_CLOUD_DIR:-/etc/cloud}"
DMI_DIR="${PISOT_DMI_DIR:-/sys/class/dmi/id}"
NODE_ENV="${PISOT_NODE_ENV_FILE:-/etc/pisot/node.env}"
MARKER="$CLOUD_DIR/cloud-init.disabled"
log() { echo "[cloud-init-once] $*"; }

case "${1:-}" in
  --undo)
    if [ ! -e "$MARKER" ]; then exit 0; fi
    if rm -f "$MARKER"; then
      log "removed $MARKER: cloud-init runs on the next boot"; exit 0
    fi
    log "could not remove $MARKER (not root?)"; exit 1 ;;
  --status) [ -e "$MARKER" ] && log "disabled (marker present)" || log "enabled (no marker)"; exit 0 ;;
  "") ;;
  *) echo "usage: $0 [--undo|--status]" >&2; exit 2 ;;
esac

want="${PISOT_CLOUD_INIT_ONCE:-}"
if [ -z "$want" ] && [ -r "$NODE_ENV" ]; then
  want=$(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?PISOT_CLOUD_INIT_ONCE=//p' "$NODE_ENV" | tail -1 | sed -E 's/[[:space:]]+#.*$//; s/^[[:space:]"'"'"']+|[[:space:]"'"'"']+$//g')
fi
if [ "${want:-1}" = 0 ]; then log "off (PISOT_CLOUD_INIT_ONCE=0); not touching cloud-init"; exit 0; fi

is_aws() {
  local f
  for f in sys_vendor board_vendor chassis_asset_tag; do
    [ "$(cat "$DMI_DIR/$f" 2>/dev/null)" = "Amazon EC2" ] && return 0
  done
  return 1
}
if ! is_aws; then log "not an AWS machine; leaving cloud-init as it is"; exit 0; fi
if [ -e "$MARKER" ]; then log "already disabled"; exit 0; fi
if [ ! -d "$CLOUD_DIR" ]; then log "no $CLOUD_DIR: cloud-init is not installed; nothing to do"; exit 0; fi
if touch "$MARKER" 2>/dev/null; then
  log "wrote $MARKER: later boots skip cloud-init (undo: sudo rm $MARKER, or run this with --undo)"
else
  log "could not write $MARKER (not root?); cloud-init stays on"
fi
exit 0
