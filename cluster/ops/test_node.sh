#!/usr/bin/env bash
# Offline test of node.sh: the clouds are stubs, and start.sh, stop.sh and deploy.sh only record how they were called.
#   bash cluster/ops/test_node.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/ops/clusters" "$T/bin" "$T/home"
cp "$HERE/lib.sh" "$HERE/node.sh" "$T/ops/"
LOG="$T/calls.log"; : > "$LOG"
for s in start stop deploy; do
  printf '#!/bin/bash\necho "%s $*" >> "%s"\nexit $(cat "%s/rc" 2>/dev/null || echo 0)\n' "$s" "$LOG" "$T" > "$T/ops/$s.sh"
done
# The oci stub answers from $T/st (what the state query says), $T/oci_fail (the list call fails), $T/kept, $T/bv_fail.
cat > "$T/bin/oci" <<STUB
#!/bin/bash
echo "oci \$*" >> "$T/oci.log"
case "\$*" in
  *"compute instance list"*'!=\`TERMINATING\`'*) [ -f "$T/oci_fail" ] && exit 1
    s="\$(cat "$T/st")"; [ "\$s" = TERMINATING ] && s=null; echo "\$s" ;;
  *"compute instance list"*) [ -f "$T/oci_fail" ] && exit 1; cat "$T/st" ;;
  *"boot-volume-attachment list"*) echo null ;;
  *"boot-volume list"*) [ -f "$T/bv_fail" ] && exit 1; cat "$T/kept" 2>/dev/null ;;
esac
exit 0
STUB
printf '#!/bin/bash\ncat "%s/aws_st"\n' "$T" > "$T/bin/aws"
printf '#!/bin/bash\ncat "%s/gcp_st"\n' "$T" > "$T/bin/gcloud"
chmod +x "$T/bin/"*
C="$T/ops/clusters"
printf 'PROVIDER=aws\nAWS_REGION=us-east-1\nAWS_INSTANCE_TYPE=c7i.8xlarge\nPISOT_HOURLY_USD=0.6\n' > "$C/a.env"
printf 'PROVIDER=gcp\nGCP_PROJECT=p\nGCP_ZONE=z\nGCP_INSTANCE=i\nGCP_MACHINE_TYPE=c4-highcpu-32\n' > "$C/g.env"
printf 'PROVIDER=oci\nOCI_COMPARTMENT_ID=c\nOCI_SHAPE=VM.Standard.E4.Flex\nOCI_OCPUS=16\nOCI_MEMORY_GB=32\n' > "$C/o.env"
{ cat "$C/o.env"; echo OCI_PREEMPTIBLE=1; } > "$C/p.env"
{ cat "$C/p.env"; echo NODE_SHAPE=flex; } > "$C/f.env"

PASS=0; FAIL=0
check() { local n="$1"; shift; if "$@"; then PASS=$((PASS+1)); echo "ok   $n"; else FAIL=$((FAIL+1)); echo "FAIL $n"; fi; }
node() { : > "$LOG"; OUT="$(PATH="$T/bin:$PATH" HOME="$T/home" bash "$T/ops/node.sh" "$@" 2>&1)"; RC=$?; }
has() { grep -qF -- "$1" <<<"$OUT"; }
calls() { [ "$(cat "$LOG")" = "$1" ]; }   # exactly these calls
clean() { rm -f "$T/oci_fail" "$T/bv_fail" "$T/kept" "$T/rc"; echo null > "$T/st"; echo stopped > "$T/aws_st"; echo TERMINATED > "$T/gcp_st"; }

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
node acquire f;                             check "...which asks when --yes is not given" calls "deploy f"
echo 1 > "$T/rc"; node acquire f --yes;     check "a refused create fails, once"         bash -c "[ $RC = 1 ] && [ \$(wc -l < '$LOG') = 1 ]"
clean; echo "v AD 50 2026-12-30T01:00:00Z" > "$T/kept"
node acquire f --yes;                       check "flex with a kept disk: start.sh uses it" calls "start f --yes"
clean; echo RUNNING > "$T/st"; node acquire f --yes; check "flex already running: no create" calls "start f --yes"
clean; : > "$T/oci_fail"; node acquire f --yes
check "Oracle does not answer: nothing is created"               calls ""
check "...and it says so"                                        has "could not read its state"
node describe f;                            check "...and describe says unknown"         has '"state":"unknown"'
clean; : > "$T/bv_fail"; node acquire f --yes; check "disk list unreadable: nothing is created" calls ""
clean; echo TERMINATING > "$T/st"; node acquire f --yes
check "old machine still being deleted: nothing is created"      calls ""
clean; echo RUNNING > "$T/st"; node release f; check "release on a flex node is stop.sh" calls "stop f"

# Refusals.
clean; { cat "$C/a.env"; echo NODE_SHAPE=flex; } > "$C/x.env"
node acquire x --yes;                       check "flex on AWS is refused"               bash -c "[ $RC != 0 ] && [ ! -s '$LOG' ]"
echo NODE_SHAPE=big >> "$C/x.env"; node describe x; check "an unknown NODE_SHAPE is refused" has "must be fixed or flex"
rm -f "$C/x.env"
node release all --yes;                     check "release does not take all"            bash -c "[ $RC != 0 ] && [ ! -s '$LOG' ]"
node a;                                     check "a missing verb is refused"            has "say describe, acquire or release"

echo; echo "passed $PASS, failed $FAIL"; [ "$FAIL" = 0 ]
