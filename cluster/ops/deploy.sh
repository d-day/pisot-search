#!/usr/bin/env bash
# Create a new node from scratch and start it working (PROVIDER=aws|gcp|oci|local).
#   deploy.sh <cluster> [--yes] [--no-wait] [--dry-run] [--from-disk]
# Shows what will be created (and the current Spot price on AWS) and asks first.
# The node installs itself from the repo at PISOT_REF using cluster/node/bootstrap.sh;
# nothing but the cluster's .env settings is copied to it.
# --from-disk (Oracle): boot the new machine from the node's newest kept disk, with the data, code and
#   settings already on it (start.sh does this for a preemptible node that is gone).
# A flex node (NODE_SHAPE=flex) is made by node.sh acquire, one choice at a time: it sets FLEX_PICK_SHAPE, _OCPUS,
#   _MEM, _AD and _HOURLY, and this script makes THAT machine on a fresh disk. On a failed launch it prints
#   "launch-result: capacity|limit|account_limit|other" so node.sh can tell a clear refusal from an unclear failure.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,/^set -/p' "${BASH_SOURCE[0]}" | sed '$d' | sed 's/^# \{0,1\}//'; }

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

deploy_oci() {
  : "${OCI_SUBNET_ID:?set OCI_SUBNET_ID (a public subnet) in the cluster file}"
  : "${OCI_SSH_KEY:?set OCI_SSH_KEY (path to the private key) in the cluster file}"
  local pub="${OCI_SSH_PUBKEY:-$OCI_SSH_KEY.pub}" ocpus="${OCI_OCPUS:-}" mem="${OCI_MEMORY_GB:-}" boot="${OCI_BOOT_GB:-100}"
  local pre="${OCI_PREEMPTIBLE:-0}" ad="${OCI_AD:-}" img="${OCI_IMAGE_ID:-}" ud id shapecfg=() preopt=() arch=x86_64
  local disk="" disk_ad disk_gb made src=() kept
  # One choice made by node.sh (the shape finder). The node's own settings must describe the machine that is made,
  # not the cluster file's defaults; the cluster file itself is not rewritten.
  if [ -n "${FLEX_PICK_SHAPE:-}" ]; then
    [ "${FROM_DISK:-0}" != 1 ] || die "a flex choice is made on a fresh disk; --from-disk does not apply"
    OCI_SHAPE="$FLEX_PICK_SHAPE"; ocpus="$FLEX_PICK_OCPUS"; mem="$FLEX_PICK_MEM"; ad="$FLEX_PICK_AD"
    PISOT_MACHINE_TYPE="$OCI_SHAPE"; PISOT_HOURLY_USD="$FLEX_PICK_HOURLY"; PISOT_RESTORE_SPEND=1
    [ -z "${PISOT_WORKERS:-}" ] || PISOT_WORKERS=$(( ocpus * 2 ))
    say "flex choice: $OCI_SHAPE, $ocpus OCPU ($(( ocpus * 2 )) vCPU), $mem GB, about \$$PISOT_HOURLY_USD/h"
  fi
  [ -r "$pub" ] || [ "$DRY_RUN" = 1 ] || die "public key not readable: $pub (set OCI_SSH_PUBKEY)"
  oci_is_arm && arch=aarch64
  # Proof work on Arm waits for the parity test; a held node, a job-list node, or a test run is fine.
  if [ "$arch" = aarch64 ] && [ "${PISOT_MODE:-proof}" = proof ] && [ "${PISOT_HOLD:-1}" != 1 ] \
     && [ -z "${PISOT_JOBS:-}" ] && [ "${PISOT_ALLOW_ARM_PROOF:-0}" != 1 ]; then
    die "$OCI_SHAPE is Arm: proof work there needs the parity test first (docs/ORACLE.md). Use PISOT_MODE=speculative, keep PISOT_HOLD=1, or set PISOT_ALLOW_ARM_PROOF=1 after the test passes"
  fi
  # A preemptible Oracle node is deleted, not stopped, when it is reclaimed: only with
  # the shared queue, where its work goes back to the other nodes.
  [ "$pre" = 1 ] && [ -z "${PISOT_S3_QUEUE:-}" ] && die "OCI_PREEMPTIBLE=1 needs PISOT_S3_QUEUE: a reclaimed node is deleted with its disk"
  case "$OCI_SHAPE" in
    *.Flex) : "${ocpus:?set OCI_OCPUS for a Flex shape}"
            [ -n "$mem" ] || mem=$(( ocpus * 4 ))
            shapecfg=(--shape-config "{\"ocpus\":$ocpus,\"memoryInGBs\":$mem}") ;;
    *) ocpus="${ocpus:-?}"; mem="${mem:-?}" ;;
  esac
  if [ "${FROM_DISK:-0}" = 1 ]; then   # the new machine must be in the disk's own availability domain
    kept="$(oci_kept_disks)" || die "could not list the kept disks of $CLUSTER"
    [ -n "$kept" ] || die "$CLUSTER has no kept disk"
    read -r disk disk_ad disk_gb made <<<"$kept"; ad="$disk_ad"; boot="$disk_gb"; img="kept disk"
    [ "$(grep -c . <<<"$kept")" -le 1 ] || warn "$CLUSTER has more than one kept disk; using the newest ($made)"
  fi
  [ -n "$ad" ] || ad="$(oci_cli iam availability-domain list --compartment-id "$OCI_COMPARTMENT_ID" \
                         --query 'data[0].name' --raw-output 2>/dev/null)" || true
  [ -n "$ad" ] && [ "$ad" != null ] || die "could not find an availability domain (set OCI_AD)"
  [ -n "$img" ] || img="$(oci_cli compute image list --compartment-id "$OCI_COMPARTMENT_ID" \
                           --operating-system "Canonical Ubuntu" --operating-system-version "24.04" --shape "$OCI_SHAPE" \
                           --sort-by TIMECREATED --sort-order DESC --limit 1 --query 'data[0].id' --raw-output 2>/dev/null)" || true
  [ -n "$img" ] && [ "$img" != null ] || die "could not look up the Ubuntu 24.04 image for $OCI_SHAPE (set OCI_IMAGE_ID)"
  local vcpus="$ocpus"; [ "$arch" = x86_64 ] && [ "$ocpus" != "?" ] && vcpus=$(( ocpus * 2 ))
  say "Plan for $CLUSTER (Oracle ${OCI_REGION:-default region} / $ad)"
  say "  shape       $OCI_SHAPE   $ocpus OCPU ($vcpus vCPU, $arch), $mem GB   instance $OCI_INSTANCE"
  say "  market      $([ "$pre" = 1 ] && echo "preemptible: machine DELETED when reclaimed, disk $([ "$(oci_keep_disk)" = true ] && echo 'kept (and billed until deleted)' || echo 'deleted too')" || echo 'on demand: stays until stopped')"
  [ "$ocpus" != "?" ] && say "  price       about \$$(oci_hourly "$ocpus" "$mem" "$pre")/h list price (unverified; check the Oracle price list)"
  case "$OCI_SHAPE" in *A1.Flex) [ "$ocpus" -le 2 ] 2>/dev/null && [ "$mem" -le 12 ] 2>/dev/null && [ "$pre" != 1 ] \
    && say "  free        within the Always Free A1 allowance (2 OCPU, 12 GB) if nothing else uses it" ;; esac
  [ "$arch" = aarch64 ] && say "  arm         test runs only until the parity test passes (docs/ORACLE.md)"
  if [ -n "$disk" ]; then say "  disk        the node's kept ${boot} GB boot volume, made $made"
  else say "  disk        ${boot} GB boot volume   image $img"; fi
  say "  repo        $PISOT_REPO_URL @ $PISOT_REF"
  confirm "Create it?" || die "aborted"
  ud="$(mktemp)"; chmod 600 "$ud"; make_userdata > "$ud"
  [ "$pre" = 1 ] && preopt=(--preemptible-instance-config "{\"preemptionAction\":{\"type\":\"TERMINATE\",\"preserveBootVolume\":$(oci_keep_disk)}}")
  # The tag that lets the orchestrator delete this machine once its guest is off (docs/ORCHESTRATOR.md). Preemptible only.
  if [ "$pre" = 1 ] && [ -n "${OCI_DELETE_TAG:-}" ]; then
    [[ "$OCI_DELETE_TAG" =~ ^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$ ]] || die "OCI_DELETE_TAG must be <tag namespace>.<tag key>"
    preopt+=(--defined-tags "{\"${OCI_DELETE_TAG%%.*}\":{\"${OCI_DELETE_TAG#*.}\":\"allowed\"}}")
  fi
  if [ -n "$disk" ]; then src=(--source-boot-volume-id "$disk"); else src=(--image-id "$img" --boot-volume-size-in-gbs "$boot"); fi
  # --no-retry: the CLI otherwise repeats an "Out of host capacity" refusal for about two minutes before saying so.
  local launch=(--no-retry)
  # A flex choice must never hang: a launch that times out is not known to have failed (node.sh then asks Oracle).
  [ -z "${FLEX_PICK_SHAPE:-}" ] || launch+=(--connection-timeout 10 --read-timeout "${FLEX_READ_TIMEOUT:-180}")
  local errf=""; [ -z "${FLEX_PICK_SHAPE:-}" ] || errf="$(mktemp)"
  id="$(run oci_cli "${launch[@]}" compute instance launch --compartment-id "$OCI_COMPARTMENT_ID" --availability-domain "$ad" \
        --shape "$OCI_SHAPE" "${shapecfg[@]}" --subnet-id "$OCI_SUBNET_ID" --assign-public-ip true \
        "${src[@]}" --display-name "$OCI_INSTANCE" \
        --ssh-authorized-keys-file "$pub" --user-data-file "$ud" \
        --freeform-tags "{\"pisot-cluster\":\"$CLUSTER\"}" "${preopt[@]}" \
        --query 'data.id' --raw-output 2>"${errf:-/dev/stderr}")" || {
    rm -f "$ud"
    if [ -n "$errf" ]; then   # only a clear capacity or limit refusal is reported as one; anything else is "other"
      cat "$errf" >&2
      # An account-wide refusal (every launch is refused for a while) is matched by its message first: another choice cannot help.
      if grep -q -i -E 'daily resource creation limit|resource creation has been temporarily reduced' "$errf"; then say "launch-result: account_limit"
      elif grep -q -i -E 'LimitExceeded|QuotaExceeded' "$errf"; then say "launch-result: limit"
      elif grep -q -i -E 'out of (host )?capacity|OutOfHostCapacity' "$errf"; then say "launch-result: capacity"
      else say "launch-result: other"; fi
      rm -f "$errf"
    fi
    die "instance launch failed"; }
  [ -z "$errf" ] || rm -f "$errf"
  rm -f "$ud"
  say "$CLUSTER: created ${id:-<dry-run>}"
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
  [ "${FROM_DISK:-0}" != 1 ] || [ "$PROVIDER" = oci ] || die "--from-disk is for Oracle nodes only"
  # The worker refuses a test without a description; say so before a machine is paid for.
  [ "${PISOT_MODE:-}" != speculative ] || [ -n "${PISOT_TEST_ABOUT:-}" ] \
    || die "a test run needs a plain-English description, PISOT_TEST_ABOUT: make the line with cluster/run_about.py (docs/TEST_RUNS.md)"
  node_exists && die "$CLUSTER: a node already exists (state: $(node_state)); use start.sh, or teardown.sh first"
  case "$PROVIDER" in aws) deploy_aws ;; gcp) deploy_gcp ;; oci) deploy_oci ;; local) deploy_local ;; esac
  notify node_action action=deploy by="$(ops_by)"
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
