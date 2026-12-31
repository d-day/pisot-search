#!/usr/bin/env bash
# One way to look at, get and give back any node, whatever its provider (docs/ORACLE.md, "Flex nodes").
#   node.sh describe <cluster...|all>
#   node.sh acquire  <cluster...> [--yes] [--no-wait] [--dry-run] [--expect-commit=SHA|main]
#                    [--memory-gb N] [--vcpus "64 32"] [--max-hourly USD]
#   node.sh release  <cluster...> [--yes] [--no-wait] [--dry-run] [--now] [--skip-grace]
# describe: one line of JSON per node: its state, size and price, and what acquire and release would do. Changes nothing.
# acquire:  a fixed node is started (start.sh). A flex node (NODE_SHAPE=flex) that has no machine is made on a FRESH
#           disk by the shape finder: size, then shape, then domain, as the cluster file lists them, until Oracle
#           accepts one (deploy.sh makes each try). Old kept disks are left alone. The three options narrow the
#           file (--max-hourly can only lower it); a fixed node ignores them. Exit 0: running, already running or
#           created. 3: every choice was refused for capacity or quota, nothing created. 4: the account
#           limit refused even the smallest size in every domain tried, nothing created. 1: anything
#           else, including "could not tell" (then do not assume nothing was created).
# release:  stop.sh: a node that can stop is stopped; an Oracle preemptible one is deleted and its disk kept.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,/^set -/p' "${BASH_SOURCE[0]}" | sed '$d' | sed 's/^# \{0,1\}//'; }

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

# Sets STATE, KEPT (kept disks: a number, or null when not known or not that kind of node) and GET:
#   nothing | wait | start | create-from-disk | create | deploy-first | release-first | unknown
plan_acquire() {
  local rows
  STATE="$(node_state_checked)"; KEPT=null; GET=unknown
  if oci_preemptible && rows="$(oci_kept_disks)"; then KEPT="$(grep -c . <<<"$rows")"; fi
  case "$STATE" in
    running) GET=nothing ;;
    pending|stopping|terminating) GET=wait ;;
    stopped) if oci_preemptible; then GET=release-first; else GET=start; fi ;;
    none|terminated)
      if ! oci_preemptible; then GET=deploy-first
      elif [ "$KEPT" = null ]; then GET=unknown
      elif is_flex; then GET=create          # a fresh disk, whatever kept disks there are (they are left alone)
      elif [ "$KEPT" -gt 0 ]; then GET=create-from-disk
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

# A flex node that has a machine: its shape, size and price are read from the machine, not from the cluster file.
# Anything Oracle does not answer stays null, never the file's value.
flex_live_size() {
  local id row o m
  SHAPE=""; VCPUS=null; MEM_GB=null; HOURLY=null
  id="$(oci_id)"; [ -n "$id" ] || return 0
  row="$(oci_cli compute instance get --instance-id "$id" \
         --query 'data.[shape,"shape-config".ocpus,"shape-config"."memory-in-gbs"] | join(`" "`, [to_string(@[0]), to_string(@[1]), to_string(@[2])])' \
         --raw-output 2>/dev/null)" || return 0
  read -r SHAPE o m <<<"$row"
  [[ "$o" =~ ^[0-9]+(\.[0-9]+)?$ ]] && [[ "$m" =~ ^[0-9]+(\.[0-9]+)?$ ]] || { SHAPE=""; return 0; }
  VCPUS="$(awk -v o="$o" 'BEGIN { printf "%d", o * 2 }')"; MEM_GB="$(awk -v m="$m" 'BEGIN { printf "%d", m }')"
  HOURLY="$(oci_hourly "$o" "$m" 1 "$SHAPE")"
}

json_str() { if [ -n "$1" ]; then printf '"%s"' "$1"; else printf null; fi; }

do_describe() {
  check_shape_hint; plan_acquire; node_size
  local extra=""
  if is_flex; then
    case "$STATE" in running|pending|stopped|stopping) flex_live_size ;; esac
    local fv="" v mem="${FLEX_MEMORY_GB:-}" mh="${FLEX_MAX_HOURLY_USD:-}"
    for v in ${FLEX_VCPUS:-}; do [[ "$v" =~ ^[0-9]+$ ]] && fv+="${fv:+,}$v"; done
    [[ "$mem" =~ ^[0-9]+$ ]] || mem=null; [[ "$mh" =~ ^[0-9]+(\.[0-9]+)?$ ]] || mh=null
    extra=",\"flex_vcpus\":[$fv],\"flex_memory_gb\":$mem,\"max_hourly_usd\":$mh"
  fi
  printf '{"cluster":"%s","provider":"%s","state":"%s","node_shape":"%s","shape":%s,"vcpus":%s,"memory_gb":%s,"market":"%s","hourly_usd":%s,"kept_disks":%s,"acquire":"%s","release":"%s"%s}\n' \
    "$CLUSTER" "$PROVIDER" "$STATE" "${NODE_SHAPE:-fixed}" "$(json_str "$SHAPE")" "$VCPUS" "$MEM_GB" "$MARKET" "$HOURLY" "$KEPT" "$GET" "$(plan_release)" "$extra"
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

# ---- the shape finder (NODE_SHAPE=flex) ------------------------------------------------------------------
# Memory a flex shape allows per OCPU (Oracle: 1 to 64 GB per OCPU on the E-series; not verified against the live
# docs). A shape not listed is skipped, which also leaves out every Arm shape.
flex_gb_per_ocpu_max() { case "$1" in VM.Standard.E[3-6].Flex) echo 64 ;; *) echo "" ;; esac; }
flex_is_num() { [[ "$1" =~ ^[0-9]+$ ]] && [ "$1" -gt 0 ]; }
flex_not_above() { awk -v p="$1" -v m="$2" 'BEGIN { exit !(p + 0 <= m + 0) }'; }   # p <= m
flex_lower_of() { awk -v a="$1" -v b="$2" 'BEGIN { print (a + 0 <= b + 0) ? a : b }'; }

# Reads the cluster file and the options. Sets F_SHAPES, F_SIZES (vCPU), F_MEM, F_MAXH and F_ADS.
flex_settings() {
  local v n; F_SHAPES=(); F_SIZES=(); F_ADS=()
  read -r -a F_SHAPES <<<"${FLEX_SHAPES:-$OCI_SHAPE}"
  [ "${#F_SHAPES[@]}" -gt 0 ] || die "$CLUSTER: FLEX_SHAPES is empty"
  local want; read -r -a want <<<"${ASK_VCPUS:-}"
  local filev; read -r -a filev <<<"${FLEX_VCPUS:-32}"
  for v in "${filev[@]}"; do [[ "$v" =~ ^[0-9]+$ ]] && [ "$v" -gt 0 ] && [ $((v % 2)) = 0 ] || die "$CLUSTER: FLEX_VCPUS must be even whole numbers, got '$v'"; done
  if [ "${#want[@]}" -gt 0 ]; then   # the option narrows: only sizes the file lists, in the option's order
    for v in "${want[@]}"; do
      [[ "$v" =~ ^[0-9]+$ ]] || die "--vcpus must be whole numbers, got '$v'"
      for n in "${filev[@]}"; do [ "$n" = "$v" ] && { F_SIZES+=("$v"); break; }; done
    done
    [ "${#F_SIZES[@]}" -gt 0 ] || die "$CLUSTER: none of --vcpus \"$ASK_VCPUS\" is in the cluster file's FLEX_VCPUS \"${FLEX_VCPUS:-32}\"; nothing created"
  else F_SIZES=("${filev[@]}"); fi
  case "${PISOT_STATUS_S3_URI:-}" in s3://*/*) ;; *) die "$CLUSTER: a flex node needs PISOT_STATUS_S3_URI (its spend is read back from its own status feed); nothing created" ;; esac
  F_MEM="${FLEX_MEMORY_GB:-64}"
  flex_is_num "$F_MEM" || die "$CLUSTER: FLEX_MEMORY_GB must be a whole number"
  if [ -n "$ASK_MEM" ]; then
    flex_is_num "$ASK_MEM" || die "--memory-gb must be a whole number"
    [ "$ASK_MEM" -le "$F_MEM" ] || F_MEM="$ASK_MEM"   # a job can only raise the memory
  fi
  F_MAXH="${FLEX_MAX_HOURLY_USD:-}"
  [[ "$F_MAXH" =~ ^[0-9]+(\.[0-9]+)?$ ]] || die "$CLUSTER: FLEX_MAX_HOURLY_USD is required for a flex node (a price per hour, e.g. 0.70); nothing created"
  if [ -n "$ASK_MAXH" ]; then
    [[ "$ASK_MAXH" =~ ^[0-9]+(\.[0-9]+)?$ ]] || die "--max-hourly must be a price per hour"
    flex_not_above "$ASK_MAXH" "$F_MAXH" || say "$CLUSTER: --max-hourly $ASK_MAXH is above the file's $F_MAXH; the file's limit stays"
    F_MAXH="$(flex_lower_of "$ASK_MAXH" "$F_MAXH")"
  fi
  read -r -a F_ADS <<<"${FLEX_ADS:-}"
  for v in "${F_ADS[@]}"; do flex_is_num "$v" || die "$CLUSTER: FLEX_ADS must be domain numbers, got '$v'"; done
}

# The domains of the region, in Oracle's order, as lines "NUMBER NAME". Unreadable = failure (nothing is tried).
flex_domains() {
  local names n i=0
  names="$(oci_cli iam availability-domain list --compartment-id "$OCI_COMPARTMENT_ID" \
           --query 'data[].name | join(`|`, @)' --raw-output 2>/dev/null)" || return 1
  [ -n "$names" ] && [ "$names" != null ] || return 1
  while IFS= read -r n; do
    [ -n "$n" ] || continue; i=$((i + 1))
    local num; num="$(sed -n 's/.*-AD-\([0-9][0-9]*\)$/\1/Ip' <<<"$n")"
    echo "${num:-$i} $n"
  done < <(tr '|' '\n' <<<"$names")
}

# The free core quota of one shape in one domain: a number, or "unknown". Unreadable is never zero.
declare -A QUOTA_SEEN=()
flex_quota() {   # flex_quota SHAPE AD_NAME: sets QUOTA
  local key="$1|$2" f v
  if [ -n "${QUOTA_SEEN[$key]:-}" ]; then QUOTA="${QUOTA_SEEN[$key]}"; return; fi
  QUOTA=unknown
  if [ "${FLEX_QUOTA_CHECK:-1}" = 1 ]; then
    f="$(tr 'A-Z' 'a-z' <<<"$1")"; f="${f#vm.}"; f="${f%.flex}"; f="${f/./-}"   # vm.standard.e4.flex -> standard-e4
    v="$(oci_cli limits resource-availability get --service-name compute --limit-name "$f-core-count" \
         --compartment-id "$OCI_COMPARTMENT_ID" --availability-domain "$2" --query 'data.available' --raw-output 2>/dev/null)" || v=""
    [[ "$v" =~ ^[0-9]+(\.[0-9]+)?$ ]] && QUOTA="${v%.*}"
  fi
  QUOTA_SEEN[$key]="$QUOTA"
}

# One line per attempt, kept in a temp file and shown in the public status file (cluster/ops/flex_status.py).
flex_note() {   # flex_note SHAPE VCPUS MEM AD_NUMBER HOURLY OUTCOME
  printf '{"ts":%s,"shape":"%s","vcpus":%s,"memory_gb":%s,"ad":%s,"hourly_usd":%s,"outcome":"%s"}\n' \
    "$(date -u +%s)" "$1" "$2" "$3" "$4" "$5" "$6" >> "$ATT_FILE"
}
flex_status() {   # flex_status STATE [SHAPE VCPUS MEM HOURLY]: display only, a failed write only warns
  [ "$DRY_RUN" != 1 ] || return 0
  local uri="${PISOT_STATUS_S3_URI:-}"
  [ -n "$uri" ] || { warn "$CLUSTER: no PISOT_STATUS_S3_URI, so no status_flex file is written"; return 0; }
  local m=(); [ -n "${2:-}" ] && m=(--shape "$2" --vcpus "$3" --memory-gb "$4" --hourly-usd "$5")
  python3 "$OPS_DIR/flex_status.py" write --uri "$uri" --cluster "$CLUSTER" --state "$1" --attempts-file "${ATT_FILE:-}" "${m[@]}" \
    </dev/null || warn "$CLUSTER: the status_flex file was not written (display only)"
  return 0
}

# Exactly one launch at a time for one node, on this machine (another machine is covered by the absence check
# before every launch, not by this lock).
flex_lock() {
  [ "$DRY_RUN" != 1 ] || return 0
  command -v flock >/dev/null 2>&1 || { warn "$CLUSTER: flock is missing, so two acquires at once on this machine are not prevented"; return 0; }
  local f="${PISOT_LOCK_DIR:-${TMPDIR:-/tmp}}/pisot-flex-$CLUSTER.lock"
  { exec 9>"$f"; } 2>/dev/null || { warn "$CLUSTER: cannot write $f, so two acquires at once are not prevented"; return 0; }
  flock -n 9 || die "$CLUSTER: another acquire for this node is running; not starting a second launch"
}

# size, then shape, then domain. Returns 0 created, 3 every choice refused, 4 the account limit refused the smallest size everywhere, 1 anything else.
flex_acquire() {
  flex_settings
  local doms d num name shape v mem ocpus price cap
  doms="$(flex_domains)" || die "$CLUSTER: could not read the availability domains; nothing created"
  local -a CAND=() skipped=()
  local ads=() ; if [ "${#F_ADS[@]}" -gt 0 ]; then ads=("${F_ADS[@]}"); else while read -r num name; do ads+=("$num"); done <<<"$doms"; fi
  for v in "${F_SIZES[@]}"; do
    ocpus=$((v / 2)); mem="$F_MEM"; [ "$mem" -ge "$ocpus" ] || mem="$ocpus"   # at least 1 GB per OCPU
    for shape in "${F_SHAPES[@]}"; do
      cap="$(flex_gb_per_ocpu_max "$shape")"
      if [ -z "$cap" ]; then skipped+=("$shape: not a shape this finder knows (Arm and unknown shapes are left out)"); continue; fi
      if [ "$mem" -gt $((ocpus * cap)) ]; then skipped+=("$shape $v vCPU: $mem GB is more than $cap GB per OCPU allows"); continue; fi
      price="$(oci_hourly "$ocpus" "$mem" 1 "$shape")"
      if ! flex_not_above "$price" "$F_MAXH"; then skipped+=("$shape $v vCPU: \$$price/h is over the \$$F_MAXH/h limit"); continue; fi
      for num in "${ads[@]}"; do
        name="$(awk -v n="$num" '$1 == n { print $2 }' <<<"$doms")"
        if [ -z "$name" ]; then skipped+=("domain $num: this region has no such domain"); continue; fi
        CAND+=("$shape|$v|$ocpus|$mem|$num|$name|$price")
      done
    done
  done
  for d in "${skipped[@]+"${skipped[@]}"}"; do say "$CLUSTER: skipped: $d"; done
  if [ "${#CAND[@]}" -eq 0 ]; then
    warn "$CLUSTER: no size, shape and domain is left to try (price limit \$$F_MAXH/h, memory ${F_MEM} GB); nothing created"
    return 1
  fi
  local hi=0; for d in "${CAND[@]}"; do IFS='|' read -r shape v ocpus mem num name price <<<"$d"; flex_not_above "$price" "$hi" || hi="$price"; done
  say "$CLUSTER: shape finder: ${#CAND[@]} choice(s), $(sed 's/ /, /g' <<<"${F_SIZES[*]}") vCPU, ${F_SHAPES[*]}, memory ${F_MEM} GB, at most \$$hi/h (limit \$$F_MAXH/h); preemptible"
  if [ "$DRY_RUN" = 1 ]; then   # nothing is launched, asked or written: only the order that a real run would use
    local i=0
    for d in "${CAND[@]}"; do
      IFS='|' read -r shape v ocpus mem num name price <<<"$d"; i=$((i + 1))
      say "$CLUSTER: would try $i: $shape, $v vCPU, $mem GB, domain $num, \$$price/h"
    done
    say "$CLUSTER: dry run: nothing was launched and no status file was written"
    return 0
  fi
  confirm "Try them in this order and keep the first one Oracle accepts?" || die "aborted"

  flex_lock
  if [ "$DRY_RUN" != 1 ] && [ -n "${PISOT_STATUS_S3_URI:-}" ]; then
    python3 "$OPS_DIR/flex_status.py" prior --uri "$PISOT_STATUS_S3_URI" --cluster "$CLUSTER" > "$ATT_FILE" 2>/dev/null </dev/null || : > "$ATT_FILE"
  fi
  flex_status searching

  # Account limit (amendment 2): two Oracle messages that look like "no machine at all" but a smaller size can still be
  # accepted. After one at size S, every choice of size S or larger is skipped. At the smallest size, each domain not yet
  # tried is tried once with the first shape, then the search stops. Exit 4 only if the smallest size was refused this
  # way everywhere it was tried.
  local smin="" smin_shape="" smin_al=0 smin_tried=0 smin_lock=0 al_min="" cs
  declare -A smin_dom=()
  for c in "${CAND[@]}"; do IFS='|' read -r shape v _ <<<"$c"; if [ -z "$smin" ] || [ "$v" -lt "$smin" ]; then smin="$v"; smin_shape="$shape"; fi; done
  local out rc res ab refused=0 limit_only=1 tried=0 c
  for c in "${CAND[@]}"; do
    IFS='|' read -r shape v ocpus mem num name price <<<"$c"
    if [ -n "$al_min" ] && [ "$v" != "$smin" ] && [ "$v" -ge "$al_min" ]; then continue; fi   # that size or larger: account limit
    if [ "$v" = "$smin" ] && [ "$smin_lock" = 1 ]; then
      if [ "$shape" != "$smin_shape" ] || [ -n "${smin_dom[$num]:-}" ]; then continue; fi
    fi
    flex_quota "$shape" "$name"
    if [ "$QUOTA" != unknown ] && [ "$QUOTA" -lt "$ocpus" ]; then
      say "$CLUSTER: skipped: $shape $v vCPU in domain $num: only $QUOTA OCPU of quota is free (quota reads have not predicted Oracle's answers; FLEX_QUOTA_CHECK=0 turns this skip off)"; continue
    fi
    # Never two launches for one node: right before each one, ask Oracle again.
    ab="$(oci_absence)"
    if [ "$ab" != none ]; then
      warn "$CLUSTER: Oracle now says: $ab. Not launching another machine; look with describe before trying again"
      flex_status error; return 1
    fi
    tried=$((tried + 1)); [ "$v" != "$smin" ] || { smin_tried=$((smin_tried + 1)); smin_dom[$num]=1; }
    say "$CLUSTER: trying $shape, $v vCPU, $mem GB, domain $num, \$$price/h"
    out="$(FLEX_PICK_SHAPE="$shape" FLEX_PICK_OCPUS="$ocpus" FLEX_PICK_MEM="$mem" FLEX_PICK_AD="$name" FLEX_PICK_HOURLY="$price" \
           bash "$OPS_DIR/deploy.sh" "$CLUSTER" "${FLAGS[@]}" $([ "$YES" = 1 ] || echo --yes) 2>&1)"; rc=$?
    sed 's/^/    /' <<<"$out"
    res="$(sed -n 's/^launch-result: //p' <<<"$out" | tail -1)"
    if [ "$rc" = 0 ]; then
      flex_note "$shape" "$v" "$mem" "$num" "$price" created
      say "$CLUSTER: created: $shape, $v vCPU, $mem GB, about \$$price/h"
      flex_status created "$shape" "$v" "$mem" "$price"
      unpark_node; return 0
    fi
    case "$res" in
      capacity) flex_note "$shape" "$v" "$mem" "$num" "$price" no_capacity; refused=$((refused + 1)); limit_only=0
                say "$CLUSTER: Oracle has no capacity for that; next choice" ;;
      account_limit) flex_note "$shape" "$v" "$mem" "$num" "$price" account_limit
                refused=$((refused + 1))
                if [ -z "$al_min" ] || [ "$v" -lt "$al_min" ]; then al_min="$v"; fi
                if [ "$v" = "$smin" ]; then smin_al=$((smin_al + 1)); smin_lock=1; fi
                say "$CLUSTER: Oracle refused it for the account limit; skipping $v vCPU and larger" ;;
      limit)    flex_note "$shape" "$v" "$mem" "$num" "$price" limit; refused=$((refused + 1))
                say "$CLUSTER: Oracle refused it for a limit or quota; next choice" ;;
      *)  # Not a clear refusal (timeout, auth, network, anything else): the machine may exist. Ask Oracle, say what it
          # answers, and stop either way. The rule: never go on to the next choice
          # after an unclear failure, even when Oracle then says "none" (that answer can lag behind a launch in progress).
          flex_note "$shape" "$v" "$mem" "$num" "$price" error
          ab="$(oci_absence)"
          case "$ab" in
            none) warn "$CLUSTER: the launch failed for a reason that is not a refusal, and Oracle shows no machine. Stopping here without trying the next choice; nothing created" ;;
            *) warn "$CLUSTER: the launch did not end cleanly and Oracle says: $ab. Stopping with nothing more launched. A machine may exist: look with describe" ;;
          esac
          flex_status error; return 1 ;;
    esac
  done
  if [ "$smin_al" -gt 0 ] && [ "$smin_al" = "$smin_tried" ]; then
    warn "$CLUSTER: Oracle refused the smallest size ($smin vCPU) for the account limit in every domain tried ($smin_tried); nothing created"
    flex_status account_limit; return 4
  fi
  if [ "$tried" = 0 ]; then warn "$CLUSTER: every choice was skipped for a quota that is used up; nothing created"; flex_status no_capacity; return 3; fi
  warn "$CLUSTER: Oracle refused all $refused choice(s) ($([ "$limit_only" = 1 ] && echo 'limit or quota' || echo 'no capacity or limit')); nothing created"
  flex_status no_capacity; return 3
}

do_acquire() {
  check_shape_hint; pass_on
  if ! is_flex && { [ -n "$ASK_MEM" ] || [ -n "$ASK_VCPUS" ] || [ -n "$ASK_MAXH" ]; }; then
    say "$CLUSTER: fixed node: --memory-gb, --vcpus and --max-hourly do not apply and are ignored"
  fi
  if is_flex; then
    plan_acquire
    case "$GET" in
      unknown) die "$CLUSTER: could not read its state or its kept disks; nothing created" ;;
      wait) [ "$STATE" = pending ] || die "$CLUSTER: its old machine is still going away; try again in a minute" ;;
      create)
        if [ "$KEPT" != null ] && [ "$KEPT" -gt 0 ]; then
          say "$CLUSTER: $KEPT kept disk(s) are left alone (nothing here deletes a disk); the new machine starts on a fresh disk"
        fi
        say "$CLUSTER: no machine; making a new one"
        ATT_FILE="$(mktemp)"; flex_acquire; local rc=$?; rm -f "$ATT_FILE"; return "$rc" ;;
    esac
  fi
  bash "$OPS_DIR/start.sh" "$CLUSTER" "${FLAGS[@]}"
}

do_release() {
  check_shape_hint; pass_on
  bash "$OPS_DIR/stop.sh" "$CLUSTER" "${FLAGS[@]}"; local rc=$?
  if [ "$rc" = 0 ] && is_flex; then
    ATT_FILE="$(mktemp)"
    [ "$DRY_RUN" = 1 ] || [ -z "${PISOT_STATUS_S3_URI:-}" ] || \
      python3 "$OPS_DIR/flex_status.py" prior --uri "$PISOT_STATUS_S3_URI" --cluster "$CLUSTER" > "$ATT_FILE" 2>/dev/null </dev/null || : > "$ATT_FILE"
    flex_status released; rm -f "$ATT_FILE"
  fi
  return "$rc"
}

# acquire's own options (a value follows each), taken out before the common ones are read.
ASK_MEM=""; ASK_VCPUS=""; ASK_MAXH=""; ARGS=()
take_flex_options() {
  ARGS=()
  while [ $# -gt 0 ]; do
    case "$1" in
      --memory-gb|--vcpus|--max-hourly)
        [ $# -ge 2 ] || die "$1 needs a value"
        case "$1" in --memory-gb) ASK_MEM="$2" ;; --vcpus) ASK_VCPUS="$2" ;; *) ASK_MAXH="$2" ;; esac; shift 2 ;;
      --memory-gb=*) ASK_MEM="${1#*=}"; shift ;;
      --vcpus=*) ASK_VCPUS="${1#*=}"; shift ;;
      --max-hourly=*) ASK_MAXH="${1#*=}"; shift ;;
      *) ARGS+=("$1"); shift ;;
    esac
  done
}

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
    if [ "$VERB" = acquire ]; then take_flex_options "$@"; set -- "${ARGS[@]+"${ARGS[@]}"}"; fi
    parse_args "$@"; dispatch "do_$VERB" ;;
  -h|--help) usage ;;
  *) usage >&2; die "say describe, acquire or release first" ;;
esac
