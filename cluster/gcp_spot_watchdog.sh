#!/usr/bin/env bash
# Budget-aware Spot-preemption watchdog for GCP Pisot VMs.
# Polls every CHECK_INTERVAL seconds (default 120s). If the VM is TERMINATED while
# active_tasks > 0 on status.json AND cum_usd < MAX_BUDGET_USD, automatically restarts
# the VM (whose @reboot cron immediately resumes ~/run_job.sh from saved checkpoints).
#
# Usage:
#   VM_NAME=gcs-cent1 MAX_BUDGET_USD=8 bash cluster/gcp_spot_watchdog.sh
set -euo pipefail

export PATH="$HOME/google-cloud-sdk/bin:$PATH"

VM_NAME="${VM_NAME:-gcs-cent1}"
ZONE="${ZONE:-us-central1-a}"
CHECK_INTERVAL="${CHECK_INTERVAL:-120}"
MAX_BUDGET_USD="${MAX_BUDGET_USD:-8}"
MAX_RESTARTS="${MAX_RESTARTS:-12}"
NTFY_TOPIC="${NTFY_TOPIC:-pisot-search}"
STATUS_URL="${STATUS_URL:-https://storage.googleapis.com/pisot-search-status-982643161449/status.json}"

notify() {
  python3 -c "import sys, urllib.request; req=urllib.request.Request('https://ntfy.sh/'+sys.argv[1], data=sys.argv[3].encode(), headers={'Title': sys.argv[2]}, method='POST'); urllib.request.urlopen(req, timeout=15).read()" \
    "$NTFY_TOPIC" "$1" "$2" >/dev/null 2>&1 || true
}

fail_streak=0
restarts=0
echo "[$(date -u +%H:%M:%SZ)] Spot watchdog started for $VM_NAME ($ZONE), check=${CHECK_INTERVAL}s, budget=\$${MAX_BUDGET_USD}"

while true; do
  status="$(gcloud compute instances describe "$VM_NAME" --zone="$ZONE" --format='value(status)' 2>/dev/null || echo 'GONE')"
  if [ "$status" = "GONE" ]; then
    echo "[$(date -u +%H:%M:%SZ)] VM $VM_NAME no longer exists; watchdog exiting."
    exit 0
  fi

  if [ "$status" = "TERMINATED" ] || [ "$status" = "STOPPED" ]; then
    # Inspect GCS status.json to distinguish clean completion from Spot preemption
    info="$(python3 -c "
import gzip, json, urllib.request, time
try:
    raw = urllib.request.urlopen('$STATUS_URL?ts=' + str(int(time.time())), timeout=15).read()
    d = json.loads((gzip.decompress(raw) if raw[:2] == b'\x1f\x8b' else raw).decode())
    act = len(d.get('active_tasks', []))
    cum = float(d.get('cum_usd', d.get('est_usd', 0.0)))
    host = d.get('host', '')
    print(f'{act} {cum:.4f} {host}')
except Exception:
    print('-1 0.0 unknown')
")"
    act="$(echo "$info" | awk '{print $1}')"
    cum="$(echo "$info" | awk '{print $2}')"
    host="$(echo "$info" | awk '{print $3}')"

    if [ "$host" = "$VM_NAME" ] && [ "$act" = "0" ]; then
      echo "[$(date -u +%H:%M:%SZ)] $VM_NAME finished cleanly (0 active tasks, cum=\$$cum). Watchdog exiting."
      exit 0
    fi

    over_budget="$(python3 -c "print(1 if float('$cum') >= float('$MAX_BUDGET_USD') else 0)")"
    if [ "$over_budget" = "1" ]; then
      msg="$VM_NAME stopped at cum=\$$cum >= budget \$$MAX_BUDGET_USD. Not restarting."
      echo "[$(date -u +%H:%M:%SZ)] $msg"
      notify "GCP Watchdog: Budget Cap" "$msg"
      exit 0
    fi

    if [ "$restarts" -ge "$MAX_RESTARTS" ]; then
      msg="$VM_NAME hit MAX_RESTARTS=$MAX_RESTARTS. Watchdog exiting."
      echo "[$(date -u +%H:%M:%SZ)] $msg"
      notify "GCP Watchdog: Max Restarts" "$msg"
      exit 1
    fi

    restarts=$((restarts + 1))
    echo "[$(date -u +%H:%M:%SZ)] $VM_NAME preempted ($status, active=$act, cum=\$$cum). Restart #$restarts..."
    if gcloud compute instances start "$VM_NAME" --zone="$ZONE" --quiet; then
      fail_streak=0
      echo "[$(date -u +%H:%M:%SZ)] Restart #$restarts succeeded; @reboot cron resuming q_search."
    else
      fail_streak=$((fail_streak + 1))
      echo "[$(date -u +%H:%M:%SZ)] Start failed (streak=$fail_streak); will retry next cycle."
      if [ "$fail_streak" -eq 3 ] || [ $((fail_streak % 10)) -eq 0 ]; then
        notify "Watchdog FAILED ($VM_NAME)" "Failed to restart preempted $VM_NAME $fail_streak times in a row (capacity/quota error, cum=\$$cum). Manual check needed."
      fi
    fi
  fi

  sleep "$CHECK_INTERVAL"
done
