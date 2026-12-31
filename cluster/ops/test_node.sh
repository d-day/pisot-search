#!/usr/bin/env bash
# Offline test of node.sh: the clouds are stubs, and start.sh, stop.sh and deploy.sh only record how they were called.
#   bash cluster/ops/test_node.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/ops/clusters" "$T/bin" "$T/home" "$T/s3"
cp "$HERE/lib.sh" "$HERE/node.sh" "$HERE/flex_status.py" "$T/ops/"
LOG="$T/calls.log"; : > "$LOG"
for s in start stop; do
  printf '#!/bin/bash\necho "%s $*" >> "%s"\nexit $(cat "%s/rc" 2>/dev/null || echo 0)\n' "$s" "$LOG" "$T" > "$T/ops/$s.sh"
done
# deploy.sh records the call and the choice it was given (FLEX_PICK_*). $T/seq holds one answer per call, taken in order:
# "RC|launch-result|STATE" (STATE is what Oracle then says about the machine, or FAIL to make Oracle stop answering).
# With no seq file it answers from $T/rc, like start and stop.
cat > "$T/ops/deploy.sh" <<STUB
#!/bin/bash
echo "deploy \$*" >> "$LOG"
[ -z "\${FLEX_PICK_SHAPE:-}" ] || echo "\$FLEX_PICK_SHAPE \$FLEX_PICK_OCPUS \$FLEX_PICK_MEM \$FLEX_PICK_AD \$FLEX_PICK_HOURLY" >> "$T/picks.log"
if [ -s "$T/seq" ]; then
  line="\$(head -n 1 "$T/seq")"; sed -i 1d "$T/seq"
  IFS='|' read -r rc res st <<<"\$line"
  [ -z "\$res" ] || echo "launch-result: \$res"
  case "\$st" in "") ;; FAIL) : > "$T/oci_fail" ;; *) echo "\$st" > "$T/st" ;; esac
  exit "\$rc"
fi
exit \$(cat "$T/rc" 2>/dev/null || echo 0)
STUB
# The oci stub answers from $T/st (what the state query says), $T/oci_fail (the list call fails), $T/kept, $T/bv_fail.
cat > "$T/bin/oci" <<STUB
#!/bin/bash
echo "oci \$*" >> "$T/oci.log"
case "\$*" in
  *"compute instance list"*'!=\`TERMINATING\`'*) [ -f "$T/oci_fail" ] && exit 1
    s="\$(cat "$T/st_first" 2>/dev/null || cat "$T/st")"; [ "\$s" = TERMINATING ] && s=null; echo "\$s" ;;
  *"compute instance list"*) [ -f "$T/oci_fail" ] && exit 1; cat "$T/st" ;;
  *"compute instance get"*) [ -f "$T/inst_fail" ] && exit 1; cat "$T/inst" 2>/dev/null ;;
  *"iam availability-domain list"*) [ -f "$T/ads_fail" ] && exit 1; echo "tenant:US-TEST-AD-1|tenant:US-TEST-AD-2|tenant:US-TEST-AD-3" ;;
  *"limits resource-availability"*) [ -f "$T/quota_fail" ] && exit 1; [ -f "$T/quota" ] || exit 1; cat "$T/quota" ;;
  *"boot-volume-attachment list"*) echo null ;;
  *"boot-volume list"*) [ -f "$T/bv_fail" ] && exit 1; cat "$T/kept" 2>/dev/null ;;
esac
exit 0
STUB
# aws: S3 objects live in $T/s3 (a missing one answers 404; $T/s3_wfail makes writes fail); anything else is the machine state.
cat > "$T/bin/aws" <<STUB
#!/bin/bash
if [ "\$1 \$2" = "s3 cp" ]; then
  if [ "\$3" = "-" ]; then [ -f "$T/s3_wfail" ] && exit 1; cat > "$T/s3/\$(basename "\$4")"; exit 0; fi
  if [ "\$4" = "-" ]; then f="$T/s3/\$(basename "\$3")"; [ -f "\$f" ] && { cat "\$f"; exit 0; }; echo "(404) Key does not exist" >&2; exit 1; fi
fi
cat "$T/aws_st"
STUB
printf '#!/bin/bash\ncat "%s/gcp_st"\n' "$T" > "$T/bin/gcloud"
chmod +x "$T/bin/"*
C="$T/ops/clusters"
printf 'PROVIDER=aws\nAWS_REGION=us-east-1\nAWS_INSTANCE_TYPE=c7i.8xlarge\nPISOT_HOURLY_USD=0.6\n' > "$C/a.env"
printf 'PROVIDER=gcp\nGCP_PROJECT=p\nGCP_ZONE=z\nGCP_INSTANCE=i\nGCP_MACHINE_TYPE=c4-highcpu-32\n' > "$C/g.env"
printf 'PROVIDER=oci\nOCI_COMPARTMENT_ID=c\nOCI_SHAPE=VM.Standard.E4.Flex\nOCI_OCPUS=16\nOCI_MEMORY_GB=32\n' > "$C/o.env"
{ cat "$C/o.env"; echo OCI_PREEMPTIBLE=1; } > "$C/p.env"
{ cat "$C/p.env"; echo NODE_SHAPE=flex; echo FLEX_MAX_HOURLY_USD=0.70; echo PISOT_STATUS_S3_URI=s3://bkt/status_oci_f.json; } > "$C/f.env"

PASS=0; FAIL=0
check() { local n="$1"; shift; if "$@"; then PASS=$((PASS+1)); echo "ok   $n"; else FAIL=$((FAIL+1)); echo "FAIL $n"; [ -z "${SHOW:-}" ] || { echo "  rc=$RC calls: $(tr '\n' ';' < "$LOG")"; echo "$OUT" | tail -8 | sed 's/^/  | /'; [ ! -f "$T/picks.log" ] || { echo "  picks: $(picks 2>/dev/null)"; }; }; fi; }
node() { : > "$LOG"; OUT="$(PATH="$T/bin:$PATH" HOME="$T/home" bash "$T/ops/node.sh" "$@" 2>&1)"; RC=$?; }
has() { grep -qF -- "$1" <<<"$OUT"; }
calls() { [ "$(cat "$LOG")" = "$1" ]; }   # exactly these calls
clean() { rm -f "$T/oci_fail" "$T/bv_fail" "$T/kept" "$T/rc" "$T/seq" "$T/picks.log" "$T/quota" "$T/quota_fail" "$T/ads_fail" "$T/inst" "$T/inst_fail" "$T/s3_wfail" "$T/st_first" "$T/s3/"*; echo null > "$T/st"; echo stopped > "$T/aws_st"; echo TERMINATED > "$T/gcp_st"; }

clean; node describe a
check "aws: stopped, so acquire starts and release does nothing" has '"state":"stopped","node_shape":"fixed","shape":"c7i.8xlarge","vcpus":32,"memory_gb":null,"market":"spot","hourly_usd":0.6,"kept_disks":null,"acquire":"start","release":"nothing"'
check "describe calls no script"                                 calls ""
echo running > "$T/aws_st"; node describe a
check "aws: running, so acquire does nothing and release stops"  has '"acquire":"nothing","release":"stop"'
node describe g
check "gcp: size read from the machine type"                     has '"vcpus":32'
clean; node describe a g o p f
check "several at once: one plain JSON line each"                test "$(grep -c '^{.*}$' <<<"$OUT")" = 5
check "...and each line is valid JSON" bash -c 'printf "%s\n" "$1" | "$2" -c "import json,sys; [json.loads(l) for l in sys.stdin]"' _ "$OUT" "$(python3 -c 1 2>/dev/null && echo python3 || echo python)"

node describe o; check "oracle on demand, no machine: deploy first"      has '"market":"on-demand","hourly_usd":0.448,"kept_disks":null,"acquire":"deploy-first","release":"nothing"'
node describe p; check "preemptible but fixed: never created by acquire" has '"acquire":"deploy-first"'
node describe f; check "flex, no machine: acquire creates, at half price" has '"hourly_usd":0.224,"kept_disks":0,"acquire":"create"'
echo RUNNING > "$T/st"; node describe f
check "flex, running: release deletes and keeps the disk"        has '"acquire":"nothing","release":"delete-keep-disk"'

# Existing nodes: the same start.sh and stop.sh calls as before, and nothing else.
clean
node acquire a --yes --expect-commit=main;  check "acquire on a fixed node is start.sh"  calls "start a --yes --expect-commit=main"
node release a --now --skip-grace;          check "release on a fixed node is stop.sh"   calls "stop a --now --skip-grace"
node acquire p --yes;                       check "a fixed preemptible node is only started" calls "start p --yes"
echo 3 > "$T/rc"; node acquire a;           check "the exit code comes through"          test "$RC" = 3

# Flex nodes.
clean; node acquire f --yes --no-wait;      check "flex, nothing there: deploy.sh"       calls "deploy f --yes --no-wait"
node acquire f;                             check "...with no --yes and no terminal it asks here and stops" bash -c "[ $RC = 1 ] && [ ! -s '$LOG' ]"
echo 1 > "$T/rc"; node acquire f --yes;     check "a refused create fails, once"         bash -c "[ $RC = 1 ] && [ \$(wc -l < '$LOG') = 1 ]"
clean; echo "v AD 50 2026-12-30T01:00:00Z" > "$T/kept"
node acquire f --yes;                       check "flex with a kept disk: a fresh disk, deploy.sh" calls "deploy f --yes"
check "...the kept disk is left alone"                           bash -c "! grep -Eqi 'instance terminate|boot-volume delete|volume delete' '$T/oci.log'"
check "...and a line says so"                                    has "left alone"
check "...and deploy.sh is not given the disk"                   bash -c "! grep -q -- --from-disk '$LOG'"
clean; echo RUNNING > "$T/st"; node acquire f --yes; check "flex already running: no create" calls "start f --yes"
clean; : > "$T/oci_fail"; node acquire f --yes
check "Oracle does not answer: nothing is created"               calls ""
check "...and it says so"                                        has "could not read its state"
node describe f;                            check "...and describe says unknown"         has '"state":"unknown"'
clean; : > "$T/bv_fail"; node acquire f --yes; check "disk list unreadable: nothing is created" calls ""
clean; echo TERMINATING > "$T/st"; node acquire f --yes
check "old machine still being deleted: nothing is created"      calls ""
clean; echo RUNNING > "$T/st"; node release f; check "release on a flex node is stop.sh" calls "stop f"

# ---- the shape finder ----
{ cat "$C/p.env"; echo NODE_SHAPE=flex; echo 'FLEX_SHAPES="VM.Standard.E4.Flex VM.Standard.E5.Flex"'; echo 'FLEX_VCPUS="64 32"'
  echo FLEX_MEMORY_GB=64; echo FLEX_MAX_HOURLY_USD=50; echo PISOT_STATUS_S3_URI=s3://bkt/status_oci_f2.json; } > "$C/f2.env"
seqn() { local i; : > "$T/seq"; for i in $(seq 1 "$1"); do echo "$2" >> "$T/seq"; done; }
picks() { awk '{ print $1, $2, substr($4, length($4)) }' "$T/picks.log" | sed 's/VM.Standard.//; s/.Flex//' | paste -sd, -; }
rcn_fail() { [ "$RC" != 0 ] && [ "$(nodep)" = 0 ]; }
rcn() { [ "$RC" = "$1" ] && [ "$(nodep)" = "$2" ]; }
nodep() { grep -c '^deploy' "$LOG"; }
st() { python3 -c "import json,sys; d=json.load(open('$T/s3/status_flex_f2.json')); print(d$1)"; }

clean; seqn 12 "1|capacity|"; node acquire f2 --yes --no-wait
check "all refused for capacity: exit 3"                          test "$RC" = 3
check "...12 tries, size then shape then domain" test "$(picks)" = "E4 32 1,E4 32 2,E4 32 3,E5 32 1,E5 32 2,E5 32 3,E4 16 1,E4 16 2,E4 16 3,E5 16 1,E5 16 2,E5 16 3"
check "...status says no_capacity, 12 attempts, newest last"      test "$(st "['state']")-$(st "['attempts'].__len__()")" = "no_capacity-12"
clean; seqn 12 "1|limit|"; node acquire f2 --yes --no-wait
check "all refused for a limit: exit 3"                           test "$RC" = 3
check "...the attempts say limit"                                 test "$(st "['attempts'][0]['outcome']")" = limit
clean; printf '1|capacity|\n1|limit|\n0||RUNNING\n' > "$T/seq"; node acquire f2 --yes --no-wait
check "capacity, limit, then created: exit 0 on the 3rd try"      bash -c "[ $RC = 0 ] && [ \$(wc -l < '$T/picks.log') = 3 ]"
check "...status created with the size and no_capacity first"     test "$(st "['state']"),$(st "['shape']"),$(st "['vcpus']"),$(st "['attempts'][0]['outcome']")" = "created,VM.Standard.E4.Flex,64,no_capacity"
check "...status holds no cloud id and no domain name"            bash -c "! grep -Eqi 'ocid|tenant|US-TEST|compartment' '$T/s3/status_flex_f2.json'"
check "...the market is preemptible"                              test "$(st "['market']")" = preemptible

# The account limit (amendment 2): skip that size and larger, go on smaller; exit 4 only if the smallest size fails everywhere.
clean; printf '1|account_limit|\n0||RUNNING\n' > "$T/seq"; node acquire f2 --yes --no-wait
check "64 refused for the account limit, then 32 created"         test "$RC,$(picks)" = "0,E4 32 1,E4 16 1"
check "...status created, attempts account_limit then created"    test "$(st "['state']"),$(st "['attempts'][0]['outcome']"),$(st "['attempts'][1]['outcome']")" = "created,account_limit,created"
clean; seqn 12 "1|account_limit|"; node acquire f2 --yes --no-wait
check "all refused for the account limit: exit 4"                 test "$RC" = 4
check "...4 launches: 64 once, then 32 in each of the 3 domains"  test "$(picks)" = "E4 32 1,E4 16 1,E4 16 2,E4 16 3"
check "...file state account_limit, last outcome account_limit"   test "$(st "['state']"),$(st "['attempts'][-1]['outcome']")" = "account_limit,account_limit"
check "...and it says so"                                         has "account limit"
{ cat "$C/f2.env"; echo 'FLEX_VCPUS="32 64"'; } > "$C/f4.env"
clean; seqn 12 "1|account_limit|"; node acquire f4 --yes --no-wait
check "sizes listed 32 then 64: 64 never tried after 32 refused"  test "$RC,$(picks)" = "4,E4 16 1,E4 16 2,E4 16 3"
rm -f "$C/f4.env"
clean; printf '1|account_limit|\n1|capacity|\n1|capacity|\n1|capacity|\n1|account_limit|\n' > "$T/seq"; node acquire f2 --yes --no-wait
check "smallest size: capacity mixed with account limit = exit 3" test "$RC,$(nodep)" = "3,5"
check "...file state no_capacity"                                 test "$(st "['state']")" = no_capacity
clean; printf '1|account_limit|\n1|account_limit|\n1|account_limit|\n1|account_limit|\n' > "$T/seq"; node acquire f2 --yes --no-wait --vcpus 64
check "--vcpus 64 only: refused at the smallest allowed size, each domain once" test "$RC,$(picks)" = "4,E4 32 1,E4 32 2,E4 32 3"
clean; printf '1|limit|\n1|limit|\n1|limit|\n1|limit|\n1|limit|\n1|limit|\n1|limit|\n1|limit|\n1|limit|\n1|limit|\n1|limit|\n1|limit|\n' > "$T/seq"; node acquire f2 --yes --no-wait
check "an ordinary limit moves on through every choice"           test "$RC,$(nodep)" = "3,12"

# Not a clear refusal: ask Oracle, never launch a second one.
clean; seqn 5 "1||RUNNING"; node acquire f2 --yes --no-wait
check "unclear failure, machine exists: exit 1, one launch"       rcn 1 1
check "...status error"                                           test "$(st "['state']")" = error
clean; seqn 5 "1||"; node acquire f2 --yes --no-wait
check "unclear failure, Oracle says none: exit 1, one launch"     rcn 1 1
check "...and it says it stopped"                                 has "Stopping here"
clean; seqn 5 "1||FAIL"; node acquire f2 --yes --no-wait
check "unclear failure, Oracle unreadable: exit 1, one launch"    rcn 1 1
clean; seqn 5 "1|capacity|FAIL"; node acquire f2 --yes --no-wait
check "a refusal, then Oracle unreadable: nothing more launched"  rcn 1 1

# Price, memory, options.
clean; node acquire f2 --yes --max-hourly 0.01
check "price limit under every choice: exit 1, nothing created"   rcn 1 0; check "...and it says why" has "over the"
clean; seqn 12 "1|capacity|"; node acquire f2 --yes --max-hourly 9999
check "--max-hourly cannot raise the file's limit"                has "the file's limit stays"
clean; seqn 12 "1|capacity|"; node acquire f2 --yes --vcpus "32"
check "--vcpus narrows to the sizes asked"                        test "$(picks | tr ',' '\n' | awk '{print $2}' | sort -u)" = 16
clean; node acquire f2 --yes --vcpus "8"
check "--vcpus not in the file: exit 1, nothing created"          rcn 1 0
clean; seqn 1 "0||RUNNING"; node acquire f2 --yes --memory-gb 128
check "--memory-gb raises the memory the machine gets"            bash -c "awk '{print \$3}' '$T/picks.log' | grep -qx 128"
clean; node acquire f2 --yes --memory-gb 100000
check "memory beyond what the shape allows: exit 1, nothing"      rcn 1 0
clean; { cat "$C/f2.env"; echo 'FLEX_SHAPES="VM.Standard.A1.Flex"'; } > "$C/f3.env"; node acquire f3 --yes
check "an Arm shape is left out: exit 1, nothing created"         rcn 1 0
rm -f "$C/f3.env"
clean; { grep -v MAX_HOURLY "$C/f2.env"; } > "$C/f3.env"; node acquire f3 --yes
check "no FLEX_MAX_HOURLY_USD: refused, nothing created"          rcn 1 0; check "...and it says it is required" has "required"
rm -f "$C/f3.env"
clean; node acquire p --yes --memory-gb 8 --vcpus 4 --max-hourly 1
check "a fixed node ignores the options, with one line"           calls "start p --yes"; check "...and says so" has "are ignored"

# Quota.
clean; echo 0 > "$T/quota"; node acquire f2 --yes
check "free quota known to be too low: skipped, exit 3, no launch" rcn 3 0
clean; : > "$T/quota_fail"; seqn 1 "0||RUNNING"; node acquire f2 --yes
check "quota unreadable is not zero: it still tries"              rcn 0 1
clean; echo 500 > "$T/quota"; seqn 1 "0||RUNNING"; node acquire f2 --yes
check "plenty of quota: it tries"                                 rcn 0 1
clean; : > "$T/ads_fail"; node acquire f2 --yes
check "domains unreadable: nothing is tried"                      rcn_fail

# Status file and describe.
clean; seqn 12 "1|capacity|"; : > "$T/s3_wfail"; node acquire f2 --yes
check "a failed status write only warns: still exit 3"            test "$RC" = 3; check "...and says it" has "display only"
clean; echo RUNNING > "$T/st"; node release f2 
check "release: status released"                                   test "$(st "['state']")" = released
check "...machine fields are null"                                 test "$(st "['shape']")" = None
clean; echo RUNNING > "$T/st"; echo "VM.Standard.E5.Flex 8 48" > "$T/inst"; node describe f2
check "describe reads the size from the live machine"             has '"shape":"VM.Standard.E5.Flex","vcpus":16,"memory_gb":48'
check "...and lists the file's settings"                          has '"flex_vcpus":[64,32],"flex_memory_gb":64,"max_hourly_usd":50'
clean; : > "$T/inst_fail"; echo RUNNING > "$T/st"; node describe f2
check "live machine unreadable: size stays null"                  has '"shape":null,"vcpus":null'
clean; node describe a; check "a fixed node's describe has no flex keys" bash -c "! grep -q flex_ <<<\"\$OUT\""

# Review fixes: no status URI, dry run, start.sh on a flex node, node_state_checked.
clean; { grep -v PISOT_STATUS_S3_URI "$C/f2.env"; } > "$C/f3.env"; node acquire f3 --yes
check "flex without PISOT_STATUS_S3_URI: nothing created"         bash -c "[ $RC = 1 ] && [ ! -s '$LOG' ] && grep -q PISOT_STATUS_S3_URI <<<\"\$1\"" _ "$OUT"
rm -f "$C/f3.env"
clean; node acquire f2 --yes --dry-run
check "dry run: exit 0, no launch, no status file"                bash -c "[ $RC = 0 ] && [ ! -s '$LOG' ] && [ ! -e '$T/s3/status_flex_f2.json' ]"
check "...says would try, lists the choices in order"             bash -c "grep -q 'would try 1: VM.Standard.E4.Flex, 64 vCPU' <<<\"\$1\" && grep -q 'would try 12:' <<<\"\$1\"" _ "$OUT"
check "...and never says created"                                 bash -c "! grep -qi 'created' <<<\"\$1\"" _ "$OUT"
check "usage shows the whole header"                              bash -c "bash '$T/ops/node.sh' --help | grep -q 'do not assume nothing was created'"
clean; echo 5 > "$T/quota"; node acquire f2 --yes
check "a quota skip says how to turn the check off"               has "FLEX_QUOTA_CHECK=0"
# node_state_checked (lib.sh): only "none" means no machine.
nsc() { PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster $1; node_state_checked" 2>/dev/null; }
clean; check "node_state_checked: really absent is none"          test "$(nsc p)" = none
clean; : > "$T/oci_fail"; check "...a failed read is unknown"     test "$(nsc p)" = unknown
clean; echo TERMINATING > "$T/st"; check "...TERMINATING is terminating" test "$(nsc p)" = terminating
clean; echo null > "$T/st_first"; echo RUNNING > "$T/st"; check "...a machine the first read missed is unknown" test "$(nsc p)" = unknown
clean; echo RUNNING > "$T/st"; check "...a running one is running" test "$(nsc p)" = running
check "...a fixed AWS node is read as before"                     test "$(nsc a)" = stopped
# start.sh on a flex node with no machine (the real start.sh, with the stubbed clouds).
cp "$HERE/start.sh" "$T/ops/start_real.sh"
clean; echo "v AD 50 2026-12-30T01:00:00Z" > "$T/kept"; : > "$T/oci.log"
OUT="$(PATH="$T/bin:$PATH" HOME="$T/home" bash "$T/ops/start_real.sh" f --yes 2>&1)"; RC=$?
check "start.sh on a flex node with no machine: refused, names acquire" bash -c "[ $RC != 0 ] && grep -q 'node.sh acquire' <<<\"\$1\"" _ "$OUT"
check "...and launches nothing from the kept disk"                bash -c "! grep -q 'deploy' '$LOG'"
rm -f "$T/ops/start_real.sh"

# Refusals.
clean; { cat "$C/a.env"; echo NODE_SHAPE=flex; } > "$C/x.env"
node acquire x --yes;                       check "flex on AWS is refused"               bash -c "[ $RC != 0 ] && [ ! -s '$LOG' ]"
echo NODE_SHAPE=big >> "$C/x.env"; node describe x; check "an unknown NODE_SHAPE is refused" has "must be fixed or flex"
rm -f "$C/x.env"
node release all --yes;                     check "release does not take all"            bash -c "[ $RC != 0 ] && [ ! -s '$LOG' ]"
node a;                                     check "a missing verb is refused"            has "say describe, acquire or release"

echo; echo "passed $PASS, failed $FAIL"; [ "$FAIL" = 0 ]
