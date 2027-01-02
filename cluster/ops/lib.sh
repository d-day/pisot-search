#!/usr/bin/env bash
# Shared helpers for the cluster/ops scripts. Source this file; do not run it.
# Run the scripts from WSL or Linux with `aws`, `gcloud` and (for Oracle) `oci` installed and signed in.

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$OPS_DIR/../.." && pwd)"
export PATH="$HOME/.local/bin:$HOME/google-cloud-sdk/bin:$HOME/bin:$PATH"
export AWS_PAGER=""

DRY_RUN="${DRY_RUN:-0}"; YES=0; NO_WAIT=0; NOW=0; FORCE=0; CHECK=0; NO_ARCHIVE=0; SKIP_GRACE=0
EXPECT_COMMIT="${START_EXPECT_COMMIT:-}"      # start.sh --expect-commit=SHA|main: the commit a started node must run
DRAIN_WAIT="${DRAIN_WAIT:-210}"        # seconds to let a planned stop finish in-flight work
SSH_WAIT="${SSH_WAIT:-600}"            # seconds to wait for a node to accept SSH
_POLL_EXPLICIT="${POLL+1}"
POLL="${POLL:-5}"
START_POLL="${START_POLL:-$([ -n "$_POLL_EXPLICIT" ] && echo "$POLL" || echo 2)}"
SSH_PROBE_TIMEOUT="${SSH_PROBE_TIMEOUT:-5}"
START_WAIT="${START_WAIT:-node}"       # node (default): confirm start.sh from the node's own up signal | ssh
START_NODE_WAIT="${START_NODE_WAIT:-90}"   # seconds to wait for that signal before falling back to SSH
START_NODE_SKEW="${START_NODE_SKEW:-5}"    # seconds of clock difference between laptop and node to forgive
START_PUSH="${START_PUSH:-0}"          # 1: with START_WAIT=node, also listen for the node's ntfy "up" push (off by default)
START_PUSH_SERVER="${START_PUSH_SERVER:-https://ntfy.sh}"
START_PUSH_HEAD="${START_PUSH_HEAD:-20}"   # seconds the push has to itself before the S3 poll joins in
START_PUSH_CURL="${START_PUSH_CURL:-curl}"
SSH_OPTS=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null
          -o ServerAliveInterval=15 -o LogLevel=ERROR)
SSH_REUSE="${SSH_REUSE:-1}"            # 1 (default): share one SSH connection per node; 0: a new one every call
SSH_CONTROL_PERSIST="${SSH_CONTROL_PERSIST:-60}"   # seconds an idle shared connection stays open

# One shared SSH connection per node (OpenSSH ControlMaster), for plain ssh/scp (AWS and
# Oracle). The socket is <dir>/<cluster>-%C: %C is a hash of this host, the node's address
# and user, so a node that comes back on a new address never meets an old connection.
# Sets _SSH_MUX (empty when off). gcloud and local nodes do not use it.
_ssh_mux_dir() {
  local d="$HOME/.cache/pisot/ssh"
  # a Unix socket path must stay under about 104 characters (macOS) once ssh adds its suffix
  # dir/cluster-%C (40 hex) plus ssh's 17-character temporary suffix must fit in 103
  if [ $(( ${#d} + 1 + ${#CLUSTER} + 1 + 40 + 17 )) -gt 103 ]; then d="${TMPDIR:-/tmp}/pisot-ssh-$(id -u 2>/dev/null || echo 0)"; fi
  echo "$d"
}
ssh_mux_opts() {
  _SSH_MUX=()
  [ "$SSH_REUSE" = 1 ] || return 0
  local d; d="$(_ssh_mux_dir)"
  mkdir -p "$d" 2>/dev/null && chmod 700 "$d" 2>/dev/null || return 0
  _SSH_MUX=(-o ControlMaster=auto -o "ControlPath=$d/$CLUSTER-%C" -o "ControlPersist=$SSH_CONTROL_PERSIST")
}
# Close the node's shared connection (if any) before its address can change or its host
# goes away; a connection to a dead host would otherwise hang the next call.
ssh_close_master() {
  [ "$SSH_REUSE" = 1 ] && [ "$DRY_RUN" != 1 ] || return 0
  case "${PROVIDER:-}" in aws|oci) ;; *) return 0 ;; esac
  local d s; d="$(_ssh_mux_dir)"
  for s in "$d/$CLUSTER-"*; do
    [ -e "$s" ] || continue
    ssh -o "ControlPath=$s" -O exit "ubuntu@close" >/dev/null 2>&1 || rm -f "$s"
  done
  return 0
}

die()  { echo "error: $*" >&2; exit 1; }
warn() { echo "warning: $*" >&2; }
say()  { echo "$*"; }
# Optional JSONL startup trace: off unless PISOT_START_TRACE names a file path.
_trace_now_ms() { date +%s%3N 2>/dev/null || echo "$(( $(date +%s) * 1000 ))"; }
_trace_event() {  # _trace_event phase elapsed_ms [detail]
  [ -n "${PISOT_START_TRACE:-}" ] || return 0
  local ph="$1" ms="${2:-0}" det="${3:-}"
  det="${det//\\/}"; det="${det//\"/\'}"
  printf '{"ts":%s,"cluster":"%s","phase":"%s","elapsed_ms":%s,"detail":"%s"}\n' \
    "$(date +%s)" "${CLUSTER:-}" "$ph" "$ms" "$det" >> "$PISOT_START_TRACE" 2>/dev/null || true
}

# Mutating commands go through run(); with --dry-run they are only printed.
run() {
  if [ "$DRY_RUN" = 1 ]; then printf '[dry-run]'; printf ' %q' "$@"; printf '\n'; return 0; fi
  "$@"
}

confirm() {
  [ "$YES" = 1 ] && return 0
  [ -t 0 ] || die "confirmation needed but input is not interactive; pass --yes"
  local a; read -r -p "$1 [y/N] " a; [[ "$a" == [yY]* ]]
}
confirm_typed() {
  [ "$YES" = 1 ] && return 0
  [ -t 0 ] || die "confirmation needed but input is not interactive; pass --yes"
  local a; read -r -p "$1 Type '$CLUSTER' to confirm: " a; [ "$a" = "$CLUSTER" ]
}

# ---- cluster files ---------------------------------------------------------
# PISOT_CLUSTERS_DIR points at the real cluster files when they are not beside this checkout.
# Otherwise fall back to the S3 cache ~/.config/pisot/clusters (auto-pulled once when jobs_uri exists).
_has_env_files() { local f; for f in "$1"/*.env; do [ -e "$f" ] && return 0; done; return 1; }
if [ -n "${PISOT_CLUSTERS_DIR:-}" ]; then
  CLUSTERS_DIR="$PISOT_CLUSTERS_DIR"
elif _has_env_files "$OPS_DIR/clusters"; then
  CLUSTERS_DIR="$OPS_DIR/clusters"
else
  _cache="${HOME:-}/.config/pisot/clusters"
  if [ -n "${HOME:-}" ] && ! _has_env_files "$_cache" && [ "${PISOT_CONFIG_AUTOPULL:-1}" != 0 ] && [ -r "$HOME/.config/pisot/jobs_uri" ]; then
    python3 "$OPS_DIR/config_store.py" pull --out-dir "$_cache" >/dev/null 2>&1 || true
  fi
  if [ -n "${HOME:-}" ] && _has_env_files "$_cache"; then
    CLUSTERS_DIR="$_cache"
  else
    CLUSTERS_DIR="$OPS_DIR/clusters"
  fi
  unset _cache
fi
list_clusters() { local f; for f in "$CLUSTERS_DIR"/*.env; do [ -e "$f" ] && basename "$f" .env; done; }

load_cluster() {
  CLUSTER="$1"
  _CACHED_NODE_ID=""
  _CACHED_NODE_IP=""
  local f="$CLUSTERS_DIR/$CLUSTER.env"
  [ -r "$f" ] || die "no cluster file clusters/$CLUSTER.env (copy clusters/$CLUSTER.env.example and fill it in)"
  set -a; . "$f"; set +a
  : "${PISOT_NODE_NAME:=$CLUSTER}" "${PISOT_REPO_URL:=https://github.com/d-day/pisot-search.git}" "${PISOT_REF:=main}"
  if [ -n "${PISOT_JOBS:-}" ]; then
    : "${PISOT_HOLD:=0}"   # job-list nodes take jobs when asked (no release.sh needed)
  else
    : "${PISOT_HOLD:=1}"   # non-job nodes start held; release.sh starts work
  fi
  export PISOT_HOLD
  export PISOT_NODE_NAME PISOT_REPO_URL PISOT_REF
  case "${PROVIDER:-}" in
    aws) : "${AWS_REGION:?set AWS_REGION in $f}" "${AWS_INSTANCE_TYPE:?set AWS_INSTANCE_TYPE in $f}" ;;
    gcp) : "${GCP_PROJECT:?set GCP_PROJECT in $f}" "${GCP_ZONE:?set GCP_ZONE in $f}" \
           "${GCP_INSTANCE:?set GCP_INSTANCE in $f}" "${GCP_MACHINE_TYPE:?set GCP_MACHINE_TYPE in $f}" ;;
    oci) : "${OCI_COMPARTMENT_ID:?set OCI_COMPARTMENT_ID in $f}"
         # A flex node picks its shape from FLEX_SHAPES each time; OCI_SHAPE then only names the first one.
         if [ "${NODE_SHAPE:-fixed}" = flex ] && [ -n "${FLEX_SHAPES:-}" ]; then : "${OCI_SHAPE:=${FLEX_SHAPES%% *}}"
         else : "${OCI_SHAPE:?set OCI_SHAPE in $f}"; fi
         : "${OCI_INSTANCE:=pisot-$CLUSTER}"
         # What the node asks Oracle for right before it powers itself off (cluster/node/cloud_stop.py).
         if oci_preemptible; then
           PISOT_CLOUD_STOP_HOW="$([ "$(oci_keep_disk)" = true ] && echo delete-keep-disk || echo delete-with-disk)"
           export PISOT_CLOUD_STOP_HOW
         fi ;;
    local) ;;
    *) die "PROVIDER must be aws, gcp, oci or local in $f" ;;
  esac
  # How to talk to the node's service. Strings are run by a shell ON the node
  # (over ssh, or locally for PROVIDER=local), so $HOME below expands there.
  case "$PROVIDER" in
    local) SYSTEMCTL="systemctl --user"; JOURNAL="journalctl --user -u pisot-node"
           NODE_SRC='$HOME/.pisot/src'; NODE_HOME='$HOME/.pisot'; RUN_AS=""; SUDO=""
           NODE_ENV_LOAD='set -a; . "$HOME/.pisot/node.env"; set +a; ' ;;
    *)     SYSTEMCTL="sudo systemctl"; JOURNAL="journalctl -u pisot-node"
           NODE_SRC=/opt/pisot/src; NODE_HOME=/var/lib/pisot; RUN_AS="sudo -u pisot"; SUDO="sudo"
           NODE_ENV_LOAD="" ;;
  esac
}

# Render every PISOT_* variable of the cluster file as /etc/pisot/node.env.
render_node_env() {
  local v val
  for v in $(compgen -v PISOT_ | sort); do
    val="${!v}"
    [[ "$val" =~ [[:space:]\'\"\$\`\\] ]] && die "$v contains a space or quote; node.env values must be plain"
    printf '%s=%s\n' "$v" "$val"
  done
}

# The same for this machine's own node (PROVIDER=local), with its paths and defaults.
LOCAL_DROPIN="$HOME/.config/systemd/user/pisot-node.service.d"
local_workers() {
  local w="${PISOT_WORKERS:-$(( $(nproc) / 4 ))}"; [ "$w" -ge 1 ] 2>/dev/null || w=1; echo "$w"
}
render_local_env() {
  local text; text="$(render_node_env)" || exit 1
  echo "$text" | grep -v -E '^PISOT_(WORKERS|SRC|DATA)='
  echo "PISOT_WORKERS=$(local_workers)"
  echo "PISOT_SRC=$HOME/.pisot/src"; echo "PISOT_DATA=$HOME/.pisot/data"
  [ -n "${PISOT_POWEROFF_WHEN_DONE:-}" ] || echo "PISOT_POWEROFF_WHEN_DONE=0"
}

# First-boot script: write the config, fetch the code, hand over to bootstrap.sh.
make_userdata() {
  local envtext; envtext="$(render_node_env)" || exit 1
  # Optional: a GCP or Oracle node on the S3 queue or status bucket needs an AWS key. Use
  # only a narrowly scoped one; the file holds "ACCESS_KEY_ID SECRET" on one line and
  # stays outside the repo. GCP_AWS_* or OCI_AWS_*, by provider.
  local keyvar=GCP_AWS_CREDENTIALS_FILE regvar=GCP_AWS_REGION
  [ "${PROVIDER:-}" = oci ] && { keyvar=OCI_AWS_CREDENTIALS_FILE; regvar=OCI_AWS_REGION; }
  local keyfile="${!keyvar:-}"
  if [ -n "$keyfile" ]; then
    [ -r "$keyfile" ] || die "$keyvar not readable: $keyfile"
    local ak sk; read -r ak sk < "$keyfile"
    [ -n "$ak" ] && [ -n "$sk" ] || die "$keyfile must hold 'ACCESS_KEY_ID SECRET'"
    envtext+=$'\n'"AWS_ACCESS_KEY_ID=$ak"$'\n'"AWS_SECRET_ACCESS_KEY=$sk"$'\n'"AWS_DEFAULT_REGION=${!regvar:-us-east-2}"
  fi
  cat <<EOF
#!/bin/bash
set -eu
[ -f /var/lib/pisot/.bootstrapped ] && exit 0
export DEBIAN_FRONTEND=noninteractive
command -v git >/dev/null 2>&1 || { apt-get update -qq; apt-get install -y -qq git; }
mkdir -p /etc/pisot /opt/pisot
cat > /etc/pisot/node.env <<'PISOT_NODE_ENV_EOF'
$envtext
PISOT_NODE_ENV_EOF
[ -d /opt/pisot/src/.git ] || git clone --quiet --depth 1 --branch "$PISOT_REF" "$PISOT_REPO_URL" /opt/pisot/src
bash /opt/pisot/src/cluster/node/bootstrap.sh >> /var/log/pisot-bootstrap.log 2>&1
EOF
}

# ---- provider layer --------------------------------------------------------
aws_cli() { aws --region "$AWS_REGION" "$@"; }

# Oracle list prices, USD per OCPU-hour and per GB-hour of memory, on demand. NOT
# verified against the live price list (its pages refused automated reads): every plan
# says so. Preemptible is about half. An Always Free A1 node within the free
# allowance costs nothing. Shared by deploy.sh and oci_burst.sh.
oci_rates() {   # oci_rates [SHAPE]
  case "${1:-$OCI_SHAPE}" in
    *A1.*) echo "0.01 0.0015" ;;
    *E3.*|*E4.*) echo "0.025 0.0015" ;;
    *Standard3.*) echo "0.04 0.0015" ;;
    *) echo "0.03 0.002" ;;            # E5, E6, A2, A4, others: the dearer E5 rates
  esac
}
oci_hourly() {  # oci_hourly OCPUS MEM_GB PREEMPTIBLE [SHAPE]
  local r; r="$(oci_rates "${4:-}")"
  awk -v r="$r" -v o="$1" -v m="$2" -v p="$3" 'BEGIN { split(r, x, " "); h = o * x[1] + m * x[2]; if (p == 1) h /= 2; printf "%.3f", h }'
}

# Oracle Cloud: the `oci` CLI, signed in through ~/.oci/config (OCI_PROFILE picks a profile).
oci_cli() {
  local o=(); [ -n "${OCI_PROFILE:-}" ] && o+=(--profile "$OCI_PROFILE"); [ -n "${OCI_REGION:-}" ] && o+=(--region "$OCI_REGION")
  [ -n "${OCI_AUTH:-}" ] && o+=(--auth "$OCI_AUTH")   # instance_principal on the orchestrator: no key file
  oci "${o[@]}" "$@"
}
oci_id() {   # the node's instance OCID, found by its display name; empty if none
  if [ -n "${OCI_NODE_ID:-}" ]; then echo "$OCI_NODE_ID"; return; fi
  if [ -n "${_CACHED_NODE_ID:-}" ]; then echo "$_CACHED_NODE_ID"; return; fi
  local id
  id="$(oci_cli compute instance list --compartment-id "$OCI_COMPARTMENT_ID" --display-name "$OCI_INSTANCE" --all \
        --query 'data[?"lifecycle-state"!=`TERMINATED` && "lifecycle-state"!=`TERMINATING`].id | [0]' --raw-output 2>/dev/null)"
  [ "$id" = null ] && id=""; echo "$id"
}
# ---- Oracle preemptible nodes (docs/ORACLE.md, "Preemptible nodes") --------
# Oracle's documentation says a preemptible instance cannot be stopped, started or rebooted: it exists or it
# is deleted. So "stop" deletes the machine and keeps its boot disk, and "start" makes a new machine from
# that disk. OCI_KEEP_DISK=0 deletes the disk with the machine, also when Oracle reclaims it.
oci_preemptible() { [ "${PROVIDER:-}" = oci ] && [ "${OCI_PREEMPTIBLE:-0}" = 1 ]; }
oci_keep_disk() { if [ "${OCI_KEEP_DISK:-1}" = 0 ]; then echo false; else echo true; fi; }
# The boot disks of this cluster that no machine uses, newest first: "ID AD GB CREATED" per line. Found by the
# pisot-cluster tag, which a boot disk copies from its machine. Returns 1 if anything could not be read,
# so an unreadable list is never taken for "no disk".
oci_kept_disks() {
  local rows id ad gb made att
  rows="$(oci_cli bv boot-volume list --compartment-id "$OCI_COMPARTMENT_ID" --all \
          --query "data[?\"freeform-tags\".\"pisot-cluster\"=='$CLUSTER' && \"lifecycle-state\"=='AVAILABLE'].join(' ', [id, \"availability-domain\", to_string(\"size-in-gbs\"), \"time-created\"]) | join('|', @)" \
          --raw-output 2>/dev/null)" || return 1
  [ -n "$rows" ] && [ "$rows" != null ] || return 0
  while read -r id ad gb made; do
    [ -n "$id" ] || continue
    att="$(oci_cli compute boot-volume-attachment list --compartment-id "$OCI_COMPARTMENT_ID" --availability-domain "$ad" \
           --boot-volume-id "$id" --all --query 'data[?"lifecycle-state"!=`DETACHED`].id | [0]' --raw-output 2>/dev/null)" || return 1
    [ -z "$att" ] || [ "$att" = null ] || continue
    echo "$id $ad $gb $made"
  done < <(tr '|' '\n' <<<"$rows") | sort -k4,4r
  return "${PIPESTATUS[0]}"
}
# Delete the machine of a preemptible node, keeping or deleting its disk as OCI_KEEP_DISK says. Refuses when
# Oracle does not itself call the instance preemptible, so a wrong cluster file cannot delete an on-demand node.
oci_end_preemptible() {
  local how
  how="$(oci_cli compute instance get --instance-id "$(oci_id)" \
         --query 'data."preemptible-instance-config"."preemption-action".type' --raw-output 2>/dev/null)" || how=""
  if [ "$how" != TERMINATE ]; then
    echo "error: $CLUSTER: OCI_PREEMPTIBLE=1, but Oracle does not say this machine is preemptible; not deleting it" >&2
    return 1
  fi
  run oci_cli compute instance terminate --instance-id "$(oci_id)" --preserve-boot-volume "$(oci_keep_disk)" --force >/dev/null
}
# Waits until Oracle says TERMINATED (it detaches the disk before that), up to $1 seconds.
oci_wait_terminated() {
  [ "$DRY_RUN" = 1 ] && return 0
  local end=$(( SECONDS + ${1:-300} ))
  while [ "$SECONDS" -lt "$end" ]; do
    [ "$(oci_raw_state)" = TERMINATED ] && return 0
    sleep "$START_POLL"
  done
  return 1
}
oci_say_kept() {   # one line about the disks left behind, for stop.sh and teardown.sh
  local rows n
  rows="$(oci_kept_disks)" || { warn "$CLUSTER: could not list its kept disks (look with oci_disks.sh $CLUSTER)"; return 0; }
  n="$(grep -c . <<<"$rows")"
  [ "$n" -gt 0 ] || return 0
  say "$CLUSTER: $n kept disk(s), billed until deleted. start.sh $CLUSTER makes a new machine from the newest; oci_disks.sh $CLUSTER --delete removes them"
}
oci_ip() {
  if [ -n "${_CACHED_NODE_IP:-}" ]; then echo "$_CACHED_NODE_IP"; return; fi
  local ip; ip="$(oci_cli compute instance list-vnics --instance-id "$(oci_id)" --query 'data[0]."public-ip"' --raw-output 2>/dev/null)"
  [ "$ip" = null ] && ip=""; echo "$ip"
}
# Arm shapes (Ampere A1/A2/A4). enum_q's long double maths differs there: test runs only
# until a parity test passes (docs/ORACLE.md).
oci_is_arm() { case "$OCI_SHAPE" in VM.Standard.A*|BM.Standard.A*) return 0 ;; *) return 1 ;; esac; }

aws_id() {
  if [ -n "${AWS_NODE_ID:-}" ]; then echo "$AWS_NODE_ID"; return; fi
  if [ -n "${_CACHED_NODE_ID:-}" ]; then echo "$_CACHED_NODE_ID"; return; fi
  aws_cli ec2 describe-instances --filters "Name=tag:pisot-cluster,Values=$CLUSTER" \
    "Name=instance-state-name,Values=pending,running,stopping,stopped" \
    --query 'Reservations[].Instances[].InstanceId' --output text | awk '{print $1}'
}
cache_node_id() {
  [ -n "${_CACHED_NODE_ID:-}" ] && return 0
  local id=""
  case "$PROVIDER" in
    aws) id="$(aws_id)" ;;
    oci) id="$(oci_id)" ;;
  esac
  [ -n "$id" ] && [ "$id" != None ] && [ "$id" != null ] && _CACHED_NODE_ID="$id"
  return 0
}
cache_node_ip() {
  [ -n "${_CACHED_NODE_IP:-}" ] && return 0
  cache_node_id
  local ip=""
  case "$PROVIDER" in
    aws) [ -n "${_CACHED_NODE_ID:-}" ] || return 0
         ip="$(aws_cli ec2 describe-instances --instance-ids "$_CACHED_NODE_ID" \
               --query 'Reservations[0].Instances[0].PublicIpAddress' --output text 2>/dev/null)" ;;
    oci) [ -n "${_CACHED_NODE_ID:-}" ] || return 0
         ip="$(oci_ip)" ;;
  esac
  [ -n "$ip" ] && [ "$ip" != None ] && [ "$ip" != null ] && _CACHED_NODE_IP="$ip"
  return 0
}

# Oracle keeps an instance RUNNING (and bills it) after its guest powers itself off; AWS and Google move
# it to stopped. A node that powers itself off writes a parked marker with by="node" (run.sh park_self) as
# its last act, so "that marker, and no status-feed update since" means the guest is off. Anything unreadable
# counts as not off, so a working node is never reported stopped. PISOT_GUEST_OFF_SEC (120) lets the
# shutdown finish before the answer changes. A node rebuilt under the same name finds the marker its previous
# machine left, so on Oracle only a marker written after this machine was created counts.
guest_parked_off() {
  local u f m made; u="$(parked_uri 2>/dev/null)" || return 1; f="${PISOT_STATUS_S3_URI:-}"
  m="$(aws s3 cp "$u" - --only-show-errors 2>/dev/null)" || return 1
  [ -n "$m" ] || return 1
  aws s3 cp "$f" - --only-show-errors 2>/dev/null | MARKER="$m" OFF_SEC="${PISOT_GUEST_OFF_SEC:-120}" python3 -c '
import gzip, json, os, sys, time
try:
    m = json.loads(os.environ["MARKER"])
    raw = sys.stdin.buffer.read()
    raw = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
    parked, fed = int(m["parked_ts"]), int(json.loads(raw).get("updated_ts") or 0)
    off = m.get("by") == "node" and time.time() - parked > float(os.environ["OFF_SEC"]) and fed <= parked + 30
except Exception:
    off = False
sys.exit(0 if off else 1)' || return 1
  [ "${PROVIDER:-}" = oci ] || return 0
  made="$(oci_cli compute instance get --instance-id "$(oci_id)" --query 'data."time-created"' --raw-output 2>/dev/null)" || return 1
  MARKER="$m" MADE="$made" python3 -c '
import datetime, json, os, sys
try:
    made = datetime.datetime.fromisoformat(os.environ["MADE"].strip().replace("Z", "+00:00")).timestamp()
    ours = int(json.loads(os.environ["MARKER"])["parked_ts"]) >= made
except Exception:
    ours = False
sys.exit(0 if ours else 1)'
}
# The other way an Oracle guest ends up RUNNING but off: it went quiet with no parked marker (the marker
# write is best effort, or something removed it). Proof is then two things together: the node's own status
# feed has not been updated for PISOT_GUEST_SILENT_SEC (900, three missed 5-minute reports), and SSH does
# not answer for PISOT_SILENT_SSH_TRIES probes in a row (12, about a minute, so a node that is only just
# booting has time to answer). Anything unreadable counts as not silent. On success it sets SILENT_AGE_SEC.
guest_silent_off() {
  [ "${PROVIDER:-}" = oci ] && [ "${DRY_RUN:-0}" != 1 ] || return 1
  local f="${PISOT_STATUS_S3_URI:-}"; [ -n "$f" ] || return 1
  local age
  age="$(aws s3 cp "$f" - --only-show-errors 2>/dev/null | python3 -c '
import gzip, json, sys, time
try:
    raw = sys.stdin.buffer.read()
    raw = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
    print(int(time.time() - int(json.loads(raw)["updated_ts"])))
except Exception:
    pass' 2>/dev/null)"
  case "$age" in ""|*[!0-9]*) return 1 ;; esac
  [ "$age" -gt "${PISOT_GUEST_SILENT_SEC:-900}" ] || return 1
  cache_node_ip; [ -n "$(oci_ip)" ] || return 1
  local i
  for ((i = 0; i < ${PISOT_SILENT_SSH_TRIES:-12}; i++)); do
    SSH_CONNECT_TIMEOUT="$SSH_PROBE_TIMEOUT" node_ssh true >/dev/null 2>&1 && return 1
    sleep "$START_POLL"
  done
  SILENT_AGE_SEC="$age"
  return 0
}
# Waits for Oracle to report STOPPED (after a STOP), up to $1 seconds.
oci_wait_stopped() {
  local i
  for ((i = 0; i < ${1:-180}; i += 3)); do
    [ "$(oci_cli compute instance get --instance-id "$(oci_id)" --query 'data."lifecycle-state"' --raw-output 2>/dev/null)" = STOPPED ] && return 0
    sleep 3
  done
  return 1
}

# What Oracle itself says about the instance (RUNNING, STOPPED, ...), empty if it cannot be read.
oci_raw_state() {
  oci_cli compute instance get --instance-id "$(oci_id)" --query 'data."lifecycle-state"' --raw-output 2>/dev/null
}
# True while Oracle still lists the instance RUNNING (and bills it) although its guest is proven off
# (guest_parked_off). After a STOP, Oracle says STOPPED and this is false, though the proof still holds:
# a STOP or START must not be sent on the strength of the proof alone.
oci_running_but_guest_off() {
  [ "${PROVIDER:-}" = oci ] || return 1
  [ "$(oci_raw_state)" = RUNNING ] || return 1
  guest_parked_off
}
# Ends the billing of an Oracle guest that powered itself off (Oracle keeps billing a RUNNING instance, docs/ORACLE.md)
# with an API STOP. The guest is already off, so nothing is lost. Returns 0 if it sent the STOP, 1 if there was
# nothing to do (anything unreadable counts as nothing to do), 2 if the STOP failed.
node_stop_off_guest() {
  cache_node_id
  oci_running_but_guest_off || return 1
  if oci_preemptible; then   # there is no STOP for these: delete the machine, its disk as OCI_KEEP_DISK says
    oci_end_preemptible || return 2
    notify node_action action=delete by="$(ops_by)"
    echo "guest-off: deleted"   # read by watchdog.py, so its log says what was done
    return 0
  fi
  run oci_cli compute instance action --instance-id "$(oci_id)" --action STOP >/dev/null || return 2
  notify node_action action=stop by="$(ops_by)"
  return 0
}

# none | pending | running | stopping | stopped | terminated | (gcp: PROVISIONING STAGING SUSPENDING ...)
# (oci: stopped also covers a RUNNING instance whose guest powered itself off; see guest_parked_off)
node_state() {
  local id st
  case "$PROVIDER" in
    aws) id="${AWS_NODE_ID:-${_CACHED_NODE_ID:-}}"
         if [ -n "$id" ]; then
           st="$(aws_cli ec2 describe-instances --instance-ids "$id" \
                 --query 'Reservations[0].Instances[0].State.Name' --output text 2>/dev/null)" || st=none
         else
           st="$(aws_cli ec2 describe-instances --filters "Name=tag:pisot-cluster,Values=$CLUSTER" \
                 "Name=instance-state-name,Values=pending,running,stopping,stopped" \
                 --query 'Reservations[].Instances[].State.Name' --output text 2>/dev/null | awk '{print $1}')" || st=none
         fi
         [ "$st" = None ] && st=none
         echo "${st:-none}" ;;
    local) local a; a="$(systemctl --user is-active pisot-node 2>/dev/null)"
           if [ "$a" = inactive ] || [ "$a" = failed ] || [ -z "$a" ]; then
             systemctl --user cat pisot-node >/dev/null 2>&1 || { echo none; return; }
           fi
           case "$a" in active|activating|reloading) echo running ;; deactivating) echo stopping ;; *) echo stopped ;; esac ;;
    oci) id="${OCI_NODE_ID:-${_CACHED_NODE_ID:-}}"
         if [ -n "$id" ]; then
           st="$(oci_cli compute instance get --instance-id "$id" --query 'data."lifecycle-state"' --raw-output 2>/dev/null)" || st=""
         else
           st="$(oci_cli compute instance list --compartment-id "$OCI_COMPARTMENT_ID" --display-name "$OCI_INSTANCE" --all \
                 --query 'data[?"lifecycle-state"!=`TERMINATED` && "lifecycle-state"!=`TERMINATING`]."lifecycle-state" | [0]' --raw-output 2>/dev/null)" || st=""
         fi
         [ "$st" = null ] && st=""
         case "$st" in "") echo none ;;
                       RUNNING) if guest_parked_off; then echo stopped; else echo running; fi ;;
                       STOPPED) echo stopped ;;
                       PROVISIONING|STARTING) echo pending ;; STOPPING) echo stopping ;;
                       TERMINATING|TERMINATED) echo terminated ;; *) echo "$st" ;; esac ;;
    gcp) st="$(gcloud compute instances describe "$GCP_INSTANCE" --project "$GCP_PROJECT" --zone "$GCP_ZONE" \
               --format='value(status)' 2>/dev/null)" || st=""
         case "$st" in "") echo none ;; RUNNING) echo running ;; TERMINATED) echo stopped ;;
                       PROVISIONING|STAGING) echo pending ;; STOPPING|SUSPENDING) echo stopping ;; *) echo "$st" ;; esac ;;
  esac
}
# node_state says "none" both when Oracle has no such machine and when the question failed. Before anything is
# created, ask again and tell them apart: none | terminating | unknown | exists.
oci_absence() {
  local st
  st="$(oci_cli compute instance list --compartment-id "$OCI_COMPARTMENT_ID" --display-name "$OCI_INSTANCE" --all \
        --query 'data[?"lifecycle-state"!=`TERMINATED`]."lifecycle-state" | [0]' --raw-output 2>/dev/null)" || { echo unknown; return; }
  case "$st" in ''|null) echo none ;; TERMINATING) echo terminating ;; *) echo exists ;; esac
}
# What node_state prints, except that for an Oracle node reading none or terminated it asks again: none (really no
# machine), terminating, or unknown (a failed read, or a machine the first read missed). Only "none" means "no machine".
node_state_checked() {
  local st; st="$(node_state)"
  if [ "$PROVIDER" = oci ]; then
    case "$st" in none|terminated) st="$(oci_absence)"; [ "$st" != exists ] || st=unknown ;; esac
  fi
  echo "$st"
}
node_exists() { case "$(node_state)" in none|terminated) return 1 ;; *) return 0 ;; esac; }

# A phone notice from the catalog (muse-resume/pipeline/pisot_ntfy.py) for a change an ops script, or
# the orchestrator, makes to a node, so that no change is silent (docs/NOTIFICATIONS.md). It needs the
# cluster file's PISOT_NTFY_TOPIC and/or PISOT_BARK_KEY and is skipped on --dry-run. OPS_NOTIFY=0 turns it off. A failed send
# never fails the action. OPS_NTFY_PY is the sender (the tests replace it).
notify() {  # notify KIND key=value ...
  [ "$DRY_RUN" != 1 ] && [ "${OPS_NOTIFY:-1}" != 0 ] && [ -n "${PISOT_NTFY_TOPIC:-}${PISOT_BARK_KEY:-}" ] || return 0
  # A laptop/orchestrator sender, not a node: its Bark notices delete
  # themselves from a local detached child, which survives here. Failures
  # go to a log file, never /dev/null (docs/NOTIFICATIONS.md).
  local log="${OPS_NOTIFY_LOG:-$HOME/.cache/pisot/notify.log}"
  mkdir -p "$(dirname "$log")" 2>/dev/null || log=/dev/stderr
  PISOT_BARK_SENDER=laptop PISOT_BARK_LOG="$log" \
    python3 "${OPS_NTFY_PY:-$REPO_ROOT/muse-resume/pipeline/pisot_ntfy.py}" "$@" </dev/null >>"$log" 2>&1 || true
}
# Who asked: OPS_ACTION_BY (the orchestrator sets it), else the script that is running.
ops_by() {
  local b="${OPS_ACTION_BY:-$(basename "${0:-ops}")}"
  case "$b" in _|bash|sh|-*|'') b=ops ;; esac
  echo "$b"
}

# An AWS node must not be started while a snapshot-inspection volume is attached to it (docs/SNAPSHOT_INSPECT.md):
# the copy of a root disk has the same label as the node's own, and the node may boot from the copy. The volumes
# are the ones snapshot_volume.py makes, found by its tag key (pisot-snapshot-inspect). The answer is a count; no
# volume id is printed. Exit 0: none attached, or the check itself failed (it warns and starts anyway, because
# the watchdog's restart after a preemption must not stop on a missing permission). Exit 3: refused.
# GUARD_REFUSED_RC is the code the watchdog looks for. Other providers have no such volumes.
GUARD_REFUSED_RC=3
snapshot_volume_guard() {
  [ "${PROVIDER:-}" = aws ] || return 0
  local id n
  id="$(aws_id 2>/dev/null)" || id=""
  if [ -z "$id" ] || [ "$id" = None ]; then return 0; fi     # no instance yet: nothing can be attached
  n="$(aws_cli ec2 describe-volumes --filters "Name=tag-key,Values=pisot-snapshot-inspect" \
         "Name=attachment.instance-id,Values=$id" --query 'length(Volumes)' --output text 2>/dev/null)" || n=""
  case "$n" in
    ''|*[!0-9]*)
      warn "$CLUSTER: could not check for an attached snapshot-inspection volume (needs ec2:DescribeVolumes); starting anyway"
      return 0 ;;
    0) return 0 ;;
  esac
  echo "error: $CLUSTER: not started: $n snapshot-inspection volume(s) still attached to it, and it could boot from the copy." >&2
  echo "       Delete them first: python3 cluster/ops/snapshot_volume.py status, then detach <alias> (docs/SNAPSHOT_INSPECT.md)." >&2
  return "$GUARD_REFUSED_RC"
}

node_start() {
  _node_start_machine "$@" || return $?
  notify node_action action=start by="$(ops_by)"
}
_node_start_machine() {
  ssh_close_master
  _CACHED_NODE_IP=""
  case "$PROVIDER" in
    aws) # A spot machine stopped a moment ago cannot be started until its request has settled
         # (IncorrectSpotRequestState); try again every SPOT_RETRY_SEC seconds (default 5) for up to
         # five minutes in all, so the node starts soon after the request settles.
         cache_node_id
         snapshot_volume_guard || return $?
         local i out n gap="${SPOT_RETRY_SEC:-5}"
         case "$gap" in ''|*[!0-9]*|0) gap=5 ;; esac
         n=$(( (300 + gap - 1) / gap + 1 ))
         for ((i = 1; i <= n; i++)); do
           out="$(run aws_cli ec2 start-instances --instance-ids "$(aws_id)" 2>&1 >/dev/null)" && return 0
           case "$out" in
             *IncorrectSpotRequestState*)
               [ "$i" -lt "$n" ] || break
               [ $(( (i - 1) % 6 )) -ne 0 ] || warn "$CLUSTER: spot request not ready to start yet (try $i of $n); trying again every $gap s, for up to 5 minutes"
               sleep "$gap" ;;
             *) echo "$out" >&2; return 1 ;;
           esac
         done
         echo "$out" >&2; return 1 ;;
    gcp) run gcloud compute instances start "$GCP_INSTANCE" --project "$GCP_PROJECT" --zone "$GCP_ZONE" --quiet ;;
    oci) cache_node_id
         # A guest that powered itself off is still RUNNING to Oracle, which refuses START for it: STOP it
         # first (nothing is lost, the guest is already off), then start it.
         # (GUEST_OFF=1 is start.sh's answer, taken before it removed the parked marker.)
         # (Not when Oracle already says STOPPED, as after node_stop_off_guest: a STOP then fails.)
         if { [ "${GUEST_OFF:-0}" = 1 ] || guest_parked_off; } && [ "$(oci_raw_state)" = RUNNING ]; then
           run oci_cli compute instance action --instance-id "$(oci_id)" --action STOP >/dev/null
           if [ "$DRY_RUN" != 1 ]; then oci_wait_stopped 180 || { echo "$CLUSTER: Oracle did not report STOPPED within 180 s" >&2; return 1; }; fi
         fi
         run oci_cli compute instance action --instance-id "$(oci_id)" --action START >/dev/null ;;
    local) run systemctl --user start --no-block pisot-node ;;
  esac
}
node_stop_cloud() {
  _node_stop_machine "$@" || return $?
  notify node_action action="$(oci_preemptible && echo delete || echo stop)" by="$(ops_by)"
}
_node_stop_machine() {
  ssh_close_master
  _CACHED_NODE_IP=""
  case "$PROVIDER" in
    aws) cache_node_id; run aws_cli ec2 stop-instances --instance-ids "$(aws_id)" >/dev/null ;;
    gcp) run gcloud compute instances stop "$GCP_INSTANCE" --project "$GCP_PROJECT" --zone "$GCP_ZONE" --quiet ;;
    oci) cache_node_id
         if oci_preemptible; then oci_end_preemptible; return; fi
         local act=SOFTSTOP; guest_parked_off && act=STOP   # ACPI (graceful) unless the guest is already off
         run oci_cli compute instance action --instance-id "$(oci_id)" --action "$act" >/dev/null ;;
    local) run systemctl --user stop pisot-node ;;   # no machine to power off; the service is the node
  esac
}
# node_interrupt notice|abrupt: a test of losing a Spot machine in the middle of a job (job.py interrupt, docs/JOBS.md,
# "Interrupting a machine"). `notice` asks the machine to shut down, as the notice before a reclaim does, and it stays
# stopped until someone starts it. `abrupt` cuts the power and the machine boots again by itself. Google Cloud only;
# there is no drain, no parked marker and no wait here. Never use it on a node that is not a test.
node_interrupt() {
  local how="${1:-}"
  case "$how" in notice|abrupt) ;; *) echo "error: node_interrupt: say notice or abrupt" >&2; return 2 ;; esac
  case "$PROVIDER" in
    gcp) ;;
    *) echo "error: node_interrupt: $PROVIDER is not supported yet (Google Cloud only)" >&2; return 2 ;;
  esac
  ssh_close_master
  _CACHED_NODE_IP=""
  case "$how" in
    notice) run gcloud compute instances stop "$GCP_INSTANCE" --project "$GCP_PROJECT" --zone "$GCP_ZONE" --quiet || return $? ;;
    abrupt) run gcloud compute instances reset "$GCP_INSTANCE" --project "$GCP_PROJECT" --zone "$GCP_ZONE" --quiet || return $? ;;
  esac
  # Told only after the command worked, so a failed one sends no notice. The action word is `stop` for both modes
  # (the notice topics know no other); `by` says which kind of interruption it was.
  notify node_action action=stop by="$(ops_by) (interrupt $how)"
}
node_terminate() {
  _node_terminate_machine "$@" || return $?
  notify node_action action=delete by="$(ops_by)"
}
_node_terminate_machine() {
  ssh_close_master
  case "$PROVIDER" in
    aws) cache_node_id; local id sir; id="$(aws_id)"
         sir="$(aws_cli ec2 describe-instances --instance-ids "$id" \
                --query 'Reservations[0].Instances[0].SpotInstanceRequestId' --output text 2>/dev/null)"
         if [ -n "$sir" ] && [ "$sir" != None ]; then
           run aws_cli ec2 cancel-spot-instance-requests --spot-instance-request-ids "$sir" >/dev/null
         fi
         run aws_cli ec2 terminate-instances --instance-ids "$id" >/dev/null ;;
    gcp) run gcloud compute instances delete "$GCP_INSTANCE" --project "$GCP_PROJECT" --zone "$GCP_ZONE" \
           --delete-disks=all --quiet ;;
    oci) cache_node_id; run oci_cli compute instance terminate --instance-id "$(oci_id)" --preserve-boot-volume false --force ;;
    local) run systemctl --user disable --now pisot-node
           run rm -f "$HOME/.config/systemd/user/pisot-node.service" "$LOCAL_DROPIN/test-run.conf"
           run systemctl --user daemon-reload
           case "$HOME/.pisot" in /*/.pisot) run rm -rf "$HOME/.pisot" ;; *) die "refusing to delete odd path" ;; esac ;;
  esac
  _CACHED_NODE_ID=""
  _CACHED_NODE_IP=""
}

node_ssh() {   # node_ssh 'shell command' -- runs as the admin user (ubuntu / your gcloud user)
  local ssh_opts=(-o "ConnectTimeout=${SSH_CONNECT_TIMEOUT:-15}" "${SSH_OPTS[@]}")
  ssh_mux_opts
  case "$PROVIDER" in
    local) bash -c "$1" ;;
    aws) local ip; ip="${_CACHED_NODE_IP:-$(aws_cli ec2 describe-instances --instance-ids "$(aws_id)" \
                     --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)}"
         [ -n "$ip" ] && [ "$ip" != None ] || return 255
         : "${AWS_SSH_KEY:?set AWS_SSH_KEY (path to the private key) in the cluster file}"
         ssh "${ssh_opts[@]}" "${_SSH_MUX[@]}" -i "$AWS_SSH_KEY" "ubuntu@$ip" "$1" ;;
    gcp) gcloud compute ssh "$GCP_INSTANCE" --project "$GCP_PROJECT" --zone "$GCP_ZONE" --quiet \
           --command "$1" -- "${ssh_opts[@]}" ;;
    oci) local ip; ip="$(oci_ip)"; [ -n "$ip" ] || return 255
         : "${OCI_SSH_KEY:?set OCI_SSH_KEY (path to the private key) in the cluster file}"
         ssh "${ssh_opts[@]}" "${_SSH_MUX[@]}" -i "$OCI_SSH_KEY" "ubuntu@$ip" "$1" ;;
  esac
}
node_scp_from() {   # node_scp_from /remote/file /local/dir
  local ssh_opts=(-o "ConnectTimeout=${SSH_CONNECT_TIMEOUT:-15}" "${SSH_OPTS[@]}")
  ssh_mux_opts
  case "$PROVIDER" in
    local) cp "$(bash -c "echo $1")" "$2" ;;
    aws) local ip; ip="${_CACHED_NODE_IP:-$(aws_cli ec2 describe-instances --instance-ids "$(aws_id)" \
                     --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)}"
         scp "${ssh_opts[@]}" "${_SSH_MUX[@]}" -i "$AWS_SSH_KEY" "ubuntu@$ip:$1" "$2" ;;
    gcp) gcloud compute scp --project "$GCP_PROJECT" --zone "$GCP_ZONE" --quiet "$GCP_INSTANCE:$1" "$2" ;;
    oci) scp "${ssh_opts[@]}" "${_SSH_MUX[@]}" -i "$OCI_SSH_KEY" "ubuntu@$(oci_ip):$1" "$2" ;;
  esac
}

# ---- parked: stopped on purpose ---------------------------------------------
# A node stopped with stop.sh (or test.sh end) is "parked": a marker in the status bucket,
# s3://<bucket>/parked/<cluster>.json, tells the orchestrator's watchdog not to start it
# again. start.sh and teardown.sh remove it. Needs PISOT_STATUS_S3_URI (the bucket).
parked_uri() {
  local u="${PISOT_STATUS_S3_URI:-}"; [ -n "$u" ] || return 1
  u="${u#s3://}"; echo "s3://${u%%/*}/parked/$CLUSTER.json"
}
park_node() {  # park_node "why"
  [ "$PROVIDER" = local ] && return 0
  local u; u="$(parked_uri)" || { warn "$CLUSTER: no PISOT_STATUS_S3_URI, so no parked marker: a watchdog may start it again"; return 0; }
  local body; body="$(printf '{"cluster":"%s","parked_ts":%s,"reason":"%s","by":"%s"}' "$CLUSTER" "$(date -u +%s)" "$1" "$(id -un 2>/dev/null || echo ops)")"
  if [ "$DRY_RUN" = 1 ]; then echo "[dry-run] park $CLUSTER: $u"; return 0; fi
  printf '%s\n' "$body" | aws s3 cp - "$u" --content-type application/json --only-show-errors \
    && say "$CLUSTER: parked (the orchestrator leaves it off until start.sh)" \
    || warn "$CLUSTER: could not write the parked marker $u: a watchdog may start it again"
}
unpark_node() {
  [ "$PROVIDER" = local ] && return 0
  local u; u="$(parked_uri)" || return 0
  if [ "$DRY_RUN" = 1 ]; then echo "[dry-run] unpark $CLUSTER: $u"; return 0; fi
  local _t0; _t0="$(_trace_now_ms)"
  aws s3 rm "$u" --only-show-errors >/dev/null 2>&1 || true
  _trace_event unpark "$(( $(_trace_now_ms) - _t0 ))"
}

# ---- the grace period: a node that ran out of work stays up for its data -------------
# A node with nothing left to do waits PISOT_IDLE_GRACE_SEC seconds before it powers itself
# off (cluster/node/README.md, "Running out of work"). It is short: copy results with the job
# (`--copy-results`) rather than counting on this wait to read them by hand. While
# wind_down.py runs, the node is in that wait. grace_guard refuses to power such a node off
# unless --skip-grace was given. A node that cannot be reached is not refused: the guard
# cannot tell, and a stop must still work on a node whose SSH is down.
grace_seconds() {   # prints how long the node has been in its grace period; nothing if it is not
  [ "$PROVIDER" = local ] && return 0
  node_ssh "p=\$(pgrep -f '[p]ython.*wind_down\\.py' | head -n 1); [ -n \"\$p\" ] && ps -o etimes= -p \"\$p\"" 2>/dev/null \
    | tr -d ' \r\n' | grep -E '^[0-9]+$' || true
}
grace_guard() {   # grace_guard "what you were about to do"
  [ "$SKIP_GRACE" = 1 ] && return 0
  [ "$DRY_RUN" = 1 ] && return 0
  local secs; secs="$(grace_seconds)"
  [ -n "$secs" ] || return 0
  die "$CLUSTER: the node is in its grace period (waiting for $((secs / 60)) min $((secs % 60)) s); it ran out of work and powers itself off when the wait ends (a stay_up file pauses it). If you need its data, touch stay_up first. To $1 anyway, add --skip-grace"
}

# ---- waiting ---------------------------------------------------------------
wait_state() {  # wait_state running 300
  [ "$DRY_RUN" = 1 ] && return 0
  local want="$1" secs="$2" end=$(( SECONDS + $2 )) st _t0 _polls=0
  _t0="$(_trace_now_ms)"
  while [ "$SECONDS" -lt "$end" ]; do
    _polls=$((_polls + 1))
    st="$(node_state)"
    if [ "$st" = "$want" ]; then
      _trace_event "wait_state_$want" "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,ok"
      return 0
    fi
    sleep "$START_POLL"
  done
  _trace_event "wait_state_$want" "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,timeout"
  return 1
}
wait_ssh() {
  [ "$DRY_RUN" = 1 ] && return 0
  local end=$(( SECONDS + SSH_WAIT )) _t0 _pt0 _pms _rc _kind _polls=0 _to_ms=$(( (SSH_PROBE_TIMEOUT - 1) * 1000 ))
  _t0="$(_trace_now_ms)"
  while [ "$SECONDS" -lt "$end" ]; do
    _polls=$((_polls + 1)); _pt0="$(_trace_now_ms)"
    cache_node_ip
    if SSH_CONNECT_TIMEOUT="$SSH_PROBE_TIMEOUT" node_ssh true >/dev/null 2>&1; then
      _pms=$(( $(_trace_now_ms) - _pt0 ))
      _trace_event ssh_probe "$_pms" "poll=$_polls,rc=0,ok"
      _trace_event wait_ssh "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,ok"
      return 0
    fi
    _rc=$?; _pms=$(( $(_trace_now_ms) - _pt0 ))
    [ "$_rc" = 255 ] && _CACHED_NODE_IP=""
    if [ "$_pms" -ge "$_to_ms" ] && [ "$_to_ms" -gt 0 ]; then _kind=timeout; elif [ "$_rc" = 255 ]; then _kind=rst_or_no_ip; else _kind=other; fi
    _trace_event ssh_probe "$_pms" "poll=$_polls,rc=$_rc,$_kind"
    sleep "$START_POLL"
  done
  _trace_event wait_ssh "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,timeout"
  return 1
}
wait_service() {
  [ "$DRY_RUN" = 1 ] && return 0
  local end=$(( SECONDS + ${1:-900} )) out st n _t0 _polls=0
  _t0="$(_trace_now_ms)"
  cache_node_ip
  while [ "$SECONDS" -lt "$end" ]; do
    _polls=$((_polls + 1))
    out="$(node_ssh "$SYSTEMCTL show -p ActiveState -p NRestarts pisot-node" 2>/dev/null)"
    st="$(sed -n 's/^ActiveState=//p' <<<"$out" | head -n 1)"
    n="$(sed -n 's/^NRestarts=//p' <<<"$out" | head -n 1)"
    case "$st" in
      active) _trace_event wait_service "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,active"; return 0 ;;
      failed) _trace_event wait_service "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,failed"; return 1 ;;
    esac
    if [ "${n:-0}" -ge 3 ] 2>/dev/null; then
      _trace_event wait_service "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,restarts=$n"
      warn "$CLUSTER: the service keeps failing and restarting"; return 1
    fi
    [ -z "$out" ] && { _CACHED_NODE_IP=""; cache_node_ip; }
    sleep "$START_POLL"
  done
  _trace_event wait_service "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,timeout"
  return 1
}

# Ask the worker to finish what it is doing, then stop the service.
#   patient (default): up to DRAIN_WAIT seconds for in-flight subtasks to finish.
#   short:             the normal 30s drain (same as a cloud preemption).
drain_node() {  # drain_node patient|short
  [ "$DRY_RUN" = 1 ] && { echo "[dry-run] drain $CLUSTER ($1)"; return 0; }
  if [ "$1" = patient ]; then
    node_ssh "$SYSTEMCTL kill --kill-whom=main -s USR1 pisot-node 2>/dev/null; \
              for i in \$(seq 1 $(( DRAIN_WAIT / 3 ))); do $SYSTEMCTL is-active --quiet pisot-node || exit 0; sleep 3; done; exit 1" \
      || warn "$CLUSTER: patient drain did not finish in ${DRAIN_WAIT}s; falling back to a normal stop"
  fi
  node_ssh "$SYSTEMCTL stop pisot-node" || warn "$CLUSTER: could not confirm the service stopped"
}

# Alternative to wait_ssh + wait_service + show_update_line (START_WAIT=node): wait until
# the node says itself that it is up on a boot that began after this start command. The
# node (run.sh) writes s3://<bucket>/queue/up/<node>.json with its boot id, time and commit. No
# SSH needed. Returns 0 on a fresh signal (NODE_UP_COMMIT / NODE_UP_BOOT set), 1 on
# timeout, 2 when there is no PISOT_STATUS_S3_URI. The caller then falls back to SSH.
node_up_uri() {
  local u="${PISOT_STATUS_S3_URI:-}"; [ -n "$u" ] || return 1
  u="${u#s3://}"; echo "s3://${u%%/*}/queue/up/${PISOT_NODE_NAME:-$CLUSTER}.json"
}
wait_node_signal() {  # wait_node_signal START_EPOCH [secs]
  NODE_UP_COMMIT=""; NODE_UP_BOOT=""      # set before the dry-run return: start.sh prints them under `set -u`
  [ "$DRY_RUN" = 1 ] && return 0
  local t0="$1" secs="${2:-$START_NODE_WAIT}" u body ts end _t0 _polls=0 _stale=0
  u="$(node_up_uri)" || return 2
  _t0="$(_trace_now_ms)"; end=$(( SECONDS + secs ))
  while [ "$SECONDS" -lt "$end" ]; do
    _polls=$((_polls + 1))
    body="$(aws s3 cp "$u" - --only-show-errors 2>/dev/null)" || body=""
    if [ -n "$body" ]; then
      ts="$(sed -n 's/.*"up_ts": *\([0-9][0-9]*\).*/\1/p' <<<"$body" | head -n 1)"
      if [ -n "$ts" ] && [ "$ts" -ge $(( t0 - START_NODE_SKEW )) ]; then
        NODE_UP_COMMIT="$(sed -n 's/.*"commit": *"\([^"]*\)".*/\1/p' <<<"$body" | head -n 1)"
        NODE_UP_BOOT="$(sed -n 's/.*"boot_id": *"\([^"]*\)".*/\1/p' <<<"$body" | head -n 1)"
        _trace_event wait_node_signal "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,ok,boot=${NODE_UP_BOOT:0:8},commit=$NODE_UP_COMMIT"
        return 0
      fi
      _stale=$((_stale + 1))
    fi
    sleep "$START_POLL"
  done
  _trace_event wait_node_signal "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,timeout,stale_seen=$_stale"
  return 1
}

# ---- START_PUSH=1: hear the node's "up" as a push (needs START_WAIT=node) ----
# run.sh (PISOT_UP_PUSH=1) sends one ntfy message "up node=<n> boot=<id> ts=<epoch> commit=<c>"
# to the topic "<PISOT_NTFY_TOPIC>-up". push_listen_start opens a curl stream on it BEFORE the
# cloud start, so nothing is missed (and `since=` replays anything just sent). The S3 poll
# (wait_node_signal) still runs as the fallback: it starts after START_PUSH_HEAD seconds, or at
# once if the stream has died. The first fresh answer from either wins. Off unless START_PUSH=1.
PUSH_PID=""; PUSH_FILE=""
push_listen_start() {  # push_listen_start START_EPOCH
  PUSH_PID=""; PUSH_FILE=""
  [ "$START_PUSH" = 1 ] && [ "$START_WAIT" = node ] || return 0
  [ "$DRY_RUN" = 1 ] && return 0
  if [ -z "${PISOT_NTFY_TOPIC:-}" ]; then _trace_event wait_node_push 0 "off,no_topic"; return 0; fi
  if ! command -v "$START_PUSH_CURL" >/dev/null 2>&1; then _trace_event wait_node_push 0 "off,no_curl"; return 0; fi
  PUSH_FILE="$(mktemp)" || { PUSH_FILE=""; return 0; }
  "$START_PUSH_CURL" -sN -m $(( START_NODE_WAIT + 60 )) \
    "$START_PUSH_SERVER/${PISOT_NTFY_TOPIC}-up/json?since=$(( $1 - START_NODE_SKEW ))" \
    >"$PUSH_FILE" 2>/dev/null </dev/null &
  PUSH_PID=$!
}
push_listen_stop() {
  [ -z "$PUSH_PID" ] || { kill "$PUSH_PID" 2>/dev/null; wait "$PUSH_PID" 2>/dev/null; }
  [ -z "$PUSH_FILE" ] || rm -f "$PUSH_FILE"
  PUSH_PID=""; PUSH_FILE=""
}
push_scan() {  # push_scan START_EPOCH: 0 and NODE_UP_* set when the stream holds a fresh message for this node
  [ -n "$PUSH_FILE" ] && [ -s "$PUSH_FILE" ] || return 1
  local name="${PISOT_NODE_NAME:-$CLUSTER}" line msg ts
  while IFS= read -r line; do
    case "$line" in *'"event":"message"'*) ;; *) continue ;; esac
    msg="$(sed -n 's/.*"message":"\([^"]*\)".*/\1/p' <<<"$line")"
    case "$msg" in "up node=$name "*) ;; *) continue ;; esac
    ts="$(sed -n 's/.* ts=\([0-9][0-9]*\).*/\1/p' <<<"$msg")"
    [ -n "$ts" ] && [ "$ts" -ge $(( $1 - START_NODE_SKEW )) ] || continue
    NODE_UP_BOOT="$(sed -n 's/.* boot=\([^ ]*\).*/\1/p' <<<"$msg")"
    NODE_UP_COMMIT="$(sed -n 's/.* commit=\([^ ]*\).*/\1/p' <<<"$msg")"
    return 0
  done < "$PUSH_FILE"
  return 1
}
wait_node_push() {  # wait_node_push START_EPOCH: like wait_node_signal, push first. Sets NODE_UP_VIA=push|s3.
  local t0="$1" end head_end _t0 s3pid="" s3f s3done=0 _polls=0
  _t0="$(_trace_now_ms)"; end=$(( SECONDS + START_NODE_WAIT )); head_end=$(( SECONDS + START_PUSH_HEAD ))
  NODE_UP_COMMIT=""; NODE_UP_BOOT=""; NODE_UP_VIA=""
  s3f="$(mktemp)" || return 1
  while [ "$SECONDS" -lt "$end" ]; do
    _polls=$((_polls + 1))
    if push_scan "$t0"; then
      NODE_UP_VIA=push
      [ -z "$s3pid" ] || { kill "$s3pid" 2>/dev/null; wait "$s3pid" 2>/dev/null; }
      rm -f "$s3f"
      _trace_event wait_node_push "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,push,ok,boot=${NODE_UP_BOOT:0:8},commit=$NODE_UP_COMMIT"
      return 0
    fi
    if [ -z "$s3pid" ] && [ "$s3done" = 0 ] && { [ "$SECONDS" -ge "$head_end" ] || ! kill -0 "$PUSH_PID" 2>/dev/null; }; then
      ( wait_node_signal "$t0" $(( end - SECONDS )) && echo "$NODE_UP_COMMIT $NODE_UP_BOOT" > "$s3f" ) >/dev/null 2>&1 &
      s3pid=$!
    fi
    if [ -n "$s3pid" ] && ! kill -0 "$s3pid" 2>/dev/null; then
      wait "$s3pid" 2>/dev/null; s3pid=""; s3done=1
      if [ -s "$s3f" ]; then
        read -r NODE_UP_COMMIT NODE_UP_BOOT < "$s3f"; NODE_UP_VIA=s3; rm -f "$s3f"
        _trace_event wait_node_push "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,s3_first,ok,boot=${NODE_UP_BOOT:0:8},commit=$NODE_UP_COMMIT"
        return 0
      fi
    fi
    sleep 0.2
  done
  [ -z "$s3pid" ] || { kill "$s3pid" 2>/dev/null; wait "$s3pid" 2>/dev/null; }
  rm -f "$s3f"
  _trace_event wait_node_push "$(( $(_trace_now_ms) - _t0 ))" "polls=$_polls,timeout,s3_started=$s3done"
  return 1
}

show_update_line() {
  [ "$DRY_RUN" = 1 ] && return 0
  node_ssh "$JOURNAL -n 200 --no-pager 2>/dev/null | grep '\[update\]' | tail -n 1" 2>/dev/null || true
}

# ---- argument handling and running several clusters ------------------------
NAMES=()
parse_args() {
  local a
  for a in "$@"; do
    case "$a" in
      --yes|-y) YES=1 ;;         --dry-run) DRY_RUN=1 ;;     --no-wait) NO_WAIT=1 ;;
      --now) NOW=1 ;;            --force) FORCE=1 ;;         --check) CHECK=1 ;;
      --from-disk) FROM_DISK=1 ;;  --delete) DELETE=1 ;;
      --no-archive) NO_ARCHIVE=1 ;;  --skip-grace) SKIP_GRACE=1 ;;
      --expect-commit=*) EXPECT_COMMIT="${a#--expect-commit=}" ;;
      -h|--help) usage; exit 0 ;;
      -*) usage >&2; die "unknown option $a" ;;
      all) mapfile -t NAMES < <(list_clusters) ;;
      *) NAMES+=("$a") ;;
    esac
  done
  [ "${#NAMES[@]}" -gt 0 ] || { usage >&2; die "name at least one cluster ($(list_clusters | paste -sd' ' -))"; }
}

# dispatch FUNCTION: run it for each named cluster (in parallel, output prefixed, when several).
dispatch() {
  local fn="$1" n rc=0 tmp
  if [ "${#NAMES[@]}" -eq 1 ]; then load_cluster "${NAMES[0]}"; "$fn"; return; fi
  [ "$YES" = 1 ] || [ "$DRY_RUN" = 1 ] || die "several clusters at once need --yes (prompts cannot be shared); or name one cluster"
  tmp="$(mktemp -d)"
  for n in "${NAMES[@]}"; do
    ( ( load_cluster "$n"; "$fn" ) </dev/null 2>&1; echo $? > "$tmp/$n.rc" ) | sed -u "s/^/[$n] /" &
  done
  wait
  for n in "${NAMES[@]}"; do [ "$(cat "$tmp/$n.rc" 2>/dev/null || echo 1)" = 0 ] || { echo "[$n] FAILED" >&2; rc=1; }; done
  rm -rf "$tmp"; return $rc
}
