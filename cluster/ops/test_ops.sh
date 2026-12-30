#!/usr/bin/env bash
# Offline test of the ops scripts: aws, gcloud, oci, ssh, scp and sleep are replaced by stubs
# that log their calls, so nothing touches a real account or machine.
#   bash cluster/ops/test_ops.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/ops/clusters" "$T/bin" "$T/home"
cp "$HERE"/*.sh "$T/ops/"; cp "$HERE/../run_about.py" "$T/"; mkdir -p "$T/node"; cp "$HERE/../node/snapshot_mount.py" "$HERE/../node/install_snapshot_mount.sh" "$T/node/"; mkdir -p "$T/cluster"; ln -s "$T/ops" "$T/cluster/ops" 2>/dev/null
LOG="$T/calls.log"; : > "$LOG"; echo none > "$T/state"
DATA_SUM="$(printf data | sha256sum | awk '{print $1}')"

cat > "$T/bin/aws" <<STUB
#!/bin/bash
echo "aws \$*" >> "$LOG"
st() { cat "$T/state"; }
case "\$*" in
  *"s3 cp - "*) cat > "$T/parked_body" ;;
  *"s3 rm "*"/parked/"*) [ -f "$T/rm_slow" ] && /bin/sleep 1; [ -f "$T/rm_fail" ] && exit 1; echo done > "$T/rm_done"; rm -f "$T/marker_body" ;;
  *"s3 cp s3://"*"/parked/"*) cat "$T/marker_body" 2>/dev/null || exit 1 ;;
  *"s3 cp s3://"*"/status_t_ocig.json"*) cat "$T/feed_body" 2>/dev/null || exit 1 ;;
  *"s3 cp s3://"*"/queue/up/"*) cat "$T/up_body" 2>/dev/null || exit 1 ;;
  *"get-parameter"*) echo ami-test ;;
  *"describe-spot-price-history"*) echo "0.40 us-east-1a" ;;
  *"describe-volumes"*) [ -f "$T/vol_fail" ] && { echo "An error occurred (UnauthorizedOperation) when calling the DescribeVolumes operation" >&2; exit 254; }
     cat "$T/vol_body" 2>/dev/null || echo 0 ;;
  *"run-instances"*) echo running > "$T/state"; echo i-test ;;
  *"start-instances"*) [ -f "$T/start_fail" ] && { echo "An error occurred (UnauthorizedOperation) when calling the StartInstances operation" >&2; exit 254; }
     [ -f "$T/rm_done" ] || echo overlap > "$T/start_before_rm_done"
     n=\$(cat "$T/spot_fails" 2>/dev/null || echo 0)
     if [ "\$n" -gt 0 ]; then echo \$((n-1)) > "$T/spot_fails"
       echo "An error occurred (IncorrectSpotRequestState) when calling the StartInstances operation" >&2; exit 254; fi
     echo running > "$T/state" ;;
  *"stop-instances"*) echo stopped > "$T/state" ;;
  *"terminate-instances"*) echo none > "$T/state" ;;
  *"describe-instances"*"--filters"*"State.Name"*) [ "\$(st)" = none ] || st ;;
  *"describe-instances"*"--filters"*) [ "\$(st)" = none ] || echo i-test ;;
  *"State.Name"*) st ;;
  *"PublicIpAddress"*) echo 1.2.3.4 ;;
  *"SpotInstanceRequestId"*) echo sir-test ;;
esac
STUB
cat > "$T/bin/gcloud" <<STUB
#!/bin/bash
echo "gcloud \$*" >> "$LOG"
case "\$*" in
  *"compute ssh"*) shift; while [ "\$1" != --command ] && [ \$# -gt 0 ]; do shift; done; exec "$T/bin/ssh" "\$2" ;;
  *"compute scp"*) printf data > "\${@: -1}" ;;
  *"instances describe"*) case "\$(cat "$T/state")" in none) exit 1 ;; running) echo RUNNING ;; stopped) echo TERMINATED ;; esac ;;
  *"instances create"*) echo running > "$T/state" ;;
  *"instances start"*) echo running > "$T/state" ;;
  *"instances stop"*) echo stopped > "$T/state" ;;
  *"instances delete"*) echo none > "$T/state" ;;
esac
STUB
cat > "$T/bin/oci" <<STUB
#!/bin/bash
echo "oci \$*" >> "$LOG"
case "\$*" in
  *"compute instance list-vnics"*) echo 5.6.7.8 ;;
  *"compute instance list"*'."lifecycle-state" | [0]'*)
    case "\$(cat "$T/state")" in none) echo null ;; running) echo RUNNING ;; stopped) echo STOPPED ;; esac ;;
  *"compute instance list"*) [ "\$(cat "$T/state")" = none ] && echo null || echo ocid1.instance.test ;;
  *"compute instance get"*) case "\$(cat "$T/state")" in none) exit 1 ;; running) echo RUNNING ;; stopped) echo STOPPED ;; esac ;;
  *"compute instance launch"*) echo running > "$T/state"; echo ocid1.instance.test ;;
  *"--action START"*) echo running > "$T/state" ;;
  *"--action SOFTSTOP"*) echo stopped > "$T/state" ;;
  *"--action STOP"*) echo stopped > "$T/state" ;;
  *"compute instance terminate"*) echo none > "$T/state" ;;
  *"availability-domain list"*) echo AD-TEST-1 ;;
  *"compute image list"*) echo ocid1.image.test ;;
esac
STUB
cat > "$T/bin/ssh" <<STUB
#!/bin/bash
cmd="\${@: -1}"; echo "ssh \$*" >> "$LOG"
[ -f "$T/ssh_down" ] && exit 255   # a guest that does not answer
# Scripts sent on stdin (test.sh on a cloud node): keep them, answer from files.
if [ "\$cmd" = "sudo bash -s" ]; then
  in="\$(cat)"; echo "\$in" >> "$T/remote.log"
  case "\$in" in
    *PISOT_TEST_ENV*) echo "\$in" > "$T/overlay_sent" ;;
    *stages.json*) cat "$T/cprog" 2>/dev/null ;;
    *"PISOT_HOLD="*) cat "$T/cinfo" 2>/dev/null ;;
  esac
  exit 0
fi
case "\$cmd" in
  *wind_down*) cat "$T/in_grace" 2>/dev/null ;;   # seconds in the grace period, if any
  *job_loop.py*) [ -f "$T/old_code" ] && exit 1 ;;   # a node whose code lacks the setting
  *"sed -n 's/^PISOT_JOBS_STAY_FOR_HELD_MIN=//p'"*) cat "$T/env_value" 2>/dev/null ;;
  *mktemp*"PISOT_JOBS_STAY_FOR_HELD_MIN="*)    # set_env.sh's edit: keep the new value to read back
    [ -f "$T/edit_fail" ] && exit 1
    echo "\$cmd" | sed -n "s/.*echo 'PISOT_JOBS_STAY_FOR_HELD_MIN=\\([0-9]*\\)'.*/\\1/p" > "$T/env_value" ;;
  "sudo tar "*) cat "$T/run.tgz" 2>/dev/null ;;
  *"show -p ActiveState -p NRestarts pisot-node"*)
    [ -f "$T/inactive" ] && echo "ActiveState=inactive" || echo "ActiveState=active"
    echo "NRestarts=\$(cat "$T/nrestarts" 2>/dev/null || echo 0)" ;;
  *"is-active pisot-node"*) [ -f "$T/inactive" ] && echo inactive || echo active ;;
  *sha256sum*) echo "$DATA_SUM  /tmp/x" ;;
  *journalctl*) echo "[update] up to date at abc1234" ;;
esac
exit 0
STUB
cat > "$T/bin/scp" <<STUB
#!/bin/bash
echo "scp \$*" >> "$LOG"; printf data > "\${@: -1}"
STUB
cat > "$T/bin/systemctl" <<STUB
#!/bin/bash
echo "systemctl \$*" >> "$LOG"
case "\$*" in
  *show-environment*) exit 0 ;;
  *"show -p ActiveState -p NRestarts"*)
    if [ "\$(cat "$T/lstate")" = active ]; then echo "ActiveState=active"; else echo "ActiveState=inactive"; fi
    echo "NRestarts=0" ;;
  *is-active*) if [ "\$(cat "$T/lstate")" = active ]; then echo active; else echo inactive; exit 3; fi ;;
  *" cat "*) [ "\$(cat "$T/lstate")" != none ] || exit 1 ;;
  *" start"*) echo active > "$T/lstate"
     # a worker on a test run writes its cell list first
     if [ -f "$T/home/.pisot/test.env" ] && [ -f "$T/home/.config/systemd/user/pisot-node.service.d/test-run.conf" ]; then
       id="\$(sed -n 's/^PISOT_SPECULATIVE_RUN_ID=//p' "$T/home/.pisot/test.env")"; d="$T/home/.pisot/data/speculative/\$id"
       mkdir -p "\$d"; echo '{"cells": [["A",11,0,2],["A",11,0,3]]}' > "\$d/run.json"
     fi ;;
  *" stop"*) echo inactive > "$T/lstate" ;;
  *disable*) echo none > "$T/lstate" ;;
esac
exit 0
STUB
cat > "$T/bin/journalctl" <<STUB
#!/bin/bash
echo "[update] up to date at abc1234"
STUB
echo none > "$T/lstate"
printf '#!/bin/bash\necho "sleep $*" >> "%s"\nexit 0\n' "$LOG" > "$T/bin/sleep"
chmod +x "$T/bin/"*

cat > "$T/ops/clusters/t-aws.env" <<EOF2
PROVIDER=aws
AWS_REGION=us-east-1
AWS_INSTANCE_TYPE=c7i.8xlarge
AWS_KEY_NAME=k
AWS_SECURITY_GROUP=sg-1
AWS_INSTANCE_PROFILE=prof
AWS_SSH_KEY=/dev/null
ARCHIVE_DIR=$T/arch
PISOT_T_MIN=12
PISOT_S3_QUEUE=s3://bucket/queue
PISOT_STATUS_S3_URI=s3://bucket/status_t_aws.json
EOF2
# a tiny source repo for the local provider to clone
S="$T/srcrepo"; mkdir -p "$S/cluster/node"
cp "$HERE/../node/pisot-node.user.service" "$S/cluster/node/"
printf '#!/bin/bash\nmkdir -p "$(dirname "$0")/../muse-resume/pipeline"; touch "$(dirname "$0")/../muse-resume/pipeline/enum_q"; chmod +x "$(dirname "$0")/../muse-resume/pipeline/enum_q"\n' > "$S/cluster/build_linux.sh"
(cd "$S" && git init -q -b main && git -c user.email=t@t -c user.name=t add -A && git -c user.email=t@t -c user.name=t commit -q -m init)
cat > "$T/ops/clusters/t-local.env" <<EOF2
PROVIDER=local
PISOT_REPO_URL=file://$S
PISOT_REF=main
PISOT_WORKERS=2
ARCHIVE_DIR=$T/arch
EOF2
cat > "$T/ops/clusters/t-gcp.env" <<EOF2
PROVIDER=gcp
GCP_PROJECT=proj
GCP_ZONE=us-central1-a
GCP_INSTANCE=node1
GCP_MACHINE_TYPE=c4-highcpu-32
GCP_SCOPES=storage-rw
ARCHIVE_DIR=$T/arch
PISOT_SHARD=0/4
EOF2
printf 'k\n' > "$T/okey"; printf 'ssh-ed25519 AAAA test\n' > "$T/okey.pub"
cat > "$T/ops/clusters/t-oci.env" <<EOF2
PROVIDER=oci
OCI_COMPARTMENT_ID=ocid1.compartment.test
OCI_SUBNET_ID=ocid1.subnet.test
OCI_SHAPE=VM.Standard.E5.Flex
OCI_OCPUS=16
OCI_MEMORY_GB=32
OCI_SSH_KEY=$T/okey
ARCHIVE_DIR=$T/arch
PISOT_T_MIN=12
EOF2
cat > "$T/ops/clusters/t-arm.env" <<EOF2
PROVIDER=oci
OCI_COMPARTMENT_ID=ocid1.compartment.test
OCI_SUBNET_ID=ocid1.subnet.test
OCI_SHAPE=VM.Standard.A1.Flex
OCI_OCPUS=2
OCI_MEMORY_GB=12
OCI_SSH_KEY=$T/okey
EOF2

PASS=0; FAIL=0
check() { # check "name" command...
  local n="$1"; shift
  if "$@"; then PASS=$((PASS+1)); echo "ok   $n"; else FAIL=$((FAIL+1)); echo "FAIL $n"; fi
}
# START_WAIT is node by default; the older checks below confirm starts over SSH, so ops() keeps
# ssh unless a check sets START_WAIT itself (START_WAIT= , set but empty, means the real default).
ops() { START_WAIT="${START_WAIT-ssh}" START_NODE_WAIT="${START_NODE_WAIT:-5}" PATH="$T/bin:$PATH" HOME="$T/home" bash "$T/ops/$1" "${@:2}" 2>&1; }
logged() { grep -q -- "$1" "$LOG"; }
not() { ! "$@"; }
not_logged() { ! grep -q -- "$1" "$LOG"; }
reset() { : > "$LOG"; }

# --- deploy (AWS) ---
out="$(ops deploy.sh t-aws --yes)"; echo "$out" | tail -3
check "deploy creates a persistent Spot instance" logged 'SpotInstanceType=persistent,InstanceInterruptionBehavior=stop'
check "deploy sets stop-on-shutdown"            logged 'instance-initiated-shutdown-behavior stop'
check "deploy tags the cluster"                 logged 'pisot-cluster'
check "deploy ends working"                     grep -q 't-aws: working' <<<"$out"
out="$(ops deploy.sh t-aws --yes)"
check "deploy refuses when a node exists"       grep -q 'already exists' <<<"$out"
out="$(ops deploy.sh t-aws t-gcp --yes)"
check "deploy takes one cluster only"           grep -q 'one cluster at a time' <<<"$out"

# --- stop / start / update ---
reset; out="$(ops stop.sh t-aws)"
check "stop drains with SIGUSR1 first"          logged 'kill --kill-whom=main -s USR1 pisot-node'
check "stop then powers off"                    logged 'stop-instances'
check "stop reports stopped"                    grep -q 'stopped' <<<"$out"
reset; out="$(ops stop.sh t-aws)"
check "stop on a stopped node is a no-op"       not_logged 'stop-instances'
reset; out="$(ops update.sh t-aws)"
check "update on a stopped node does nothing"   grep -q 'update itself the next time' <<<"$out"
check "update on a stopped node makes no change" not_logged 'start-instances'
reset; out="$(ops start.sh t-aws)"
check "start starts the instance"               logged 'start-instances'
check "start shows the update line"             grep -q 'up to date at abc1234' <<<"$out"
reset; out="$(ops update.sh t-aws)"
check "update drains then restarts the service" logged 'systemctl start pisot-node'
check "update drains first"                     logged 'USR1'
reset; ops update.sh t-aws --check >/dev/null
check "update --check runs the checker only"    logged 'update.sh --check'
check "update --check does not restart"         not_logged 'systemctl start pisot-node'
reset; ops update.sh t-aws --force --yes >/dev/null
check "update --force passes --force"           logged 'update.sh --force'
reset; ops stop.sh t-aws --now >/dev/null
check "stop --now skips the patient drain"      not_logged 'USR1'
check "stop --now still stops the service"      logged 'systemctl stop pisot-node'

# --- snapshot_mount_setup.sh: off by default; sends the helper from this checkout and runs it as root on a running node ---
reset; out="$(ops snapshot_mount_setup.sh t-aws --yes)"
check "mount setup refuses a stopped node"       grep -q 'must be running' <<<"$out"
check "...and runs nothing on it"                not_logged 'sudo bash -s'
ops start.sh t-aws >/dev/null
: > "$T/remote.log"; reset; out="$(ops snapshot_mount_setup.sh t-aws --check)"
check "mount setup --check only checks"          grep -q 'install_snapshot_mount.sh" --check' "$T/remote.log"
check "...and sends the checkout's helper"       grep -q 'base64 -d > "$d/snapshot_mount.py"' "$T/remote.log"
check "...never running anything from /opt/pisot" not grep -q '/opt/pisot' "$T/remote.log"
: > "$T/remote.log"; reset; ops snapshot_mount_setup.sh t-aws --yes >/dev/null
check "mount setup installs as root on the node" grep -q 'install_snapshot_mount.sh" $' "$T/remote.log"
check "...from a root-owned temporary folder"    grep -q 'mktemp -d' "$T/remote.log"
: > "$T/remote.log"; reset; ops snapshot_mount_setup.sh t-aws --remove >/dev/null
check "mount setup --remove takes it away"       grep -q 'install_snapshot_mount.sh" --remove' "$T/remote.log"
: > "$T/remote.log"; reset; out="$(ops snapshot_mount_setup.sh t-aws --dry-run)"
check "mount setup --dry-run touches no node"    not_logged 'sudo bash -s'
check "...and says what it would send"           grep -q 'dry-run.*sha256' <<<"$out"
reset; out="$(ops snapshot_mount_setup.sh t-aws --check --remove)"
check "mount setup refuses --check with --remove" grep -q 'not both' <<<"$out"
check "...and runs nothing"                      not_logged 'sudo bash -s'
reset; out="$(ops snapshot_mount_setup.sh t-aws)"
check "mount setup asks before it installs"      grep -q 'confirmation needed' <<<"$out"
check "...and installs nothing without it"       not_logged 'sudo bash -s'
echo stopped > "$T/state"

# --- the grace period: a node that ran out of work stays up so its data can be collected ---
echo running > "$T/state"; echo 125 > "$T/in_grace"; reset; out="$(ops stop.sh t-aws)"
check "stop refuses a node in its grace period"  grep -q 'in its grace period (waiting for 2 min 5 s)' <<<"$out"
check "...and says how to override"              grep -q -- '--skip-grace' <<<"$out"
check "...and does not drain it"                 not_logged 'USR1'
check "...and does not power it off"             not_logged 'stop-instances'
check "...and does not park it"                  not_logged '/parked/'
reset; out="$(ops stop.sh t-aws --dry-run)"
check "stop --dry-run does not refuse"           not grep -q 'grace period' <<<"$out"
reset; out="$(ops stop.sh t-aws --skip-grace)"
check "stop --skip-grace stops it anyway"        logged 'stop-instances'
check "...after the usual drain"                 logged 'USR1'
echo running > "$T/state"; : > "$T/in_grace"; reset; out="$(ops stop.sh t-aws)"
check "stop does not refuse a node doing work"   logged 'stop-instances'
echo running > "$T/state"; echo 125 > "$T/in_grace"; reset
out="$(ops stop.sh t-aws --now --no-wait)"
check "stop --now is refused in the grace period too" not_logged 'stop-instances'
reset; out="$(ops teardown.sh t-aws --yes --no-archive)"
check "teardown refuses a node in its grace period" grep -q 'in its grace period' <<<"$out"
check "...and deletes nothing"                   not_logged 'terminate-instances'
reset; out="$(ops teardown.sh t-aws --yes --no-archive --skip-grace)"
check "teardown --skip-grace deletes it anyway"  logged 'terminate-instances'
rm -f "$T/in_grace"
# The probe must match the grace process, and nothing that only mentions the file or itself.
pat="$(sed -n "s/.*pgrep -f '\([^']*\)'.*/\1/p" "$HERE/lib.sh" | head -1 | sed 's/\\\\/\\/g')"
check "grace probe matches the wait itself"      bash -c "echo 'python3 -u /opt/pisot/src/cluster/node/wind_down.py --headline idle' | grep -Eq '$pat'"
check "grace probe ignores a pager on the file"  bash -c "! echo 'less /opt/pisot/src/cluster/node/wind_down.py' | grep -Eq '$pat'"
check "grace probe ignores its own command"      bash -c "! echo \"pgrep -f '$pat'\" | grep -Eq '$pat'"

# --- several clusters at once ---
echo none > "$T/state"; reset
out="$(ops start.sh t-aws t-gcp)"
check "several clusters need --yes"             grep -q 'need --yes' <<<"$out"

# --- teardown ---
echo running > "$T/state"; reset
out="$(ops teardown.sh t-aws --yes)"; echo "$out" | tail -4
check "teardown archives before deleting"       bash -c "ls '$T/arch'/t-aws-*.tgz >/dev/null 2>&1"
check "teardown verifies a checksum file"       bash -c "ls '$T/arch'/t-aws-*.tgz.sha256 >/dev/null 2>&1"
check "teardown cancels the Spot request"       logged 'cancel-spot-instance-requests'
check "teardown terminates"                     logged 'terminate-instances'
check "cancel comes before terminate"           bash -c "[ \$(grep -n cancel-spot '$LOG' | cut -d: -f1) -lt \$(grep -n terminate-instances '$LOG' | cut -d: -f1) ]"
echo stopped > "$T/state"; reset
out="$(ops teardown.sh t-aws --yes)"
check "teardown starts a stopped node to read it" logged 'start-instances'
echo running > "$T/state"; reset
out="$(ops teardown.sh t-aws --no-archive --yes)"
check "teardown --no-archive skips the tarball" not_logged 'tar -C'

# --- GCP + dry-run ---
echo none > "$T/state"; reset
out="$(ops deploy.sh t-gcp --yes --dry-run)"; echo "$out" | tail -3
check "gcp deploy builds a Spot/STOP create"    grep -q 'provisioning-model=SPOT' <<<"$out"
check "dry-run runs no create"                  not_logged 'instances create'
echo none > "$T/state"; reset
out="$(ops deploy.sh t-gcp --yes)"
check "gcp deploy creates the instance"         logged 'instances create node1'
reset; out="$(ops stop.sh t-gcp)"
check "gcp stop uses gcloud stop"               logged 'instances stop node1'
echo running > "$T/state"; reset
out="$(ops teardown.sh t-gcp --yes --dry-run)"
check "dry-run teardown deletes nothing"        not_logged 'instances delete'
check "dry-run teardown does not stop anything" not_logged 'instances stop'

# --- local provider (this machine, user-level service) ---
reset; out="$(ops deploy.sh t-local --yes)"; echo "$out" | tail -4
check "local deploy writes node.env with paths"   grep -q "PISOT_DATA=$T/home/.pisot/data" "$T/home/.pisot/node.env"
check "local deploy never powers off"             grep -q 'PISOT_POWEROFF_WHEN_DONE=0' "$T/home/.pisot/node.env"
check "local deploy clones and builds"            test -x "$T/home/.pisot/src/muse-resume/pipeline/enum_q"
check "local deploy installs the user unit"       test -f "$T/home/.config/systemd/user/pisot-node.service"
check "local deploy starts it"                     logged 'systemctl --user start --no-block pisot-node'
check "local deploy does not enable auto-start"   not_logged 'systemctl --user enable'
check "local deploy ends working"                 grep -q 't-local: working' <<<"$out"
out="$(ops deploy.sh t-local --yes)"
check "local deploy refuses a second time"        grep -q 'already exists' <<<"$out"
reset; ops stop.sh t-local >/dev/null
check "local stop drains with USR1 (no sudo)"     logged 'systemctl --user kill --kill-whom=main -s USR1 pisot-node'
check "local stop uses no sudo"                   not_logged 'sudo'
reset; out="$(ops start.sh t-local)"
check "local start starts the user service"       logged 'systemctl --user start --no-block pisot-node'
reset; ops update.sh t-local >/dev/null
check "local update restarts the user service"    logged 'systemctl --user start pisot-node'

# --- test runs on the local node ---
ABOUT=(--what "The small rows are searched again to try out the start command. It isn't a real test."
       --learn "Whether the start command passes its settings on to the machine." --series "This test stands alone and has no follow-up.")
L="$T/home/.pisot"; OV="$L/test.env"; DROP="$T/home/.config/systemd/user/pisot-node.service.d/test-run.conf"
RD="$L/data/speculative/t11-x"; mkdir -p "$T/node"; printf '#!/bin/bash\necho "update $PISOT_SRC $PISOT_REF" >> "%s"\n' "$LOG" > "$T/node/update.sh"
out="$(ops test.sh t-local start "${ABOUT[@]}" --t 11)"
check "test.sh refuses a running node"            grep -q 'stop it first' <<<"$out"
ops stop.sh t-local >/dev/null; cp "$L/node.env" "$T/node.env.before"
out="$(ops test.sh t-local start "${ABOUT[@]}" --t 11)"
check "test.sh refuses code without test runs"    grep -q 'too old for test runs' <<<"$out"
check "...and leaves no test settings behind"     test ! -e "$OV" -a ! -e "$DROP"
mkdir -p "$L/src/cluster/node" "$L/src/muse-resume/pipeline"
echo PISOT_SPECULATIVE_RUN_ID > "$L/src/cluster/node/run.sh"; echo --test-run > "$L/src/muse-resume/pipeline/worker.py"
out="$(ops test.sh t-local start --t 11)"
check "test.sh refuses a test without description" bash -c "grep -q 'what: missing' <<<'$out' && test ! -e '$OV'"
out="$(ops test.sh t-local start --t 11 "${ABOUT[@]}" --learn "Whether enum_q is faster.")"
check "test.sh refuses code words"                bash -c "grep -q 'name from the code' <<<'$out' && test ! -e '$OV'"
for bad in "--t x" "--t 12-11" "--t 11 --kind proof" "--t 11 --run-id a/b" "--t 11 --workers 0" "--t 11 --by a;b"; do
  out="$(ops test.sh t-local start "${ABOUT[@]}" $bad)"; check "test.sh rejects $bad" bash -c "grep -q ^error <<<'$out' && test ! -e '$OV'"
done
reset; out="$(ops test.sh t-local start "${ABOUT[@]}" --t 11 --dry-run)"
check "test.sh --dry-run changes nothing"         bash -c "! grep -q ' start' '$LOG' && test ! -e '$OV'"
reset; out="$(ops test.sh t-local start "${ABOUT[@]}" --t 11 --run-id t11-x --by Drew --workers 3)"; echo "$out" | tail -2
check "test.sh updates the node's code first"     logged "update $L/src main"
check "test.sh writes a speculative run"          bash -c "grep -q '^PISOT_MODE=speculative$' '$OV' && grep -q '^PISOT_SPECULATIVE_RUN_ID=t11-x$' '$OV' && grep -q '^PISOT_T_MIN=11$' '$OV' && grep -q '^PISOT_T_MAX=11$' '$OV'"
check "test.sh labels it"                         bash -c "grep -q '^PISOT_TEST_KIND=verification$' '$OV' && grep -q '^PISOT_TEST_BY=Drew$' '$OV'"
check "test.sh passes the description on"         bash -c "sed -n 's/^PISOT_TEST_ABOUT=//p' '$OV' | base64 -d | grep -q \"It isn't a real test\""
check "test.sh runs alone by default"             grep -q '^PISOT_TEST_SHARED=0$' "$OV"
check "test.sh never powers off or holds"         bash -c "grep -q '^PISOT_POWEROFF_WHEN_DONE=0$' '$OV' && grep -q '^PISOT_POWEROFF_WHEN_IDLE=0$' '$OV' && grep -q '^PISOT_HOLD=0$' '$OV'"
check "test.sh sets the worker count once"        test "$(grep -c '^PISOT_WORKERS=' "$OV")$(grep '^PISOT_WORKERS=' "$OV")" = 1PISOT_WORKERS=3
check "test settings are private"                 test "$(stat -c %a "$OV")" = 600
check "test settings override through systemd"    grep -q "^EnvironmentFile=$OV$" "$DROP"
check "test.sh reports the run"                   grep -q 'speculative/t11-x' <<<"$out"
out="$(ops test.sh t-local start "${ABOUT[@]}" --t 11 --run-id other)"
check "a second start is refused"                 grep -q 't11-x is still set up' <<<"$out"
echo '{"case":"A","t":11,"delta":0,"L":2}' > "$RD/results.jsonl"; ops stop.sh t-local >/dev/null
out="$(ops test.sh t-local wait)"; rc=$?
check "wait fails if the run did not complete"    bash -c "[ $rc != 0 ] && grep -q '1/2 cells' <<<'$out'"
echo '{"case":"A","t":11,"delta":0,"L":3}' >> "$RD/results.jsonl"
out="$(ops test.sh t-local wait)"; rc=$?
check "wait ends when every cell is done"         bash -c "[ $rc = 0 ] && grep -q 't11-x: complete' <<<'$out'"
echo '{"passed": false}' > "$RD/recheck_result.json"; out="$(ops test.sh t-local wait)"; rc=$?
check "wait: a recheck that did not pass fails, cells or not" bash -c "[ $rc != 0 ] && grep -q 'did not pass' <<<'$out'"
echo '{"passed": true}' > "$RD/recheck_result.json"; out="$(ops test.sh t-local wait)"; rc=$?
check "wait: a passed recheck is complete"         bash -c "[ $rc = 0 ] && grep -q 't11-x: complete' <<<'$out'"
rm -f "$RD/recheck_result.json"
ops start.sh t-local >/dev/null; reset; out="$(ops test.sh t-local end)"
check "end drains the run"                        logged 'USR1 pisot-node'
check "end removes the test settings"             test ! -e "$OV" -a ! -e "$DROP"
check "end keeps the results"                     test -s "$RD/results.jsonl"
check "end leaves node.env as it was"             cmp -s "$L/node.env" "$T/node.env.before"
check "node.env is private"                       test "$(stat -c %a "$L/node.env")" = 600
reset; out="$(ops test.sh t-local end)"
check "end without a run touches nothing"         bash -c "grep -q 'nothing to end' <<<'$out' && ! grep -q -e USR1 -e ' stop' '$LOG'"
reset; out="$(ops teardown.sh t-local --yes)"
check "local teardown archives data"              bash -c "ls '$T/arch'/t-local-*.tgz >/dev/null 2>&1"
check "local teardown removes the service"        logged 'systemctl --user disable --now pisot-node'
check "local teardown removes ~/.pisot"           test ! -e "$T/home/.pisot"
check "local teardown leaves other files alone"   test -d "$T/home"

# --- test runs on a cloud node ---
{ cat "$T/ops/clusters/t-gcp.env"; echo PISOT_MODE=speculative; } > "$T/ops/clusters/t-spec.env"
out="$(ops deploy.sh t-spec --dry-run --yes)"
check "deploy refuses a test without description" grep -q 'needs a plain-English description' <<<"$out"
OS="$T/overlay_sent"; RL="$T/remote.log"
has() { grep -qx -- "$1" "$OS"; }
echo stopped > "$T/state"; echo '1||0|0.5' > "$T/cinfo"; : > "$RL"
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" --survivors analysis/x.jsonl --per-cell 3 --run-id chk-1 --by Drew \
               --keep 15 --set PISOT_TEST_WALK_CAP_B=0 --set PISOT_REF=feat/x)"; echo "$out" | tail -2
check "cloud test powers on a stopped node"        logged 'instances start'
check "cloud test: a checker run"                  bash -c "grep -qx PISOT_SPECULATIVE_RUN_ID=chk-1 '$OS' && grep -qx PISOT_TEST_SURVIVORS=analysis/x.jsonl '$OS' && grep -qx PISOT_TEST_PER_CELL=3 '$OS'"
check "cloud test: speculative, not held"          bash -c "grep -qx PISOT_MODE=speculative '$OS' && grep -qx PISOT_HOLD=0 '$OS' && grep -qx PISOT_TEST_BY=Drew '$OS'"
check "cloud test: on --keep minutes, then off"    bash -c "grep -qx PISOT_IDLE_GRACE_SEC=900 '$OS' && grep -qx PISOT_POWEROFF_WHEN_DONE=1 '$OS'"
check "cloud test: budget = spent so far + \$2"     has PISOT_BUDGET_USD=2.50
check "cloud test: the overlay names itself"       has PISOT_TEST_OVERLAY=/var/lib/pisot/data/test.env
check "cloud test: --set settings"                 bash -c "grep -qx PISOT_TEST_WALK_CAP_B=0 '$OS' && grep -qx PISOT_REF=feat/x '$OS'"
check "cloud test: no search lines for a checker"  bash -c "grep -qx PISOT_T_MIN=1 '$OS' && grep -qx PISOT_T_MAX=0 '$OS'"
check "cloud test: overlay owned by the service"   grep -q 'chown pisot:pisot' "$RL"
check "cloud test: drop-in tolerates no overlay"   grep -q 'EnvironmentFile=-%s' "$RL"
check "cloud test: restarts the service"           grep -q 'systemctl restart --no-block pisot-node' "$RL"
check "cloud test reports the run"                 grep -q 'chk-1 is running' <<<"$out"
check "a default grace gives no warning"           bash -c "! grep -q 'PISOT_IDLE_GRACE_SEC' <<<'$out'"
# A node whose own node.env keeps a longer grace (a leftover from an earlier run) is named at start.
echo stopped > "$T/state"; echo '1||0|0.5|||300' > "$T/cinfo"
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" --t 9 --run-id grace-1 --keep 15)"
check "a node.env grace of 300 is warned about"    grep -q 'sets PISOT_IDLE_GRACE_SEC=300, not the default 45' <<<"$out"
check "...and the test still starts"               bash -c "grep -q 'grace-1 is running' <<<'$out' && grep -qx PISOT_IDLE_GRACE_SEC=900 '$OS'"
echo stopped > "$T/state"; echo '1||0|0.5' > "$T/cinfo"
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" --survivors analysis/x.csv.gz --run-id chk-2 --set PISOT_TEST_SURVIVORS_TIER=easy --set PISOT_TEST_SURVIVORS_PART=1/4)"
check "cloud test: part of a .csv.gz survivor file" bash -c "grep -qx PISOT_TEST_SURVIVORS=analysis/x.csv.gz '$OS' && grep -qx PISOT_TEST_SURVIVORS_TIER=easy '$OS' && grep -qx PISOT_TEST_SURVIVORS_PART=1/4 '$OS'"
echo running > "$T/state"; echo '1|chk-1|1|0.7' > "$T/cinfo"
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" --t 9 --run-id t9-a)"
check "a node still on after a test is reused"     bash -c "grep -q 'still on after chk-1' <<<'$out' && ! grep -q 'instances start' '$LOG' && grep -qx PISOT_SPECULATIVE_RUN_ID=t9-a '$OS'"
check "...the run before it named no cells"          bash -c "! grep -q PISOT_TEST_CELLS '$OS'"
check "...with its budget from what it spent"      has PISOT_BUDGET_USD=2.70
echo '1|t9-a|1|0.7' > "$T/cinfo"
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" --cells B13.1.7,B12.1.4 --cells A13.0.2 --run-id cells-1)"
check "cloud test: only some cells, lines from them" bash -c "grep -qx PISOT_TEST_CELLS=B13.1.7,B12.1.4,A13.0.2 '$OS' && grep -qx PISOT_T_MIN=12 '$OS' && grep -qx PISOT_T_MAX=13 '$OS'"
echo '1|cells-1|1|0.7' > "$T/cinfo"
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" --certs /home/me/t14run/out/root --run-id certs-1 --set PISOT_TEST_CERTCHECK_MODE=both)"
check "cloud test: a certificate-check run"        bash -c "grep -qx PISOT_TEST_CERTS=/home/me/t14run/out/root '$OS' && grep -qx PISOT_TEST_CERTCHECK_MODE=both '$OS' && grep -qx PISOT_SPECULATIVE_RUN_ID=certs-1 '$OS'"
check "...with no search lines"                     bash -c "grep -qx PISOT_T_MIN=1 '$OS' && grep -qx PISOT_T_MAX=0 '$OS' && ! grep -q PISOT_TEST_SURVIVORS '$OS'"
echo '1|certs-1|1|0.7' > "$T/cinfo"
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" --recheck t14cuts2/out/root --run-id rck-1)"
check "cloud test: a recheck run"                  bash -c "grep -qx PISOT_SPECULATIVE_RUN_ID=rck-1 '$OS' && grep -qx PISOT_TEST_RECHECK=t14cuts2/out/root '$OS' && grep -qx PISOT_TEST_KIND=verification '$OS'"
check "cloud test: no search lines for a recheck"  bash -c "grep -qx PISOT_T_MIN=1 '$OS' && grep -qx PISOT_T_MAX=0 '$OS' && ! grep -q 'PISOT_TEST_SURVIVORS\\|PISOT_TEST_CELLS' '$OS'"
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" --t 9 --run-id t9-c)"
check "...the run before it named no recheck"      bash -c "! grep -q PISOT_TEST_RECHECK '$OS'"
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" --recheck t14cuts2/out/root --dry-run)"
check "a recheck run gets its own run id"          grep -q 'recheck-' <<<"$out"
for bad in "--recheck /etc/x" "--recheck ../x" "--recheck a/../x" "--recheck a;b" "--recheck x --t 9" "--recheck x --cells B13.1.7" \
           "--recheck x --survivors analysis/x.jsonl" "--recheck x --certs /home/me/x" "--recheck x --per-cell 3" "--set PISOT_TEST_RECHECK=x"; do
  reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" $bad)"; check "cloud test rejects $bad" grep -q ^error <<<"$out"
done
echo '1|t9-a|0|0.7' > "$T/cinfo"; : > "$OS"
out="$(ops test.sh t-gcp start "${ABOUT[@]}" --t 9 --run-id t9-b)"
check "a running test is not replaced"             bash -c "grep -q 't9-a is still running' <<<'$out' && test ! -s '$OS'"
echo '1||0|0.7|s3://bucket/queue/jobs' > "$T/cinfo"
out="$(ops test.sh t-gcp start "${ABOUT[@]}" --t 9)"
check "a node on the job list is refused"          bash -c "grep -q 'job.py' <<<'$out' && test ! -s '$OS'"
echo '0||0|0.7' > "$T/cinfo"
out="$(ops test.sh t-gcp start "${ABOUT[@]}" --t 9)"
check "a node doing its normal work is refused"    bash -c "grep -q 'normal work' <<<'$out' && test ! -s '$OS'"
sed '/^GCP_AWS_CREDENTIALS_FILE/d' "$T/ops/clusters/t-gcp.env" > "$T/ops/clusters/t-gcp0.env"; echo PISOT_HOLD=0 >> "$T/ops/clusters/t-gcp0.env"
echo stopped > "$T/state"; reset; out="$(ops test.sh t-gcp0 start "${ABOUT[@]}" --t 9)"
check "a stopped proof node is not powered on"     bash -c "grep -q 'PISOT_HOLD=0' <<<'$out' && ! grep -q 'instances start' '$LOG'"
for bad in "--set PISOT_MODE=proof" "--set PISOT_TEST_X=a;b" "--set PISOT_TEST_OVERLAY=/x" "--set PISOT_TEST_ABOUT=x" "--budget 50" "--survivors /etc/x.jsonl" "--survivors ../x.jsonl" "--keep x" "--cells B13.1" "--cells B13.1.7;x" "--cells C9.0.2" "--cells B13.1.7" "--certs out/root" "--certs /a/../b" "--certs /a;b" "--certs /a --survivors analysis/x.jsonl"; do
  out="$(ops test.sh t-gcp start "${ABOUT[@]}" --t 9 $bad)"; check "cloud test rejects $bad" grep -q ^error <<<"$out"
done
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" --t 9 --dry-run)"
check "cloud test --dry-run changes nothing"       bash -c "grep -q dry-run <<<'$out' && ! grep -q 'instances start' '$LOG'"
echo running > "$T/state"; echo '1|chk-1|0|0.7' > "$T/cinfo"; echo '3 3 1 1' > "$T/cprog"
mkdir -p "$T/rundir"; echo '# Test run chk-1' > "$T/rundir/report.md"; tar -czf "$T/run.tgz" -C "$T/rundir" .
out="$(ops test.sh t-gcp wait)"; rc=$?
check "wait copies the run here and prints its report" bash -c "[ $rc = 0 ] && grep -q '# Test run chk-1' <<<'$out' && test -s '$T/home/pisot-test-runs/chk-1/report.md'"
echo '2 3 1 1' > "$T/cprog"; out="$(ops test.sh t-gcp wait)"; rc=$?
check "wait fails if the run ended unfinished"     bash -c "[ $rc != 0 ] && grep -q '2/3' <<<'$out'"
# wait on a recheck run: its verdict decides, not the group count (cloud) or the cell count (a failed cell stays open)
echo running > "$T/state"; echo '1|rck-1|0|0.7' > "$T/cinfo"; echo '3 3 1 1' > "$T/cprog"
for verdict in true false; do
  rm -rf "$T/rundir"; mkdir -p "$T/rundir"; echo '# Test run rck-1' > "$T/rundir/report.md"
  echo "{\"passed\": $verdict}" > "$T/rundir/recheck_result.json"; tar -czf "$T/run.tgz" -C "$T/rundir" .
  rm -rf "$T/home/pisot-test-runs/rck-1"; out="$(ops test.sh t-gcp wait)"; rc=$?
  if [ $verdict = true ]; then check "wait: a passed recheck exits 0"  bash -c "[ $rc = 0 ] && grep -q '# Test run rck-1' <<<'$out'"
  else check "wait: a failed recheck exits non-zero, with its report" bash -c "[ $rc != 0 ] && grep -q '# Test run rck-1' <<<'$out' && grep -q 'did not pass' <<<'$out'"; fi
done
# the copy fails while an old verdict says "passed" is lying around locally: it must not be believed
mkdir -p "$T/home/pisot-test-runs/rck-1"; echo '{"passed": true}' > "$T/home/pisot-test-runs/rck-1/recheck_result.json"; rm -f "$T/run.tgz"
out="$(ops test.sh t-gcp wait)"; rc=$?
check "wait: a failed copy fails, whatever an old verdict said" test "$rc" != 0
check "...and says that the folder was not copied"  grep -q 'was not copied' <<<"$out"
check "...and removes the old verdict"             test ! -e "$T/home/pisot-test-runs/rck-1/recheck_result.json"
# a watch-only run: a program the harness did not start, found by its systemd unit name
WATCH=(--watch-unit 'p1kit-runner@*.service' --watch-log /var/lib/p1kit/work/build.log)
echo running > "$T/state"; echo '1||0|0.5' > "$T/cinfo"; : > "$OS"
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" "${WATCH[@]}" --run-id watch-1 --by Drew)"; echo "$out" | tail -2
check "watch: a watch-only run"                    bash -c "grep -qxF 'PISOT_TEST_FOREIGN=p1kit-runner@*.service' '$OS' && grep -qx PISOT_TEST_FOREIGN_LOG=/var/lib/p1kit/work/build.log '$OS' && grep -qx PISOT_TEST_KIND=watch '$OS' && grep -qx PISOT_SPECULATIVE_RUN_ID=watch-1 '$OS'"
check "watch: never powers the node off"           bash -c "grep -qx PISOT_POWEROFF_WHEN_DONE=0 '$OS' && grep -qx PISOT_POWEROFF_WHEN_IDLE=0 '$OS'"
check "watch: adds no budget cap of its own"       bash -c "! grep -q PISOT_BUDGET_USD '$OS'"
check "watch: no search lines, runs alone"         bash -c "grep -qx PISOT_T_MIN=1 '$OS' && grep -qx PISOT_T_MAX=0 '$OS' && grep -qx PISOT_TEST_SHARED=0 '$OS' && ! grep -q 'PISOT_TEST_SURVIVORS\\|PISOT_TEST_CELLS' '$OS'"
check "watch: says the node stays on"              grep -q 'keeps its own budget cap and stays on' <<<"$out"
check "watch: reports the run"                     grep -q 'watch-1 is watching' <<<"$out"
check "watch: starts nothing but the service"      not_logged 'instances stop'
reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" --watch-unit 'a.service' --dry-run)"
check "watch: a default run id says watch"         grep -q 'watch-only run watch-' <<<"$out"
echo stopped > "$T/state"; : > "$OS"; reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" "${WATCH[@]}")"
check "watch: a stopped node is refused"           grep -q 'nothing running to watch' <<<"$out"
check "...and not powered on"                      not_logged 'instances start'
check "...and given no settings"                   test ! -s "$OS"
echo running > "$T/state"
for bad in "--watch-unit pisot-node.service" "--watch-unit pisot*.service" "--watch-unit *.service" "--watch-unit x" "--watch-unit x;y.service" \
           "--watch-unit a.service --t 9" "--watch-unit a.service --cells B13.1.7" "--watch-unit a.service --survivors analysis/x.jsonl" \
           "--watch-unit a.service --recheck x" "--watch-unit a.service --workers 2" "--watch-unit a.service --shared" \
           "--watch-unit a.service --watch-log rel.log" "--watch-unit a.service --watch-log /a/../b" "--watch-log /x/y.log" "--kind watch --t 9"; do
  reset; out="$(ops test.sh t-gcp start "${ABOUT[@]}" $bad)"; check "watch: rejects $bad" grep -q ^error <<<"$out"
done
echo '1|chk-9|0|0.7' > "$T/cinfo"; : > "$OS"; echo 1 > "$T/state.unused"
reset; out="$(ops test.sh t-local start "${ABOUT[@]}" --watch-unit a.service)"
check "watch: not for the PC's own node"           grep -q 'cloud nodes' <<<"$out"
echo '1|watch-1|0|0.7||p1kit-runner@*.service' > "$T/cinfo"; echo '0 0 1 1' > "$T/cprog"
rm -rf "$T/rundir"; mkdir -p "$T/rundir"; echo '# Watched program watch-1' > "$T/rundir/report.md"; tar -czf "$T/run.tgz" -C "$T/rundir" .
reset; out="$(ops test.sh t-gcp wait)"; rc=$?
check "watch: wait ends when the watch is over, whatever the count" test "$rc" = 0
check "...prints the report"                       grep -q '# Watched program watch-1' <<<"$out"
check "...and says the node is back on its own settings" grep -q 'back on its own settings' <<<"$out"
check "...and not that it powers off"              not grep -q 'powers itself off' <<<"$out"
reset; out="$(ops test.sh t-gcp end)"
check "watch: end drains the watch"                logged 'USR1 pisot-node'
check "watch: end puts the node back to its own settings" logged 'systemctl restart --no-block pisot-node'
check "watch: end does not power the node off"     not_logged 'instances stop'
check "watch: end says the program was not touched" grep -q 'program was not touched' <<<"$out"
echo '1|rck-1|0|0.7' > "$T/cinfo"

reset; out="$(ops test.sh t-gcp end)"
check "end drains the run"                         logged 'USR1 pisot-node'
check "end removes the test settings"              logged 'rm -f /var/lib/pisot/data/test.env /etc/systemd/system/pisot-node.service.d/test-run.conf'
check "end powers the node off"                    logged 'instances stop'
echo running > "$T/state"; echo 200 > "$T/in_grace"; reset; out="$(ops test.sh t-gcp end)"
check "end refuses a node in its grace period"     grep -q 'in its grace period (waiting for 3 min 20 s)' <<<"$out"
check "...changing nothing"                        bash -c "! grep -q -e USR1 -e 'rm -f' -e 'instances stop' '$LOG'"
reset; out="$(ops test.sh t-gcp end --skip-grace)"
check "end --skip-grace ends it anyway"            logged 'instances stop'
rm -f "$T/in_grace"; echo running > "$T/state"; reset; out="$(ops test.sh t-gcp end)"
check "end does not refuse a node doing work"      logged 'instances stop'
reset; out="$(ops test.sh t-gcp end)"
check "end on a stopped node does nothing"         bash -c "grep -q 'already stopped' <<<'$out' && ! grep -q ssh '$LOG'"

# --- node.env rendering / safety ---
user_data() { PATH="$T/bin:$PATH" bash -c ". '$T/ops/lib.sh'; load_cluster t-aws; make_userdata"; }
check "user-data writes the cluster settings"   bash -c "$(declare -f user_data); PATH='$T/bin:$PATH'; T='$T'; user_data | grep -q 'PISOT_S3_QUEUE=s3://bucket/queue'"
echo 'PISOT_BAD="has space"' >> "$T/ops/clusters/t-aws.env"
check "values with spaces are rejected"         bash -c "PATH='$T/bin:$PATH' bash -c \". '$T/ops/lib.sh'; load_cluster t-aws; make_userdata\" 2>&1 | grep -q 'plain'"

# --- optional AWS key for a GCP node on the S3 queue ---
printf 'AKIATESTKEY0000000 secretvalue123\n' > "$T/awskey"
gcp_ud() { PATH="$T/bin:$PATH" bash -c ". '$T/ops/lib.sh'; load_cluster t-gcp; make_userdata"; }
check "gcp user-data has no AWS key unless asked" bash -c "$(declare -f gcp_ud); T='$T'; ! gcp_ud | grep -q AWS_ACCESS_KEY_ID"
echo "GCP_AWS_CREDENTIALS_FILE=$T/awskey" >> "$T/ops/clusters/t-gcp.env"
check "gcp user-data carries the AWS key when configured" bash -c "$(declare -f gcp_ud); T='$T'; gcp_ud | grep -q '^AWS_ACCESS_KEY_ID=AKIATESTKEY0000000$'"
check "gcp user-data sets the key's region"          bash -c "$(declare -f gcp_ud); T='$T'; gcp_ud | grep -q '^AWS_DEFAULT_REGION=us-east-2$'"
printf 'onlyonefield\n' > "$T/badkey"
sed -i "s#GCP_AWS_CREDENTIALS_FILE=.*#GCP_AWS_CREDENTIALS_FILE=$T/badkey#" "$T/ops/clusters/t-gcp.env"
check "a malformed key file is rejected"             bash -c "$(declare -f gcp_ud); T='$T'; gcp_ud 2>&1 | grep -q 'ACCESS_KEY_ID SECRET'"

# --- hold by default; release lifts it ---
sed '/PISOT_BAD/d' "$T/ops/clusters/t-aws.env" > "$T/ops/clusters/t-hold.env"
hold_ud() { PATH="$T/bin:$PATH" bash -c ". '$T/ops/lib.sh'; load_cluster t-hold; make_userdata"; }
check "new nodes are written held by default"       bash -c "$(declare -f hold_ud); T='$T'; hold_ud | grep -q '^PISOT_HOLD=1$'"
echo 'PISOT_HOLD=0' >> "$T/ops/clusters/t-hold.env"
check "an explicit PISOT_HOLD=0 is respected"        bash -c "$(declare -f hold_ud); T='$T'; hold_ud | grep -q '^PISOT_HOLD=0$'"
check "release.sh exists and parses"                 bash -n "$T/ops/release.sh"

# --- set_env.sh: one allowed line of node.env, then a restart ---
echo running > "$T/state"; echo 0 > "$T/env_value"; reset; out="$(ops set_env.sh t-aws PISOT_JOBS_STAY_FOR_HELD_MIN=35 --yes)"
check "set_env drains the node first"               logged 'kill --kill-whom=main -s USR1 pisot-node'
check "set_env writes the line into node.env"       logged "echo 'PISOT_JOBS_STAY_FOR_HELD_MIN=35' >>"
check "set_env restarts the service"                logged 'systemctl start pisot-node'
check "set_env reads the value back and says so"    grep -q 'PISOT_JOBS_STAY_FOR_HELD_MIN=35 is set' <<<"$out"
check "set_env reminds you of the cluster file"     grep -q 'clusters/t-aws.env' <<<"$out"
reset; out="$(ops set_env.sh t-aws PISOT_JOBS_STAY_FOR_HELD_MIN=35 --yes)"
check "already set: nothing is drained or restarted" bash -c "grep -q 'already 35' <<<'$out' && ! grep -q -e USR1 -e 'systemctl start' '$LOG'"
echo 0 > "$T/env_value"
for bad in PISOT_JOBS_STAY_FOR_HELD_MIN=121 PISOT_JOBS_STAY_FOR_HELD_MIN=-1 \
           PISOT_JOBS_STAY_FOR_HELD_MIN=soon PISOT_JOBS_STAY_FOR_HELD_MIN= PISOT_JOBS_STAY_FOR_HELD_MIN=99999 \
           PISOT_ASTRA_WALK=fastest PISOT_ASTRA_WALK= PISOT_ASTRA_WALK=Fast \
           "PISOT_X=a b" "PISOT_X=a'b" 'PISOT_X=a`b' 'PISOT_X=a$b' 'PISOT_X=a"b' 'PISOT_X=a;b' 'PISOT_X=a|b' 'PISOT_X=a\b' 'PISOT_X=a&b'; do
  reset; out="$(ops set_env.sh t-aws "$bad" --yes)"
  check "set_env refuses $bad"                      grep -q 'error: PISOT' <<<"$out"
  check "set_env reaches no machine for $bad"       bash -c "! grep -q -e ssh -e 'describe-instances' '$LOG'"
done
reset; out="$(ops set_env.sh t-aws 'PISOT_X$Y=1' --yes)"
check "set_env refuses a name that is not capitals, digits, underscores" bash -c "! grep -q -e ssh -e 'describe-instances' '$LOG'"
reset; out="$(ops set_env.sh t-aws PISOT_HOLD=0 --dry-run)"
check "set_env now accepts any other well-formed setting" bash -c "grep -q 'dry-run' <<<'$out' && grep -q 'set PISOT_HOLD=0' <<<'$out'"
reset; out="$(ops set_env.sh t-aws PISOT_ASTRA_WALK=fast --dry-run)"
check "set_env accepts PISOT_ASTRA_WALK=fast (dry run)" bash -c "grep -q 'dry-run' <<<'$out' && grep -q 'set PISOT_ASTRA_WALK=fast' <<<'$out'"
reset; out="$(ops set_env.sh t-aws PISOT_ASTRA_WALK=python --dry-run)"
check "set_env accepts PISOT_ASTRA_WALK=python (dry run)" bash -c "grep -q 'set PISOT_ASTRA_WALK=python' <<<'$out'"
reset; out="$(ops set_env.sh t-aws --yes)"
check "set_env needs a setting"                     grep -q 'give one setting' <<<"$out"
reset; out="$(ops set_env.sh t-aws PISOT_JOBS_STAY_FOR_HELD_MIN=35 PISOT_HOLD=0 --yes)"
check "set_env takes one setting at a time"         grep -q 'one setting at a time' <<<"$out"
reset; out="$(ops set_env.sh t-aws PISOT_JOBS_STAY_FOR_HELD_MIN=35 --dry-run)"
check "set_env --dry-run changes nothing"           bash -c "grep -q 'dry-run' <<<'$out' && ! grep -q -e USR1 -e 'systemctl start' -e mktemp '$LOG'"
echo stopped > "$T/state"; reset; out="$(ops set_env.sh t-aws PISOT_JOBS_STAY_FOR_HELD_MIN=35 --yes)"
check "set_env refuses a stopped node"              bash -c "grep -q 'start it first' <<<'$out' && ! grep -q -e USR1 -e 'start-instances' '$LOG'"
echo running > "$T/state"; echo 200 > "$T/in_grace"; reset; out="$(ops set_env.sh t-aws PISOT_JOBS_STAY_FOR_HELD_MIN=35 --yes)"
check "set_env refuses a node in its grace period"  bash -c "grep -q 'in its grace period' <<<'$out' && ! grep -q -e USR1 -e mktemp '$LOG'"
rm -f "$T/in_grace"
: > "$T/old_code"; reset; out="$(ops set_env.sh t-aws PISOT_JOBS_STAY_FOR_HELD_MIN=35 --yes)"
check "set_env warns when the node's code is older"  grep -q 'does not read PISOT_JOBS_STAY_FOR_HELD_MIN yet' <<<"$out"
rm -f "$T/old_code"; echo 0 > "$T/env_value"; : > "$T/edit_fail"; reset; out="$(ops set_env.sh t-aws PISOT_JOBS_STAY_FOR_HELD_MIN=35 --yes)"
check "a failed edit starts the service again"       bash -c "grep -q 'was not changed' <<<'$out' && grep -q 'systemctl start pisot-node' '$LOG'"
rm -f "$T/edit_fail"

# --- parked: stopped on purpose, so the orchestrator leaves it off ---
sed -i '/PISOT_BAD/d' "$T/ops/clusters/t-aws.env"
echo running > "$T/state"; reset; out="$(ops stop.sh t-aws)"
check "stop parks the node in the status bucket"    logged 'aws s3 cp - s3://bucket/parked/t-aws.json'
check "the parked marker says who and why"          bash -c "grep -q '\"cluster\":\"t-aws\"' '$T/parked_body' && grep -q 'stopped by stop.sh' '$T/parked_body'"
check "stop says it is parked"                      grep -q 'parked' <<<"$out"
reset; ops stop.sh t-aws >/dev/null
check "stop on a stopped node parks it too"         logged 'parked/t-aws.json'
reset; ops start.sh t-aws >/dev/null
check "start removes the parked marker"             logged 'aws s3 rm s3://bucket/parked/t-aws.json'
# The unpark now runs beside the cloud start (it used to come first). The rule: both happen, the
# unpark is launched no later than the start, and start.sh waits for both before it reports.
check "unpark and start both happen"                bash -c "grep -q 'parked/t-aws' '$LOG' && grep -q start-instances '$LOG'"
check "unpark is launched no later than the start"  bash -c "[ \$(grep -n 'parked/t-aws' '$LOG' | head -1 | cut -d: -f1) -le \$(grep -n start-instances '$LOG' | cut -d: -f1) ]"
rm -f "$T/rm_done" "$T/start_before_rm_done"; : > "$T/rm_slow"
echo stopped > "$T/state"; reset; out="$(ops start.sh t-aws --no-wait)"
check "a slow unpark does not hold the start back"  test -f "$T/start_before_rm_done"
check "start.sh waits for the unpark before it ends" test -f "$T/rm_done"
check "start still says it is starting"             grep -q 't-aws: starting' <<<"$out"
rm -f "$T/rm_done" "$T/start_before_rm_done"; echo running > "$T/state"; reset; out="$(ops start.sh t-aws)"
check "already running: waits for the unpark too"   bash -c "test -f '$T/rm_done' && grep -q 'already running' <<<'$out'"
rm -f "$T/rm_slow" "$T/rm_done"; : > "$T/rm_fail"; echo stopped > "$T/state"; reset; out="$(ops start.sh t-aws --no-wait)"
check "a failed unpark is as quiet as before"       bash -c "grep -q 't-aws: starting' <<<'$out' && grep -q start-instances '$LOG'"
rm -f "$T/rm_fail"
echo stopped > "$T/state"; reset; out="$(ops start.sh t-aws --dry-run)"
check "dry-run still shows the unpark"              grep -q '\[dry-run\] unpark t-aws' <<<"$out"
reset; ops stop.sh t-aws --dry-run >/dev/null
check "dry-run stop writes no marker"               not_logged 's3 cp -'
echo running > "$T/state"; reset; out="$(ops stop.sh t-gcp)"
check "no status bucket: stop warns, still stops"   bash -c "grep -q 'no parked marker' <<<'$out' && grep -q 'instances stop' '$LOG'"
reset; ops stop.sh t-local >/dev/null 2>&1
check "the local node is never parked"              not_logged 'parked/'
echo running > "$T/state"; reset; ops teardown.sh t-aws --no-archive --yes >/dev/null
check "teardown removes the parked marker"          logged 'aws s3 rm s3://bucket/parked/t-aws.json'

# --- Oracle (PROVIDER=oci) ---
echo none > "$T/state"; reset
out="$(ops deploy.sh t-oci --yes)"; echo "$out" | tail -3
check "oci deploy launches the Flex shape"          logged 'compute instance launch .*--shape VM.Standard.E5.Flex --shape-config {"ocpus":16,"memoryInGBs":32}'
check "oci deploy passes key and first-boot script" bash -c "grep -q -- '--ssh-authorized-keys-file $T/okey.pub --user-data-file' '$LOG'"
check "oci deploy tags the cluster"                 logged '"pisot-cluster":"t-oci"'
check "oci deploy is on demand by default"          not_logged 'preemptible-instance-config'
check "oci deploy looks up Ubuntu 24.04 for the shape" logged 'image list .*--operating-system-version 24.04 --shape VM.Standard.E5.Flex'
check "oci deploy plan shows vCPUs and a price"     bash -c "grep -q '16 OCPU (32 vCPU, x86_64)' <<<'$out' && grep -q '0.544/h list price (unverified' <<<'$out'"
check "oci deploy ends working"                     grep -q 't-oci: working' <<<"$out"
out="$(ops deploy.sh t-oci --yes)"
check "oci deploy refuses when a node exists"       grep -q 'already exists' <<<"$out"
reset; out="$(ops stop.sh t-oci)"
check "oci stop drains first"                       logged 'USR1'
check "oci stop is a soft (ACPI) stop"              logged 'instance action --instance-id ocid1.instance.test --action SOFTSTOP'
check "oci stop reports stopped"                    grep -q 'stopped' <<<"$out"
reset; out="$(ops start.sh t-oci)"
check "oci start starts the instance"               logged 'action START'
check "oci start reaches the node over ssh"         grep -q 'up to date at abc1234' <<<"$out"
echo running > "$T/state"; reset
out="$(ops teardown.sh t-oci --yes)"; echo "$out" | tail -2
check "oci teardown archives through scp"           bash -c "grep -q 'scp .*ubuntu@5.6.7.8:/tmp/t-oci-' '$LOG' && ls '$T/arch'/t-oci-*.tgz >/dev/null 2>&1"
check "oci teardown deletes the boot volume too"    logged 'instance terminate --instance-id ocid1.instance.test --preserve-boot-volume false --force'
check "oci node with no instance reads none"        bash -c "PATH='$T/bin:$PATH' bash -c \". '$T/ops/lib.sh'; load_cluster t-oci; node_state\" | grep -qx none"
echo none > "$T/state"

# --- Oracle: the guest powered itself off, but Oracle still says RUNNING (and bills it) ---
{ cat "$T/ops/clusters/t-oci.env"; echo "PISOT_STATUS_S3_URI=s3://bkt/status_t_ocig.json"; } > "$T/ops/clusters/t-ocig.env"
NOW="$(date -u +%s)"
marker() { printf '{"cluster":"t-ocig","parked_ts":%s,"reason":"powered itself off: out of work","by":"%s"}\n' "$1" "$2" > "$T/marker_body"; }
feed() { printf '{"updated_ts": %s}\n' "$1" > "$T/feed_body"; }
nstate() { PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster t-ocig; node_state" 2>/dev/null; }
echo running > "$T/state"; rm -f "$T/marker_body" "$T/feed_body"
check "oci RUNNING with no parked marker reads running"          bash -c "[ '$(nstate)' = running ]"
marker $((NOW-3600)) node; feed $((NOW-3600))
check "oci RUNNING, parked by the node, silent since: stopped"   bash -c "[ '$(nstate)' = stopped ]"
feed $((NOW-100))
check "oci RUNNING but the node reported after parking: running" bash -c "[ '$(nstate)' = running ]"
feed $((NOW-3600)); marker $((NOW-3600)) alice
check "oci RUNNING, parked by a person, not the node: running"   bash -c "[ '$(nstate)' = running ]"
marker $((NOW-30)) node; feed $((NOW-30))
check "oci RUNNING, parked 30 s ago, still shutting down: running" bash -c "[ '$(nstate)' = running ]"
marker $((NOW-3600)) node; rm -f "$T/feed_body"
check "oci RUNNING with an unreadable feed reads running"        bash -c "[ '$(nstate)' = running ]"
printf 'not json\n' > "$T/marker_body"; feed $((NOW-3600))
check "oci RUNNING with an unreadable marker reads running"      bash -c "[ '$(nstate)' = running ]"

marker $((NOW-3600)) node; feed $((NOW-3600)); echo running > "$T/state"; reset
out="$(ops start.sh t-ocig)"
check "oci start of a parked-off RUNNING guest stops it first"   logged 'action STOP'
check "oci start then starts it"                                 logged 'action START'
check "oci start does not call it already running"               not grep -q 'already running' <<<"$out"
check "oci start stops before it starts"                         bash -c "[ \$(grep -n 'action STOP' '$LOG' | head -1 | cut -d: -f1) -lt \$(grep -n 'action START' '$LOG' | head -1 | cut -d: -f1) ]"
marker $((NOW-3600)) node; feed $((NOW-3600)); echo running > "$T/state"; reset
out="$(ops stop.sh t-ocig)"
check "oci stop of a parked-off RUNNING guest ends the billing"  logged 'action STOP'
check "oci stop of it is not the ACPI soft stop"                 not_logged 'action SOFTSTOP'
check "oci stop of it says why"                                  grep -q 'powered off but Oracle still lists it as running' <<<"$out"
# node_stop_off_guest: the orchestrator's STOP for a guest that is off but still billed (ORCH_STOP_OFF_GUESTS)
nsh() { PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster t-ocig; $1" >/dev/null 2>&1; }
marker $((NOW-3600)) node; feed $((NOW-3600)); echo running > "$T/state"; reset
nsh node_stop_off_guest; rc=$?
check "off-guest stop: sends an API STOP"                        logged 'action STOP'
check "off-guest stop: never the soft stop"                      not_logged 'action SOFTSTOP'
check "off-guest stop: returns 0"                                bash -c "[ $rc = 0 ]"
check "off-guest stop: Oracle then says STOPPED"                 bash -c "[ \"\$(cat '$T/state')\" = stopped ]"
reset; nsh node_stop_off_guest; rc=$?
check "off-guest stop: asked again, sends nothing"               not_logged 'action'
check "off-guest stop: asked again, returns 1"                   bash -c "[ $rc = 1 ]"
reset; out="$(ops start.sh t-ocig)"
check "start after the off-guest stop: no second STOP"           not_logged 'action STOP'
check "start after the off-guest stop: just START"               logged 'action START'
check "start after the off-guest stop: no STOP failure"          not grep -qi 'did not report STOPPED' <<<"$out"
marker $((NOW-3600)) node; feed $((NOW-3600)); echo stopped > "$T/state"; reset
out="$(ops stop.sh t-ocig)"
check "stop.sh of an already STOPPED parked-off guest: no STOP"  not_logged 'action'
check "stop.sh of it says already stopped"                       grep -q 'already stopped' <<<"$out"
feed $((NOW-100)); echo running > "$T/state"; reset; nsh node_stop_off_guest; rc=$?
check "off-guest stop: node reported after parking: nothing"     not_logged 'action'
check "off-guest stop: node reported after parking: returns 1"   bash -c "[ $rc = 1 ]"
marker $((NOW-3600)) alice; feed $((NOW-3600)); reset; nsh node_stop_off_guest; rc=$?
check "off-guest stop: parked by a person: nothing"              not_logged 'action'
marker $((NOW-3600)) node; rm -f "$T/feed_body"; reset; nsh node_stop_off_guest; rc=$?
check "off-guest stop: unreadable feed: nothing"                 not_logged 'action'
marker $((NOW-3600)) node; feed $((NOW-3600)); echo running > "$T/state"; reset
PATH="$T/bin:$PATH" HOME="$T/home" DRY_RUN=1 bash -c ". '$T/ops/lib.sh'; load_cluster t-ocig; DRY_RUN=1; node_stop_off_guest" >/dev/null 2>&1
check "off-guest stop: dry run sends no STOP"                    not_logged 'action STOP'
rm -f "$T/marker_body" "$T/feed_body"; echo running > "$T/state"; reset
out="$(ops start.sh t-ocig)"
check "oci start of a really running node changes nothing"       not_logged 'action'

# --- Oracle: RUNNING, no parked marker, but the node is silent and SSH is dead (guest_silent_off) ---
rm -f "$T/marker_body"; feed $((NOW-3600)); touch "$T/ssh_down"; echo running > "$T/state"; reset
out="$(ops start.sh t-ocig --no-wait)"   # --no-wait: the stubbed ssh stays down, so there is no node to wait for
check "silent: no marker, stale feed, no ssh: stops it first"    logged 'action STOP'
check "silent: ...then starts it"                                logged 'action START'
check "silent: ...and says why"                                  grep -q 'has not reported for 60 min and SSH does not answer' <<<"$out"
check "silent: does not call it already running"                 not grep -q 'already running' <<<"$out"
check "silent: stops before it starts"                           bash -c "[ \$(grep -n 'action STOP' '$LOG' | head -1 | cut -d: -f1) -lt \$(grep -n 'action START' '$LOG' | head -1 | cut -d: -f1) ]"
check "silent: probed ssh more than once before deciding"        bash -c "[ \$(grep -c '^ssh ' '$LOG') -ge 12 ]"
rm -f "$T/ssh_down"; feed $((NOW-3600)); echo running > "$T/state"; reset
out="$(ops start.sh t-ocig)"
check "silent feed but ssh answers: changes nothing"             not_logged 'action'
check "silent feed but ssh answers: reads already running"       grep -q 'already running' <<<"$out"
touch "$T/ssh_down"; feed $((NOW-100)); echo running > "$T/state"; reset
out="$(ops start.sh t-ocig)"
check "fresh feed, ssh not answering: changes nothing"           not_logged 'action'
check "fresh feed: does not even probe ssh"                      not_logged '^ssh '
rm -f "$T/feed_body"; echo running > "$T/state"; reset
out="$(ops start.sh t-ocig)"
check "unreadable feed, ssh dead: changes nothing"               not_logged 'action'
feed $((NOW-3600)); echo running > "$T/state"; reset
out="$(ops start.sh t-ocig --dry-run)"
check "dry run never probes or stops"                            bash -c "! grep -q 'action' '$LOG' && ! grep -q '^ssh ' '$LOG'"
feed $((NOW-3600)); echo running > "$T/state"; reset
out="$(PISOT_GUEST_SILENT_SEC=7200 ops start.sh t-ocig)"
check "feed younger than PISOT_GUEST_SILENT_SEC: changes nothing" not_logged 'action'
rm -f "$T/ssh_down" "$T/feed_body"; echo none > "$T/state"
echo none > "$T/state"
{ cat "$T/ops/clusters/t-oci.env"; echo OCI_PREEMPTIBLE=1; } > "$T/ops/clusters/t-ocip.env"
out="$(ops deploy.sh t-ocip --yes --dry-run)"
check "oci preemptible needs the shared queue"      grep -q 'needs PISOT_S3_QUEUE' <<<"$out"
echo PISOT_S3_QUEUE=s3://bucket/queue >> "$T/ops/clusters/t-ocip.env"
out="$(ops deploy.sh t-ocip --yes --dry-run)"
check "oci preemptible: deleted when reclaimed, half price" bash -c "grep -q 'preemptionAction' <<<'$out' && grep -q 'DELETED when reclaimed' <<<'$out' && grep -q '0.272/h' <<<'$out'"
out="$(ops deploy.sh t-arm --yes --dry-run)"
check "oci Arm node held by default may deploy"     bash -c "grep -q 'aarch64' <<<'$out' && grep -q 'test runs only' <<<'$out' && grep -q 'Always Free' <<<'$out'"
check "oci Arm counts cores, not vCPU pairs"        grep -q '2 OCPU (2 vCPU, aarch64)' <<<"$out"
echo PISOT_HOLD=0 >> "$T/ops/clusters/t-arm.env"
out="$(ops deploy.sh t-arm --yes --dry-run)"
check "oci Arm refuses proof work"                  grep -q 'parity test first' <<<"$out"
echo PISOT_MODE=speculative >> "$T/ops/clusters/t-arm.env"; echo PISOT_TEST_ABOUT=eA== >> "$T/ops/clusters/t-arm.env"
out="$(ops deploy.sh t-arm --yes --dry-run)"
check "oci Arm allows a test run"                   bash -c "! grep -q 'parity test first' <<<'$out' && grep -q 'compute instance launch' <<<'$out'"
printf 'AKIAOCITEST0000000 secretoci\n' > "$T/ocikey"
oci_ud() { PATH="$T/bin:$PATH" bash -c ". '$T/ops/lib.sh'; load_cluster t-oci; make_userdata"; }
check "oci user-data has no AWS key unless asked"   bash -c "$(declare -f oci_ud); T='$T'; ! oci_ud | grep -q AWS_ACCESS_KEY_ID"
printf 'OCI_AWS_CREDENTIALS_FILE=%s\nOCI_AWS_REGION=us-east-1\n' "$T/ocikey" >> "$T/ops/clusters/t-oci.env"
check "oci user-data carries the AWS key when configured" bash -c "$(declare -f oci_ud); T='$T'; oci_ud | grep -q '^AWS_ACCESS_KEY_ID=AKIAOCITEST0000000$' && oci_ud | grep -q '^AWS_DEFAULT_REGION=us-east-1$'"
check "an unknown provider is refused"              bash -c "printf 'PROVIDER=azure\n' > '$T/ops/clusters/t-bad.env'; PATH='$T/bin:$PATH' bash '$T/ops/start.sh' t-bad 2>&1 | grep -q 'aws, gcp, oci or local'"

# --- fast start/wait regressions ---
echo running > "$T/state"; reset
st="$(PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster t-aws; node_state")"
check "aws node_state returns running in 1 call"    bash -c "[ '$st' = running ] && [ \$(grep -c 'ec2 describe-instances' '$LOG') -eq 1 ]"
reset
st="$(PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster t-oci; node_state")"
check "oci node_state returns running in 1 call"    bash -c "[ '$st' = running ] && [ \$(grep -c '^oci compute instance' '$LOG') -eq 1 ]"
reset
PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster t-aws; wait_service 5" >/dev/null
check "wait_service makes 1 ssh call when active"   bash -c "[ \$(grep -c '^ssh ' '$LOG') -eq 1 ]"
touch "$T/inactive"; echo 3 > "$T/nrestarts"; reset
PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster t-aws; wait_service 5" >/dev/null 2>&1; rc=$?
check "wait_service fails fast on NRestarts=3"      bash -c "[ $rc != 0 ] && [ \$(grep -c '^ssh ' '$LOG') -eq 1 ]"
rm -f "$T/inactive" "$T/nrestarts"
reset
PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster t-aws; wait_ssh" >/dev/null
check "wait_ssh uses ConnectTimeout=5"              logged 'ConnectTimeout=5'
reset
PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster t-aws; node_ssh true" >/dev/null
check "normal node_ssh keeps ConnectTimeout=15"     logged 'ConnectTimeout=15'
check "IP cache clears on stop/start/terminate"     bash -c "PATH='$T/bin:$PATH' HOME='$T/home' bash -c \". '$T/ops/lib.sh'; load_cluster t-aws; _CACHED_NODE_IP=1.2.3.4; node_stop_cloud; [ -z \\\"\$_CACHED_NODE_IP\\\" ] && _CACHED_NODE_IP=1.2.3.4; node_start; [ -z \\\"\$_CACHED_NODE_IP\\\" ]\""

# --- spot start retry: IncorrectSpotRequestState is retried every SPOT_RETRY_SEC (default 5 s) ---
spot_start() { PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster t-aws; $1node_start" 2>&1; }
echo stopped > "$T/state"; echo 2 > "$T/spot_fails"; reset
out="$(spot_start '')"; rc=$?
check "spot start succeeds after two refusals"      bash -c "[ $rc = 0 ] && [ \$(grep -c 'start-instances' '$LOG') -eq 3 ]"
check "spot retry sleeps 5 s by default"            bash -c "[ \$(grep -c '^sleep 5\$' '$LOG') -eq 2 ] && ! grep -q '^sleep 30' '$LOG'"
check "spot retry warns it is waiting"              bash -c "echo '$out' | grep -q 'spot request not ready'"
echo stopped > "$T/state"; echo 1 > "$T/spot_fails"; reset
spot_start 'SPOT_RETRY_SEC=20; ' >/dev/null
check "SPOT_RETRY_SEC sets the wait"                bash -c "[ \$(grep -c '^sleep 20\$' '$LOG') -eq 1 ]"
echo stopped > "$T/state"; echo 1000 > "$T/spot_fails"; reset
spot_start '' >/dev/null; rc=$?
check "spot retry gives up after 5 minutes"         bash -c "[ \$(grep -c '^sleep 5\$' '$LOG') -eq 60 ] && [ \$(grep -c 'start-instances' '$LOG') -eq 61 ]"
rm -f "$T/spot_fails"

# --- restart guard: no start while a snapshot-inspection volume is attached (lib.sh snapshot_volume_guard) ---
echo stopped > "$T/state"; echo 2 > "$T/vol_body"; reset
out="$(spot_start '')"; rc=$?
check "guard: node_start is refused with code 3"    bash -c "[ $rc = 3 ]"
check "guard: nothing is started"                   not_logged 'start-instances'
check "guard: it says how many and what to do"      bash -c "echo '$out' | grep -q '2 snapshot-inspection volume(s) still attached' && echo '$out' | grep -q 'snapshot_volume.py status'"
check "guard: asks AWS for the tag on this node"    bash -c "grep -q 'describe-volumes.*Name=tag-key,Values=pisot-snapshot-inspect' '$LOG' && grep -q 'Name=attachment.instance-id,Values=i-test' '$LOG'"
check "guard: sends no start notice"                not_logged 'pisot_ntfy'
check "guard: the tag is the one snapshot_volume.py writes" grep -q "^TAG = 'pisot-snapshot-inspect'" "$HERE/snapshot_volume.py"
reset; out="$(ops start.sh t-aws)"; rc=$?
check "guard: start.sh refuses with code 3"         bash -c "[ $rc = 3 ]"
check "guard: start.sh does not start"              not_logged 'start-instances'
check "guard: start.sh does not unpark either"      not_logged 'parked/t-aws'
check "guard: start.sh says it was refused"         bash -c "echo '$out' | grep -q 'not started'"
reset; out="$(ops start.sh t-aws --dry-run)"; rc=$?
check "guard: --dry-run is refused too"             bash -c "[ $rc = 3 ]"
echo 0 > "$T/vol_body"; reset
out="$(spot_start '')"; rc=$?
check "guard: none attached, the node starts"       bash -c "[ $rc = 0 ] && grep -q 'start-instances' '$LOG'"
echo stopped > "$T/state"; : > "$T/vol_fail"; reset
out="$(spot_start '')"; rc=$?
check "guard: a failed check warns and starts"      bash -c "[ $rc = 0 ] && grep -q 'start-instances' '$LOG' && echo '$out' | grep -q 'could not check for an attached snapshot-inspection volume'"
rm -f "$T/vol_fail"
echo running > "$T/state"; echo 1 > "$T/vol_body"; reset
out="$(ops start.sh t-aws)"
check "guard: a running node is not checked"        bash -c "echo '$out' | grep -q 'already running' && ! grep -q describe-volumes '$LOG'"
echo stopped > "$T/state"; reset
out="$(PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster t-gcp; node_start" 2>&1)"; rc=$?
check "guard: other providers are not asked"        bash -c "[ $rc = 0 ] && ! grep -q describe-volumes '$LOG'"
echo stopped > "$T/state"; echo 1 > "$T/vol_body"; reset
out="$(ops start.sh t-aws --no-wait --yes)"; rc=$?
check "guard: start.sh --no-wait does not report success on a refusal" bash -c "[ $rc = 3 ]"
echo 0 > "$T/vol_body"; : > "$T/start_fail"; reset
out="$(ops start.sh t-aws --no-wait --yes)"; rc=$?
check "start.sh stops with the failure when the cloud start fails" bash -c "[ $rc != 0 ] && echo '$out' | grep -q UnauthorizedOperation"
rm -f "$T/start_fail"
echo 1 > "$T/vol_body"; echo stopped > "$T/state"; reset
out="$(ops teardown.sh t-aws --yes 2>&1)"; rc=$?
check "guard: teardown of a stopped node does not start it, deletes nothing" bash -c "[ $rc != 0 ] && ! grep -q 'start-instances\\|terminate-instances' '$LOG' && echo '$out' | grep -q 'not started; nothing deleted'"
rm -f "$T/vol_body"; echo stopped > "$T/state"

# --- optional PISOT_START_TRACE JSONL ---
TRACE="$T/start_trace.jsonl"; rm -f "$TRACE"
echo stopped > "$T/state"; reset
PISOT_START_TRACE="$TRACE" ops start.sh t-aws >/dev/null
check "PISOT_START_TRACE records wait_state, ssh, service" bash -c "grep -q '\"phase\":\"wait_state_running\"' '$TRACE' && grep -q '\"phase\":\"wait_ssh\"' '$TRACE' && grep -q '\"phase\":\"wait_service\"' '$TRACE'"

# --- START_WAIT=node: confirm a start from the node's own up signal ---
now_s() { date -u +%s; }
up_json() { printf '{"cluster":"t-aws","boot_id":"%s","up_ts":%s,"commit":"%s"}\n' "$1" "$2" "$3" > "$T/up_body"; }
rm -f "$T/up_body"
echo stopped > "$T/state"; reset; out="$(ops start.sh t-aws)"
check "START_WAIT=ssh still confirms over ssh"       bash -c "grep -q '^ssh ' '$LOG' && ! grep -q 'queue/up/t-aws.json' '$LOG'"
up_json bootfresh1234 "$(( $(now_s) + 3 ))" fresh77
echo stopped > "$T/state"; reset; out="$(START_WAIT= ops start.sh t-aws)"
check "the default is the node signal (no ssh)"      bash -c "grep -q 'working (node signal: commit fresh77' <<<'$out' && ! grep -q '^ssh ' '$LOG'"
echo stopped > "$T/state"; reset; out="$(START_WAIT=node ops start.sh t-aws)"
check "node signal: start succeeds"                  grep -q 't-aws: working (node signal: commit fresh77, boot bootfres)' <<<"$out"
check "node signal: reads the up object"             logged 'aws s3 cp s3://bucket/queue/up/t-aws.json -'
check "node signal: no ssh call at all"              not_logged '^ssh '
check "node signal: no journalctl call"              not_logged 'journalctl'
up_json bootfresh1234 "$(( $(now_s) + 3 ))" fresh77
echo stopped > "$T/state"; reset; out="$(START_WAIT=node ops start.sh t-aws --dry-run)"
check "start --dry-run does not crash on the node signal" bash -c "! grep -q 'unbound variable' <<<'$out' && grep -q 't-aws: working' <<<'$out'"
check "start --dry-run starts nothing"               not_logged 'start-instances'
up_json bootold0000 "$(( $(now_s) - 3600 ))" old1234
echo stopped > "$T/state"; reset; out="$(START_WAIT=node START_NODE_WAIT=2 ops start.sh t-aws)"
check "stale signal (older boot) is not accepted"    bash -c "! grep -q 'node signal:' <<<'$out'"
check "stale signal falls back to ssh"               bash -c "grep -q '^ssh ' '$LOG' && grep -q 't-aws: working' <<<'$out'"
check "fallback warns why"                           grep -q 'no fresh up signal' <<<"$out"
rm -f "$T/up_body"
echo stopped > "$T/state"; reset; out="$(START_WAIT=node START_NODE_WAIT=2 ops start.sh t-aws)"
check "missing signal falls back to ssh"             bash -c "grep -q '^ssh ' '$LOG' && grep -q 't-aws: working' <<<'$out'"
up_json bootfresh1234 "$(( $(now_s) + 3 ))" fresh77
echo running > "$T/state"; reset; out="$(START_WAIT=node ops start.sh t-aws)"
check "already running: no signal wait"              grep -q 'already running' <<<"$out"
sed '/PISOT_STATUS_S3_URI/d' "$T/ops/clusters/t-aws.env" > "$T/ops/clusters/t-nouri.env"
echo stopped > "$T/state"; reset; out="$(START_WAIT=node ops start.sh t-nouri)"
check "no status URI falls back to ssh"              bash -c "grep -q '^ssh ' '$LOG' && ! grep -q 'up/' '$LOG'"
rm -f "$T/ops/clusters/t-nouri.env"
TRACE="$T/node_trace.jsonl"; rm -f "$TRACE"; echo stopped > "$T/state"; reset
START_WAIT=node PISOT_START_TRACE="$TRACE" ops start.sh t-aws >/dev/null
check "trace records wait_node_signal"               grep -q '"phase":"wait_node_signal".*polls=1,ok' "$TRACE"

# --- start.sh --expect-commit: warn and exit 3 when the node boots on other code (node stays on) ---
up_json bootfresh1234 "$(( $(now_s) + 3 ))" fresh77
echo stopped > "$T/state"; reset; out="$(START_WAIT=node ops start.sh t-aws --expect-commit=fresh77; echo "rc=$?")"
check "expect-commit: same commit passes"            bash -c "grep -q 'code matches (fresh77)' <<<'$out' && grep -q 'rc=0' <<<'$out'"
echo stopped > "$T/state"; reset; out="$(START_WAIT=node ops start.sh t-aws --expect-commit=fresh77abcdef; echo "rc=$?")"
check "expect-commit: a longer sha still matches"    bash -c "grep -q 'code matches' <<<'$out' && grep -q 'rc=0' <<<'$out'"
echo stopped > "$T/state"; reset; out="$(START_WAIT=node ops start.sh t-aws --expect-commit=other1; echo "rc=$?")"
check "expect-commit: other commit exits 3"          grep -q 'rc=3' <<<"$out"
check "expect-commit: mismatch says so"              grep -q 'CODE MISMATCH: the node runs commit fresh77, expected other1' <<<"$out"
check "expect-commit: mismatch names the fix"        grep -q 'update.sh' <<<"$out"
check "expect-commit: mismatch does not stop the node" not_logged 'stop-instances'
echo stopped > "$T/state"; reset; out="$(START_WAIT=node ops start.sh t-aws; echo "rc=$?")"
check "no expect-commit: unchanged, no check"        bash -c "! grep -q -e 'code matches' -e MISMATCH -e UNCHECKED <<<'$out' && grep -q 'rc=0' <<<'$out'"
echo stopped > "$T/state"; reset; out="$(START_WAIT=node START_EXPECT_COMMIT=other1 ops start.sh t-aws; echo "rc=$?")"
check "START_EXPECT_COMMIT works like the flag"      grep -q 'rc=3' <<<"$out"

# --- START_PUSH=1: hear "up" from the node's ntfy push (needs START_WAIT=node); curl is a stub ---
cat > "$T/bin/curl" <<STUB
#!/bin/bash
echo "curl \$*" >> "$LOG"; echo \$\$ > "$T/curl.pid"
[ -f "$T/push_body" ] && cat "$T/push_body"
[ -f "$T/push_hang" ] && exec /bin/sleep 30
exit 0
STUB
chmod +x "$T/bin/curl"
FAKE_TOPIC=sekrit   # a variable, so the secret scan sees no literal topic
{ cat "$T/ops/clusters/t-aws.env"; echo "PISOT_NTFY_TOPIC=$FAKE_TOPIC"; } > "$T/ops/clusters/t-push.env"
push_msg() {  # push_msg NODE TS BOOT COMMIT: one line of ntfy's JSON stream
  printf '{"id":"x%s","time":%s,"expires":1,"event":"message","topic":"sekrit-up","title":"%s","message":"up node=%s boot=%s ts=%s commit=%s"}\n' "$2" "$2" "$1" "$1" "$3" "$2" "$4" >> "$T/push_body"; }
rm -f "$T/up_body" "$T/push_body" "$T/push_hang" "$T/curl.pid"
echo stopped > "$T/state"; reset; out="$(START_WAIT=node START_NODE_WAIT=1 ops start.sh t-push)"
check "push off by default: no curl"                 not_logged '^curl '
push_msg t-push "$(( $(now_s) + 3 ))" bootpush9999 push77
echo stopped > "$T/state"; reset; out="$(START_WAIT=node START_PUSH=1 START_PUSH_HEAD=5 ops start.sh t-push)"
check "push: start succeeds from the push"           grep -q 't-push: working (node signal via push: commit push77, boot bootpush)' <<<"$out"
check "push: no S3 poll"                             not_logged 'up/t-push'
check "push: no ssh call at all"                     not_logged '^ssh '
check "push: listens on <topic>-up with since="      logged "^curl .*https://ntfy.sh/$FAKE_TOPIC-up/json?since="
check "push: listens before the cloud start"         bash -c "[ \$(grep -n '^curl ' '$LOG' | head -1 | cut -d: -f1) -lt \$(grep -n start-instances '$LOG' | cut -d: -f1) ]"
check "push: the topic is not printed"               bash -c "! grep -q sekrit <<<'$out'"
rm -f "$T/push_body"
push_msg t-push "$(( $(now_s) - 3600 ))" bootold0000 old1234
push_msg other-node "$(( $(now_s) + 3 ))" bootother999 other77
up_json bootfresh1234 "$(( $(now_s) + 3 ))" fresh77
echo stopped > "$T/state"; reset; out="$(START_WAIT=node START_PUSH=1 START_PUSH_HEAD=5 START_NODE_WAIT=5 ops start.sh t-push)"
check "stale and other-node pushes are ignored"      bash -c "! grep -q 'commit old1234\|commit other77' <<<'$out'"
check "then the S3 poll answers (stream had ended)"  grep -q 't-push: working (node signal via s3: commit fresh77' <<<"$out"
rm -f "$T/push_body" "$T/up_body"; : > "$T/push_hang"
echo stopped > "$T/state"; reset; out="$(START_WAIT=node START_PUSH=1 START_PUSH_HEAD=1 START_NODE_WAIT=3 ops start.sh t-push)"
check "no push: S3 poll joins after the head start"  logged 'aws s3 cp s3://bucket/queue/up/t-push.json -'
check "no push, no S3: falls back to ssh"            bash -c "grep -q '^ssh ' '$LOG' && grep -q 'no fresh up signal' <<<'$out'"
check "the curl stream is killed on exit"            bash -c "! kill -0 \$(cat '$T/curl.pid') 2>/dev/null"
rm -f "$T/push_hang"; up_json bootfresh1234 "$(( $(now_s) + 3 ))" fresh77
echo stopped > "$T/state"; reset; out="$(START_WAIT=node START_PUSH=1 START_PUSH_CURL=/nonexistent/curl ops start.sh t-push)"
check "curl missing: plain S3 poll answers"          grep -q 't-push: working (node signal: commit fresh77' <<<"$out"
check "curl missing: no curl call"                   not_logged '^curl '
echo stopped > "$T/state"; reset; out="$(START_WAIT=node START_PUSH=1 ops start.sh t-aws)"
check "no PISOT_NTFY_TOPIC: no curl, S3 poll"        bash -c "! grep -q '^curl ' '$LOG' && grep -q 't-aws: working (node signal: commit' <<<'$out'"
echo stopped > "$T/state"; reset; out="$(START_PUSH=1 ops start.sh t-push)"
check "START_PUSH without START_WAIT=node: ignored"  bash -c "! grep -q '^curl ' '$LOG' && grep -q '^ssh ' '$LOG'"
echo stopped > "$T/state"; reset; : > "$T/push_hang"; out="$(START_WAIT=node START_PUSH=1 ops start.sh t-push --no-wait)"
check "--no-wait kills the stream at once"           bash -c "! kill -0 \$(cat '$T/curl.pid') 2>/dev/null"
rm -f "$T/push_hang"
TRACE="$T/push_trace.jsonl"; rm -f "$TRACE"; echo stopped > "$T/state"; reset
push_msg t-push "$(( $(now_s) + 3 ))" bootpush9999 push77
START_WAIT=node START_PUSH=1 START_PUSH_HEAD=5 PISOT_START_TRACE="$TRACE" ops start.sh t-push >/dev/null
check "trace records wait_node_push"                 grep -q '"phase":"wait_node_push".*push,ok' "$TRACE"
check "trace has no topic"                           bash -c "! grep -q sekrit '$TRACE'"
rm -f "$T/push_body"

# --- SSH connection reuse (ControlMaster) ---
SH="$(mktemp -d -p /tmp pisot.XXXX)"   # short HOME: the control socket path must fit the limit
lib() { PATH="$T/bin:$PATH" HOME="${LIBHOME:-$SH}" bash -c ". '$T/ops/lib.sh'; $1" 2>&1; }
MUXDIR="$SH/.cache/pisot/ssh"
reset; lib "load_cluster t-aws; node_ssh true" >/dev/null
check "ssh reuse is on by default (ControlMaster)"    logged '^ssh .*-o ControlMaster=auto'
check "control path is under ~/.cache/pisot/ssh"      logged "ControlPath=$MUXDIR/t-aws-%C"
check "control persist is 60 s"                       logged 'ControlPersist=60'
check "control dir has mode 700"                      bash -c "[ \$(stat -c %a '$MUXDIR') = 700 ]"
check "control path stays short (macOS limit)"        bash -c "[ \$(( \${#MUXDIR} + 6 + 1 + 40 + 20 )) -lt 104 ]"
reset; lib "load_cluster t-aws; node_scp_from /x '$T'" >/dev/null
check "scp reuses the connection too"                 logged '^scp .*-o ControlMaster=auto'
reset; lib "load_cluster t-oci; node_ssh true" >/dev/null
check "oci ssh reuses the connection"                 logged '^ssh .*-o ControlMaster=auto'
reset; SSH_REUSE=0 lib "load_cluster t-aws; node_ssh true" >/dev/null
check "SSH_REUSE=0 passes no ControlMaster"           bash -c "grep -q '^ssh ' '$LOG' && ! grep -q 'Control' '$LOG'"
reset; lib "load_cluster t-gcp; node_ssh true" >/dev/null
check "gcloud ssh is left alone"                      bash -c "grep -q '^gcloud compute ssh' '$LOG' && ! grep -q 'Control' '$LOG'"
# a stale master must be closed when the node is stopped or started (new host, maybe same address)
mkdir -p "$MUXDIR"; : > "$MUXDIR/t-aws-abc123"; : > "$MUXDIR/t-oci-zzz"
reset; lib "load_cluster t-aws; _CACHED_NODE_IP=1.2.3.4; node_stop_cloud" >/dev/null
check "stop closes the shared connection"             logged "^ssh -o ControlPath=$MUXDIR/t-aws-abc123 -O exit"
check "stop leaves another node's connection alone"   not_logged 't-oci-zzz'
mkdir -p "$T/failbin"; printf '#!/bin/bash\nexit 255\n' > "$T/failbin/ssh"; chmod +x "$T/failbin/ssh"
: > "$MUXDIR/t-aws-dead"
PATH="$T/failbin:$T/bin:$PATH" HOME="$SH" bash -c ". '$T/ops/lib.sh'; load_cluster t-aws; ssh_close_master" >/dev/null 2>&1
check "a socket that will not close is removed"       bash -c "[ ! -e '$MUXDIR/t-aws-dead' ]"
: > "$MUXDIR/t-aws-abc123"; echo stopped > "$T/state"
reset; lib "load_cluster t-aws; node_start" >/dev/null
check "start closes the shared connection"            logged "^ssh -o ControlPath=$MUXDIR/t-aws-abc123 -O exit"
: > "$MUXDIR/t-aws-abc123"; echo running > "$T/state"
reset; SSH_REUSE=0 lib "load_cluster t-aws; node_stop_cloud" >/dev/null
check "SSH_REUSE=0 closes nothing"                    not_logged '-O exit'
reset; lib "load_cluster t-aws; DRY_RUN=1; node_stop_cloud" >/dev/null
check "dry-run closes nothing"                        not_logged '-O exit'
check "a long HOME falls back to a short path in /tmp"   bash -c "LIBHOME=\"$T/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\"; mkdir -p \"\$LIBHOME\"; PATH=\"$T/bin:\$PATH\" HOME=\"\$LIBHOME\" bash -c \". $T/ops/lib.sh; load_cluster t-aws; _ssh_mux_dir\" | grep -q \"^/tmp/pisot-ssh-\""
rm -rf "$MUXDIR" "$SH"

# --- phone notices for changes made from outside the node (docs/NOTIFICATIONS.md) ---
# The sender is replaced by a stub that logs its arguments, so nothing is sent.
NTFY_LOG="$T/ntfy.log"
cat > "$T/ntfy_stub.py" <<'PYEOF'
import os, sys
with open(os.environ['NTFY_LOG'], 'a') as f:
    f.write(' '.join(sys.argv[1:]) + '\n')
PYEOF
# NT= (empty) means no topic; OPS_NOTIFY=0 and DRY_RUN=1 are set per check.
NT_DEFAULT=probe-topic
nlib() { NTFY_LOG="$NTFY_LOG" OPS_NTFY_PY="${NPY:-$T/ntfy_stub.py}" OPS_ACTION_BY=probe PISOT_NTFY_TOPIC="${NT-$NT_DEFAULT}" lib "$1"; }
sent() { grep -qx -- "$1" "$NTFY_LOG"; }
silent() { [ ! -s "$NTFY_LOG" ]; }

echo stopped > "$T/state"; : > "$NTFY_LOG"
nlib "load_cluster t-aws; node_start" >/dev/null
check "node_start sends a start notice"            sent 'node_action action=start by=probe'
echo running > "$T/state"; : > "$NTFY_LOG"
nlib "load_cluster t-aws; node_stop_cloud" >/dev/null
check "node_stop_cloud sends a stop notice"        sent 'node_action action=stop by=probe'
echo running > "$T/state"; : > "$NTFY_LOG"
nlib "load_cluster t-aws; node_terminate" >/dev/null
check "node_terminate sends a delete notice"       sent 'node_action action=delete by=probe'
echo stopped > "$T/state"; : > "$NTFY_LOG"
nlib "load_cluster t-aws; OPS_ACTION_BY=orchestrator node_start" >/dev/null
check "the orchestrator is named as the one who asked" sent 'node_action action=start by=orchestrator'

echo stopped > "$T/state"; : > "$NTFY_LOG"
NT= nlib "load_cluster t-aws; node_start" >/dev/null
check "no topic: no notice, and the start still happens" silent
check "...and the node did start"                  bash -c "[ \"\$(cat '$T/state')\" = running ]"
echo stopped > "$T/state"; : > "$NTFY_LOG"
OPS_NOTIFY=0 nlib "load_cluster t-aws; node_start" >/dev/null
check "OPS_NOTIFY=0: no notice"                    silent
echo stopped > "$T/state"; : > "$NTFY_LOG"
nlib "load_cluster t-aws; DRY_RUN=1; node_start" >/dev/null
check "dry run: no notice"                         silent
echo stopped > "$T/state"; : > "$NTFY_LOG"
nlib "load_cluster t-aws; run() { return 1; }; node_start; echo rc=\$?" > "$T/rc.out"
check "a failed start sends no notice"             silent
check "...and still fails"                         grep -q 'rc=1' "$T/rc.out"
echo stopped > "$T/state"; : > "$NTFY_LOG"
NPY=/nonexistent/sender.py nlib "load_cluster t-aws; node_start; echo rc=\$?" > "$T/rc.out"
check "a sender that fails never fails the action" grep -q 'rc=0' "$T/rc.out"

# The scripts: each names itself as the one who asked.
echo none > "$T/state"; : > "$NTFY_LOG"
NTFY_LOG="$NTFY_LOG" OPS_NTFY_PY="$T/ntfy_stub.py" PISOT_NTFY_TOPIC="$NT_DEFAULT" ops deploy.sh t-aws --yes >/dev/null
check "deploy.sh sends a created notice"           sent 'node_action action=deploy by=deploy.sh'
: > "$NTFY_LOG"
NTFY_LOG="$NTFY_LOG" OPS_NTFY_PY="$T/ntfy_stub.py" PISOT_NTFY_TOPIC="$NT_DEFAULT" ops update.sh t-aws >/dev/null
check "update.sh sends a restart notice"           sent 'node_action action=restart by=update.sh detail=update to the latest code'
echo 0 > "$T/env_value"; : > "$NTFY_LOG"
NTFY_LOG="$NTFY_LOG" OPS_NTFY_PY="$T/ntfy_stub.py" PISOT_NTFY_TOPIC="$NT_DEFAULT" ops set_env.sh t-aws PISOT_JOBS_STAY_FOR_HELD_MIN=35 --yes >/dev/null
check "set_env.sh sends a restart notice"          sent 'node_action action=restart by=set_env.sh detail=set PISOT_JOBS_STAY_FOR_HELD_MIN=35 in node.env'
: > "$NTFY_LOG"
NTFY_LOG="$NTFY_LOG" OPS_NTFY_PY="$T/ntfy_stub.py" PISOT_NTFY_TOPIC="$NT_DEFAULT" ops stop.sh t-aws >/dev/null
check "stop.sh sends a stop notice"                sent 'node_action action=stop by=stop.sh'
: > "$NTFY_LOG"
NTFY_LOG="$NTFY_LOG" OPS_NTFY_PY="$T/ntfy_stub.py" PISOT_NTFY_TOPIC="$NT_DEFAULT" ops start.sh t-aws >/dev/null
check "start.sh sends a start notice"              sent 'node_action action=start by=start.sh'
: > "$NTFY_LOG"
NTFY_LOG="$NTFY_LOG" OPS_NTFY_PY="$T/ntfy_stub.py" PISOT_NTFY_TOPIC="$NT_DEFAULT" ops start.sh t-aws >/dev/null
check "start.sh on a running node sends nothing"   silent
NTFY_LOG="$NTFY_LOG" OPS_NTFY_PY="$T/ntfy_stub.py" PISOT_NTFY_TOPIC="$NT_DEFAULT" ops teardown.sh t-aws --yes --no-archive >/dev/null
check "teardown.sh sends a delete notice"          sent 'node_action action=delete by=teardown.sh'

# --- node_interrupt: the machine is stopped or reset the way a Spot reclaim would (job.py interrupt) ---
nint() { PATH="$T/bin:$PATH" HOME="$T/home" bash -c ". '$T/ops/lib.sh'; load_cluster $1; node_interrupt $2" >/dev/null 2>&1; }
echo running > "$T/state"; reset; nint t-gcp notice; rc=$?
check "interrupt notice: stops the instance (ACPI)"              logged 'compute instances stop node1 --project proj --zone us-central1-a'
check "interrupt notice: does not reset"                         not_logged 'instances reset'
check "interrupt notice: returns 0"                              bash -c "[ $rc = 0 ]"
reset; nint t-gcp abrupt; rc=$?
check "interrupt abrupt: resets the instance (power cut)"        logged 'compute instances reset node1 --project proj --zone us-central1-a'
check "interrupt abrupt: does not stop"                          not_logged 'instances stop'
check "interrupt abrupt: returns 0"                              bash -c "[ $rc = 0 ]"
reset; nint t-gcp sideways; rc=$?
check "interrupt: a bad mode touches nothing"                    not_logged 'compute instances'
check "interrupt: a bad mode returns 2"                          bash -c "[ $rc = 2 ]"
reset; nint t-aws notice; rc=$?
check "interrupt: not Google Cloud touches nothing"              not_logged 'compute instances'
check "interrupt: not Google Cloud returns 2"                    bash -c "[ $rc = 2 ]"

echo; echo "passed $PASS, failed $FAIL"; [ "$FAIL" = 0 ]
