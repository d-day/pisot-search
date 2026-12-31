#!/usr/bin/env bash
# One way to look at, get and give back any node, whatever its provider (docs/ORACLE.md, "Flex nodes").
#   node.sh describe <cluster...|all>
#   node.sh acquire  <cluster...> [--yes] [--no-wait] [--dry-run] [--expect-commit=SHA|main]
#   node.sh release  <cluster...> [--yes] [--no-wait] [--dry-run] [--now] [--skip-grace]
# describe: one line of JSON per node: its state, size and price, and what acquire and release would do. Changes nothing.
# acquire:  a fixed node is started (start.sh). A flex node (NODE_SHAPE=flex) that has no machine and no kept disk
#           is also created (deploy.sh, which shows the plan and asks unless --yes).
# release:  stop.sh: a node that can stop is stopped; an Oracle preemptible one is deleted and its disk kept.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

# NODE_SHAPE in the cluster file: fixed (default) = the machine is made once and started and stopped;
# flex = each acquire may make a new machine. Only Oracle preemptible nodes can be flex today.
check_shape_hint() {
  case "${NODE_SHAPE:-fixed}" in
    fixed) ;;
    flex) oci_preemptible || die "$CLUSTER: NODE_SHAPE=flex needs PROVIDER=oci and OCI_PREEMPTIBLE=1" ;;
    *) die "$CLUSTER: NODE_SHAPE must be fixed or flex" ;;
  esac
}
is_flex() { [ "${NODE_SHAPE:-fixed}" = flex ]; }

# node_state says "none" both when Oracle has no such machine and when the question failed. Before anything is
# created, ask again and tell them apart: none | terminating | unknown | exists.
oci_absence() {
  local st
  st="$(oci_cli compute instance list --compartment-id "$OCI_COMPARTMENT_ID" --display-name "$OCI_INSTANCE" --all \
        --query 'data[?"lifecycle-state"!=`TERMINATED`]."lifecycle-state" | [0]' --raw-output 2>/dev/null)" || { echo unknown; return; }
  case "$st" in ''|null) echo none ;; TERMINATING) echo terminating ;; *) echo exists ;; esac
}

# Sets STATE, KEPT (kept disks: a number, or null when not known or not that kind of node) and GET:
#   nothing | wait | start | create-from-disk | create | deploy-first | release-first | unknown
plan_acquire() {
  local rows
  STATE="$(node_state)"; KEPT=null; GET=unknown
  if [ "$PROVIDER" = oci ]; then
    case "$STATE" in none|terminated) STATE="$(oci_absence)"; [ "$STATE" != exists ] || STATE=unknown ;; esac
  fi
  if oci_preemptible && rows="$(oci_kept_disks)"; then KEPT="$(grep -c . <<<"$rows")"; fi
  case "$STATE" in
    running) GET=nothing ;;
    pending|stopping|terminating) GET=wait ;;
    stopped) if oci_preemptible; then GET=release-first; else GET=start; fi ;;
    none|terminated)
      if ! oci_preemptible; then GET=deploy-first
      elif [ "$KEPT" = null ]; then GET=unknown
      elif [ "$KEPT" -gt 0 ]; then GET=create-from-disk
      elif is_flex; then GET=create
      else GET=deploy-first; fi ;;
  esac
}

plan_release() {   # prints nothing | wait | stop | delete-keep-disk | delete-with-disk | unknown
  case "$STATE" in
    none|terminated) echo nothing ;;
    stopping|terminating) echo wait ;;
    running|pending|stopped)
      if oci_preemptible; then
        if [ "$(oci_keep_disk)" = true ]; then echo delete-keep-disk; else echo delete-with-disk; fi
      elif [ "$STATE" != stopped ] || { [ "$PROVIDER" = oci ] && oci_running_but_guest_off; }; then echo stop
      else echo nothing; fi ;;
    *) echo unknown ;;
  esac
}

# The size the cluster file asks for. Sets SHAPE, VCPUS, MEM_GB, MARKET, HOURLY; null = the file does not say.
node_size() {
  local n
  VCPUS=null; MEM_GB=null; HOURLY="${PISOT_HOURLY_USD:-null}"
  case "$PROVIDER" in
    aws) SHAPE="$AWS_INSTANCE_TYPE"; MARKET="$([ "${AWS_SPOT:-1}" = 1 ] && echo spot || echo on-demand)"
         case "$SHAPE" in *.large) VCPUS=2 ;; *.xlarge) VCPUS=4 ;;
           *.*xlarge) n="${SHAPE##*.}"; n="${n%xlarge}"; [[ "$n" =~ ^[0-9]+$ ]] && VCPUS=$((n * 4)) ;; esac ;;
    gcp) SHAPE="$GCP_MACHINE_TYPE"; MARKET="$([ "${GCP_SPOT:-1}" = 1 ] && echo spot || echo on-demand)"
         n="${SHAPE##*-}"; [[ "$n" =~ ^[0-9]+$ ]] && VCPUS="$n" ;;
    oci) SHAPE="$OCI_SHAPE"; MARKET="$(oci_preemptible && echo preemptible || echo on-demand)"
         if [ -n "${OCI_OCPUS:-}" ]; then
           MEM_GB="${OCI_MEMORY_GB:-$((OCI_OCPUS * 4))}"
           if ! oci_is_arm; then VCPUS=$((OCI_OCPUS * 2)); else case "$SHAPE" in *A1.*) VCPUS="$OCI_OCPUS" ;; esac; fi
           if is_flex || [ "$HOURLY" = null ]; then HOURLY="$(oci_hourly "$OCI_OCPUS" "$MEM_GB" "${OCI_PREEMPTIBLE:-0}")"; fi
         fi ;;
    local) SHAPE=this-machine; MARKET=own; VCPUS="$(nproc)"; HOURLY=0 ;;
  esac
}

do_describe() {
  check_shape_hint; plan_acquire; node_size
  printf '{"cluster":"%s","provider":"%s","state":"%s","node_shape":"%s","shape":"%s","vcpus":%s,"memory_gb":%s,"market":"%s","hourly_usd":%s,"kept_disks":%s,"acquire":"%s","release":"%s"}\n' \
    "$CLUSTER" "$PROVIDER" "$STATE" "${NODE_SHAPE:-fixed}" "$SHAPE" "$VCPUS" "$MEM_GB" "$MARKET" "$HOURLY" "$KEPT" "$GET" "$(plan_release)"
}

# The options that were given, for the script that does the work.
pass_on() {
  FLAGS=()
  [ "$YES" = 1 ] && FLAGS+=(--yes);        [ "$NO_WAIT" = 1 ] && FLAGS+=(--no-wait)
  [ "$DRY_RUN" = 1 ] && FLAGS+=(--dry-run); [ "$NOW" = 1 ] && FLAGS+=(--now)
  [ "$SKIP_GRACE" = 1 ] && FLAGS+=(--skip-grace)
  [ -n "$EXPECT_COMMIT" ] && FLAGS+=("--expect-commit=$EXPECT_COMMIT")
  return 0
}

do_acquire() {
  check_shape_hint; pass_on
  if is_flex; then
    plan_acquire
    case "$GET" in
      unknown) die "$CLUSTER: could not read its state or its kept disks; nothing created" ;;
      wait) [ "$STATE" = pending ] || die "$CLUSTER: its old machine is still going away; try again in a minute" ;;
      create)
        say "$CLUSTER: no machine and no kept disk; making a new one"
        bash "$OPS_DIR/deploy.sh" "$CLUSTER" "${FLAGS[@]}" || return $?
        unpark_node; return 0 ;;
    esac
  fi
  bash "$OPS_DIR/start.sh" "$CLUSTER" "${FLAGS[@]}"
}

do_release() { check_shape_hint; pass_on; bash "$OPS_DIR/stop.sh" "$CLUSTER" "${FLAGS[@]}"; }

VERB="${1:-}"; [ $# -eq 0 ] || shift
case "$VERB" in
  describe)
    parse_args "$@"
    pids=(); rc=0   # side by side, one plain JSON line each
    for n in "${NAMES[@]}"; do ( load_cluster "$n"; do_describe ) </dev/null & pids+=($!); done
    for p in "${pids[@]}"; do wait "$p" || rc=1; done
    exit "$rc" ;;
  acquire|release)
    for a in "$@"; do [ "$a" != all ] || die "$VERB: name the nodes; it does not take all"; done
    parse_args "$@"; dispatch "do_$VERB" ;;
  -h|--help) usage ;;
  *) usage >&2; die "say describe, acquire or release first" ;;
esac
