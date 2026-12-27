#!/usr/bin/env bash
# Install, check or remove the snapshot-mount helper on THIS node. Run as root (through sudo).
#   install_snapshot_mount.sh            install the helper and its sudoers rule
#   install_snapshot_mount.sh --check    say whether both are in place; change nothing
#   install_snapshot_mount.sh --remove   take both away again
#
# Off by default: bootstrap.sh does not call this. `cluster/ops/snapshot_mount_setup.sh` sends this script
# and the helper from the laptop's checkout into a root-owned temporary folder on the node and runs it
# there (docs/SNAPSHOT_INSPECT.md). It is never run from /opt/pisot/src: that tree belongs to the pisot
# user, and a file that user can edit must never run as root. What it installs:
#   /usr/local/sbin/pisot-snapshot-mount        a COPY of snapshot_mount.py (SRC), owned by root.
#   /etc/sudoers.d/pisot-snapshot-mount         lets `pisot` run that helper with `mount` or `umount`, no more.
# The first of the node's own sudo rules (bootstrap.sh) is left alone: poweroff stays the only other one.
#
# SRC is the helper to install (the ops script sets it to the copy it sent). SBIN_DIR, SUDOERS_DIR, OWNER,
# VISUDO, UNMOUNT and MOUNTED can be set for a test; a real run uses the defaults.
set -eu
MODE=install
case "${1:-}" in --check) MODE=check ;; --remove) MODE=remove ;; "") ;; *) echo "usage: $0 [--check|--remove]" >&2; exit 2 ;; esac

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="${SRC:-$HERE/snapshot_mount.py}"
SBIN_DIR="${SBIN_DIR:-/usr/local/sbin}"
SUDOERS_DIR="${SUDOERS_DIR:-/etc/sudoers.d}"
OWNER="${OWNER:-root:root}"
VISUDO="${VISUDO:-visudo}"
HELPER="$SBIN_DIR/pisot-snapshot-mount"
UNMOUNT="${UNMOUNT:-$HELPER umount}"
RULE="$SUDOERS_DIR/pisot-snapshot-mount"
LINE="pisot ALL=(root) NOPASSWD: $HELPER mount, $HELPER umount"

if [ "$MODE" = check ]; then
  ok=1
  [ -x "$HELPER" ] && cmp -s "$SRC" "$HELPER" && echo "helper: installed, same as the repository" \
    || { echo "helper: missing or different from the repository"; ok=0; }
  [ -f "$RULE" ] && [ "$(cat "$RULE")" = "$LINE" ] && echo "sudoers: in place" \
    || { echo "sudoers: missing or different"; ok=0; }
  [ "$ok" = 1 ]; exit $?
fi

if [ "$MODE" = remove ]; then
  # Never strand a mounted disk: the helper is the only thing that can unmount it for the pisot user.
  if [ -e "$HELPER" ]; then
    $UNMOUNT || { echo "could not unmount the snapshot disk; nothing was removed" >&2; exit 1; }
  elif ${MOUNTED:-mountpoint -q /mnt/pisot-snapshot} 2>/dev/null; then
    echo "a disk is mounted on /mnt/pisot-snapshot and the helper is gone; run 'umount /mnt/pisot-snapshot' as root first" >&2; exit 1
  fi
  rm -f "$RULE" "$HELPER"
  echo "removed the sudoers rule and the helper"
  exit 0
fi

[ -f "$SRC" ] || { echo "no helper source at $SRC" >&2; exit 1; }
mkdir -p "$SBIN_DIR" "$SUDOERS_DIR"
install -m 0755 -o "${OWNER%%:*}" -g "${OWNER##*:}" "$SRC" "$HELPER"
tmp="$(mktemp "$SUDOERS_DIR/.pisot-snapshot-mount.XXXXXX")"
printf '%s\n' "$LINE" > "$tmp"
chmod 440 "$tmp"
"$VISUDO" -cf "$tmp" >/dev/null || { rm -f "$tmp"; echo "bad sudoers line; nothing installed" >&2; rm -f "$HELPER"; exit 1; }
mv "$tmp" "$RULE"
echo "installed $HELPER and $RULE"
