#!/usr/bin/env bash
# One-time (idempotent) node setup. Run as root on a fresh Ubuntu/Debian machine,
# normally from the user-data/startup script that cluster/ops/deploy.sh generates,
# after /etc/pisot/node.env has been written and the repo cloned to /opt/pisot/src.
set -eu
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
SRC=/opt/pisot/src; DATA=/var/lib/pisot/data
[ -d "$SRC/.git" ] || { echo "expected a checkout at $SRC" >&2; exit 1; }
[ -r /etc/pisot/node.env ] || { echo "missing /etc/pisot/node.env" >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive

if [ ! -f /var/lib/pisot/.packages ]; then
  # Ubuntu's own first-boot apt run can hold the lock on the package lists, and `apt-get update` does not wait
  # for it (seen on an Oracle node, 2026-12-31): try again for up to 5 minutes.
  for i in $(seq 60); do apt-get update -qq && break; [ "$i" -lt 60 ] || exit 1; sleep 5; done
  apt-get -o DPkg::Lock::Timeout=300 install -y -qq gcc m4 make git python3 python3-pip python3-mpmath python3-sympy curl ca-certificates >/dev/null
  command -v aws >/dev/null 2>&1 || pip3 install --break-system-packages -q awscli
  mkdir -p /var/lib/pisot && touch /var/lib/pisot/.packages
fi

id pisot >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/pisot --shell /usr/sbin/nologin pisot
mkdir -p "$DATA"
chown -R pisot:pisot "$SRC" /var/lib/pisot
chmod 640 /etc/pisot/node.env; chgrp pisot /etc/pisot/node.env

# The worker may only power the machine off (budget guard, job finished); nothing else.
printf 'pisot ALL=(root) NOPASSWD: /usr/sbin/poweroff, /sbin/poweroff, /usr/bin/systemctl poweroff\n' > /etc/sudoers.d/pisot-node
chmod 440 /etc/sudoers.d/pisot-node
visudo -cf /etc/sudoers.d/pisot-node >/dev/null || { rm -f /etc/sudoers.d/pisot-node; echo "bad sudoers" >&2; exit 1; }

# Automatic security updates must not restart pisot-node in the middle of a job.
install -D -m 644 "$SRC/cluster/node/needrestart-pisot.conf" /etc/needrestart/conf.d/pisot.conf

# Build the search binary once; later updates rebuild only when enum_q.c changes.
if [ ! -x "$SRC/muse-resume/pipeline/enum_q" ]; then
  runuser -u pisot -- bash "$SRC/cluster/build_linux.sh" >/var/log/pisot-build.log 2>&1 \
    || { echo "build failed; see /var/log/pisot-build.log" >&2; exit 1; }
fi

install -m 644 "$SRC/cluster/node/pisot-node.service" /etc/systemd/system/pisot-node.service
systemctl daemon-reload
systemctl enable pisot-node >/dev/null
touch /var/lib/pisot/.bootstrapped
systemctl start pisot-node
# Last of all, so a failed setup keeps cloud-init for the next boot: later boots skip it (AWS only,
# PISOT_CLOUD_INIT_ONCE=0 opts out; cluster/node/cloud_init_once.sh). A failure here never fails setup.
bash "$SRC/cluster/node/cloud_init_once.sh" || echo "cloud_init_once.sh failed; cloud-init stays on" >&2
echo "pisot-node installed and started"
