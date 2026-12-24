#!/bin/bash
# node_do.sh - run the certificate search on a pisot fleet node without touching its search service.
# Run from WSL/Linux, where the ops checkout (default ~/pisot-ops-main) and the cloud CLIs live.
#
#   node_do.sh <cluster> state                 power state
#   node_do.sh <cluster> start                 start a stopped node (removes its parked marker, like start.sh)
#   node_do.sh <cluster> stay | unstay         set / remove the documented stay-up marker (see README)
#   node_do.sh <cluster> up   [script]         upload bundle.tgz + script, unpack in ~/t14run, run the script
#   node_do.sh <cluster> cmd  [script]         upload the script only and run it in ~/t14run
#   node_do.sh <cluster> fetch <remote> <dir>  copy a file back
#
# Files are taken from the directory of this script unless T14_WORK is set: bundle.tgz and the
# script (default remote_cmd.sh).  Nothing here reads or prints the private cluster files; it only
# sources the ops library, which loads them.
SP="${T14_WORK:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
OPS="${PISOT_OPS:-$HOME/pisot-ops-main}/cluster/ops"
cd "$OPS" || { echo "no ops checkout at $OPS"; exit 1; }
. ./lib.sh
load_cluster "$1"
RC="${3:-remote_cmd.sh}"
aws_ip() { aws_cli ec2 describe-instances --instance-ids "$(aws_id)" --query 'Reservations[0].Instances[0].PublicIpAddress' --output text; }
push() {   # push <files...>  -> ~/t14run/ on the node
  node_ssh 'mkdir -p ~/t14run' 2>&1 | grep -v "Using private SSH key"
  case "$PROVIDER" in
    aws) scp "${SSH_OPTS[@]}" -i "$AWS_SSH_KEY" "$@" "ubuntu@$(aws_ip):t14run/" ;;
    gcp) gcloud compute scp --project "$GCP_PROJECT" --zone "$GCP_ZONE" --quiet "$@" "$GCP_INSTANCE:t14run/" 2>&1 | grep -i error ;;
    *) echo "provider $PROVIDER not handled"; exit 1 ;;
  esac
}
case "$2" in
  state) echo "$1: $(node_state)" ;;
  start) st="$(node_state)"; echo "$1: $st"
         case "$st" in
           stopped) unpark_node; node_start; wait_state running 300 && wait_ssh && echo "$1: ssh up" ;;
           running) echo "$1: already running" ;;
           *) echo "$1: not started (state $st)" ;;
         esac ;;
  stay)   node_ssh 'sudo touch /var/lib/pisot/data/stay_up && ls -la /var/lib/pisot/data/stay_up' 2>&1 | grep -v "Using private SSH key" ;;
  unstay) node_ssh 'sudo rm -f /var/lib/pisot/data/stay_up; echo removed' 2>&1 | grep -v "Using private SSH key" ;;
  up)  push "$SP/bundle.tgz" "$SP/$RC" || exit 1
       node_ssh "cd ~/t14run && tar xzf bundle.tgz && bash $RC" 2>&1 | grep -v "Using private SSH key" ;;
  cmd) push "$SP/$RC" || exit 1
       node_ssh "cd ~/t14run && bash $RC" 2>&1 | grep -v "Using private SSH key" ;;
  fetch) mkdir -p "$4"; node_scp_from "$3" "$4" ;;
  *) sed -n '2,12p' "${BASH_SOURCE[0]}" ;;
esac
