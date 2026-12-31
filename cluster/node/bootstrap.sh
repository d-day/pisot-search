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
  # for it (seen on an Oracle node, 2026-12-31): try again. A mirror connection can also go dead and hang apt for
  # 12 minutes (seen the same day), so each download try has a time limit. Stopping a download is safe; the install
  # itself, which then needs no network, is never cut short.
  TRY="${PISOT_APT_TRY_SEC:-180}"; END=$(( SECONDS + ${PISOT_APT_TOTAL_SEC:-900} ))
  again() {   # again NAME COMMAND...: repeat a download until it works or the total time is up
    local name="$1" t0=$SECONDS n=1; shift
    until "$@"; do
      [ "$SECONDS" -lt "$END" ] || { echo "bootstrap: $name still failing after $n tries, $((SECONDS - t0)) s" >&2; return 1; }
      echo "bootstrap: $name failed or took over $TRY s (try $n), trying again" >&2; n=$((n + 1)); sleep 5
    done
    echo "bootstrap: $name done in $((SECONDS - t0)) s, $n tries"
  }
  packages() {   # packages [WRAPPER...] -- [APT OPTION...]
    local wrap=(); while [ "$1" != -- ]; do wrap+=("$1"); shift; done; shift
    "${wrap[@]}" apt-get install "$@" -o DPkg::Lock::Timeout=300 -y -qq gcc m4 make git python3 python3-pip python3-mpmath python3-sympy curl ca-certificates >/dev/null
  }
  again "package lists" timeout -k 10 "$TRY" apt-get update -qq || exit 1
  again "package download" packages timeout -k 10 "$TRY" -- --download-only || exit 1
  packages -- || exit 1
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
