#!/usr/bin/env bash
# Create a new node from scratch and start it working (PROVIDER=aws|gcp|local).
#   deploy.sh <cluster> [--yes] [--no-wait] [--dry-run]
# Shows what will be created (and the current Spot price on AWS) and asks first.
# The node installs itself from the repo at PISOT_REF using cluster/node/bootstrap.sh;
# nothing but the cluster's .env settings is copied to it.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,6p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

aws_price() {
  aws_cli ec2 describe-spot-price-history --instance-types "$AWS_INSTANCE_TYPE" \
    --product-descriptions "Linux/UNIX" --start-time "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    --query 'sort_by(SpotPriceHistory,&SpotPrice)[0].[SpotPrice,AvailabilityZone]' --output text 2>/dev/null
}

deploy_aws() {
  : "${AWS_KEY_NAME:?set AWS_KEY_NAME}" "${AWS_SECURITY_GROUP:?set AWS_SECURITY_GROUP}"
  local ami="${AWS_AMI:-}" price spot="${AWS_SPOT:-1}" vol="${AWS_VOLUME_GB:-100}" ud id mkt=()
  [ -n "$ami" ] || ami="$(aws_cli ssm get-parameter --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
                          --query Parameter.Value --output text)" || die "could not look up the Ubuntu AMI"
  price="$(aws_price)"
  say "Plan for $CLUSTER (AWS $AWS_REGION)"
  say "  type        $AWS_INSTANCE_TYPE   ($([ "$spot" = 1 ] && echo 'persistent Spot, stops when interrupted' || echo on-demand))"
  say "  spot price  ${price:-unknown} (USD/h, cheapest zone right now)"
  say "  disk        ${vol} GB gp3      image $ami"
  say "  repo        $PISOT_REPO_URL @ $PISOT_REF"
  confirm "Create it?" || die "aborted"
  ud="$(mktemp)"; make_userdata > "$ud"
  [ "$spot" = 1 ] && mkt=(--instance-market-options 'MarketType=spot,SpotOptions={SpotInstanceType=persistent,InstanceInterruptionBehavior=stop}')
  local prof=(); [ -n "${AWS_INSTANCE_PROFILE:-}" ] && prof=(--iam-instance-profile "Name=$AWS_INSTANCE_PROFILE")
  id="$(run aws_cli ec2 run-instances --image-id "$ami" --instance-type "$AWS_INSTANCE_TYPE" \
        --key-name "$AWS_KEY_NAME" --security-group-ids "$AWS_SECURITY_GROUP" "${prof[@]}" "${mkt[@]}" \
        --instance-initiated-shutdown-behavior stop --metadata-options HttpTokens=required,HttpEndpoint=enabled \
        --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=$vol,VolumeType=gp3,DeleteOnTermination=true}" \
        --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=pisot-$CLUSTER},{Key=pisot-cluster,Value=$CLUSTER}]" \
                             "ResourceType=volume,Tags=[{Key=pisot-cluster,Value=$CLUSTER}]" \
        --user-data "file://$ud" --query 'Instances[0].InstanceId' --output text)" || { rm -f "$ud"; die "run-instances failed"; }
  rm -f "$ud"
  say "$CLUSTER: created ${id:-<dry-run>}"
}

deploy_gcp() {
  local disk="${GCP_DISK_GB:-100}" spot="${GCP_SPOT:-1}" dtype="${GCP_DISK_TYPE:-hyperdisk-balanced}" ud flags=()
  say "Plan for $CLUSTER (GCP $GCP_PROJECT / $GCP_ZONE)"
  say "  machine     $GCP_MACHINE_TYPE   instance $GCP_INSTANCE   ($([ "$spot" = 1 ] && echo 'Spot, stops when preempted' || echo on-demand))"
  say "  disk        ${disk} GB $dtype"
  say "  repo        $PISOT_REPO_URL @ $PISOT_REF"
  say "  (GCP prices vary by machine and region; see the console pricing page for $GCP_MACHINE_TYPE Spot)"
  confirm "Create it?" || die "aborted"
  ud="$(mktemp)"; make_userdata > "$ud"
  [ "$spot" = 1 ] && flags+=(--provisioning-model=SPOT --instance-termination-action=STOP)
  [ -n "${GCP_SCOPES:-}" ] && flags+=(--scopes="$GCP_SCOPES")
  run gcloud compute instances create "$GCP_INSTANCE" --project "$GCP_PROJECT" --zone "$GCP_ZONE" \
      --machine-type "$GCP_MACHINE_TYPE" --image-family=ubuntu-2404-lts-amd64 --image-project=ubuntu-os-cloud \
      --boot-disk-size "${disk}GB" --boot-disk-type "$dtype" --metadata-from-file "startup-script=$ud" \
      --labels "pisot-cluster=$CLUSTER" "${flags[@]}" --quiet || { rm -f "$ud"; die "instance create failed"; }
  rm -f "$ud"
}

deploy_local() {
  local home="$HOME/.pisot" ud missing=() unit="$HOME/.config/systemd/user/pisot-node.service"
  for c in git gcc python3; do command -v "$c" >/dev/null 2>&1 || missing+=("$c"); done
  python3 -c 'import mpmath, sympy' 2>/dev/null || missing+=("python3-mpmath/python3-sympy")
  [ -n "${PISOT_S3_QUEUE:-}${PISOT_STATUS_S3_URI:-}" ] && { command -v aws >/dev/null 2>&1 || missing+=("aws (needed for the S3 queue)"); }
  systemctl --user show-environment >/dev/null 2>&1 || missing+=("systemd --user (enable systemd in /etc/wsl.conf, then wsl --shutdown)")
  [ "${#missing[@]}" = 0 ] || die "this machine is missing: ${missing[*]}"
  say "Plan for $CLUSTER (this machine, user-level service, no sudo)"
  say "  code        $home/src   <- $PISOT_REPO_URL @ $PISOT_REF"
  say "  state       $home/data  (results, checkpoints, logs)"
  local workers; workers="$(local_workers)"
  say "  workers     $workers of $(nproc) cores, lowest CPU/disk priority  (change: PISOT_WORKERS in the cluster file)"
  say "  cost        none (never powers this machine off)"
  confirm "Install it and start working?" || die "aborted"
  run mkdir -p "$home/data" "$(dirname "$unit")"
  if [ "$DRY_RUN" = 1 ]; then echo "[dry-run] write $home/node.env, clone repo, build enum_q, install unit, enable --now"; return 0; fi
  local envtext; envtext="$(render_local_env)" || exit 1
  ( umask 077; echo "$envtext" > "$home/node.env" )   # may hold the relay token
  [ -d "$home/src/.git" ] || git clone --quiet --depth 1 --branch "$PISOT_REF" "$PISOT_REPO_URL" "$home/src" || die "clone failed"
  [ -x "$home/src/muse-resume/pipeline/enum_q" ] || bash "$home/src/cluster/build_linux.sh" >"$home/build.log" 2>&1 \
    || die "build failed; see $home/build.log"
  install -m 644 "$home/src/cluster/node/pisot-node.user.service" "$unit"
  systemctl --user daemon-reload
  # Not enabled: on WSL the user manager starts whenever WSL does, which would start a
  # CPU-heavy search by itself. Start it with start.sh (or set LOCAL_AUTOSTART=1).
  [ "${LOCAL_AUTOSTART:-0}" = 1 ] && systemctl --user enable pisot-node >/dev/null 2>&1
  systemctl --user start --no-block pisot-node
}

do_deploy() {
  # The worker refuses a test without a description; say so before a machine is paid for.
  [ "${PISOT_MODE:-}" != speculative ] || [ -n "${PISOT_TEST_ABOUT:-}" ] \
    || die "a test run needs a plain-English description, PISOT_TEST_ABOUT: make the line with cluster/run_about.py (docs/TEST_RUNS.md)"
  node_exists && die "$CLUSTER: a node already exists (state: $(node_state)); use start.sh, or teardown.sh first"
  case "$PROVIDER" in aws) deploy_aws ;; gcp) deploy_gcp ;; local) deploy_local ;; esac
  [ "$NO_WAIT" = 1 ] && return 0
  wait_state running 300 || die "$CLUSTER: did not reach running"
  wait_ssh || die "$CLUSTER: SSH did not come up in ${SSH_WAIT}s"
  say "$CLUSTER: installing (first boot takes a few minutes)..."
  wait_service 1500 || die "$CLUSTER: service not active; on the node see /var/log/pisot-bootstrap.log and journalctl -u pisot-node"
  say "$CLUSTER: working."
}

[ "${1:-}" = "all" ] && { usage >&2; die "deploy takes one cluster at a time (you choose where to spend)"; }
parse_args "$@"
[ "${#NAMES[@]}" -eq 1 ] || die "deploy takes one cluster at a time (you choose where to spend)"
dispatch do_deploy
