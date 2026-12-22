#!/usr/bin/env bash
# Spot auto-resume watchdog for the GCP VM and AWS shards named in the
# private watchdog.env (see below).
# Polls every CHECK_INTERVAL seconds (default 120s). Checks each shard's
# live status JSON before restarting so cleanly finished or budget-capped
# VMs are NEVER restarted in an idle-billing loop. Alerts ntfy ONLY on
# budget cap or after 3 consecutive failed restarts.
set -euo pipefail
export PATH="$HOME/google-cloud-sdk/bin:$HOME/.local/bin:$PATH"

CHECK_INTERVAL="${CHECK_INTERVAL:-120}"
GCP_BUDGET_USD="${GCP_BUDGET_USD:-12.0}"

# Which machines to watch (VM name, instance IDs), their status feeds and the
# ntfy topic live in a private file outside git, since this repo is public.
# Template: cluster/watchdog.env.example.
WATCHDOG_ENV="${PISOT_WATCHDOG_ENV:-$HOME/.config/pisot/watchdog.env}"
NTFY_TOPIC="${NTFY_TOPIC:-}"
GCP_VM=""
GCP_ZONE=""
GCP_STATUS_URL=""
AWS_SHARDS=()   # "region:instance-id:status-url:budget-usd", one per AWS shard
if [ ! -r "$WATCHDOG_ENV" ]; then
  echo "missing $WATCHDOG_ENV: copy cluster/watchdog.env.example there and fill it in" >&2
  exit 2
fi
# shellcheck source=/dev/null
. "$WATCHDOG_ENV"

notify() {
  [ -n "$NTFY_TOPIC" ] || return 0
  python3 -c "import sys, urllib.request; req=urllib.request.Request('https://ntfy.sh/'+sys.argv[1], data=sys.argv[3].encode(), headers={'Title': sys.argv[2]}, method='POST'); urllib.request.urlopen(req, timeout=15).read()" \
    "$NTFY_TOPIC" "$1" "$2" >/dev/null 2>&1 || true
}

# Returns: "done:<n>", "budget:<usd>", or "restart"
shard_stop_reason() {
  local url="$1"
  local budget="$2"
  python3 - "$url" "$budget" <<'PY' 2>/dev/null || echo "restart"
import gzip, json, sys, urllib.request
url, budget = sys.argv[1], float(sys.argv[2])
try:
    with urllib.request.urlopen(url, timeout=10) as r:
        raw = r.read()
        # Status files are uploaded gzipped; an unreadable feed must not
        # look like a stopped shard (that would trigger a restart).
        d = json.loads((gzip.decompress(raw) if raw[:2] == b'\x1f\x8b' else raw).decode('utf-8'))
except Exception:
    print("restart")
    sys.exit(0)
usd = float(d.get('cum_usd', d.get('est_usd', 0.0)) or 0.0)
if budget > 0 and usd >= budget * 0.95:
    print(f"budget:{usd:.2f}")
    sys.exit(0)
active = d.get('active_tasks', [])
done = int(d.get('completed_tasks', 0) or 0)
if isinstance(active, list) and len(active) == 0 and done > 0:
    print(f"done:{done}")
    sys.exit(0)
print("restart")
PY
}

declare -A FAILS=()
declare -A STOPPED=()
STOPPED_COUNT=0

mark_stopped() {
  local key="$1"
  local reason="$2"
  if [ -z "${STOPPED[$key]:-}" ]; then
    STOPPED[$key]="$reason"
    STOPPED_COUNT=$(( STOPPED_COUNT + 1 ))
  fi
}

check_gcp() {
  if [ -n "${STOPPED[gcp]:-}" ]; then
    return
  fi
  if [ -z "$GCP_VM" ]; then
    mark_stopped gcp "not configured"
    return
  fi
  local st
  st="$(gcloud compute instances describe "$GCP_VM" --zone="$GCP_ZONE" --format='value(status)' 2>/dev/null || echo 'GONE')"
  if [ "$st" = "GONE" ]; then
    echo "[$(date -u +%H:%M:%SZ)] GCP $GCP_VM is GONE — marking retired."
    mark_stopped gcp "gone"
    return
  fi
  if [ "$st" = "RUNNING" ] || [ "$st" = "PROVISIONING" ] || [ "$st" = "STAGING" ]; then
    FAILS[gcp]=0
    return
  fi
  local reason
  reason="$(shard_stop_reason "$GCP_STATUS_URL" "$GCP_BUDGET_USD")"
  if [[ "$reason" == done:* ]]; then
    echo "[$(date -u +%H:%M:%SZ)] GCP $GCP_VM cleanly finished ($reason) — NOT restarting."
    mark_stopped gcp "$reason"
    return
  fi
  if [[ "$reason" == budget:* ]]; then
    echo "[$(date -u +%H:%M:%SZ)] GCP $GCP_VM hit budget cap ($reason / \$$GCP_BUDGET_USD) — NOT restarting."
    notify "Watchdog: Budget Cap (GCP $GCP_VM)" "Stopped $GCP_VM at $reason (cap \$$GCP_BUDGET_USD); auto-restart disabled."
    mark_stopped gcp "$reason"
    return
  fi
  echo "[$(date -u +%H:%M:%SZ)] GCP $GCP_VM is $st — starting..."
  if gcloud compute instances start "$GCP_VM" --zone="$GCP_ZONE" --quiet; then
    FAILS[gcp]=0
  else
    FAILS[gcp]=$(( ${FAILS[gcp]:-0} + 1 ))
    if [ "${FAILS[gcp]}" -eq 3 ] || [ $(( ${FAILS[gcp]} % 10 )) -eq 0 ]; then
      notify "Watchdog FAILED (GCP $GCP_VM)" "Failed to restart $GCP_VM ${FAILS[gcp]} times in a row (status=$st)."
    fi
  fi
}

check_aws() {
  local spec="$1"
  local reg id url budget
  IFS=':' read -r reg id rest <<< "$spec"
  budget="${rest##*:}"
  url="${rest%:*}"
  if [ -n "${STOPPED[$reg]:-}" ]; then
    return
  fi
  local st
  st="$(aws ec2 describe-instances --region "$reg" --instance-ids "$id" --query 'Reservations[0].Instances[0].State.Name' --output text 2>/dev/null || echo 'GONE')"
  if [ "$st" = "GONE" ] || [ "$st" = "terminated" ] || [ "$st" = "None" ]; then
    echo "[$(date -u +%H:%M:%SZ)] AWS $reg ($id) is $st — marking retired."
    mark_stopped "$reg" "gone"
    return
  fi
  if [ "$st" = "running" ] || [ "$st" = "pending" ] || [ "$st" = "stopping" ]; then
    FAILS[$reg]=0
    return
  fi
  local reason
  reason="$(shard_stop_reason "$url" "$budget")"
  if [[ "$reason" == done:* ]]; then
    echo "[$(date -u +%H:%M:%SZ)] AWS $reg ($id) cleanly finished ($reason) — NOT restarting."
    mark_stopped "$reg" "$reason"
    return
  fi
  if [[ "$reason" == budget:* ]]; then
    echo "[$(date -u +%H:%M:%SZ)] AWS $reg ($id) hit budget cap ($reason / \$$budget) — NOT restarting."
    notify "Watchdog: Budget Cap (AWS $reg)" "Stopped $id ($reg) at $reason (cap \$$budget); auto-restart disabled."
    mark_stopped "$reg" "$reason"
    return
  fi
  echo "[$(date -u +%H:%M:%SZ)] AWS $reg ($id) is $st — starting..."
  if aws ec2 start-instances --region "$reg" --instance-ids "$id" >/dev/null 2>&1; then
    FAILS[$reg]=0
  else
    FAILS[$reg]=$(( ${FAILS[$reg]:-0} + 1 ))
    if [ "${FAILS[$reg]}" -eq 3 ] || [ $(( ${FAILS[$reg]} % 10 )) -eq 0 ]; then
      notify "Watchdog FAILED (AWS $reg)" "Failed to restart $id ($reg) ${FAILS[$reg]} times in a row (status=$st)."
    fi
  fi
}

echo "[$(date -u +%H:%M:%SZ)] Cluster watchdog started (GCP + ${#AWS_SHARDS[@]} AWS shard(s), check=${CHECK_INTERVAL}s)"
while true; do
  check_gcp
  for s in "${AWS_SHARDS[@]}"; do
    check_aws "$s"
  done
  if [ "$STOPPED_COUNT" -ge $(( 1 + ${#AWS_SHARDS[@]} )) ]; then
    echo "[$(date -u +%H:%M:%SZ)] All shards finished/capped/retired — watchdog exiting cleanly."
    exit 0
  fi
  sleep "$CHECK_INTERVAL"
done
