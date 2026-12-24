#!/bin/bash
# q.sh <cluster> <script> [refresh]: run a local script on a node over plain ssh ('bash -s' on the node).
# The node's address is looked up once (aws / gcloud) and cached in ops/.addr_<cluster>; pass "refresh" after a restart.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OPS="${PISOT_OPS:-$HOME/pisot-ops-main/cluster/ops}"
cd "$OPS" || exit 1
. ./lib.sh
load_cluster "$1"
ipf="$here/.addr_$1"
if [ ! -s "$ipf" ] || [ "$3" = refresh ]; then
  if [ "$PROVIDER" = aws ]; then
    echo "ubuntu@$(aws_cli ec2 describe-instances --instance-ids "$(aws_id)" --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)" > "$ipf"
  else
    ip="$(gcloud compute instances describe "$GCP_INSTANCE" --project "$GCP_PROJECT" --zone "$GCP_ZONE" --format='get(networkInterfaces[0].accessConfigs[0].natIP)' 2>/dev/null)"
    u="$(gcloud compute ssh "$GCP_INSTANCE" --project "$GCP_PROJECT" --zone "$GCP_ZONE" --quiet --command whoami < /dev/null 2>/dev/null | tail -1)"
    echo "$u@$ip" > "$ipf"
  fi
fi
addr="$(cat "$ipf")"
if [ "$PROVIDER" = aws ]; then
  ssh "${SSH_OPTS[@]}" -i "$AWS_SSH_KEY" "$addr" 'bash -s' < "$2"
else
  ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=$HOME/.ssh/google_compute_known_hosts -o ConnectTimeout=25 -o ServerAliveInterval=20 -i $HOME/.ssh/google_compute_engine "$addr" 'bash -s' < "$2"
fi
