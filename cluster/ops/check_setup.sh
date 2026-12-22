#!/usr/bin/env bash
# Check that credentials and cluster files are in place, without creating or changing anything.
#   check_setup.sh [cluster...]        every clusters/*.env if none named
#   check_setup.sh --orchestrator      on the orchestrator: its settings and one dry-run round
# Each line is "ok", "warn" or "FAIL"; exit 1 if anything failed. Read-only: it signs nothing
# in, starts nothing and spends nothing. Checklist: docs/CREDENTIALS.md.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

FAILS=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; FAILS=$((FAILS + 1)); }
note() { echo "warn  $*"; }
have() { command -v "$1" >/dev/null 2>&1; }

private_file() {  # private_file LABEL PATH: exists, readable, not readable by others
  local p="$2" mode
  [ -r "$p" ] || { bad "$1: $p not readable"; return 1; }
  mode="$(stat -c %a "$p" 2>/dev/null || echo 600)"
  case "$mode" in ?00) ok "$1: $p (mode $mode)" ;; *) note "$1: $p is mode $mode; chmod 600 it" ;; esac
}

key_file() {  # an AWS key file for a node: "ACCESS_KEY_ID SECRET" on one line
  private_file "$1" "$2" || return
  local ak sk; read -r ak sk < "$2"
  [ -n "$ak" ] && [ -n "$sk" ] && ok "$1: holds a key id and a secret" || bad "$1: must hold 'ACCESS_KEY_ID SECRET' on one line"
}

check_repo() {
  local tracked; tracked="$(git -C "$REPO_ROOT" ls-files 'cluster/ops/clusters/*.env' 2>/dev/null)"
  [ -z "$tracked" ] && ok "no cluster .env file is tracked by git" || bad "tracked by git (remove from the index!): $tracked"
}

check_cluster() {
  local n="$1" st
  echo "== $n"
  ( load_cluster "$n" ) >/dev/null 2>&1 || { bad "$n: clusters/$n.env does not load: $( (load_cluster "$n") 2>&1 | tail -1)"; return; }
  load_cluster "$n"
  grep -q CHANGE-ME "$OPS_DIR/clusters/$n.env" && bad "$n: still has CHANGE-ME placeholders"
  case "$PROVIDER" in
    aws)
      have aws || { bad "aws CLI not found"; return; }
      aws_cli sts get-caller-identity --query Account --output text >/dev/null 2>&1 \
        && ok "aws: signed in" || bad "aws: not signed in (aws configure)"
      [ -n "${AWS_SSH_KEY:-}" ] && private_file "ssh key" "$AWS_SSH_KEY" ;;
    gcp)
      have gcloud || { bad "gcloud CLI not found"; return; }
      [ -n "$(gcloud auth list --filter=status:ACTIVE --format='value(account)' 2>/dev/null)" ] \
        && ok "gcloud: signed in" || bad "gcloud: not signed in (gcloud auth login)"
      gcloud projects describe "$GCP_PROJECT" --format='value(projectId)' >/dev/null 2>&1 \
        && ok "gcloud: project $GCP_PROJECT visible" || bad "gcloud: cannot see project $GCP_PROJECT"
      [ -n "${GCP_AWS_CREDENTIALS_FILE:-}" ] && key_file "node AWS key" "$GCP_AWS_CREDENTIALS_FILE" ;;
    oci)
      have oci || { bad "oci CLI not found (docs/CREDENTIALS.md, step 1)"; return; }
      oci_cli iam compartment get --compartment-id "$OCI_COMPARTMENT_ID" --query 'data.name' --raw-output >/dev/null 2>&1 \
        && ok "oci: signed in, compartment visible" || bad "oci: cannot read the compartment (oci setup config; check OCI_COMPARTMENT_ID)"
      if [ -n "${OCI_SUBNET_ID:-}" ]; then
        st="$(oci_cli network subnet get --subnet-id "$OCI_SUBNET_ID" --query 'data."prohibit-public-ip-on-vnic"' --raw-output 2>/dev/null)"
        case "$st" in false) ok "oci: subnet visible and public" ;; true) bad "oci: subnet is private; deploy needs a public one" ;;
                      *) bad "oci: cannot read OCI_SUBNET_ID" ;; esac
      else note "oci: no OCI_SUBNET_ID (needed for deploy only)"; fi
      local img; img="$(oci_cli compute image list --compartment-id "$OCI_COMPARTMENT_ID" --operating-system "Canonical Ubuntu" \
        --operating-system-version "24.04" --shape "$OCI_SHAPE" --limit 1 --query 'data[0].id' --raw-output 2>/dev/null)"
      [ -n "$img" ] && [ "$img" != null ] && ok "oci: Ubuntu 24.04 image for $OCI_SHAPE" || bad "oci: no Ubuntu 24.04 image for $OCI_SHAPE"
      if [ -n "${OCI_SSH_KEY:-}" ]; then
        private_file "ssh key" "$OCI_SSH_KEY"
        [ -r "${OCI_SSH_PUBKEY:-$OCI_SSH_KEY.pub}" ] && ok "ssh public key" || bad "no public key ${OCI_SSH_PUBKEY:-$OCI_SSH_KEY.pub}"
      else note "oci: no OCI_SSH_KEY (needed to deploy and stop cleanly)"; fi
      [ -n "${OCI_AWS_CREDENTIALS_FILE:-}" ] && key_file "node AWS key" "$OCI_AWS_CREDENTIALS_FILE"
      oci_is_arm && note "oci: $OCI_SHAPE is Arm: test runs only until the parity test (docs/ORACLE.md)" ;;
    local) ok "local node: nothing to sign in" ;;
  esac
  if [ -n "${PISOT_STATUS_S3_URI:-}" ]; then
    local bucket="${PISOT_STATUS_S3_URI#s3://}"; bucket="${bucket%%/*}"
    if have aws && aws s3 ls "s3://$bucket/" >/dev/null 2>&1; then ok "status bucket $bucket reachable from here"
    else note "status bucket $bucket not listable from here (stop.sh needs to write parked/ markers)"; fi
  else note "no PISOT_STATUS_S3_URI: not on the dashboard, and the orchestrator cannot tell a stop was on purpose"; fi
  [ -n "${PISOT_BUDGET_USD:-}" ] && [ -z "${PISOT_HOURLY_USD:-}" ] && note "PISOT_BUDGET_USD without PISOT_HOURLY_USD: the guard guesses the rate"
}

check_orchestrator() {
  local conf="${PISOT_ORCH_ENV:-$HOME/.config/pisot/orchestrator.env}" n
  echo "== orchestrator"
  private_file "settings" "$conf" || return
  grep -q CHANGE-ME "$conf" && bad "settings: still has CHANGE-ME placeholders"
  for n in $(sed -n 's/^ORCH_CLUSTERS=//p' "$conf"); do
    n="${n%%:*}"; [ -r "$OPS_DIR/clusters/$n.env" ] && ok "cluster file $n" || bad "no clusters/$n.env for ORCH_CLUSTERS"
  done
  for c in aws gcloud oci python3; do have "$c" && ok "$c installed" || note "$c not installed (setup.sh)"; done
  echo "-- one dry-run round (starts nothing, publishes nothing):"
  python3 "$REPO_ROOT/cluster/orchestrator/watchdog.py" --once --dry-run || bad "watchdog dry run failed"
}

check_repo
if [ "${1:-}" = --orchestrator ]; then check_orchestrator
else
  names=("$@"); [ "${#names[@]}" -gt 0 ] || mapfile -t names < <(list_clusters)
  [ "${#names[@]}" -gt 0 ] || note "no cluster files yet: copy a clusters/*.env.example to .env and fill it in"
  # One subshell per cluster, so one file's settings never leak into the next check.
  for n in "${names[@]}"; do ( FAILS=0; check_cluster "$n"; exit "$FAILS" ); FAILS=$((FAILS + $?)); done
fi
echo; [ "$FAILS" = 0 ] && echo "all checks passed" || { echo "$FAILS check(s) failed"; exit 1; }
