#!/usr/bin/env bash
# Set up the orchestrator on an always-on Ubuntu 24.04 machine (the Always Free Oracle A1 VM;
# x86_64 works too). Run it on that machine, as the admin user, from a clone of this repo:
#   bash cluster/orchestrator/setup.sh [--dry-run]
# Installs git, python3, the aws CLI v2, the gcloud CLI and the oci CLI, and a systemd service
# (pisot-orchestrator) that runs watchdog.py. It signs nothing in and starts nothing until
# ~/.config/pisot/orchestrator.env is filled in: credentials are your step (docs/ORCHESTRATOR.md).
set -euo pipefail
DRY=0; [ "${1:-}" = --dry-run ] && DRY=1
die() { echo "error: $*" >&2; exit 1; }
run() { if [ "$DRY" = 1 ]; then printf '[dry-run]'; printf ' %q' "$@"; printf '\n'; else "$@"; fi; }
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ME="$(id -un)"; CONF="$HOME/.config/pisot/orchestrator.env"; UNIT=/etc/systemd/system/pisot-orchestrator.service
BILLED_CONF="$HOME/.config/pisot/billed.env"
BILLED_UNIT=/etc/systemd/system/pisot-billed-sync.service
BILLED_TIMER=/etc/systemd/system/pisot-billed-sync.timer
FABLE_CONF="$HOME/.config/pisot/fable.env"
FABLE_UNIT=/etc/systemd/system/pisot-fable.service
FABLE_TIMER=/etc/systemd/system/pisot-fable.timer
case "$(uname -m)" in
  aarch64) AWS_ZIP=awscli-exe-linux-aarch64.zip ;;
  x86_64)  AWS_ZIP=awscli-exe-linux-x86_64.zip ;;
  *) die "unsupported machine $(uname -m)" ;;
esac
[ "$ME" != root ] || die "run as the admin user (ubuntu), not root; it uses sudo where needed"
[ -d "$REPO/.git" ] || die "run from a git clone of the repo"

echo "== packages"
run sudo apt-get update -qq
run sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git python3 python3-venv unzip curl ca-certificates gnupg

echo "== aws CLI v2"
if command -v aws >/dev/null 2>&1; then echo "already installed: $(aws --version 2>&1 | cut -d' ' -f1)"
else
  tmp="$(mktemp -d)"
  run curl -fsSL "https://awscli.amazonaws.com/$AWS_ZIP" -o "$tmp/awscliv2.zip"
  run unzip -q "$tmp/awscliv2.zip" -d "$tmp"
  run sudo "$tmp/aws/install"
  rm -rf "$tmp"
fi

echo "== gcloud CLI"
if command -v gcloud >/dev/null 2>&1; then echo "already installed"
else
  if [ "$DRY" = 1 ]; then echo "[dry-run] add the Google Cloud apt repository and its key"
  else
    curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg | sudo gpg --dearmor --yes -o /usr/share/keyrings/cloud.google.gpg
    echo "deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main" \
      | sudo tee /etc/apt/sources.list.d/google-cloud-sdk.list >/dev/null
  fi
  run sudo apt-get update -qq
  run sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq google-cloud-cli
fi

echo "== oci CLI (its own Python environment)"
if command -v oci >/dev/null 2>&1 || [ -x "$HOME/.local/bin/oci" ]; then echo "already installed"
else
  run python3 -m venv "$HOME/.local/oci-cli"
  run "$HOME/.local/oci-cli/bin/pip" install --quiet oci-cli
  run mkdir -p "$HOME/.local/bin"
  run ln -sf "$HOME/.local/oci-cli/bin/oci" "$HOME/.local/bin/oci"
fi

echo "== settings"
run mkdir -p "$HOME/.config/pisot"; run chmod 700 "$HOME/.config/pisot"
if [ -e "$CONF" ]; then echo "keeping $CONF"
else run install -m 600 "$REPO/cluster/orchestrator/orchestrator.env.example" "$CONF"; fi

echo "== service"
if [ "$DRY" = 1 ]; then echo "[dry-run] write $UNIT, $BILLED_UNIT, $BILLED_TIMER, $FABLE_UNIT and $FABLE_TIMER for $ME, repo $REPO"
else
  sed -e "s#@USER@#$ME#g" -e "s#@REPO@#$REPO#g" "$REPO/cluster/orchestrator/pisot-orchestrator.service" \
    | sudo tee "$UNIT" >/dev/null
  sed -e "s#@USER@#$ME#g" -e "s#@REPO@#$REPO#g" "$REPO/cluster/orchestrator/pisot-billed-sync.service" \
    | sudo tee "$BILLED_UNIT" >/dev/null
  sudo install -m 644 "$REPO/cluster/orchestrator/pisot-billed-sync.timer" "$BILLED_TIMER"
  sed -e "s#@USER@#$ME#g" -e "s#@REPO@#$REPO#g" "$REPO/cluster/orchestrator/pisot-fable.service" \
    | sudo tee "$FABLE_UNIT" >/dev/null
  sudo install -m 644 "$REPO/cluster/orchestrator/pisot-fable.timer" "$FABLE_TIMER"
fi
run sudo systemctl daemon-reload
run sudo systemctl enable pisot-orchestrator

# Off by default: enable the daily billed-cost timer only when billed.env is filled in.
if [ -f "$BILLED_CONF" ] && ! grep -q CHANGE-ME "$BILLED_CONF" 2>/dev/null; then
  run sudo systemctl enable --now pisot-billed-sync.timer
else
  echo "pisot-billed-sync.timer installed but left disabled (no $BILLED_CONF yet; see docs/ORCHESTRATOR.md)"
fi

# Off by default, and it spends API money: the timer is enabled only by hand, after fable.env is filled in and
# FABLE_ENABLED=1 is set (docs/FABLE_OBSERVATORY.md). setup.sh never enables it.
echo "pisot-fable.timer installed but left disabled (docs/FABLE_OBSERVATORY.md; copy cluster/orchestrator/fable.env.example to $FABLE_CONF)"

if [ "$DRY" = 0 ] && ! grep -q CHANGE-ME "$CONF" 2>/dev/null; then
  run sudo systemctl restart pisot-orchestrator
  echo "pisot-orchestrator started: journalctl -u pisot-orchestrator -f"
else
  echo
  echo "Next (docs/ORCHESTRATOR.md):"
  echo "  1. fill in $CONF"
  echo "  2. sign in: aws configure (the restricted user), gcloud auth activate-service-account,"
  echo "     Oracle through its dynamic group (nothing to do here)"
  echo "  3. copy the cluster files it watches into $REPO/cluster/ops/clusters/"
  echo "  4. python3 $REPO/cluster/orchestrator/watchdog.py --once --dry-run"
  echo "  5. sudo systemctl start pisot-orchestrator"
fi
