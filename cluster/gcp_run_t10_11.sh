#!/usr/bin/env bash
# Launch a GCP Spot VM (tries c4-highcpu-96, auto-falls back to c4-highcpu-32 if global quota < 96)
# to clear trace -2 for T_MIN..T_MAX with:
#   - 10s live dashboard status.json updates (https://d-day.github.io/pisot-search/dashboard.html)
#   - Alerts-only ntfy.sh/pisot-search notifications
#   - Multi-layer budget guard (MAX_BUDGET_USD, hard <= $250)
#   - Automatic Stage-1 LLL check + sudo poweroff on completion (STOP preserves disk!)
set -euo pipefail

export PATH="$HOME/google-cloud-sdk/bin:$PATH"

VM_NAME="${VM_NAME:-gcs-cent1}"
ZONE="${ZONE:-us-central1-a}"
T_MIN="${T_MIN:-12}"
T_MAX="${T_MAX:-12}"
AUTO_BENCH="${AUTO_BENCH:-1}"
REPO_URL="${REPO_URL:-https://github.com/d-day/pisot-search.git}"
NTFY_TOPIC="${NTFY_TOPIC:-pisot-search}"
NTFY_INTERVAL="${NTFY_INTERVAL:-10}"
STATUS_GCS_URI="${STATUS_GCS_URI:-gs://pisot-search-status-982643161449/status.json}"
MAX_BUDGET_USD="${MAX_BUDGET_USD:-8}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
if [ ! -f "$HOME/.ssh/google_compute_engine" ]; then
  ssh-keygen -t rsa -b 2048 -f "$HOME/.ssh/google_compute_engine" -N "" -q
fi

MACHINE_TYPE="${MACHINE_TYPE:-c4-highcpu-96}"
WORKERS=96; WINDOW=98; HOURLY_USD=0.96

if gcloud compute instances describe "$VM_NAME" --zone="$ZONE" --quiet >/dev/null 2>&1; then
  echo "=== VM $VM_NAME already exists; starting if stopped ==="
  gcloud compute instances start "$VM_NAME" --zone="$ZONE" --quiet || true
  MACHINE_TYPE="$(gcloud compute instances describe "$VM_NAME" --zone="$ZONE" --format='value(machineType.basename())')"
else
  MAX_DURATION="$(python3 "$SCRIPT_DIR/gcp_budget_guard.py" --calc --machine-type "$MACHINE_TYPE" --budget-usd "$MAX_BUDGET_USD")"
  echo "=== Trying $MACHINE_TYPE Spot (budget=\$$MAX_BUDGET_USD -> max $MAX_DURATION) ==="
  if ! gcloud compute instances create "$VM_NAME" \
    --zone="$ZONE" --machine-type="$MACHINE_TYPE" \
    --provisioning-model=SPOT --instance-termination-action=STOP \
    --max-run-duration="$MAX_DURATION" \
    --image-family=ubuntu-2404-lts-amd64 --image-project=ubuntu-os-cloud \
    --boot-disk-size=30GB --boot-disk-type=hyperdisk-balanced \
    --scopes=storage-rw --quiet 2>/tmp/gcp_t11_create.err; then
    cat /tmp/gcp_t11_create.err
    MACHINE_TYPE="c4-highcpu-32"
    WORKERS=32; WINDOW=34; HOURLY_USD=0.32
    MAX_DURATION="$(python3 "$SCRIPT_DIR/gcp_budget_guard.py" --calc --machine-type "$MACHINE_TYPE" --budget-usd "$MAX_BUDGET_USD")"
    echo "=== Falling back to $MACHINE_TYPE Spot (budget=\$$MAX_BUDGET_USD -> max $MAX_DURATION) ==="
    gcloud compute instances create "$VM_NAME" \
      --zone="$ZONE" --machine-type="$MACHINE_TYPE" \
      --provisioning-model=SPOT --instance-termination-action=STOP \
      --max-run-duration="$MAX_DURATION" \
      --image-family=ubuntu-2404-lts-amd64 --image-project=ubuntu-os-cloud \
      --boot-disk-size=30GB --boot-disk-type=hyperdisk-balanced \
      --scopes=storage-rw --quiet
  fi
  echo "=== Waiting 30s for SSH on $VM_NAME ($MACHINE_TYPE) ==="
  sleep 30
fi

if [ "$MACHINE_TYPE" = "c4-highcpu-32" ]; then
  WORKERS=32; WINDOW=34; HOURLY_USD=0.32
elif [ "$MACHINE_TYPE" = "c4-highcpu-16" ]; then
  WORKERS=16; WINDOW=18; HOURLY_USD=0.16
fi

echo "=== Building v0.5 on $VM_NAME ($MACHINE_TYPE, $WORKERS vCPUs) and launching t=$T_MIN..$T_MAX ==="
gcloud compute ssh "$VM_NAME" --zone="$ZONE" --quiet --command="
set -euo pipefail
which gcc >/dev/null 2>&1 || (sudo apt-get update -qq && sudo apt-get install -y -qq gcc git python3 python3-pip >/dev/null)
python3 -c 'import sympy, mpmath' 2>/dev/null || pip3 install --break-system-packages -q sympy mpmath

if [ ! -d ~/pisot-search/.git ]; then
  git clone --depth 1 '$REPO_URL' ~/pisot-search
else
  cd ~/pisot-search && git pull --ff-only || true
fi

cd ~/pisot-search
bash cluster/build_linux.sh

cat > ~/run_job.sh <<'INNER'
#!/usr/bin/env bash
set -u
PIPE_DIR=\"\$HOME/pisot-search/muse-resume/pipeline\"
cd \"\$PIPE_DIR\" || exit 1
NTFY_TOPIC=\"$NTFY_TOPIC\"
NTFY_INTERVAL=\"$NTFY_INTERVAL\"

notify() {
  python3 -c \"import sys, urllib.request; req=urllib.request.Request('https://ntfy.sh/'+sys.argv[1], data=sys.argv[3].encode(), headers={'Title': sys.argv[2]}, method='POST'); urllib.request.urlopen(req, timeout=15).read()\" \
    \"\$NTFY_TOPIC\" \"\$1\" \"\$2\" >/dev/null 2>&1 || true
}

BENCH_SUMMARY=\"auto-bench skipped\"
if [ \"$AUTO_BENCH\" != \"0\" ] && [ ! -f startup_bench.txt ]; then
  BENCH_SUMMARY=\"\$(python3 \"\$HOME/pisot-search/cluster/startup_bench.py\" --workers $WORKERS --t-min $T_MIN --t-max $T_MAX --hourly-usd $HOURLY_USD 2>&1 || echo 'bench failed')\"
  echo \"\$BENCH_SUMMARY\" > startup_bench.txt
elif [ -f startup_bench.txt ]; then
  BENCH_SUMMARY=\"Resumed from checkpoint (prior bench cached)\"
fi

notify 'GCP Pisot Started' \"$MACHINE_TYPE ($WORKERS vCPUs, v0.5, budget=\$$MAX_BUDGET_USD) t=$T_MIN..$T_MAX.
\$BENCH_SUMMARY
Live dashboard: https://d-day.github.io/pisot-search/dashboard.html\"

setsid python3 -u watch_status.py -i \"\$NTFY_INTERVAL\" \
  --gcs-uri \"$STATUS_GCS_URI\" \
  --ntfy-topic \"\$NTFY_TOPIC\" --ntfy-alerts-only \
  --hourly-usd $HOURLY_USD \
  </dev/null >> gcp_ntfy.log 2>&1 &
WATCH_PID=\$!

setsid python3 -u \"\$HOME/pisot-search/cluster/gcp_budget_guard.py\" --watch \
  --machine-type \"$MACHINE_TYPE\" --budget-usd \"$MAX_BUDGET_USD\" --ntfy-topic \"\$NTFY_TOPIC\" \
  </dev/null >> gcp_budget.log 2>&1 &
GUARD_PID=\$!

python3 -u worker.py --t-min $T_MIN --t-max $T_MAX --caps-mode certified --workers $WORKERS --window $WINDOW --sub-timeout 120 \
  >> gcp_worker.log 2>&1
RC=\$?
if [ \"\$RC\" -eq 0 ]; then
  touch \"\$HOME/pisot_job_done\"
fi

# Final dashboard publish before shutting down watcher
python3 -u watch_status.py --once --gcs-uri \"$STATUS_GCS_URI\" --hourly-usd $HOURLY_USD >/dev/null 2>&1 || true
kill \"\$WATCH_PID\" \"\$GUARD_PID\" 2>/dev/null || true

SNAP=\"\$(python3 watch_status.py --once 2>&1 | head -n 15)\"
notify \"GCP Pisot t=$T_MIN..$T_MAX DONE (rc=\$RC)\" \"\$SNAP

Powering off $VM_NAME now to stop billing.\"

sleep 5
sudo poweroff
INNER
chmod +x ~/run_job.sh
rm -f ~/pisot_job_done

# Auto-resume on Spot restart via @reboot cron (skips if ~/pisot_job_done exists)
(crontab -l 2>/dev/null | grep -v 'run_job.sh' || true; echo '@reboot sleep 10 && [ ! -f \$HOME/pisot_job_done ] && setsid \$HOME/run_job.sh </dev/null >>/tmp/run_job.out 2>&1 &') | crontab -

setsid ~/run_job.sh </dev/null >/tmp/run_job.out 2>&1 &
sleep 5
ps aux | grep -E 'run_job|worker\.py|watch_status\.py|gcp_budget_guard|enum_q' | grep -v grep | head -n 15
"

echo "=== LIVE: $VM_NAME ($MACHINE_TYPE, $WORKERS vCPUs) clearing t=$T_MIN..$T_MAX ==="
echo "=== Dashboard: https://d-day.github.io/pisot-search/dashboard.html ==="
