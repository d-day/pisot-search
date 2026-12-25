#!/usr/bin/env bash
# Offline test of oci_burst.sh: `oci` (and the ssh/aws the ops scripts would call) are stubs
# that log their calls, so nothing touches a real account. teardown.sh is replaced by a logger:
# the real one is covered by test_ops.sh.
#   bash cluster/ops/test_oci_burst.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/ops/clusters" "$T/bin" "$T/home"
cp "$HERE"/*.sh "$T/ops/"; cp "$HERE/../run_about.py" "$T/"; mkdir -p "$T/cluster"; ln -s "$T/ops" "$T/cluster/ops" 2>/dev/null
LOG="$T/calls.log"; : > "$T/limfail"; : > "$LOG"; : > "$T/launched"; : > "$T/capfail"; : > "$T/hardfail"
cat > "$T/ops/teardown.sh" <<'STUB'
#!/bin/bash
echo "teardown $*" >> "$(dirname "$0")/../teardown.log"
STUB

# Quota like the real account: E5 13 OCPU per AD but none in AD-3, E3 16, Standard3 10.
cat > "$T/bin/oci" <<STUB
#!/bin/bash
echo "oci \$*" >> "$LOG"
arg() { local k="\$1"; shift; while [ \$# -gt 0 ]; do [ "\$1" = "\$k" ] && { echo "\$2"; return; }; shift; done; }
case "\$*" in
  *"availability-domain list"*) printf '[\n  "AD-1",\n  "AD-2",\n  "AD-3"\n]\n' ;;
  *"resource-availability get"*)
     if [ -s "$T/limfail" ] && [ "\$(cat "$T/limfail")" -gt 0 ]; then echo \$(( \$(cat "$T/limfail") - 1 )) > "$T/limfail"; echo "ServiceError: NotAuthenticated" >&2; exit 1; fi
     lim="\$(arg --limit-name "\$@")"; ad="\$(arg --availability-domain "\$@")"
     case "\$lim" in
       standard-e5-core-count) [ "\$ad" = AD-3 ] && echo 0 || echo 13 ;;
       standard-e3-core-ad-count) echo 16 ;;
       standard3-core-count) echo 10 ;;
       *) echo 0 ;;
     esac ;;
  *"compute image list"*) echo ocid1.image.test ;;
  *"compute instance launch"*)
     n="\$(arg --display-name "\$@")"
     if [ -s "$T/limitmax" ] && [ "\$(arg --shape-config "\$@" | sed -E 's/.*"ocpus":([0-9]+).*/\\1/')" -gt "\$(cat "$T/limitmax")" ]; then echo '"code": "LimitExceeded", "message": "Your resource creation limit has been reached. please upgrade to a Pay As You Go"' >&2; exit 1; fi
     if grep -qx "\$n" "$T/hardfail"; then echo "ServiceError: NotAuthorizedOrNotFound" >&2; exit 1; fi
     if grep -qx "\$n" "$T/capfail"; then echo "ServiceError: Out of host capacity." >&2; exit 1; fi
     echo "\$n" >> "$T/launched"; echo "ocid1.instance.\$n" ;;
  *"compute instance list "*'."lifecycle-state" | [0]'*)
     n="\$(arg --display-name "\$@")"; grep -qx "\$n" "$T/launched" && echo RUNNING || echo null ;;
  *"compute instance list "*)
     n="\$(arg --display-name "\$@")"; grep -qx "\$n" "$T/launched" && echo "ocid1.instance.\$n" || echo null ;;
  *"compute instance get"*"time-created"*) echo "\$(date -u -d '5 hours ago' +%Y-%m-%dT%H:%M:%S).000000+00:00" ;;
  *"compute instance get"*) echo RUNNING ;;
esac
STUB
printf '#!/bin/bash\necho "ssh $*" >> "%s"\n' "$LOG" > "$T/bin/ssh"
# aws keeps the body written to the dashboard's config hint (s3 cp - <uri>) and reads its stdin
cat > "$T/bin/aws" <<STUB
#!/bin/bash
echo "aws \$*" >> "$LOG"
case "\$*" in *"s3 cp -"*) cat > "$T/config.json" ;; esac
STUB
chmod +x "$T"/bin/* "$T/ops/teardown.sh"

printf 'k\n' > "$T/okey"; printf 'ssh-ed25519 AAAA test\n' > "$T/okey.pub"; printf 'AKIATEST SECRETTEST\n' > "$T/awskey"
cat > "$T/ops/clusters/t-template.env" <<EOF2
PROVIDER=aws
AWS_REGION=us-east-2
AWS_INSTANCE_TYPE=c7i.8xlarge
PISOT_T_MIN=12
PISOT_T_MAX=13
PISOT_S3_QUEUE=s3://bkt/queue/q12
PISOT_STATUS_S3_URI=s3://bkt/status_aws_x.json
PISOT_BUDGET_USD=30
PISOT_HOURLY_USD=0.40
PISOT_HOLD=0
PISOT_PULSE_TOKEN=tok123
EOF2
conf() { # conf FILE [extra lines]
  cat > "$1" <<EOF2
BURST_COMPARTMENT_ID=ocid1.compartment.test
BURST_SUBNET_ID=ocid1.subnet.test
BURST_SSH_KEY=$T/okey
BURST_AWS_CREDENTIALS_FILE=$T/awskey
BURST_TEMPLATE=t-template
BURST_BUDGET_USD=270
BURST_ARCHIVE_DIR=$T/arch
${2:-}
EOF2
}
conf "$T/burst.conf"
conf "$T/burst3.conf" "BURST_MAX_NODES=3"
conf "$T/burstad.conf" "BURST_PREFS=VM.Standard.E3.Flex
BURST_MAX_NODES=1
BURST_ADS=\"2 3\""
conf "$T/burstbadad.conf" "BURST_ADS=two"
conf "$T/burstsoon.conf" "BURST_END_DATE=$(date -u -d "+1 day" +%F)"

PASS=0; FAIL=0
check() { local n="$1"; shift; if "$@"; then PASS=$((PASS+1)); echo "ok   $n"; else FAIL=$((FAIL+1)); echo "FAIL $n"; fi; }
burst() { BURST_RETRY_SLEEP=0 PATH="$T/bin:$PATH" HOME="$T/home" bash "$T/ops/oci_burst.sh" "$@" 2>&1 </dev/null; }
logged() { grep -q -- "$1" "$LOG"; }
not_logged() { ! grep -q -- "$1" "$LOG"; }
nfiles() { ls "$T"/ops/clusters/oci-*.env 2>/dev/null | wc -l; }
count_log() { grep -c -- "$1" "$LOG"; }

# --- plan ---
out="$(burst --conf "$T/burst.conf")"; echo "$out" | sed -n 1,20p
PLAN_RC=$(PATH="$T/bin:$PATH" HOME="$T/home" bash "$T/ops/oci_burst.sh" --conf "$T/burst.conf" plan >/dev/null 2>&1 </dev/null; echo $?)
check "plan exits 0" test "$PLAN_RC" = 0
check "plan finds 8 nodes from the quota (E5 has none in AD-3)" grep -q '8 nodes' <<<"$out"
check "plan lists E5 first, at the quota size"  grep -q 'oci-e5-ad1 .*VM.Standard.E5.Flex .*13/26' <<<"$out"
check "plan skips the AD with no E5 quota"      bash -c '! grep -q "oci-e5-ad3" <<<"$1"' _ "$out"
check "plan then lists E3 and Standard3"        bash -c 'grep -q "oci-e3-ad3" <<<"$1" && grep -q "oci-s3-ad1 .*VM.Standard3.Flex .*10/20" <<<"$1"' _ "$out"
check "plan says the prices are unverified"     grep -q 'unverified' <<<"$out"
check "plan says how long the budget lasts"     grep -q 'budget lasts about' <<<"$out"
check "plan states the disk size and why"       grep -q '50 GB boot volume' <<<"$out"
check "plan creates nothing"                    not_logged 'instance launch'
check "plan writes no cluster files"            test "$(nfiles)" = 0
out="$(burst --conf "$T/burst3.conf")"
check "BURST_MAX_NODES caps the plan"           grep -q '3 nodes' <<<"$out"
check "preference order: E5 AD1, E5 AD2, then E3" bash -c 'grep -q "oci-e5-ad2" <<<"$1" && grep -q "oci-e3-ad1" <<<"$1" && ! grep -q "oci-s3" <<<"$1"' _ "$out"
out="$(burst --conf "$T/burstad.conf")"
check "BURST_ADS skips availability domain 1"   bash -c 'grep -q "oci-e3-ad2" <<<"$1" && ! grep -q "oci-e3-ad1" <<<"$1"' _ "$out"
out="$(burst --conf "$T/burstbadad.conf")"
check "BURST_ADS rejects anything but numbers"  grep -q 'BURST_ADS must be' <<<"$out"
out="$(burst --conf "$T/burstsoon.conf")"
check "plan warns when the budget outlasts the end date" grep -q 'budget outlasts' <<<"$out"
echo 3 > "$T/limfail"
out="$(burst --conf "$T/burst.conf")"
check "a transient quota error is retried and the plan is complete" grep -q '8 nodes' <<<"$out"
echo 100 > "$T/limfail"
out="$(burst --conf "$T/burst.conf")"
check "a persistent quota error aborts instead of planning less" grep -q 'not planning from a partial picture' <<<"$out"
: > "$T/limfail"

# --- go ---
out="$(burst --conf "$T/burst.conf" go)"
check "go without --yes needs confirmation"     grep -q 'pass --yes' <<<"$out"
check "go without --yes launches nothing"       not_logged 'instance launch'
echo pisot-oci-e3-ad2 > "$T/capfail"; : > "$LOG"
out="$(burst --conf "$T/burst.conf" go --yes)"; echo "$out" | tail -4
check "go launches the other 7 nodes"           test "$(count_log 'compute instance launch')" = 8   # 8 attempts, one fails
check "go reports 7 created, 1 skipped"         grep -q -E 'created 7 .*, kept 0, skipped for capacity 1' <<<"$out"
check "a capacity failure leaves no cluster file" test ! -e "$T/ops/clusters/oci-e3-ad2.env"
check "go keeps the cluster files of the others" test "$(nfiles)" = 7
check "E5 launched with the quota size"         logged 'shape VM.Standard.E5.Flex --shape-config {"ocpus":13,"memoryInGBs":26}'
check "launch is preemptible"                   logged 'preemptible-instance-config'
check "launch uses the 50 GB boot volume"       logged 'boot-volume-size-in-gbs 50'
F="$T/ops/clusters/oci-e5-ad1.env"
check "cluster file is marked as generated"     grep -q '^# generated by oci_burst.sh' "$F"
check "cluster file is held"                    grep -qx 'PISOT_HOLD=1' "$F"
check "cluster file has no WAKE unless asked"  bash -c '! grep -q "^WAKE" "$1"' _ "$F"
check "cluster file copies the queue"           grep -qx 'PISOT_S3_QUEUE=s3://bkt/queue/q12' "$F"
check "cluster file copies the work settings"   grep -qx 'PISOT_T_MIN=12' "$F"
check "cluster file does not copy the template's per-node values" bash -c '! grep -q "PISOT_HOURLY_USD=0.40\|PISOT_BUDGET_USD=30\|aws_x" "$1"' _ "$F"
check "cluster file has its own status feed"    grep -qx 'PISOT_STATUS_S3_URI=s3://bkt/status_oci_e5_ad1.json' "$F"
check "node budget is its share of the total"   grep -qx 'PISOT_BUDGET_USD=33.75' "$F"
check "the node records its minutes in the cost ledger" grep -qx 'PISOT_COST_LEDGER=s3://bkt/cost' "$F"
check "the node's hourly rate is set for the ledger"   grep -q '^PISOT_HOURLY_USD=0\.[0-9]' "$F"
check "cluster file is private (mode 600)"      test "$(stat -c %a "$F")" = 600
check "the node gets the AWS key in its user data" logged 'user-data-file'

# --- re-run, status, safety ---
: > "$LOG"; : > "$T/capfail"
out="$(burst --conf "$T/burst.conf" go --yes)"
check "re-running go keeps existing nodes"      grep -q 'kept 7' <<<"$out"
check "re-running go fills the one that failed" grep -q 'created 1' <<<"$out"
out="$(burst --conf "$T/burst.conf" status)"; echo "$out" | tail -4
check "status lists the burst nodes"            grep -q 'oci-e5-ad1 .*running' <<<"$out"
check "status estimates spend from creation time" grep -q 'estimated spend so far' <<<"$out"
echo pisot-oci-s3-ad1 > "$T/hardfail"; rm -f "$T/ops/clusters/oci-s3-ad1.env"; sed -i "/pisot-oci-s3-ad1/d" "$T/launched"
out="$(burst --conf "$T/burst.conf" go --yes)"
check "an unknown launch error stops the run"   grep -q 'launch failed for another reason' <<<"$out"
printf 'PROVIDER=oci\n' > "$T/ops/clusters/oci-s3-ad1.env"
out="$(burst --conf "$T/burst.conf" go --yes)"
check "it will not overwrite a hand-made cluster file" grep -q 'was not made by oci_burst.sh' <<<"$out"
rm -f "$T/ops/clusters/oci-s3-ad1.env"; : > "$T/hardfail"
sed -i '/PISOT_S3_QUEUE/d' "$T/ops/clusters/t-template.env"
out="$(burst --conf "$T/burst.conf" go --yes)"
check "preemptible burst needs the template's queue" grep -q 'no PISOT_S3_QUEUE' <<<"$out"

# --- teardown ---
out="$(burst --conf "$T/burst.conf" teardown)"
check "teardown without --yes needs confirmation" grep -q 'pass --yes' <<<"$out"
check "teardown without --yes deletes nothing"  test ! -e "$T/teardown.log"
out="$(burst --conf "$T/burst.conf" teardown --yes)"
check "teardown tears down every burst node"    test "$(wc -l < "$T/teardown.log")" = 7
check "teardown removes the cluster files"      test "$(nfiles)" = 0
check "teardown leaves the template alone"      test -e "$T/ops/clusters/t-template.env"

# --- an account that rejects big sizes (LimitExceeded) is retried smaller ---
echo 'PISOT_S3_QUEUE=s3://bkt/queue/q12' >> "$T/ops/clusters/t-template.env"
conf "$T/burstnoshrink.conf" "BURST_SHRINK=0
BURST_FAMILY_STOP=0"
conf "$T/burstall.conf" "BURST_FAMILY_STOP=0"
: > "$T/launched"; : > "$T/capfail"; : > "$T/hardfail"; echo 8 > "$T/limitmax"; : > "$LOG"
out="$(burst --conf "$T/burstnoshrink.conf" go --yes)"
check "BURST_SHRINK=0 makes one attempt per node and creates none" test "$(count_log 'compute instance launch')" = 8
check "with shrinking off, rejected nodes are skipped"       grep -q 'created 0 .*skipped for capacity 8' <<<"$out"
check "rejected nodes leave no cluster file"                 test "$(nfiles)" = 0
: > "$LOG"
out="$(burst --conf "$T/burstall.conf" go --yes)"; echo "$out" | tail -5
check "a rejected size is retried smaller until accepted"    logged '"ocpus":8,"memoryInGBs":16'
check "the larger sizes were tried first"                    logged '"ocpus":12,"memoryInGBs":24'
check "all 8 nodes end at the accepted size (64 OCPU)"       grep -q 'created 8 (64 OCPU, about \$1.124/h)' <<<"$out"
check "go says the larger sizes need a pay-as-you-go upgrade" grep -q 'pay-as-you-go upgrade' <<<"$out"
check "go reports the planned size for a shrunk node"        grep -q 'oci-e5-ad1: 8 OCPU, \$0.136/h (planned 13' <<<"$out"
F="$T/ops/clusters/oci-e5-ad1.env"
check "the cluster file records the accepted size"           grep -qx 'OCI_OCPUS=8' "$F"
check "the cluster file records the rate for that size"      grep -qx 'PISOT_HOURLY_USD=0.136' "$F"
burst --conf "$T/burst.conf" teardown --yes >/dev/null; : > "$T/launched"
echo 0 > "$T/limitmax"; : > "$LOG"
out="$(burst --conf "$T/burstall.conf" go --yes)"
check "if no size is accepted, every node is skipped"        grep -q 'created 0 .*skipped for capacity 8' <<<"$out"
check "and no cluster file is left"                          test "$(nfiles)" = 0

# --- one node of a family that came out smaller than planned: the rest of that family is skipped ---
echo 8 > "$T/limitmax"; : > "$T/launched"; : > "$LOG"
out="$(burst --conf "$T/burst.conf" go --yes)"; echo "$out" | tail -8
check "only one node per limited family is created"          grep -q 'created 3 (' <<<"$out"
check "the other nodes are skipped for the family limit"     grep -q 'skipped for the family limit 5' <<<"$out"
check "and they say why"                                     grep -q 'oci-e5-ad2: this account.s e5 allowance is already used' <<<"$out"
check "the skipped nodes were never tried"                   test "$(grep -c 'display-name pisot-oci-e5-ad2' "$LOG")" = 0
check "three cluster files exist (one per family)"           test "$(nfiles)" = 3
# a re-run keeps the nodes, keeps their real sizes, and does not retry the family
cp "$T/ops/clusters/oci-e5-ad1.env" "$T/before.env"; : > "$LOG"
out="$(burst --conf "$T/burst.conf" go --yes)"
check "a re-run keeps the three nodes"                       grep -q 'kept 3' <<<"$out"
check "a re-run leaves the cluster file as it was"           cmp -s "$T/before.env" "$T/ops/clusters/oci-e5-ad1.env"
check "a re-run records no .prev leftovers"                  test "$(ls "$T"/ops/clusters/*.prev 2>/dev/null | wc -l)" = 0
# nothing accepted for a family at all: that family is not retried on its other ADs
burst --conf "$T/burst.conf" teardown --yes >/dev/null; : > "$T/launched"
echo 0 > "$T/limitmax"; : > "$LOG"
out="$(burst --conf "$T/burst.conf" go --yes)"
check "a family with no accepted size is tried once, not per AD" grep -q 'created 0 .*skipped for capacity 3, skipped for the family limit 5' <<<"$out"
: > "$T/limitmax"

# --- groups: the small group (several nodes) and the big group (one node) are kept apart ---
# The big group is one E5 node on demand. This stub account accepts up to 12 OCPU, as the real trial did.
conf "$T/burstbig.conf" "BURST_GROUP=big
BURST_PREFS=VM.Standard.E5.Flex
BURST_MAX_NODES=1
BURST_PREEMPTIBLE=0"
conf "$T/burstbad.conf" "BURST_GROUP=Big_1"
out="$(burst --conf "$T/burstbig.conf")"; echo "$out" | sed -n 1,14p
check "the big plan is one node"                              grep -q '1 nodes' <<<"$out"
check "the big plan names the group and the node"             bash -c 'grep -q "group       big" <<<"$1" && grep -q "oci-big-1 .*VM.Standard.E5.Flex" <<<"$1"' _ "$out"
check "a bad group name is refused"                           grep -q 'BURST_GROUP must be' <<<"$(burst --conf "$T/burstbad.conf")"
burst --conf "$T/burst3.conf" teardown --yes >/dev/null; rm -f "$T/teardown.log"
: > "$T/launched"; : > "$LOG"; echo 12 > "$T/limitmax"
out="$(burst --conf "$T/burst3.conf" go --yes)"
# (12 OCPU is under the planned 13, so the family stop leaves e5-ad2 out: two small nodes exist, E5 and E3)
check "the ungrouped nodes are made first (two of them)"      test "$(nfiles)" = 2
check "go tells the dashboard the config: the small group"      grep -q '"group":"small"' "$T/config.json"
: > "$LOG"
out="$(burst --conf "$T/burstbig.conf" go --yes)"; echo "$out" | tail -6
check "going big warns that nodes of another group exist"     grep -q 'burst nodes of another group exist' <<<"$out"
check "the big node is created, one only"                     grep -q 'created 1 (12 OCPU, about \$0.408/h)' <<<"$out"
check "the big node is planned at the quota and shrunk to the accepted size" grep -q 'oci-big-1: 12 OCPU, \$0.408/h (planned 13' <<<"$out"
check "its cluster file is oci-big-1.env"                     test -e "$T/ops/clusters/oci-big-1.env"
B="$T/ops/clusters/oci-big-1.env"
check "its file records the group"                            grep -qx 'OCI_BURST_GROUP=big' "$B"
check "its status feed is status_oci_big_1.json"              grep -qx 'PISOT_STATUS_S3_URI=s3://bkt/status_oci_big_1.json' "$B"
check "it has the whole budget (one node)"                    grep -qx 'PISOT_BUDGET_USD=270.00' "$B"
check "it is on demand"                                       grep -qx 'OCI_PREEMPTIBLE=0' "$B"
check "it is held"                                            grep -qx 'PISOT_HOLD=1' "$B"
check "it records its minutes in the cost ledger"             grep -qx 'PISOT_COST_LEDGER=s3://bkt/cost' "$B"
check "go tells the dashboard the config: both groups now exist"  grep -q '"group":"both".*"oci-big-1"' "$T/config.json"
check "the hint is written to the status bucket, next to the feeds" logged 'aws s3 cp - s3://bkt/status_oci_config.json'
check "the ungrouped files carry no group line"               bash -c '! grep -q OCI_BURST_GROUP "$1"' _ "$T/ops/clusters/oci-e5-ad1.env"
check "the ungrouped files keep their feeds"                  grep -qx 'PISOT_STATUS_S3_URI=s3://bkt/status_oci_e5_ad1.json' "$T/ops/clusters/oci-e5-ad1.env"
out="$(burst --conf "$T/burstbig.conf" status)"
check "status of the big group lists only its node"           bash -c 'grep -q "oci-big-1 " <<<"$1" && ! grep -q "oci-e5-ad1" <<<"$1"' _ "$out"
out="$(burst --conf "$T/burst3.conf" status)"
check "status of the ungrouped nodes does not list the big one" bash -c 'grep -q "oci-e5-ad1 " <<<"$1" && ! grep -q "oci-big-1" <<<"$1"' _ "$out"
out="$(burst --conf "$T/burstbig.conf" teardown --yes)"
check "tearing down the big group deletes only its node"      test "$(wc -l < "$T/teardown.log")" = 1 -a ! -e "$B"
check "teardown tells the dashboard the small group remains"  grep -q '"group":"small".*"oci-e5-ad1"' "$T/config.json"
check "and leaves the other two nodes"                        test "$(nfiles)" = 2
out="$(burst --conf "$T/burstbig.conf" teardown --yes)"
check "tearing down an empty group says so"                   grep -q 'no burst nodes in group big' <<<"$out"
burst --conf "$T/burst3.conf" teardown --yes >/dev/null
check "the ungrouped teardown removes the rest"               test "$(nfiles)" = 0
check "and the dashboard is told no Oracle nodes exist"       grep -q '"group":"none","nodes":\[\]' "$T/config.json"
: > "$T/limitmax"

# --- BURST_WAKE ---
conf "$T/burstwake.conf" "BURST_MAX_NODES=1
BURST_WAKE=auto"
conf "$T/burstbadwake.conf" "BURST_WAKE=yes"
out="$(burst --conf "$T/burstbadwake.conf")"
check "BURST_WAKE rejects anything but auto"    grep -q 'BURST_WAKE must be' <<<"$out"
echo 'PISOT_S3_QUEUE=s3://bkt/queue/q12' >> "$T/ops/clusters/t-template.env"; : > "$LOG"
out="$(burst --conf "$T/burstwake.conf" go --yes)"
check "BURST_WAKE=auto puts WAKE=auto in the generated file" grep -qx 'WAKE=auto' "$T/ops/clusters/oci-e5-ad1.env"
burst --conf "$T/burstwake.conf" teardown --yes >/dev/null
check "and its teardown removes the file again" test "$(nfiles)" = 0

echo "$PASS passed, $FAIL failed"; [ "$FAIL" = 0 ]
